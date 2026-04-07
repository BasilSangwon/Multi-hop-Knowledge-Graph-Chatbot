"""검색 컴포넌트 단위 테스트 (모킹 사용)."""
from __future__ import annotations

import pytest

from src.search.query_rewriter import QueryRewriter, RewriteResult, _CONJUNCTION_PATTERN


class TestShouldDecompose:
    """QueryRewriter.should_decompose 정적 메서드 테스트."""

    def test_long_question_with_conjunction_returns_true(self):
        """30자 이상 + 접속사 포함 → True."""
        question = "사업예산은 얼마이고 사업기간은 언제부터 언제까지이며 그리고 투입인력은 몇 명인가요?"
        assert QueryRewriter.should_decompose(question) is True

    def test_question_with_and_conjunction(self):
        """'및' 접속사 포함 긴 질문 → True."""
        question = "클라우드 인프라 요구사항 및 보안 요구사항을 알려주세요."
        assert QueryRewriter.should_decompose(question) is True

    def test_question_with_also_conjunction(self):
        """'또한' 접속사 포함 긴 질문 → True."""
        question = "예산 규모를 알려주세요. 또한 사업 기간도 함께 확인해주세요."
        assert QueryRewriter.should_decompose(question) is True

    def test_short_question_returns_false(self):
        """30자 미만 단순 질문 → False."""
        question = "예산은 얼마인가요?"
        assert QueryRewriter.should_decompose(question) is False

    def test_long_question_without_conjunction_returns_false(self):
        """30자 이상이지만 접속사 없음 → False."""
        question = "이 사업에서 요구하는 클라우드 인프라의 상세 스펙을 알려주세요."
        assert QueryRewriter.should_decompose(question) is False

    def test_short_question_with_conjunction_returns_false(self):
        """접속사 있지만 30자 미만 → False (길이 조건 불충족)."""
        question = "예산 그리고 기간?"
        assert len(question) < 30
        assert QueryRewriter.should_decompose(question) is False


class TestRewriteResultDataclass:
    """RewriteResult 데이터클래스 필드 테스트."""

    def test_required_fields(self):
        """필수 필드로 인스턴스 생성."""
        result = RewriteResult(
            original_query="테스트 질문",
            queries=["테스트 질문", "변형 1", "변형 2"],
            filters={"header_path": "사업개요"},
        )
        assert result.original_query == "테스트 질문"
        assert len(result.queries) == 3
        assert result.filters == {"header_path": "사업개요"}

    def test_default_values(self):
        """기본값이 올바르게 설정되는지 확인."""
        result = RewriteResult(
            original_query="q",
            queries=["q"],
            filters={},
        )
        assert result.cost_usd == 0.0
        assert result.latency_ms == 0.0
        assert result.raw_response == ""
        assert result.decomposed is False
        assert result.sub_queries == []

    def test_decomposed_result(self):
        """decomposed=True 일 때 sub_queries 설정."""
        result = RewriteResult(
            original_query="복합 질문",
            queries=["서브1", "서브2"],
            filters={},
            decomposed=True,
            sub_queries=["서브1", "서브2"],
        )
        assert result.decomposed is True
        assert len(result.sub_queries) == 2


class TestConjunctionPattern:
    """접속사 정규식 패턴 테스트."""

    @pytest.mark.parametrize("text,expected", [
        ("예산 그리고 기간", True),
        ("요구사항 및 제약조건", True),
        ("A와 B의 차이", True),
        ("인프라 또한 보안", True),
        ("뿐만 아니라 성능", True),
        ("단순한 질문입니다", False),
        ("예산을 알려주세요", False),
    ])
    def test_conjunction_detection(self, text: str, expected: bool):
        """접속사 패턴이 올바르게 매칭되는지 확인."""
        assert bool(_CONJUNCTION_PATTERN.search(text)) is expected
