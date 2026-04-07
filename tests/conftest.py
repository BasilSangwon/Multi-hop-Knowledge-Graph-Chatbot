"""Pytest fixtures for mkg_chatbot tests."""
import pytest
import os
import sys

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture
def sample_chunks():
    """테스트용 소량 청크 데이터."""
    return [
        {"chunk_id": "test_001", "content": "사업예산은 370,000,000원입니다.", "metadata": {"header_path": "사업개요 > 예산", "source_file": "test.md"}},
        {"chunk_id": "test_002", "content": "사업기간은 계약일부터 2025년 12월까지입니다.", "metadata": {"header_path": "사업개요 > 기간", "source_file": "test.md"}},
        {"chunk_id": "test_003", "content": "시스템은 클라우드 기반으로 구축됩니다.", "metadata": {"header_path": "요구사항 > 인프라", "source_file": "test.md"}},
    ]


@pytest.fixture
def cache_dir(tmp_path):
    """임시 캐시 디렉토리."""
    return tmp_path / "cache"
