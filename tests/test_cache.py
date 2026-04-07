"""ResponseCache 단위 테스트."""
from __future__ import annotations

import time

import pytest

from src.cache import ResponseCache, CachedResponse


def _set_entry(cache: ResponseCache, query: str = "예산은 얼마인가요?", model: str = "test-model") -> None:
    """헬퍼: 캐시에 항목 하나를 저장한다."""
    cache.set(
        query=query,
        model=model,
        answer="사업예산은 3.7억원입니다.",
        sources=[{"chunk_id": "c1", "score": 0.9}],
        input_tokens=100,
        output_tokens=50,
        total_cost=0.001,
        latency_ms=320.0,
    )


class TestResponseCache:
    """ResponseCache 기본 동작 테스트."""

    def test_exact_hit(self, cache_dir):
        """set 후 동일 query+model로 get → CachedResponse 반환."""
        cache = ResponseCache(cache_dir=cache_dir, ttl_hours=1)
        _set_entry(cache)

        result = cache._get_old("예산은 얼마인가요?", "test-model")

        assert result is not None
        assert isinstance(result, CachedResponse)
        assert result.answer == "사업예산은 3.7억원입니다."
        assert result.model == "test-model"
        assert result.hit_count == 1

    def test_exact_miss(self, cache_dir):
        """저장하지 않은 쿼리 조회 → None."""
        cache = ResponseCache(cache_dir=cache_dir, ttl_hours=1)

        result = cache._get_old("존재하지 않는 질문", "test-model")
        assert result is None

    def test_ttl_expired(self, cache_dir):
        """ttl_hours=0 으로 설정 후 조회 → 만료되어 None."""
        cache = ResponseCache(cache_dir=cache_dir, ttl_hours=0)
        _set_entry(cache)

        # ttl_seconds == 0 이므로 즉시 만료
        time.sleep(0.05)
        result = cache._get_old("예산은 얼마인가요?", "test-model")
        assert result is None

    def test_clear(self, cache_dir):
        """set → clear → get returns None."""
        cache = ResponseCache(cache_dir=cache_dir, ttl_hours=1)
        _set_entry(cache)

        cleared = cache.clear()
        assert cleared == 1

        result = cache._get_old("예산은 얼마인가요?", "test-model")
        assert result is None

    def test_stats(self, cache_dir):
        """set 후 여러 번 get → stats에 hit_count 반영."""
        cache = ResponseCache(cache_dir=cache_dir, ttl_hours=1)
        _set_entry(cache)

        # 3번 조회 → hit_count 누적
        for _ in range(3):
            cache._get_old("예산은 얼마인가요?", "test-model")

        stats = cache.stats()
        assert stats["total_entries"] == 1
        assert stats["total_hits"] == 3
        assert stats["total_cost_saved"] > 0

    def test_cleanup_expired(self, cache_dir):
        """만료 항목 정리 테스트."""
        cache = ResponseCache(cache_dir=cache_dir, ttl_hours=0)
        _set_entry(cache)

        time.sleep(0.05)
        removed = cache.cleanup_expired()
        assert removed == 1
        assert cache.stats()["total_entries"] == 0
