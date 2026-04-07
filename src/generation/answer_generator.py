"""LLM 답변 생성 모듈.

검색 결과를 context로 조합하여 LLM에 전달하고 답변을 생성합니다.
Sliding Window: 검색된 청크의 앞뒤 인접 청크를 자동 포함하여 문맥 단절 보완.
"""
from __future__ import annotations

from collections.abc import Generator
from typing import Optional

from src.llm.base import LLMProvider, LLMResponse, UsageTracker
from src.ingestion.metadata_store import load_mechanical_metadata


# ──────────────────────────────────────────────
# System Prompt (Hallucination 방지)
# ──────────────────────────────────────────────

_SYSTEM_PROMPT = """당신은 RFP(제안요청서) 문서 전문 분석 AI입니다.

반드시 아래 규칙을 지켜주세요:
1. 제공된 [참고 문서]에 명시된 정보만 사용하세요. 일반 상식이나 추측을 추가하지 마세요.
2. 정보가 부족하면 "이 부분에 대한 정보가 확인되지 않습니다"라고 명시하세요.
3. 답변에서 참조한 문서는 출처 번호 [1], [2] 등으로 정확히 매핑하세요.
4. 문서의 정확한 용어를 사용하세요. 추상적 표현으로 대체하지 마세요.
5. 멀티파트 질문은 각 파트별로 분리하여 답변하세요.
6. 답변은 한국어로 작성하세요."""


# ──────────────────────────────────────────────
# Sliding Window
# ──────────────────────────────────────────────

def _expand_with_sliding_window(
    search_results: list,
    chunk_contents: dict[str, str] | None = None,
) -> list:
    """검색된 청크의 앞뒤 인접 청크를 추가하여 문맥 단절을 보완합니다.

    mechanical.json의 prev_id/next_id를 이용합니다.
    """
    if chunk_contents is None:
        return search_results

    mechanical = load_mechanical_metadata()
    seen_ids = {r.chunk_id for r in search_results}
    expanded = list(search_results)

    for result in search_results:
        meta = mechanical.get(result.chunk_id, {})
        for neighbor_key in ("prev_id", "next_id"):
            neighbor_id = meta.get(neighbor_key)
            if neighbor_id and neighbor_id not in seen_ids and neighbor_id in chunk_contents:
                seen_ids.add(neighbor_id)
                # 인접 청크를 낮은 점수로 추가 (원본 결과 순위를 보존)
                from src.search.hybrid_fusion import HybridSearchResult
                neighbor_meta = mechanical.get(neighbor_id, {})
                expanded.append(HybridSearchResult(
                    chunk_id=neighbor_id,
                    content=chunk_contents[neighbor_id],
                    score=0.0,
                    metadata=neighbor_meta,
                ))

    return expanded


# ──────────────────────────────────────────────
# Context Builder
# ──────────────────────────────────────────────

def _build_context(search_results: list, max_chars: int = 12000) -> str:
    """검색 결과를 LLM 프롬프트용 context 문자열로 변환합니다."""
    parts = []
    total_chars = 0

    for i, result in enumerate(search_results, start=1):
        header = result.metadata.get("header_path", "")
        page = result.metadata.get("page_range", "")
        source_info = f"[{i}] {header}"
        if page:
            source_info += f" (p.{page})"

        content = result.content
        if total_chars + len(content) > max_chars:
            remaining = max_chars - total_chars
            if remaining > 200:
                content = content[:remaining] + "..."
            else:
                break

        parts.append(f"{source_info}\n{content}")
        total_chars += len(content)

    return "\n\n".join(parts)


# ──────────────────────────────────────────────
# AnswerGenerator
# ──────────────────────────────────────────────

