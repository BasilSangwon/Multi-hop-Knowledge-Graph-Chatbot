"""OpenRouter 통합 프로바이더.

OpenAI, Anthropic 등의 모델을 OpenRouter API를 통해 호출합니다.
OpenRouter는 OpenAI 호환 API를 제공합니다.
"""
from __future__ import annotations

from collections.abc import Generator

from openai import OpenAI
from config.settings import OPENROUTER_API_KEY
from src.llm.base import LLMProvider


class OpenRouterProvider(LLMProvider):
    """OpenRouter API를 통한 LLM 프로바이더."""

    def __init__(self, model_name: str):
        super().__init__(model_name)
        # 로컬 vLLM 등 커스텀 base_url 지원
        api_base = self.config.get("api_base", "https://openrouter.ai/api/v1")
        api_key = OPENROUTER_API_KEY if "openrouter.ai" in api_base else "not-needed"
        self._is_local = "openrouter.ai" not in api_base
        self.client = OpenAI(
            base_url=api_base,
            api_key=api_key,
        )

    def _adjust_max_tokens(self, max_tokens: int, text_length: int) -> int:
        """모델별 컨텍스트 제한이 있으면 max_tokens를 자동으로 줄입니다."""
        max_ctx = self.config.get("max_context_tokens")
        if max_ctx:
            estimated_input = int(text_length / 2.5)
            available = max_ctx - estimated_input - 64
            return max(128, min(max_tokens, available))
        return max_tokens

    def _build_messages(self, prompt: str, system_prompt: str) -> list[dict]:
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        return messages

    def _extra_body(self) -> dict | None:
        """로컬 vLLM (Qwen3.5 등) thinking 모드 비활성화."""
        if self._is_local:
            return {"chat_template_kwargs": {"enable_thinking": False}}
        return None

    def _call_api(self, prompt: str, system_prompt: str, max_tokens: int) -> tuple[str, int, int]:
        messages = self._build_messages(prompt, system_prompt)
        max_tokens = self._adjust_max_tokens(max_tokens, len(prompt + (system_prompt or "")))

        kwargs = dict(
            model=self.model_id,
            messages=messages,
            max_tokens=max_tokens,
            temperature=0.0,
        )
        extra = self._extra_body()
        if extra:
            kwargs["extra_body"] = extra

        response = self.client.chat.completions.create(**kwargs)

        text = response.choices[0].message.content or ""
        usage = response.usage
        return text, usage.prompt_tokens, usage.completion_tokens

    def _call_api_chat(self, messages: list[dict], max_tokens: int) -> tuple[str, int, int]:
        """멀티턴 대화 API 호출 (messages 직접 전달)."""
        text_len = sum(len(m.get("content", "")) for m in messages)
        max_tokens = self._adjust_max_tokens(max_tokens, text_len)

        kwargs = dict(
            model=self.model_id,
            messages=messages,
            max_tokens=max_tokens,
            temperature=0.0,
        )
        extra = self._extra_body()
        if extra:
            kwargs["extra_body"] = extra

        response = self.client.chat.completions.create(**kwargs)

        text = response.choices[0].message.content or ""
        usage = response.usage
        return text, usage.prompt_tokens, usage.completion_tokens

    def _call_api_stream(
        self, prompt: str, system_prompt: str, max_tokens: int
    ) -> Generator[tuple[str, int, int], None, None]:
        """스트리밍 API 호출."""
        messages = self._build_messages(prompt, system_prompt)
        max_tokens = self._adjust_max_tokens(max_tokens, len(prompt + (system_prompt or "")))

        kwargs = dict(
            model=self.model_id,
            messages=messages,
            max_tokens=max_tokens,
            temperature=0.0,
            stream=True,
            stream_options={"include_usage": True},
        )
        extra = self._extra_body()
        if extra:
            kwargs["extra_body"] = extra

        stream = self.client.chat.completions.create(**kwargs)

        input_tokens = 0
        output_tokens = 0

        for chunk in stream:
            if chunk.usage:
                input_tokens = chunk.usage.prompt_tokens
                output_tokens = chunk.usage.completion_tokens

            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content, input_tokens, output_tokens
