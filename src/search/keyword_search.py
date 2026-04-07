"""BM25 기반 키워드 검색 모듈.

kiwipiepy 형태소 분석기를 사용하여 한국어 조사/어미를 분리한 뒤
BM25 매칭을 수행합니다.

Before (regex): "사업의" → ["사업의"]  ← "사업"과 매칭 실패
After  (kiwi):  "사업의" → ["사업"]    ← "사업" 정확 매칭
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from rank_bm25 import BM25Okapi
from kiwipiepy import Kiwi

# 형태소 분석기 (싱글턴)
_kiwi: Kiwi | None = None


def _get_kiwi() -> Kiwi:
    global _kiwi
    if _kiwi is None:
        _kiwi = Kiwi()
    return _kiwi


# BM25에 사용할 품사 태그 (내용어만 추출)
# NNG: 일반명사, NNP: 고유명사, NNB: 의존명사
# VV: 동사, VA: 형용사, MAG: 일반부사
# SL: 외국어, SN: 숫자, SH: 한자
_CONTENT_TAGS = {"NNG", "NNP", "NNB", "VV", "VA", "MAG", "SL", "SN", "SH"}


@dataclass
class KeywordSearchResult:
    """키워드 검색 결과."""
    chunk_id: str
    score: float
    content: str
    metadata: dict


class KeywordSearchEngine:
    """BM25 기반 키워드 검색 엔진 (kiwipiepy 형태소 분석)."""

    def __init__(self):
        self.bm25: BM25Okapi | None = None
        self.documents: list[dict] = []

    def build_index(self, chunks: list[dict]) -> None:
        """문서 리스트로 BM25 인덱스를 빌드합니다.

        Args:
            chunks: [{"chunk_id": str, "content": str, "metadata": dict}, ...]
        """
        self.documents = chunks
        tokenized_corpus = [self._tokenize(doc["content"]) for doc in chunks]
        self.bm25 = BM25Okapi(tokenized_corpus)

    def search(self, query: str, top_k: int = 5) -> list[KeywordSearchResult]:
        """BM25 키워드 검색을 수행합니다."""
        if self.bm25 is None:
            raise RuntimeError("Index not built. Call build_index() first.")

        tokenized_query = self._tokenize(query)
        scores = self.bm25.get_scores(tokenized_query)

        # 상위 K개 선택
        ranked_indices = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:top_k]

        results = []
        for idx in ranked_indices:
            if scores[idx] > 0:
                doc = self.documents[idx]
                results.append(KeywordSearchResult(
                    chunk_id=doc["chunk_id"],
                    score=float(scores[idx]),
                    content=doc["content"],
                    metadata=doc.get("metadata", {}),
                ))

        return results

    @staticmethod
    def _tokenize(text: str) -> list[str]:
        """kiwipiepy 형태소 분석기로 토큰화합니다.

        한국어 조사/어미를 분리하고 내용어(명사, 동사, 형용사 등)만 추출합니다.
        영문/숫자는 소문자로 통일합니다.

        예시:
          "이 사업의 예산은 얼마인가요?"
          → ["사업", "예산", "얼마"]

          "사업예산 : 370,000,000원"
          → ["사업", "예산", "370,000,000", "원"]
        """
        kiwi = _get_kiwi()
        tokens = kiwi.tokenize(text)

        result = []
        for token in tokens:
            if token.tag in _CONTENT_TAGS:
                form = token.form.lower()
                if len(form) >= 1:
                    result.append(form)

        return result
