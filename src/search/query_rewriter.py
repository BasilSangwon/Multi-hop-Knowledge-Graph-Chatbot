"""멀티쿼리 리라이팅 + 필터 추출 모듈.

LLM 1회 호출로 다음을 동시 생성:
  1. 3개의 다른 관점 쿼리 (원본 + 세부 + 관련 문맥)
  2. 메타데이터 필터 조건 (header_path, has_table 등)

비용: 쿼리당 ~$0.00015 (gemini-2.0-flash-lite 기준)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from src.llm import get_provider
from src.llm.base import LLMResponse
from src.utils import parse_llm_json


# 쿼리 리라이팅에 사용할 모델 (저비용)
REWRITE_MODEL = "gemini-2.0-flash-lite"

# 시스템 프롬프트 (한국어 RFP 문서 전문)
SYSTEM_PROMPT = """당신은 한국어 RFP(제안요청서) 문서를 검색하는 전문가입니다.
사용자 질문을 분석하여 검색 품질을 높이기 위한 멀티쿼리와 필터를 생성합니다.

출력 형식 (JSON):
{
  "queries": [
    "원본 질문을 명확하게 재작성",
    "문서에서 실제 사용될 공식 용어로 바꾼 쿼리 (동의어/유사 표현 포함)",
    "관련 섹션 제목이나 항목명을 포함한 쿼리"
  ],
  "filters": {
    "header_path": "섹션 경로 (예: '사업개요', '요구사항' 등) 또는 null",
    "has_table": true/false/null
  }
}

규칙:
1. queries는 정확히 3개 생성
2. 2번째 쿼리는 반드시 동의어/공식 용어 변환 포함 (예: "사업기간" → "추진 일정", "처리시간" → "성능 요구사항", "메모리" → "시스템 자원 사용률")
3. 3번째 쿼리는 RFP 문서의 섹션 구조를 반영 (예: "사업 개요", "요구사항 목록", "추진계획" 등)
4. filters.header_path는 확실할 때만 설정, 불확실하면 null
5. filters.has_table은 표/수치 데이터가 필요한 질문일 때만 true
6. JSON만 출력 (다른 텍스트 없이)"""

USER_PROMPT_TEMPLATE = """사용자 질문: {question}

위 질문에 대해 멀티쿼리와 필터를 JSON 형식으로 생성하세요."""


# 접속사 패턴 (분해 트리거)
_CONJUNCTION_PATTERN = re.compile(r'그리고|또한|및|와|과|동시에|함께|아울러|뿐만\s*아니라')
# 멀티홉 패턴 (인과관계, 종합 질문 트리거)
_MULTIHOP_PATTERN = re.compile(
    r'→|에서\s*출발하여|부터\s*.+까지|전체\s*인과|인과\s*관계|종합적으로\s*설명'
    r'|종합하시오|전체\s*흐름|각각\s*설명|전체\s*프로세스'
)

DECOMPOSE_SYSTEM_PROMPT = """당신은 복잡한 질문을 분해하는 전문가입니다.
복합 질문을 독립적인 서브쿼리로 분해합니다.

출력 형식 (JSON):
{
  "sub_queries": [
    "서브쿼리 1",
    "서브쿼리 2",
    "서브쿼리 3"
  ]
}

