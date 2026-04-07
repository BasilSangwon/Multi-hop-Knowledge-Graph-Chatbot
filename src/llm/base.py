from __future__ import annotations

import time
from abc import ABC, abstractmethod
from collections.abc import Generator
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class LLMResponse:
    """LLM 호출 결과를 담는 데이터 클래스."""
    text: str
    model_name: str
    input_tokens: int
    output_tokens: int
    input_cost: float      # USD
    output_cost: float     # USD
    latency_ms: float      # 밀리초

    @property
    def total_cost(self) -> float:
        return self.input_cost + self.output_cost

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "model_name": self.model_name,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "input_cost": self.input_cost,
            "output_cost": self.output_cost,
            "total_cost": self.total_cost,
            "total_tokens": self.total_tokens,
            "latency_ms": self.latency_ms,
        }


@dataclass
class UsageTracker:
    """전체 세션의 누적 토큰 사용량 및 비용을 추적합니다."""
    records: list[dict] = field(default_factory=list)

    @property
    def total_input_tokens(self) -> int:
        return sum(r["input_tokens"] for r in self.records)

    @property
    def total_output_tokens(self) -> int:
        return sum(r["output_tokens"] for r in self.records)

    @property
    def total_cost(self) -> float:
        return sum(r["total_cost"] for r in self.records)

    def record(self, response: LLMResponse) -> None:
        self.records.append(response.to_dict())

    def summary_by_model(self) -> dict[str, dict]:
        """모델별 사용량 요약을 반환합니다."""
        summary: dict[str, dict] = {}
        for r in self.records:
            model = r["model_name"]
            if model not in summary:
                summary[model] = {
                    "calls": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "total_cost": 0.0,
                    "total_latency_ms": 0.0,
                }
            summary[model]["calls"] += 1
            summary[model]["input_tokens"] += r["input_tokens"]
            summary[model]["output_tokens"] += r["output_tokens"]
            summary[model]["total_cost"] += r["total_cost"]
            summary[model]["total_latency_ms"] += r["latency_ms"]
        return summary

    def reset(self) -> None:
        self.records.clear()


class LLMProvider(ABC):
    """모든 LLM 프로바이더의 추상 기반 클래스."""

    def __init__(self, model_name: str):
        from config.settings import MODEL_CONFIGS
        self.model_name = model_name
        self.config = MODEL_CONFIGS[model_name]
        self.model_id = self.config["model_id"]
        self.input_cost_per_1m = self.config["input_cost_per_1m"]
        self.output_cost_per_1m = self.config["output_cost_per_1m"]

    def _calculate_cost(self, input_tokens: int, output_tokens: int) -> tuple[float, float]:
        """토큰 수로 비용(USD)을 계산합니다."""
        input_cost = (input_tokens / 1_000_000) * self.input_cost_per_1m
        output_cost = (output_tokens / 1_000_000) * self.output_cost_per_1m
        return input_cost, output_cost

    def generate(self, prompt: str, system_prompt: str = "", max_tokens: int = 1024) -> LLMResponse:
        """프롬프트에 대한 LLM 응답을 생성하고 비용/토큰을 추적합니다."""
        start = time.perf_counter()
        text, input_tokens, output_tokens = self._call_api(prompt, system_prompt, max_tokens)
        latency_ms = (time.perf_counter() - start) * 1000

        input_cost, output_cost = self._calculate_cost(input_tokens, output_tokens)

        return LLMResponse(
            text=text,
            model_name=self.model_name,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            input_cost=input_cost,
            output_cost=output_cost,
            latency_ms=latency_ms,
        )

    def generate_chat(self, messages: list[dict], max_tokens: int = 1024) -> LLMResponse:
        """멀티턴 대화용 생성. messages=[{"role":"system"|"user"|"assistant", "content":"..."}]"""
        start = time.perf_counter()
        text, input_tokens, output_tokens = self._call_api_chat(messages, max_tokens)
        latency_ms = (time.perf_counter() - start) * 1000

        input_cost, output_cost = self._calculate_cost(input_tokens, output_tokens)

        return LLMResponse(
            text=text,
            model_name=self.model_name,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            input_cost=input_cost,
            output_cost=output_cost,
            latency_ms=latency_ms,
        )

    def stream_generate(
        self, prompt: str, system_prompt: str = "", max_tokens: int = 1024
    ) -> Generator[str, None, Optional[LLMResponse]]:
        """스트리밍 생성. 텍스트 청크를 yield하고, 마지막에 LLMResponse를 return합니다."""
        start = time.perf_counter()
        full_text = ""
        input_tokens = 0
        output_tokens = 0

        for chunk_text, in_tok, out_tok in self._call_api_stream(prompt, system_prompt, max_tokens):
            full_text += chunk_text
            input_tokens = in_tok or input_tokens
            output_tokens = out_tok or output_tokens
            yield chunk_text

        latency_ms = (time.perf_counter() - start) * 1000
        input_cost, output_cost = self._calculate_cost(input_tokens, output_tokens)

        return LLMResponse(
            text=full_text,
            model_name=self.model_name,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            input_cost=input_cost,
            output_cost=output_cost,
            latency_ms=latency_ms,
        )

    @abstractmethod
    def _call_api(self, prompt: str, system_prompt: str, max_tokens: int) -> tuple[str, int, int]:
        """실제 API 호출. (응답 텍스트, input_tokens, output_tokens)를 반환합니다."""
        ...

    def _call_api_chat(self, messages: list[dict], max_tokens: int) -> tuple[str, int, int]:
        """멀티턴 대화 API 호출. 기본 구현: messages에서 prompt/system_prompt 추출 후 _call_api 위임."""
        system_prompt = ""
        prompt = ""
        for msg in messages:
            if msg["role"] == "system":
                system_prompt = msg["content"]
            elif msg["role"] == "user":
                prompt = msg["content"]
        return self._call_api(prompt, system_prompt, max_tokens)

    def _call_api_stream(
        self, prompt: str, system_prompt: str, max_tokens: int
    ) -> Generator[tuple[str, int, int], None, None]:
        """스트리밍 API 호출. 기본 구현: 논스트리밍 fallback."""
        text, input_tokens, output_tokens = self._call_api(prompt, system_prompt, max_tokens)
        yield text, input_tokens, output_tokens
