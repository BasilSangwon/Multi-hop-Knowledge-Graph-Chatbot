"""Google Gemini 모델 프로바이더.

google-genai SDK (신규) 사용. google-generativeai는 EOL.
"""
from __future__ import annotations

import time
from collections.abc import Generator

from google import genai
from google.genai import types
from google.genai.errors import ClientError
from config.settings import GOOGLE_API_KEY
from src.llm.base import LLMProvider


class GoogleProvider(LLMProvider):
    """Google Gemini 모델 프로바이더."""

    def __init__(self, model_name: str):
        super().__init__(model_name)
        self.client = genai.Client(api_key=GOOGLE_API_KEY)

    def _make_config(self, system_prompt: str, max_tokens: int) -> types.GenerateContentConfig:
        config = types.GenerateContentConfig(
            max_output_tokens=max_tokens,
            temperature=0.0,
        )
        if system_prompt:
            config.system_instruction = system_prompt
        return config

    def _retry_on_rate_limit(self, fn, max_retries: int = 5, base_delay: int = 10):
        """429 에러 시 지수 백오프 재시도."""
        for attempt in range(max_retries):
            try:
                return fn()
            except ClientError as e:
                if e.code == 429 or "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e) or "retryDelay" in str(e):
                    if attempt < max_retries - 1:
                        wait_time = base_delay * (2 ** attempt)
                        print(f"⚠️  Rate limit hit. Retrying in {wait_time}s... (Attempt {attempt+1}/{max_retries})")
                        time.sleep(wait_time)
                        continue
                raise e
        raise Exception("Max retries exceeded for Google API")

    def _call_api(self, prompt: str, system_prompt: str, max_tokens: int) -> tuple[str, int, int]:
        config = self._make_config(system_prompt, max_tokens)

        def call():
            response = self.client.models.generate_content(
                model=self.model_id,
                contents=prompt,
                config=config,
            )
            text = response.text or ""
            usage = response.usage_metadata
            return text, usage.prompt_token_count, usage.candidates_token_count

        return self._retry_on_rate_limit(call)

    def _call_api_chat(self, messages: list[dict], max_tokens: int) -> tuple[str, int, int]:
        """멀티턴 대화 API 호출."""
        system_prompt = ""
        contents = []
        for msg in messages:
            if msg["role"] == "system":
                system_prompt = msg["content"]
            else:
                role = "model" if msg["role"] == "assistant" else "user"
                contents.append(types.Content(role=role, parts=[types.Part(text=msg["content"])]))

        config = self._make_config(system_prompt, max_tokens)

        def call():
            response = self.client.models.generate_content(
                model=self.model_id,
                contents=contents,
                config=config,
            )
            text = response.text or ""
            usage = response.usage_metadata
            return text, usage.prompt_token_count, usage.candidates_token_count

        return self._retry_on_rate_limit(call)

    def _call_api_stream(
        self, prompt: str, system_prompt: str, max_tokens: int
    ) -> Generator[tuple[str, int, int], None, None]:
        """스트리밍 API 호출."""
        config = self._make_config(system_prompt, max_tokens)

        response_stream = self.client.models.generate_content_stream(
            model=self.model_id,
            contents=prompt,
            config=config,
        )

        input_tokens = 0
        output_tokens = 0

        for chunk in response_stream:
            if chunk.usage_metadata:
                input_tokens = chunk.usage_metadata.prompt_token_count or input_tokens
                output_tokens = chunk.usage_metadata.candidates_token_count or output_tokens

            if chunk.text:
                yield chunk.text, input_tokens, output_tokens
