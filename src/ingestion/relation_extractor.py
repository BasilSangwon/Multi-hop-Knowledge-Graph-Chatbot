"""Knowledge Graph 트리플 추출 (LLM 기반).

청크 텍스트 + 기계적 메타데이터(엔티티 힌트) → (주어, 관계, 목적어) 트리플 추출.
llm_extractor.py와 동일한 패턴으로 구현.
"""
from __future__ import annotations

import json
import logging
import os
import re
from functools import lru_cache
from src.ingestion.markdown_parser import Chunk
from src.llm.base import LLMResponse, UsageTracker
from src.utils import parse_llm_json

logger = logging.getLogger(__name__)

# 재시도 횟수
MAX_RETRIES = 2

_ONTOLOGY_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "config", "ontology.yaml",
)


@lru_cache(maxsize=1)
def _load_ontology() -> dict:
    """config/ontology.yaml을 로드합니다. 없으면 기본값 반환."""
    try:
        import yaml
        with open(_ONTOLOGY_PATH, encoding="utf-8") as f:
            return yaml.safe_load(f)
    except FileNotFoundError:
        logger.warning("ontology.yaml not found at %s. Using defaults.", _ONTOLOGY_PATH)
        return {
            "entity_types": ["기관명", "시스템명", "기술명", "금액", "날짜"],
            "relation_types": ["발주", "연동", "포함", "담당", "준수"],
        }
    except Exception as e:
        logger.warning("ontology.yaml load failed: %s. Using defaults.", e)
        return {
            "entity_types": ["기관명", "시스템명", "기술명", "금액", "날짜"],
            "relation_types": ["발주", "연동", "포함", "담당", "준수"],
        }


def _build_system_prompt() -> str:
    """ontology.yaml 기반으로 시스템 프롬프트를 동적 생성합니다."""
    ont = _load_ontology()
    entity_list = ", ".join(ont.get("entity_types", []))
    relation_list = ", ".join(ont.get("relation_types", []))
    return f"""당신은 한국어 문서에서 지식 그래프 트리플을 추출하는 전문가입니다.

주어진 텍스트와 참고 엔티티를 기반으로 (Subject, Predicate, Object) 트리플을 추출하세요.

규칙:
1. Subject/Object는 구체적 엔티티 ({entity_list} 등)
2. Predicate는 두 엔티티 간의 관계를 간결하게 표현 ({relation_list} 등)
3. 텍스트에 명시된 관계만 추출 (추론/추측 금지)
4. 동일 엔티티는 가장 짧고 공식적인 명칭으로 통일
5. JSON 배열로만 출력, 다른 텍스트 없이

출력 형식:
[
  {{"s": "주어", "p": "관계", "o": "목적어"}},
  ...
]

트리플이 없으면 빈 배열 [] 을 출력하세요."""


TRIPLE_USER_PROMPT = """다음 텍스트에서 엔티티 간 관계를 트리플로 추출하세요.

텍스트:
---
{content}
---

참고 엔티티 (metadata에서 추출됨):
{entity_hints}

위 텍스트에서 엔티티 간의 관계를 (Subject, Predicate, Object) 형태로 추출하세요.
JSON 배열로만 응답하세요."""


def _build_entity_hints(chunk: Chunk, mechanical_meta: dict | None = None) -> str:
    """청크의 기계적 메타데이터에서 엔티티 힌트를 구성합니다."""
    hints = []
    meta = mechanical_meta or chunk.metadata

    # top_nouns
    top_nouns = meta.get("top_nouns", [])
    if top_nouns:
        # top_nouns는 [["단어", 횟수], ...] 형식
        if isinstance(top_nouns, list) and top_nouns:
            if isinstance(top_nouns[0], list):
                nouns = [n[0] for n in top_nouns[:10]]
            else:
                nouns = top_nouns[:10]
            hints.append(f"- 주요 명사: {nouns}")

    # dates
    dates = meta.get("dates", [])
    if dates:
        hints.append(f"- 날짜: {dates}")

    # currencies
    currencies = meta.get("currencies", [])
    if currencies:
        hints.append(f"- 금액: {currencies}")

    # product_codes
    product_codes = meta.get("product_codes", [])
    if product_codes:
        hints.append(f"- 제품코드: {product_codes}")

    # model_names
    model_names = meta.get("model_names", [])
    if model_names:
        hints.append(f"- 모델명: {model_names}")

    # bold_keywords
    bold_keywords = meta.get("bold_keywords", [])
    if bold_keywords:
        hints.append(f"- 강조 키워드: {bold_keywords[:10]}")

    if not hints:
        hints.append("- (없음)")

    return "\n".join(hints)


def _parse_triples(text: str) -> list[dict]:
    """LLM 출력에서 트리플 JSON 배열을 파싱합니다.

    파싱 실패 시 json.JSONDecodeError를 raise하여 extract_triples()의
    retry 로직이 정상 작동하도록 한다.
    """
    triples = parse_llm_json(
        text, strip_thinking=True, extract_array=True, default=None
    )
    if triples is None:
        raise json.JSONDecodeError("Failed to parse triples from LLM response", text[:100], 0)

    if not isinstance(triples, list):
        return []

    # 유효한 트리플만 필터링
    valid = []
    for t in triples:
        if isinstance(t, dict) and "s" in t and "p" in t and "o" in t:
            # 빈 값 제거
            if t["s"].strip() and t["p"].strip() and t["o"].strip():
                valid.append({
                    "s": t["s"].strip(),
                    "p": t["p"].strip(),
                    "o": t["o"].strip(),
                })

    return valid