class AnswerGenerator:
    """검색 결과를 기반으로 LLM 답변을 생성합니다."""

    def __init__(
        self,
        provider: LLMProvider,
        tracker: UsageTracker | None = None,
    ):
        self.provider = provider
        self.tracker = tracker

    def generate(
        self,
        query: str,
        search_results: list,
        sliding_window: bool = False,
        chunk_contents: dict[str, str] | None = None,
        use_metadata: bool = False,
        metadata_model: str | None = None,
    ) -> LLMResponse:
        """검색 결과 기반 답변 생성.

        Args:
            query: 사용자 질문
            search_results: HybridSearchResult 리스트
            sliding_window: Sliding Window 문맥 확장 사용
            chunk_contents: {chunk_id: content} 맵 (sliding window용)
            use_metadata: 미사용 (하위 호환)
            metadata_model: 미사용 (하위 호환)

        Returns:
            LLMResponse (text, input_tokens, output_tokens, total_cost, ...)
        """
        if sliding_window:
            search_results = _expand_with_sliding_window(search_results, chunk_contents)

        context = _build_context(search_results)
        prompt = f"[참고 문서]\n{context}\n\n[질문]\n{query}"

        response = self.provider.generate(prompt, system_prompt=_SYSTEM_PROMPT, max_tokens=2048)

        if self.tracker:
            self.tracker.record(response)

        return response

    def verify_answer(
        self,
        query: str,
        answer: str,
        search_results: list,
        provider: "LLMProvider | None" = None,
    ) -> dict:
        """답변이 참고 문서에 근거하는지 검증합니다.

        Args:
            query: 사용자 질문
            answer: 생성된 답변
            search_results: 검색 결과
            provider: 검증용 LLM (None이면 self.provider 사용)

        Returns:
            {"grounded": bool, "reason": str, "cost": float, "latency_ms": float}
        """
        context = _build_context(search_results, max_chars=8000)
        verify_prompt = f"""아래 [참고 문서]와 [답변]을 비교하여 답변이 문서에 근거하는지 판단하세요.

[참고 문서]
{context}

[질문]
{query}

[답변]
{answer}

판단 기준:
1. 답변의 핵심 주장이 참고 문서에 명시되어 있는가?
2. 문서에 없는 정보를 추측하거나 꾸며내지 않았는가?

반드시 아래 형식으로만 답하세요:
GROUNDED: YES 또는 NO
REASON: (한 줄 이유)"""

        p = provider or self.provider
        response = p.generate(verify_prompt, system_prompt="당신은 답변 검증기입니다. 답변이 제공된 문서에 근거하는지만 판단하세요.", max_tokens=128)

        text = response.text.strip()
        grounded = "YES" in text.split("\n")[0].upper()
        reason = ""
        for line in text.split("\n"):
            if line.strip().upper().startswith("REASON:"):
                reason = line.split(":", 1)[1].strip()
                break

        return {
            "grounded": grounded,
            "reason": reason,
            "input_tokens": response.input_tokens,
            "output_tokens": response.output_tokens,
            "cost": response.total_cost,
            "latency_ms": response.latency_ms,
        }

    def generate_with_history(
        self,
        query: str,
        search_results: list,
        history: list[dict] | None = None,
        sliding_window: bool = False,
        chunk_contents: dict[str, str] | None = None,
    ) -> LLMResponse:
        """Multi-turn: 대화 히스토리를 포함한 답변 생성.

        Args:
            query: 현재 질문
            search_results: 검색 결과
            history: [{"role": "user"|"assistant", "content": "..."}, ...]
            sliding_window: Sliding Window 사용
            chunk_contents: chunk 내용 맵
        """
        if sliding_window:
            search_results = _expand_with_sliding_window(search_results, chunk_contents)

        context = _build_context(search_results)

        messages = [{"role": "system", "content": _SYSTEM_PROMPT}]

        # 이전 대화 히스토리 추가
        if history:
            for msg in history:
                messages.append({"role": msg["role"], "content": msg["content"]})

        # 현재 질문 + context
        user_content = f"[참고 문서]\n{context}\n\n[질문]\n{query}"
        messages.append({"role": "user", "content": user_content})

        response = self.provider.generate_chat(messages, max_tokens=2048)

        if self.tracker:
            self.tracker.record(response)

        return response

    def generate_stream(
        self,
        query: str,
        search_results: list,
        sliding_window: bool = False,
        chunk_contents: dict[str, str] | None = None,
    ) -> Generator[str, None, Optional[LLMResponse]]:
        """스트리밍 답변 생성. 텍스트 청크를 yield합니다.

        Args:
            query: 사용자 질문
            search_results: 검색 결과
            sliding_window: Sliding Window 사용
            chunk_contents: chunk 내용 맵

        Yields:
            str: 텍스트 청크
        """
        if sliding_window:
            search_results = _expand_with_sliding_window(search_results, chunk_contents)

        context = _build_context(search_results)
        prompt = f"[참고 문서]\n{context}\n\n[질문]\n{query}"

        gen = self.provider.stream_generate(prompt, system_prompt=_SYSTEM_PROMPT, max_tokens=2048)

        try:
            while True:
                chunk = next(gen)
                yield chunk
        except StopIteration as e:
            # stream_generate의 return 값 (LLMResponse)
            response = e.value
            if response and self.tracker:
                self.tracker.record(response)
            return response
