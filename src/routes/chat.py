"""채팅 API 라우트: /api/chat, /api/chat/stream."""
import re
import json
import asyncio

from fastapi import APIRouter
from fastapi.responses import JSONResponse, StreamingResponse

from src.schemas import ChatRequest
from src.dependencies import (
    get_graph_engine, get_hybrid_engine, get_chunk_contents,
)
from src.search.scoring import calculate_confidence, get_related_sections
from src.search.query_analysis import (
    extract_query_entities as _extract_query_entities,
    should_use_graph as _should_use_graph,
)
from src.search.query_rewriter import QueryRewriter
from src.search.reranker import get_reranker
from src.generation.answer_generator import AnswerGenerator
from src.llm import get_provider
from src.llm.base import UsageTracker
from src.cache import get_cache
from src.session import get_session_store
from config.settings import (
    SEARCH_TOP_K, GRAPH_CYPHER_ENABLED,
    CONTEXT_RERANK_MIN_SCORE, CONTEXT_MIN_CHUNKS,
)

router = APIRouter()


@router.post("/api/chat")
async def chat_endpoint(request: ChatRequest):
    try:
        graph_engine = get_graph_engine()
        hybrid_engine = get_hybrid_engine()
        chunk_contents = get_chunk_contents()

        query = request.message
        model_name = request.model
        cache = get_cache()

        print(f"\n{'='*60}")
        print(f"[REQUEST] model={model_name}  cache={request.use_cache}")
        print(f"[REQUEST] query=\"{query}\"")

        # 0. 캐시 확인
        if request.use_cache:
            cached = cache.get(query, model_name)
            if cached:
                print(f"[CACHE] HIT → 캐시 응답 반환")
                return JSONResponse({
                    "answer": cached.answer,
                    "sources": cached.sources,
                    "confidence": {"score": 0.9, "level": "high", "label": "확실함 (캐시)"},
                    "related_sections": [],
                    "config": {"model": model_name},
                    "stats": {
                        "input_tokens": cached.input_tokens,
                        "output_tokens": cached.output_tokens,
                        "cost": 0.0,
                        "latency": 0,
                        "cached": True,
                        "original_cost": round(cached.total_cost, 6),
                    }
                })

        # 1. Hybrid Search (스마트 라우팅: 관계 쿼리만 3-way, 단순 조회는 2-way)
        search_mode = "basic"
        query_entities = []
        use_cypher = request.use_cypher and GRAPH_CYPHER_ENABLED

        if graph_engine.available:
            query_entities = _extract_query_entities(query)
            if _should_use_graph(query, query_entities, use_cypher):
                search_mode = "3way"
                print(f"[GRAPH] 3-way 모드 (entities={query_entities}, cypher={use_cypher})")
            else:
                print(f"[GRAPH] 2-way 모드 (단순 조회, entities={query_entities})")

        # 1-1. Query Expansion: 동의어/공식 용어로 보조 쿼리 생성 (항상 실행)
        expanded_queries = []
        try:
            rewriter = QueryRewriter()
            expansion = rewriter.rewrite(query)
            if expansion and expansion.queries:
                expanded_queries = [q for q in expansion.queries if q.strip() != query.strip()]
                if expanded_queries:
                    print(f"[EXPAND] 확장 쿼리: {expanded_queries}")
        except Exception as e:
            print(f"[EXPAND] 스킵: {e}")

        search_results = hybrid_engine.search(
            query, top_k=SEARCH_TOP_K,
            mode=search_mode, entities=query_entities,
            use_cypher=use_cypher,
        )

        # 1-2. 확장 쿼리로 보조 검색 → 결과 병합 (원본에 없는 청크만 추가)
        if expanded_queries:
            seen_chunks = {r.chunk_id for r in search_results}
            for eq in expanded_queries[:2]:
                eq_results = hybrid_engine.search(eq, top_k=5, mode="basic")
                for res in eq_results:
                    if res.chunk_id not in seen_chunks:
                        seen_chunks.add(res.chunk_id)
                        search_results.append(res)
            search_results.sort(key=lambda x: x.score, reverse=True)
            search_results = search_results[:SEARCH_TOP_K]

        # 2. 신뢰도 점수 계산
        confidence = calculate_confidence(search_results, search_mode)
        top_score = search_results[0].score if search_results else 0
        print(f"[SEARCH] Query: \"{query}\"")
        print(f"[SEARCH] 1차 검색({search_mode}) → 신뢰도: {confidence['level']} (top_score={top_score:.4f})")

        # 2-0. 2-way로 시작했는데 신뢰도 낮고 엔티티 있으면 → 3-way로 에스컬레이션
        if search_mode == "basic" and confidence["level"] == "low" and query_entities:
            print(f"[GRAPH] 신뢰도 낮음 → 3-way 에스컬레이션 (entities={query_entities})")
            search_results = hybrid_engine.search(
                query, top_k=SEARCH_TOP_K,
                mode="3way", entities=query_entities,
                use_cypher=False,
            )
            search_mode = "3way_escalated"
            confidence = calculate_confidence(search_results, search_mode)
            top_score = search_results[0].score if search_results else 0
            print(f"[GRAPH] 에스컬레이션 후 신뢰도: {confidence['level']} (top_score={top_score:.4f})")

        # 2-0.5. 포커스 보조 검색: 쿼리 마지막 명사구만으로 보완 검색
        _focus_m = re.search(r'([가-힣A-Za-z0-9\s]{4,30})[은는]\s*\?$', query)
        if _focus_m:
            _focus_q = _focus_m.group(1).strip()
            if _focus_q.lower() != query.lower():
                _focus_results = hybrid_engine.search(_focus_q, top_k=5, mode="basic")
                _seen = {r.chunk_id for r in search_results}
                _added = [r for r in _focus_results if r.chunk_id not in _seen]
                if _added:
                    print(f"[FOCUS] '{_focus_q}' → +{len(_added)}개 보완")
                    search_results = sorted(
                        search_results + _added, key=lambda x: x.score, reverse=True
                    )[:SEARCH_TOP_K]

        # 2-0.7. Query Decomposition: 복합 질문 분해
        decompose_result = None
        if QueryRewriter.should_decompose(query):
            try:
                rewriter = QueryRewriter()
                decompose_result = rewriter.decompose(query)
                if decompose_result.decomposed:
                    n_subs = len(decompose_result.sub_queries)
                    adaptive_k = min(n_subs * 5, 25)
                    print(f"[DECOMPOSE] 복합 질문 분해 → {n_subs}개 서브쿼리 (adaptive_k={adaptive_k})")
                    for i, sq in enumerate(decompose_result.sub_queries):
                        print(f"[DECOMPOSE]   SQ{i+1}: \"{sq}\"")
                    seen_chunks = {r.chunk_id for r in search_results}
                    for sq in decompose_result.sub_queries:
                        sq_results = hybrid_engine.search(sq, top_k=SEARCH_TOP_K)
                        for res in sq_results:
                            if res.chunk_id not in seen_chunks:
                                seen_chunks.add(res.chunk_id)
                                search_results.append(res)
                    search_results.sort(key=lambda x: x.score, reverse=True)
                    search_results = search_results[:adaptive_k]
                    confidence = calculate_confidence(search_results, search_mode)
            except Exception as e:
                print(f"[DECOMPOSE] 실패: {e}")

        # 2-1. 신뢰도가 낮으면 Query Rewriting 시도 (Fallback)
        _REWRITE_SKIP_THRESHOLD = 0.022
        rewrite_result = None
        if confidence["level"] == "low" and top_score < _REWRITE_SKIP_THRESHOLD and not (decompose_result and decompose_result.decomposed):
            try:
                print(f"[REWRITE] 신뢰도 낮음 → Query Rewriting 실행...")
                rewriter = QueryRewriter()
                rewrite_result = rewriter.rewrite(query)

                for i, q in enumerate(rewrite_result.queries):
                    print(f"[REWRITE]   Q{i+1}: \"{q}\"")

                seen_chunks = {r.chunk_id for r in search_results}
                for rewritten_query in rewrite_result.queries:
                    if rewritten_query.strip().lower() != query.strip().lower():
                        additional_results = hybrid_engine.search(rewritten_query, top_k=SEARCH_TOP_K)
                        for res in additional_results:
                            if res.chunk_id not in seen_chunks:
                                seen_chunks.add(res.chunk_id)
                                search_results.append(res)

                search_results.sort(key=lambda x: x.score, reverse=True)
                search_results = search_results[:SEARCH_TOP_K * 2]

                confidence = calculate_confidence(search_results, search_mode)
                new_top_score = search_results[0].score if search_results else 0
                print(f"[SEARCH] 2차 검색 → 신뢰도: {confidence['level']} (top_score={new_top_score:.4f})")
                confidence["label"] += " (리라이팅 적용)"
            except Exception as e:
                print(f"[REWRITE] 실패: {e}")

        # 2-2. Cross-encoder Reranking (검색 결과 재정렬)
        rerank_k = adaptive_k if (decompose_result and decompose_result.decomposed) else SEARCH_TOP_K
        try:
            reranker = get_reranker()
            search_results = reranker.rerank(query, search_results, top_k=rerank_k)
            print(f"[RERANK] Cross-encoder 적용 완료 (top_k={rerank_k})")
        except Exception as e:
            print(f"[RERANK] 스킵: {e}")

        # 2-3. MVC 컨텍스트 필터링: rerank_score 낮은 노이즈 청크 제거
        pre_filter_count = len(search_results)
        if pre_filter_count > CONTEXT_MIN_CHUNKS:
            filtered = [r for r in search_results if r.rerank_score >= CONTEXT_RERANK_MIN_SCORE]
            if len(filtered) < CONTEXT_MIN_CHUNKS:
                filtered = search_results[:CONTEXT_MIN_CHUNKS]
            if len(filtered) < pre_filter_count:
                print(f"[MVC] 컨텍스트 필터링: {pre_filter_count}개 → {len(filtered)}개 (threshold={CONTEXT_RERANK_MIN_SCORE})")
            search_results = filtered

        # 3. 관련 섹션 추출
        related_sections = get_related_sections(search_results, top_n=5)

        # 4. Answer Generation (with Sliding Window)
        tracker = UsageTracker()
        provider = get_provider(model_name)
        generator = AnswerGenerator(provider, tracker)

        # Multi-turn: 세션 히스토리가 있으면 generate_with_history 사용
        session_store = get_session_store()
        history = None
        if request.session_id:
            session_store.get_or_create(request.session_id)
            history = session_store.get_history(request.session_id)

        if history:
            response = await asyncio.to_thread(
                generator.generate_with_history,
                query, search_results,
                history=history,
                sliding_window=True,
                chunk_contents=chunk_contents,
            )
        else:
            response = await asyncio.to_thread(
                generator.generate,
                query, search_results,
                sliding_window=True,
                chunk_contents=chunk_contents,
            )

        # 4-1. 답변 자가 검증 (저비용 모델로 hallucination 체크)
        verification = None
        try:
            verify_provider = get_provider("gemini-2.0-flash-lite")
            verification = await asyncio.to_thread(
                generator.verify_answer,
                query, response.text, search_results,
                provider=verify_provider,
            )
            if not verification["grounded"]:
                confidence["level"] = "low"
                confidence["label"] = "검증 실패: " + (verification.get("reason") or "근거 부족")
                print(f"[VERIFY] NOT GROUNDED: {verification['reason']}")
            else:
                print(f"[VERIFY] GROUNDED (cost=${verification['cost']:.5f})")
        except Exception as e:
            print(f"[VERIFY] 스킵: {e}")

        # 세션에 대화 기록 저장
        if request.session_id:
            session_store.add_message(request.session_id, "user", query)
            session_store.add_message(request.session_id, "assistant", response.text)

        # 5. Format Response
        sources = []
        for res in search_results:
            sources.append({
                "chunk_id": res.chunk_id,
                "header": res.metadata.get("header_path", "N/A"),
                "page_range": res.metadata.get("page_range", ""),
                "score": round(res.score, 4),
                "content": res.content[:300] + "..." if len(res.content) > 300 else res.content,
            })

        result = {
            "answer": response.text,
            "sources": sources,
            "confidence": confidence,
            "related_sections": related_sections,
            "config": {"model": model_name},
            "stats": {
                "input_tokens": response.input_tokens,
                "output_tokens": response.output_tokens,
                "cost": round(
                    response.total_cost
                    + (rewrite_result.cost_usd if rewrite_result else 0)
                    + (decompose_result.cost_usd if decompose_result else 0)
                    + (verification["cost"] if verification else 0),
                    6,
                ),
                "latency": round(
                    response.latency_ms
                    + (rewrite_result.latency_ms if rewrite_result else 0)
                    + (decompose_result.latency_ms if decompose_result else 0)
                    + (verification["latency_ms"] if verification else 0),
                    0,
                ),
                "cached": False,
                "rewritten": rewrite_result is not None,
                "rewrite_queries": rewrite_result.queries if rewrite_result else None,
                "decomposed": decompose_result.decomposed if decompose_result else False,
                "sub_queries": decompose_result.sub_queries if decompose_result and decompose_result.decomposed else None,
                "verified": verification["grounded"] if verification else None,
            }
        }

        # 6. 캐시 저장
        if request.use_cache:
            cache.set(
                query=query,
                model=model_name,
                answer=response.text,
                sources=sources,
                input_tokens=response.input_tokens,
                output_tokens=response.output_tokens,
                total_cost=response.total_cost,
                latency_ms=response.latency_ms,
            )

        print(f"[DONE] conf={confidence['level']}  cost=${result['stats']['cost']}  latency={result['stats']['latency']}ms")
        return JSONResponse(result)

    except Exception as e:
        import traceback
        traceback.print_exc()
        return JSONResponse({"error": str(e)}, status_code=500)


