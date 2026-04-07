"""Cross-encoder reranker for hybrid search results.

모델: Dongjin-kr/ko-reranker (한국어 전용 Cross-encoder)
사용 흐름: BM25 + Vector → RRF (overfetch) → Reranker → top_k
"""

from __future__ import annotations

from src.search.hybrid_fusion import HybridSearchResult

_reranker_instance: CrossEncoderReranker | None = None


class CrossEncoderReranker:
    """Dongjin-kr/ko-reranker cross-encoder reranker with lazy loading."""

    def __init__(
        self,
        model_name: str = "Dongjin-kr/ko-reranker",
        device: str | None = None,
    ):
        self.model_name = model_name
        self.device = device
        self._model = None

    def _load_model(self):
        if self._model is None:
            import torch
            from sentence_transformers import CrossEncoder

            print(f"[Reranker] Loading cross-encoder model: {self.model_name} ...")
            device = self.device
            if device is None:
                device = "cuda" if torch.cuda.is_available() else "cpu"
            self._model = CrossEncoder(self.model_name, device=device)
            print(f"[Reranker] Model loaded on {device}.")
        return self._model

    def rerank(
        self,
        query: str,
        results: list[HybridSearchResult],
        top_k: int = 10,
    ) -> list[HybridSearchResult]:
        """Rerank search results using cross-encoder scores.

        기존 RRF score는 보존하고, rerank_score 필드에 CE 점수를 저장합니다.
        정렬은 rerank_score 기준.
        """
        if not results:
            return []

        model = self._load_model()

        pairs = [(query, r.content) for r in results]
        scores = model.predict(pairs)

        for result, score in zip(results, scores):
            result.rerank_score = float(score)

        ranked = sorted(results, key=lambda r: r.rerank_score, reverse=True)
        return ranked[:top_k]


def get_reranker(
    model_name: str = "Dongjin-kr/ko-reranker",
    device: str | None = None,
) -> CrossEncoderReranker:
    """Return singleton CrossEncoderReranker instance."""
    global _reranker_instance
    if _reranker_instance is None:
        _reranker_instance = CrossEncoderReranker(model_name=model_name, device=device)
    return _reranker_instance