def extract_triples(
    chunk: Chunk,
    llm_provider,
    tracker: UsageTracker | None = None,
    mechanical_meta: dict | None = None,
) -> tuple[list[dict], LLMResponse | None]:
    """단일 청크에서 트리플을 추출합니다.

    Args:
        chunk: 청크 객체
        llm_provider: LLM 프로바이더
        tracker: 비용 추적기
        mechanical_meta: 해당 청크의 기계적 메타데이터 (엔티티 힌트용)

    Returns:
        (트리플 리스트, LLM 응답) — 실패 시 ([], None)
    """
    entity_hints = _build_entity_hints(chunk, mechanical_meta)
    prompt = TRIPLE_USER_PROMPT.format(
        content=chunk.content[:3000],
        entity_hints=entity_hints,
    )

    last_response = None
    system_prompt = _build_system_prompt()  # ontology.yaml 기반 동적 생성
    for attempt in range(MAX_RETRIES + 1):
        try:
            response = llm_provider.generate(
                prompt=prompt,
                system_prompt=system_prompt,
                max_tokens=1024,
            )
            last_response = response

            if tracker:
                tracker.record(response)

            triples = _parse_triples(response.text)
            return triples, response, False  # success

        except json.JSONDecodeError:
            if attempt < MAX_RETRIES:
                logger.warning(
                    "Triple extraction JSON parse failed for %s (attempt %d/%d)",
                    chunk.chunk_id, attempt + 1, MAX_RETRIES + 1,
                )
                continue
            logger.error(
                "Triple extraction failed after %d attempts for %s",
                MAX_RETRIES + 1, chunk.chunk_id,
            )
            return [], last_response, True  # failed

        except Exception as e:
            logger.error("Triple extraction error for %s: %s", chunk.chunk_id, e)
            return [], last_response, True  # failed

    return [], last_response, True  # failed


def _extract_single(args: tuple) -> tuple[int, str, str, list[dict], object, bool]:
    """ThreadPoolExecutor용 래퍼. 반환값에 에러 여부 포함."""
    idx, chunk, llm_provider, tracker, chunk_meta = args
    triples, response, had_error = extract_triples(chunk, llm_provider, tracker, chunk_meta)
    return idx, chunk.chunk_id, chunk.source_file, triples, response, had_error


def extract_all_triples(
    chunks: list[Chunk],
    llm_provider,
    tracker: UsageTracker | None = None,
    mechanical_metadata: dict[str, dict] | None = None,
    max_workers: int = 6,
) -> dict:
    """모든 청크에서 트리플을 병렬 추출합니다.

    Args:
        chunks: 청크 리스트
        llm_provider: LLM 프로바이더
        tracker: 비용 추적기
        mechanical_metadata: {chunk_id: {metadata}} 기계적 메타데이터
        max_workers: 병렬 워커 수 (기본 8)

    Returns:
        triples.json 저장용 dict
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    mech_meta = mechanical_metadata or {}
    all_triples = []
    entity_chunks: dict[str, set] = {}
    failed_chunk_ids: list[str] = []

    total = len(chunks)
    completed = 0

    # 작업 목록 생성
    tasks = [
        (i, chunk, llm_provider, tracker, mech_meta.get(chunk.chunk_id))
        for i, chunk in enumerate(chunks)
    ]

    print(f"  Starting parallel extraction: {total} chunks, {max_workers} workers")

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(_extract_single, task): task[1].chunk_id
            for task in tasks
        }

        for future in as_completed(futures):
            completed += 1
            try:
                idx, chunk_id, source_file, triples, _, had_error = future.result()

                for t in triples:
                    all_triples.append({
                        "subject": t["s"],
                        "predicate": t["p"],
                        "object": t["o"],
                        "chunk_id": chunk_id,
                        "source_file": source_file,
                    })
                    for ent in [t["s"], t["o"]]:
                        if ent not in entity_chunks:
                            entity_chunks[ent] = set()
                        entity_chunks[ent].add(chunk_id)

                if had_error:
                    failed_chunk_ids.append(chunk_id)

                print(f"  [{completed}/{total}] {len(all_triples)} triples ({len(triples)} new)")

            except Exception as e:
                failed_chunk_ids.append(futures[future])
                print(f"  [{completed}/{total}] ERROR: {e}")

    # 엔티티 목록 정리
    entities = {}
    for name, cids in entity_chunks.items():
        entities[name] = {
            "type": "unknown",
            "aliases": [],
            "chunk_ids": sorted(cids),
        }

    # 실패 chunk_id를 파일에 저장
    if failed_chunk_ids:
        import os
        failed_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
            "data", "metadata", "graph", "failed_chunks.json",
        )
        os.makedirs(os.path.dirname(failed_path), exist_ok=True)
        with open(failed_path, "w", encoding="utf-8") as f:
            json.dump(failed_chunk_ids, f, ensure_ascii=False, indent=2)
        print(f"  Failed chunks saved: {failed_path} ({len(failed_chunk_ids)} chunks)")

    return {
        "version": "1.0",
        "model": llm_provider.model_name,
        "triples": all_triples,
        "entities": entities,
        "failed_chunk_ids": failed_chunk_ids,
    }
