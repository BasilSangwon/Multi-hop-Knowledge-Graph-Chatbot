"""LLM 기반 메타데이터 추출 (요약, 카테고리, 엔티티).

모든 LLM 모델로 동일 작업을 수행하여 비용/품질 비교 데이터를 생성합니다.
"""
from __future__ import annotations

import json
from src.ingestion.markdown_parser import Chunk
from src.llm.base import LLMResponse, UsageTracker

EXTRACTION_SYSTEM_PROMPT = """You are a metadata extraction assistant.
Given a document chunk, extract structured metadata in JSON format.
Always respond with valid JSON only, no markdown formatting."""

EXTRACTION_USER_PROMPT = """Analyze the following document chunk and extract metadata.

Document chunk:
---
{content}
---

Return a JSON object with these fields:
- "summary": A concise 1-2 sentence summary in the same language as the content
- "category": One of ["guide", "reference", "troubleshooting", "faq", "specification", "overview", "tutorial", "other"]
- "entities": A list of key entities (product names, technologies, features) mentioned (max 10)
- "difficulty": One of ["beginner", "intermediate", "advanced"]
- "actionable": true if the chunk contains step-by-step instructions, false otherwise

Respond with valid JSON only."""


def extract_llm_metadata(
    chunk: Chunk,
    llm_provider,
    tracker: UsageTracker | None = None,
) -> tuple[dict, LLMResponse]:
    """LLM을 사용하여 청크에서 메타데이터를 추출합니다.

    Returns:
        (추출된 메타데이터 dict, LLM 응답 객체)
    """
    prompt = EXTRACTION_USER_PROMPT.format(content=chunk.content[:3000])

    response = llm_provider.generate(
        prompt=prompt,
        system_prompt=EXTRACTION_SYSTEM_PROMPT,
        max_tokens=512,
    )

    if tracker:
        tracker.record(response)

    # JSON 파싱
    try:
        text = response.text.strip()
        # 마크다운 코드블록 제거
        if text.startswith("```"):
            text = text.split("\n", 1)[1]
            text = text.rsplit("```", 1)[0]
        metadata = json.loads(text)
    except (json.JSONDecodeError, IndexError):
        metadata = {
            "summary": response.text[:200],
            "category": "other",
            "entities": [],
            "difficulty": "intermediate",
            "actionable": False,
            "parse_error": True,
        }

    return metadata, response


def _extract_single_llm(args: tuple) -> tuple[int, dict]:
    """ThreadPoolExecutor용 래퍼."""
    idx, chunk, llm_provider, tracker = args
    metadata, _ = extract_llm_metadata(chunk, llm_provider, tracker)
    return idx, metadata


def extract_all_llm(
    chunks: list[Chunk],
    llm_provider,
    tracker: UsageTracker | None = None,
    prefix: str = "llm",
    max_workers: int = 6,
) -> list[Chunk]:
    """모든 청크에 LLM 기반 메타데이터를 병렬 추가합니다.

    Args:
        prefix: 메타데이터 키 접두사 (모델 구분용, 예: "gpt4o", "claude")
        max_workers: 병렬 워커 수 (기본 8)
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    total = len(chunks)
    completed = 0

    tasks = [(i, chunk, llm_provider, tracker) for i, chunk in enumerate(chunks)]
    results: dict[int, dict] = {}

    print(f"    Starting parallel extraction: {total} chunks, {max_workers} workers")

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(_extract_single_llm, task): task[0]
            for task in tasks
        }

        for future in as_completed(futures):
            completed += 1
            try:
                idx, metadata = future.result()
                results[idx] = metadata
                if completed % 5 == 0 or completed == total:
                    print(f"    [{completed}/{total}] LLM metadata extracted")
            except Exception as e:
                print(f"    [{completed}/{total}] ERROR: {e}")

    # 결과를 원래 순서대로 청크에 적용
    for idx, metadata in results.items():
        for key, value in metadata.items():
            chunks[idx].metadata[f"{prefix}_{key}"] = value

    return chunks
