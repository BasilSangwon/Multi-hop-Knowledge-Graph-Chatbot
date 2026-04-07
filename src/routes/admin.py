"""어드민 API 라우트: /admin, /api/admin/*."""
import os
import re
import json
import time
import asyncio
from pathlib import Path

from fastapi import APIRouter, Request, UploadFile, File
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse

from src.schemas import (
    ChatRequest, SearchTestRequest, QATestRequest,
    BuildRequest, GraphExtractRequest, RetryFailedRequest,
)
from src.dependencies import (
    get_base_dir, get_templates, get_collection_instance,
    get_keyword_engine, get_vector_engine, get_graph_engine,
    get_hybrid_engine,
)
from src.search.query_analysis import (
    extract_query_entities as _extract_query_entities,
    should_use_graph as _should_use_graph,
)
from src.search.reranker import get_reranker
from src.admin.task_manager import get_task_manager
from src.routes.chat import chat_endpoint
from config.settings import (
    SEARCH_TOP_K, DATA_DIR, MODEL_CONFIGS,
    HYBRID_KEYWORD_WEIGHT, HYBRID_VECTOR_WEIGHT, HYBRID_GRAPH_WEIGHT,
    GRAPH_MAX_HOPS, GRAPH_CYPHER_ENABLED, GRAPH_CYPHER_MODEL, GRAPH_CYPHER_MAX_HOPS,
    CHUNK_MAX_CHARS, CHUNK_MAX_TOKENS,
)

router = APIRouter()


# ──────────────────────────────────────────
# Admin Dashboard Page
# ──────────────────────────────────────────

@router.get("/admin", response_class=HTMLResponse)
async def admin_page(request: Request):
    templates = get_templates()
    return templates.TemplateResponse("admin.html", {"request": request})


# ──────────────────────────────────────────
# Admin: Search Test & Config APIs
# ──────────────────────────────────────────

