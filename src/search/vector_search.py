"""ChromaDB 벡터 유사도 검색 모듈.

'뜨겁다'와 같은 의미적 유사성을 매칭합니다.
"""
from __future__ import annotations

from dataclasses import dataclass
from src.ingestion.indexer import get_collection


@dataclass
class VectorSearchResult:
    """벡터 검색 결과."""
    chunk_id: str
    score: float        # 코사인 유사도 (0~1, 높을수록 유사)
    content: str
    metadata: dict


class VectorSearchEngine:
    """ChromaDB 기반 벡터 검색 엔진."""

    def __init__(self, collection_name: str = "documents"):
        self.collection_name = collection_name
        self._collection = None

    @property
    def collection(self):
        if self._collection is None:
            self._collection = get_collection(self.collection_name)
        return self._collection

    def search(self, query: str, top_k: int = 5, where: dict | None = None) -> list[VectorSearchResult]:
        """벡터 유사도 검색을 수행합니다.

        Args:
            query: 검색 쿼리
            top_k: 반환할 결과 수
            where: ChromaDB 메타데이터 필터 (선택)
        """
        query_params = {
            "query_texts": [query],
            "n_results": top_k,
        }
        if where:
            query_params["where"] = where

        results = self.collection.query(**query_params)

        search_results = []
        if results["ids"] and results["ids"][0]:
            for i, chunk_id in enumerate(results["ids"][0]):
                # ChromaDB distance를 유사도로 변환 (cosine: 1 - distance)
                distance = results["distances"][0][i] if results["distances"] else 0
                similarity = 1.0 - distance

                search_results.append(VectorSearchResult(
                    chunk_id=chunk_id,
                    score=similarity,
                    content=results["documents"][0][i] if results["documents"] else "",
                    metadata=results["metadatas"][0][i] if results["metadatas"] else {},
                ))

        return search_results