@router.post("/api/chat/stream")
async def chat_stream_endpoint(request: ChatRequest):
    """스트리밍 채팅 엔드포인트 (SSE) — Multi-turn 세션 지원."""
    try:
        graph_engine = get_graph_engine()
        hybrid_engine = get_hybrid_engine()
        chunk_contents = get_chunk_contents()

        query = request.message
        model_name = request.model
        use_cypher = request.use_cypher and GRAPH_CYPHER_ENABLED

        # Multi-turn 세션 관리
        session_store = get_session_store()
        session_id = request.session_id
        if session_id:
            session_id = session_store.get_or_create(session_id)
        else:
            session_id = session_store.get_or_create()
        history = session_store.get_history(session_id) if session_id else []

        # 검색 (동기 → to_thread)
        search_mode = "basic"
        query_entities = []
        if graph_engine.available:
            query_entities = _extract_query_entities(query)
            if _should_use_graph(query, query_entities, use_cypher):
                search_mode = "3way"

        search_results = await asyncio.to_thread(
            hybrid_engine.search,
            query, SEARCH_TOP_K, None, search_mode, None, query_entities, use_cypher,
        )

        # Reranking + MVC 필터링
        try:
            reranker = get_reranker()
            search_results = reranker.rerank(query, search_results, top_k=SEARCH_TOP_K)
        except Exception as e:
            print(f"[STREAM-RERANK] 스킵: {e}")

        pre_count = len(search_results)
        if pre_count > CONTEXT_MIN_CHUNKS:
            filtered = [r for r in search_results if r.rerank_score >= CONTEXT_RERANK_MIN_SCORE]
            if len(filtered) < CONTEXT_MIN_CHUNKS:
                filtered = search_results[:CONTEXT_MIN_CHUNKS]
            search_results = filtered

        # 소스 정보
        sources = [
            {
                "chunk_id": res.chunk_id,
                "header": res.metadata.get("header_path", "N/A"),
                "score": round(res.score, 4),
            }
            for res in search_results[:5]
        ]

        # 스트리밍 답변 생성 (asyncio.Queue 브릿지)
        provider = get_provider(model_name)
        generator = AnswerGenerator(provider)
        queue: asyncio.Queue = asyncio.Queue()
        collected_text = []

        def run_stream():
            """동기 generator → Queue로 청크 전달."""
            gen = generator.generate_stream(
                query, search_results,
                sliding_window=True,
                chunk_contents=chunk_contents,
            )
            try:
                while True:
                    chunk = next(gen)
                    collected_text.append(chunk)
                    queue.put_nowait(chunk)
            except StopIteration:
                pass
            finally:
                queue.put_nowait(None)

        async def event_generator():
            yield f"data: {json.dumps({'type': 'session', 'session_id': session_id}, ensure_ascii=False)}\n\n"
            yield f"data: {json.dumps({'type': 'sources', 'sources': sources}, ensure_ascii=False)}\n\n"

            stream_task = asyncio.get_event_loop().run_in_executor(None, run_stream)

            while True:
                chunk = await queue.get()
                if chunk is None:
                    break
                yield f"data: {json.dumps({'type': 'chunk', 'text': chunk}, ensure_ascii=False)}\n\n"

            await stream_task

            full_answer = "".join(collected_text)
            session_store.add_message(session_id, "user", query)
            session_store.add_message(session_id, "assistant", full_answer)

            verified = None
            try:
                verify_provider = get_provider("gemini-2.0-flash-lite")
                vgen = AnswerGenerator(verify_provider)
                vresult = await asyncio.to_thread(
                    vgen.verify_answer,
                    query, full_answer, search_results,
                )
                verified = vresult["grounded"]
            except Exception:
                pass

            yield f"data: {json.dumps({'type': 'done', 'verified': verified})}\n\n"

        return StreamingResponse(event_generator(), media_type="text/event-stream")

    except Exception as e:
        import traceback
        traceback.print_exc()
        return JSONResponse({"error": str(e)}, status_code=500)
