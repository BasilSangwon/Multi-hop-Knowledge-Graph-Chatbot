"""FastAPI 엔드포인트 테스트 (LLM/ChromaDB 불필요한 항목만)."""
from __future__ import annotations

from unittest.mock import patch, MagicMock

import pytest


def _make_test_client():
    """서버 모듈의 무거운 초기화를 모킹하고 TestClient를 반환한다."""
    # ChromaDB collection mock
    mock_collection = MagicMock()
    mock_collection.get.return_value = {
        "ids": [],
        "documents": [],
        "metadatas": [],
    }
    mock_collection.count.return_value = 0

    # GraphSearchEngine mock
    mock_graph = MagicMock()
    mock_graph.available = False
    mock_graph.cypher_available = False

    patches = [
        patch("src.dependencies.get_collection", return_value=mock_collection),
        patch("src.dependencies.KeywordSearchEngine", return_value=MagicMock()),
        patch("src.dependencies.VectorSearchEngine", return_value=MagicMock()),
        patch("src.dependencies.GraphSearchEngine", return_value=mock_graph),
        patch("src.routes.chat.get_provider", return_value=MagicMock()),
    ]

    for p in patches:
        p.start()

    # Import after patching to avoid heavy initialization
    from src.server import app
    from fastapi.testclient import TestClient

    client = TestClient(app)
    return client, patches


# Module-level setup: create client once
_client = None
_patches = None


def _get_client():
    global _client, _patches
    if _client is None:
        _client, _patches = _make_test_client()
    return _client


class TestRootPage:
    """GET / 테스트."""

    def test_root_page_returns_200(self):
        """루트 페이지가 200 OK를 반환."""
        client = _get_client()
        response = client.get("/")
        assert response.status_code == 200


class TestCacheStats:
    """GET /api/cache/stats 테스트."""

    def test_cache_stats_returns_json(self):
        """캐시 통계가 올바른 키를 포함한 JSON 반환."""
        client = _get_client()
        response = client.get("/api/cache/stats")

        assert response.status_code == 200
        data = response.json()
        assert "total_entries" in data
        assert "total_hits" in data
        assert "total_cost_saved" in data


class TestAdminConfig:
    """GET /api/admin/config 테스트."""

    def test_admin_config_returns_json(self):
        """설정 API가 search, models 키를 포함한 JSON 반환."""
        client = _get_client()
        response = client.get("/api/admin/config")

        assert response.status_code == 200
        data = response.json()
        assert "search" in data
        assert "models" in data