규칙:
1. 질문이 이미 단순하면 원본만 반환: {"sub_queries": ["원본 질문"]}
2. 서브쿼리는 각각 독립적으로 검색 가능해야 함
3. 인과관계/흐름 질문은 각 단계를 별도 서브쿼리로 분해 (최대 5개)
4. 단순 비교/나열 질문은 2~3개로 분해
5. JSON만 출력"""


@dataclass
class RewriteResult:
    """쿼리 리라이팅 결과."""
    original_query: str           # 원본 사용자 질문
    queries: list[str]            # 생성된 멀티쿼리 (3개)
    filters: dict[str, any]       # 추출된 필터 조건
    cost_usd: float = 0.0         # LLM 호출 비용
    latency_ms: float = 0.0       # LLM 호출 레이턴시
    raw_response: str = ""        # 디버깅용 원본 응답
    decomposed: bool = False      # 분해 여부
    sub_queries: list[str] = field(default_factory=list)  # 분해된 서브쿼리


class QueryRewriter:
    """멀티쿼리 생성 + 필터 추출기."""

    def __init__(self, model_name: str = REWRITE_MODEL):
        """
        Args:
            model_name: 리라이팅에 사용할 LLM 모델
        """
        self.model_name = model_name
        self.provider = get_provider(model_name)

    def rewrite(self, question: str) -> RewriteResult:
        """사용자 질문을 멀티쿼리 + 필터로 변환합니다.

        Args:
            question: 사용자 원본 질문

        Returns:
            RewriteResult: 멀티쿼리 리스트와 필터 조건
        """
        user_prompt = USER_PROMPT_TEMPLATE.format(question=question)

        try:
            response: LLMResponse = self.provider.generate(
                prompt=user_prompt,
                system_prompt=SYSTEM_PROMPT,
                max_tokens=512,
            )

            parsed = self._parse_response(response.text)

            return RewriteResult(
                original_query=question,
                queries=parsed.get("queries", [question]),
                filters=self._sanitize_filters(parsed.get("filters", {})),
                cost_usd=response.total_cost,
                latency_ms=response.latency_ms,
                raw_response=response.text,
            )

        except Exception as e:
            # LLM 호출 실패 시 원본 쿼리만 반환 (graceful degradation)
            return RewriteResult(
                original_query=question,
                queries=[question],
                filters={},
                cost_usd=0.0,
                latency_ms=0.0,
                raw_response=f"Error: {e}",
            )

    def _parse_response(self, text: str) -> dict:
        """LLM 응답을 JSON으로 파싱합니다."""
        return parse_llm_json(text, default={})

    def _sanitize_filters(self, filters: dict) -> dict:
        """필터 값을 정리합니다 (null → None 제거)."""
        if not isinstance(filters, dict):
            return {}

        sanitized = {}
        for key, value in filters.items():
            if value is not None and value != "" and value != "null":
                sanitized[key] = value

        return sanitized

    @staticmethod
    def should_decompose(question: str) -> bool:
        """질문이 분해가 필요한지 판단합니다."""
        if len(question) < 30:
            return False
        return bool(_CONJUNCTION_PATTERN.search(question) or _MULTIHOP_PATTERN.search(question))

    def decompose(self, question: str) -> RewriteResult:
        """복합 질문을 서브쿼리로 분해합니다.

        분해가 불필요하면 rewrite()로 위임합니다.
        """
        if not self.should_decompose(question):
            return self.rewrite(question)

        user_prompt = f"사용자 질문: {question}\n\n위 질문을 독립적인 서브쿼리로 분해하세요."

        try:
            response: LLMResponse = self.provider.generate(
                prompt=user_prompt,
                system_prompt=DECOMPOSE_SYSTEM_PROMPT,
                max_tokens=256,
            )

            parsed = self._parse_response(response.text)
            sub_queries = parsed.get("sub_queries", [question])[:5]  # 최대 5개

            # 서브쿼리가 1개면 분해 불필요 → 일반 rewrite
            if len(sub_queries) <= 1:
                result = self.rewrite(question)
                result.cost_usd += response.total_cost
                result.latency_ms += response.latency_ms
                return result

            return RewriteResult(
                original_query=question,
                queries=sub_queries,
                filters={},
                cost_usd=response.total_cost,
                latency_ms=response.latency_ms,
                raw_response=response.text,
                decomposed=True,
                sub_queries=sub_queries,
            )

        except Exception as e:
            return self.rewrite(question)


def rewrite_query(question: str, model_name: str = REWRITE_MODEL) -> RewriteResult:
    """편의 함수: 쿼리 리라이팅 실행.

    Args:
        question: 사용자 질문
        model_name: LLM 모델명 (기본: gemini-2.0-flash-lite)

    Returns:
        RewriteResult: 멀티쿼리와 필터
    """
    rewriter = QueryRewriter(model_name)
    return rewriter.rewrite(question)
