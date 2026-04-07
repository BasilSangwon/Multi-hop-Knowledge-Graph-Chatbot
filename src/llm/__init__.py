from src.llm.base import LLMProvider, LLMResponse, UsageTracker
from src.llm.openrouter_provider import OpenRouterProvider
from src.llm.google_provider import GoogleProvider

def get_provider(model_name: str) -> LLMProvider:
    """모델 이름으로 적절한 LLM 프로바이더 인스턴스를 반환합니다."""
    from config.settings import MODEL_CONFIGS

    config = MODEL_CONFIGS[model_name]
    provider_type = config["provider"]

    if provider_type == "openrouter":
        return OpenRouterProvider(model_name)
    elif provider_type == "google":
        return GoogleProvider(model_name)
    else:
        raise ValueError(f"Unknown provider: {provider_type}")

__all__ = [
    "LLMProvider", "LLMResponse", "UsageTracker",
    "OpenRouterProvider", "GoogleProvider",
    "get_provider",
]