@router.post("/api/admin/search-test")
async def admin_search_test(request: SearchTestRequest):
    """검색 테스트: BM25/Vector/Graph 개별 결과 + RRF 융합 반환."""
    keyword_engine = get_keyword_engine()
    vector_engine = get_vector_engine()
    graph_engine = get_graph_engine()
    hybrid_engine = get_hybrid_engine()
    base_dir = get_base_dir()

    query = request.query.strip()
    top_k = max(1, min(50, request.top_k))
    fetch_k = top_k * 3

    # 엔티티 추출
    entities = _extract_query_entities(query)

    # BM25 단독
    bm25_raw = keyword_engine.search(query, top_k=fetch_k)
    bm25_out = [
        {"chunk_id": r.chunk_id, "score": r.score,
         "header_path": r.metadata.get("header_path", "")}
        for r in bm25_raw[:top_k]
    ]

    # Vector 단독
    vec_raw = vector_engine.search(query, top_k=fetch_k)
    vec_out = [
        {"chunk_id": r.chunk_id, "score": r.score,
         "header_path": r.metadata.get("header_path", "")}
        for r in vec_raw[:top_k]
    ]

    # Graph 단독
    graph_out = []
    if graph_engine.available and entities:
        graph_raw = graph_engine.search_entities(entities, max_hops=GRAPH_MAX_HOPS)
        graph_out = [
            {"chunk_id": r.chunk_id, "score": r.score, "path": r.path}
            for r in graph_raw[:top_k]
        ]

    # RRF 융합
    use_graph = graph_engine.available and _should_use_graph(query, entities, request.use_cypher)
    mode = "3way" if use_graph else "basic"
    rrf_raw = hybrid_engine.search(
        query, top_k=top_k, mode=mode,
        entities=entities, use_cypher=request.use_cypher,
    )
    rrf_out = [
        {
            "chunk_id": r.chunk_id, "score": r.score,
            "keyword_score": r.keyword_score, "vector_score": r.vector_score,
            "graph_score": r.graph_score,
            "header_path": r.metadata.get("header_path", ""),
        }
        for r in rrf_raw
    ]

    # Reranker 적용 (실제 서빙과 동일 조건)
    reranked_out = []
    reranked_results = list(rrf_raw)
    try:
        reranker = get_reranker()
        reranked_results = reranker.rerank(query, reranked_results, top_k=top_k)
        reranked_out = [
            {
                "chunk_id": r.chunk_id, "rerank_score": r.rerank_score,
                "rrf_score": r.score,
                "header_path": r.metadata.get("header_path", ""),
                "content_preview": r.content[:200],
            }
            for r in reranked_results
        ]
    except Exception as e:
        reranked_out = [{"error": str(e)}]

    result = {
        "query": query,
        "entities": entities,
        "mode": mode,
        "bm25": bm25_out,
        "vector": vec_out,
        "graph": graph_out,
        "rrf": rrf_out,
        "rrf_reranked": reranked_out,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
    }

    # JSON 자동 저장
    search_log_dir = os.path.join(base_dir, "data", "search_logs")
    os.makedirs(search_log_dir, exist_ok=True)
    ts = time.strftime("%y%m%d_%H%M%S")
    safe_query = re.sub(r'[^\w가-힣]', '_', query)[:30]
    log_path = os.path.join(search_log_dir, f"search_{ts}_{safe_query}.json")
    with open(log_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    return JSONResponse(result)


# ──────────────────────────────────────────
# Admin: QA Auto Test (질문지 기반 답변 생성 + 검증)
# ──────────────────────────────────────────

def _parse_qa_questions(md_path: str) -> list[dict]:
    """질문지.md를 파싱하여 [{id, question, expected, page}] 리스트 반환."""
    questions = []
    if not os.path.exists(md_path):
        return questions
    with open(md_path, "r", encoding="utf-8") as f:
        content = f.read()

    blocks = re.split(r"### (Q\d+-\d+)", content)
    for i in range(1, len(blocks) - 1, 2):
        qid = blocks[i].strip()
        body = blocks[i + 1]
        q_match = re.search(r"\*\*질문\*\*:\s*(.+)", body)
        e_match = re.search(r"\*\*기대 답변\*\*:\s*(.+)", body)
        p_match = re.search(r"\*\*정답 근거\*\*:\s*(.+)", body)
        if q_match and e_match:
            questions.append({
                "id": qid,
                "question": q_match.group(1).strip(),
                "expected": e_match.group(1).strip(),
                "page": p_match.group(1).strip() if p_match else "",
            })
    return questions


@router.get("/api/admin/qa-questions")
async def admin_qa_questions():
    """질문지.md에서 질문 목록을 반환합니다."""
    base_dir = get_base_dir()
    qa_path = os.path.join(base_dir, "docs", "질문지.md")
    questions = _parse_qa_questions(qa_path)
    return JSONResponse({"questions": questions, "total": len(questions)})


@router.post("/api/admin/qa-test")
async def admin_qa_test(request: QATestRequest):
    """단일 질문 또는 전체 질문에 대해 답변 생성 + 기대답변 비교."""
    base_dir = get_base_dir()
    qa_path = os.path.join(base_dir, "docs", "질문지.md")
    all_questions = _parse_qa_questions(qa_path)
    if not all_questions:
        return JSONResponse({"error": "질문지.md를 찾을 수 없거나 파싱 실패"}, status_code=404)

    # 선택된 질문만 필터링
    if request.question_ids:
        targets = [q for q in all_questions if q["id"] in request.question_ids]
    else:
        targets = all_questions

    results = []
    for qa in targets:
        try:
            # /api/chat과 동일한 파이프라인 (캐시 미사용)
            chat_req = ChatRequest(
                message=qa["question"],
                model=request.model,
                use_cache=False,
            )
            resp = await chat_endpoint(chat_req)
            body = json.loads(resp.body.decode("utf-8"))

            answer = body.get("answer", "")
            exp = qa["expected"]
            exp_norm = re.sub(r'(\d),(\d)', r'\1\2', exp)
            exp_norm = re.sub(r'(\d)\.(\d)', r'\1_\2', exp_norm)
            expected_keywords = [
                kw.strip().strip('.').strip()
                for kw in re.split(r'[,，·、→↔;；\[\]()（）]', exp_norm)
                if len(kw.strip().strip('.').strip()) >= 2
            ]
            expected_keywords = [kw.replace('_', '.') for kw in expected_keywords]
            answer_nospace = answer.replace(" ", "")

            def _kw_match(kw, ans, ans_ns):
                """키워드 매칭: 정확 매칭 → 토큰 부분 매칭"""
                if kw in ans or kw.replace(" ", "") in ans_ns:
                    return True
                if len(kw) > 4:
                    tokens = [t for t in re.split(r'[\s→./:·,]', kw) if len(t) >= 2]
                    if tokens:
                        hit = sum(1 for t in tokens if t in ans or t in ans_ns)
                        return hit / len(tokens) >= 0.6
                return False

            matched = [kw for kw in expected_keywords if _kw_match(kw, answer, answer_nospace)]
            match_ratio = len(matched) / len(expected_keywords) if expected_keywords else 0

            results.append({
                "id": qa["id"],
                "question": qa["question"],
                "expected": qa["expected"],
                "answer": answer[:800],
                "matched_keywords": matched,
                "total_keywords": len(expected_keywords),
                "match_ratio": round(match_ratio, 2),
                "pass": match_ratio >= 0.5,
                "confidence": body.get("confidence", {}).get("level", ""),
                "cost": body.get("stats", {}).get("cost", 0),
                "latency": body.get("stats", {}).get("latency", 0),
            })
        except Exception as e:
            results.append({
                "id": qa["id"],
                "question": qa["question"],
                "expected": qa["expected"],
                "answer": f"오류: {e}",
                "matched_keywords": [],
                "total_keywords": 0,
                "match_ratio": 0,
                "pass": False,
                "confidence": "",
                "cost": 0,
                "latency": 0,
            })

    passed = sum(1 for r in results if r["pass"])
    total_cost = sum(r["cost"] for r in results)
    return JSONResponse({
        "model": request.model,
        "total": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "pass_rate": round(passed / len(results), 2) if results else 0,
        "total_cost": round(total_cost, 6),
        "results": results,
    })


@router.get("/api/admin/config")
async def admin_config():
    """현재 서버 설정값 반환."""
    return JSONResponse({
        "search": {
            "SEARCH_TOP_K": SEARCH_TOP_K,
            "HYBRID_KEYWORD_WEIGHT": HYBRID_KEYWORD_WEIGHT,
            "HYBRID_VECTOR_WEIGHT": HYBRID_VECTOR_WEIGHT,
            "HYBRID_GRAPH_WEIGHT": HYBRID_GRAPH_WEIGHT,
        },
        "graph": {
            "GRAPH_MAX_HOPS": GRAPH_MAX_HOPS,
            "GRAPH_CYPHER_ENABLED": GRAPH_CYPHER_ENABLED,
            "GRAPH_CYPHER_MODEL": GRAPH_CYPHER_MODEL,
            "GRAPH_CYPHER_MAX_HOPS": GRAPH_CYPHER_MAX_HOPS,
        },
        "chunking": {
            "CHUNK_MAX_CHARS": CHUNK_MAX_CHARS,
            "CHUNK_MAX_TOKENS": CHUNK_MAX_TOKENS,
        },
        "models": list(MODEL_CONFIGS.keys()),
    })


# ──────────────────────────────────────────
# Admin: Build / Extract / Task Management
# ──────────────────────────────────────────

@router.post("/api/admin/build")
async def admin_build(request: BuildRequest):
    """Vector DB 빌드 (ingest.py 실행)."""
    tm = get_task_manager()

    args = ["-m", "scripts.ingest", "--data-dir", request.data_dir]
    label = f"Build ({request.mode})"

    if request.mode == "incremental":
        args.append("--incremental")
    if request.from_meta:
        args.append("--from-meta")
    if request.llm_models:
        args.extend(["--llm-models"] + request.llm_models)

    result = tm.start_task(args, label)
    if "error" in result:
        return JSONResponse(result, status_code=409)
    return JSONResponse(result)


@router.post("/api/admin/extract-graph")
async def admin_extract_graph(request: GraphExtractRequest):
    """Knowledge Graph 트리플 추출."""
    tm = get_task_manager()

    args = [
        "-m", "scripts.ingest",
        "--data-dir", request.data_dir,
        "--from-meta",
        "--extract-graph",
        "--graph-model", request.graph_model,
    ]
    label = f"Graph Extract ({request.graph_model})"

    result = tm.start_task(args, label)
    if "error" in result:
        return JSONResponse(result, status_code=409)
    return JSONResponse(result)


@router.post("/api/admin/retry-failed")
async def admin_retry_failed(request: RetryFailedRequest):
    """실패한 트리플 재추출 + Neo4j 반영."""
    tm = get_task_manager()

    args = [
        "-m", "scripts.retry_failed_triples",
        "--data-dir", request.data_dir,
        "--graph-model", request.graph_model,
    ]
    if request.chunk_ids:
        args.extend(["--chunk-ids"] + request.chunk_ids)

    label = f"Retry Failed ({len(request.chunk_ids) or 'auto'} chunks)"

    result = tm.start_task(args, label)
    if "error" in result:
        return JSONResponse(result, status_code=409)
    return JSONResponse(result)


@router.post("/api/admin/load-neo4j")
async def admin_load_neo4j():
    """triples.json을 Neo4j에 적재."""
    tm = get_task_manager()

    args = [
        "-c",
        "import sys, os; "
        "sys.path.insert(0, os.getcwd()); "
        "from src.search.graph_search import GraphSearchEngine; "
        "from src.ingestion.metadata_store import load_graph_triples; "
        "engine = GraphSearchEngine(); "
        "engine.setup_schema(); "
        "triples = load_graph_triples(); "
        "print(f'Triples: {len(triples.get(\"triples\", []))}') if triples else print('No triples found'); "
        "engine.load_triples(triples) if triples else None; "
        "h = engine.health_check(); "
        "print(f'Neo4j: Entities={h.get(\"entities\",0)}, Relations={h.get(\"relations\",0)}, Chunks={h.get(\"chunks\",0)}'); "
        "engine.close()"
    ]
    label = "Load triples to Neo4j"

    result = tm.start_task(args, label)
    if "error" in result:
        return JSONResponse(result, status_code=409)
    return JSONResponse(result)


@router.get("/api/admin/task/status")
async def admin_task_status():
    """현재 태스크 상태 조회."""
    tm = get_task_manager()
    return JSONResponse(tm.get_status())


@router.get("/api/admin/task/logs")
async def admin_task_logs():
    """태스크 로그 SSE 스트리밍."""
    tm = get_task_manager()

    async def event_generator():
        offset = 0
        for _ in range(10):
            st = tm.get_status()
            if st.get("status") != "idle":
                break
            await asyncio.sleep(0.3)

        while True:
            lines = tm.get_logs(offset)
            for line in lines:
                yield f"data: {json.dumps({'line': line}, ensure_ascii=False)}\n\n"
                offset += 1

            st = tm.get_status()
            if st.get("status") in ("completed", "failed", "cancelled"):
                for line in tm.get_logs(offset):
                    yield f"data: {json.dumps({'line': line}, ensure_ascii=False)}\n\n"
                yield f"event: done\ndata: {json.dumps(st, ensure_ascii=False)}\n\n"
                break

            if st.get("status") == "idle":
                yield f"event: done\ndata: {json.dumps({'status': 'idle'}, ensure_ascii=False)}\n\n"
                break

            await asyncio.sleep(0.3)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.post("/api/admin/task/cancel")
async def admin_task_cancel():
    """실행 중인 태스크 취소."""
    tm = get_task_manager()
    result = tm.cancel()
    if "error" in result:
        return JSONResponse(result, status_code=400)
    return JSONResponse(result)


@router.get("/api/admin/index-stats")
async def admin_index_stats():
    """인덱스 및 메타데이터 통계."""
    from src.ingestion.metadata_store import (
        load_mechanical_metadata, load_graph_triples,
    )

    collection = get_collection_instance()
    graph_engine = get_graph_engine()

    stats = {}

    try:
        stats["chromadb_count"] = collection.count()
    except Exception:
        stats["chromadb_count"] = 0

    try:
        mech = load_mechanical_metadata()
        stats["mechanical_chunks"] = len(mech) if mech else 0
    except Exception:
        stats["mechanical_chunks"] = 0

    try:
        triples = load_graph_triples()
        if triples:
            stats["graph_triples"] = len(triples.get("triples", []))
            stats["graph_entities"] = len(triples.get("entities", {}))
            stats["graph_model"] = triples.get("model", "")
        else:
            stats["graph_triples"] = 0
            stats["graph_entities"] = 0
    except Exception:
        stats["graph_triples"] = 0
        stats["graph_entities"] = 0

    stats["neo4j"] = graph_engine.health_check()
    stats["available_models"] = list(MODEL_CONFIGS.keys())

    return JSONResponse(stats)


@router.post("/api/admin/benchmark")
async def admin_benchmark(request: Request):
    """멀티홉 벤치마크 실행."""
    tm = get_task_manager()
    body = await request.json()
    model = body.get("model", "gemini-2.0-flash")
    hops = body.get("hops", [1, 2, 3, 4, 5])
    no_cache = body.get("no_cache", True)

    args = ["-m", "scripts.benchmark_multihop", "--model", model, "--hops"] + [str(h) for h in hops]
    if no_cache:
        args.append("--no-cache")

    label = f"Benchmark [{model}] hops={hops}"
    result = tm.start_task(args, label)
    if "error" in result:
        return JSONResponse(result, status_code=409)
    return JSONResponse(result)


@router.get("/api/admin/benchmark/results")
async def admin_benchmark_results():
    """가장 최근 벤치마크 결과 JSON 반환."""
    base_dir = get_base_dir()
    results_dir = os.path.join(base_dir, "data", "benchmark_results")
    if not os.path.isdir(results_dir):
        return JSONResponse({"error": "No results found"}, status_code=404)

    files = sorted(
        [f for f in os.listdir(results_dir) if f.startswith("multihop_") and f.endswith(".json")],
        reverse=True,
    )
    if not files:
        return JSONResponse({"error": "No results found"}, status_code=404)

    with open(os.path.join(results_dir, files[0]), encoding="utf-8") as f:
        data = json.load(f)
    data["filename"] = files[0]
    return JSONResponse(data)


@router.post("/api/admin/upload")
async def admin_upload(file: UploadFile = File(...)):
    """MD 파일 업로드 → data/markdown/ 저장 후 인제스트 자동 트리거."""
    if not file.filename or not file.filename.endswith(".md"):
        return JSONResponse({"error": "MD 파일만 업로드 가능합니다."}, status_code=400)

    upload_dir = Path(DATA_DIR) / "markdown"
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest = upload_dir / file.filename

    content = await file.read()
    dest.write_bytes(content)
    print(f"[UPLOAD] {file.filename} → {dest}")

    tm = get_task_manager()
    args = ["-m", "scripts.ingest", "--data-dir", str(upload_dir), "--incremental"]
    result = tm.start_task(args, f"Ingest (upload: {file.filename})")

    return JSONResponse({
        "status": "ok",
        "filename": file.filename,
        "size": len(content),
        "ingest": result,
    })


@router.post("/api/admin/eval")
async def admin_eval_quality(request: Request):
    """LLM-as-Judge 품질 평가 실행."""
    tm = get_task_manager()
    body = await request.json()
    model = body.get("model", "gemini-2.0-flash")
    eval_model = body.get("eval_model", "gemini-2.0-flash")
    limit = body.get("limit")

    use_reranker = body.get("use_reranker", False)

    args = ["-m", "scripts.eval_quality", "--model", model, "--eval-model", eval_model]
    if limit:
        args.extend(["--limit", str(limit)])
    if use_reranker:
        args.append("--reranker")

    label = f"Quality Eval [{model}] judge={eval_model}"
    result = tm.start_task(args, label)
    if "error" in result:
        return JSONResponse(result, status_code=409)
    return JSONResponse(result)


@router.get("/api/admin/eval/results")
async def admin_eval_results():
    """가장 최근 품질 평가 결과 JSON 반환."""
    base_dir = get_base_dir()
    results_dir = os.path.join(base_dir, "data", "benchmark_results")
    if not os.path.isdir(results_dir):
        return JSONResponse({"error": "No results found"}, status_code=404)

    files = sorted(
        [f for f in os.listdir(results_dir) if f.startswith("quality_") and f.endswith(".json")],
        reverse=True,
    )
    if not files:
        return JSONResponse({"error": "No evaluation results found"}, status_code=404)

    with open(os.path.join(results_dir, files[0]), encoding="utf-8") as f:
        data = json.load(f)
    data["filename"] = files[0]
    return JSONResponse(data)


# ═══════════════════════════════════ QA 데이터 CRUD ═══════════════════════════════════

def _get_qa_path() -> str:
    base_dir = get_base_dir()
    return os.path.join(base_dir, "tests", "test_data", "qa_pairs.json")


def _load_qa():
    qa_path = _get_qa_path()
    if not os.path.exists(qa_path):
        return []
    with open(qa_path, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_qa(data):
    qa_path = _get_qa_path()
    os.makedirs(os.path.dirname(qa_path), exist_ok=True)
    with open(qa_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


@router.get("/api/admin/qa")
async def get_qa_list():
    """QA 데이터셋 전체 조회."""
    qa_list = _load_qa()
    categories = {}
    for qa in qa_list:
        cat = qa.get("category", "unknown")
        categories[cat] = categories.get(cat, 0) + 1
    return JSONResponse({"total": len(qa_list), "categories": categories, "items": qa_list})


@router.post("/api/admin/qa")
async def add_qa(request: Request):
    """QA 항목 추가."""
    body = await request.json()
    question = body.get("question", "").strip()
    answer = body.get("answer", "").strip()
    category = body.get("category", "factual").strip()
    if not question or not answer:
        return JSONResponse({"error": "question과 answer는 필수입니다"}, status_code=400)
    qa_list = _load_qa()
    qa_list.append({"question": question, "answer": answer, "category": category})
    _save_qa(qa_list)
    return JSONResponse({"status": "added", "total": len(qa_list)})


@router.put("/api/admin/qa/{index}")
async def update_qa(index: int, request: Request):
    """QA 항목 수정."""
    body = await request.json()
    qa_list = _load_qa()
    if index < 0 or index >= len(qa_list):
        return JSONResponse({"error": "유효하지 않은 인덱스"}, status_code=404)
    if "question" in body:
        qa_list[index]["question"] = body["question"].strip()
    if "answer" in body:
        qa_list[index]["answer"] = body["answer"].strip()
    if "category" in body:
        qa_list[index]["category"] = body["category"].strip()
    _save_qa(qa_list)
    return JSONResponse({"status": "updated", "item": qa_list[index]})


@router.delete("/api/admin/qa/{index}")
async def delete_qa(index: int):
    """QA 항목 삭제."""
    qa_list = _load_qa()
    if index < 0 or index >= len(qa_list):
        return JSONResponse({"error": "유효하지 않은 인덱스"}, status_code=404)
    removed = qa_list.pop(index)
    _save_qa(qa_list)
    return JSONResponse({"status": "deleted", "removed": removed, "total": len(qa_list)})


# ═══════════════════════════════════ 서버 관리 ═══════════════════════════════════

@router.post("/api/admin/restart")
async def admin_restart():
    """서버 프로세스 재시작 (파일 touch로 uvicorn reload 트리거)."""
    base_dir = get_base_dir()
    restart_marker = os.path.join(base_dir, ".restart_trigger")

    async def _trigger():
        await asyncio.sleep(0.3)
        with open(restart_marker, "w") as f:
            f.write(str(time.time()))

    asyncio.create_task(_trigger())
    return JSONResponse({"status": "restarting"})
