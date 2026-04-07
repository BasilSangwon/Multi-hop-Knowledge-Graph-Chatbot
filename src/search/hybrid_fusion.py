"""하이브리드 검색 엔진 (2-way / 3-way RRF + BM25 강신호 보정).

검색 모드:
  - basic (2-way):  BM25 + Vector
  - 3way:           BM25 + Vector + Graph (Neo4j entity-hop / Cypher)

RRF 수식:
  score = weight × 1/(k + rank)   (k=60)

BM25 강신호 보정:
  BM25 top-1 raw score ≥ 15 → 상위 3개 RRF 점수에 최대 50% boost
"""
from __future__ import annotations

from dataclasses import dataclass, field

from config.settings import (
    HYBRID_KEYWORD_WEIGHT,
    HYBRID_VECTOR_WEIGHT,
    HYBRID_GRAPH_WEIGHT,
    GRAPH_MAX_HOPS,
    SEARCH_TOP_K,
)
from src.search.keyword_search import KeywordSearchEngine
from src.search.vector_search import VectorSearchEngine


# ──────────────────────────────────────────────
# Data classes
# ──────────────────────────────────────────────

@dataclass
class HybridSearchResult:
    """하이브리드 검색 결과."""
    chunk_id: str
    content: str
    score: float              # RRF 최종 점수
    metadata: dict = field(default_factory=dict)

    # 개별 소스 점수 (디버깅/Admin용)
    keyword_score: float = 0.0
    vector_score: float = 0.0
    graph_score: float = 0.0

    # Cross-encoder rerank 점수 (reranker.py가 설정)
    rerank_score: float = 0.0


# ──────────────────────────────────────────────
# RRF 계산
# ──────────────────────────────────────────────

_RRF_K = 60  # RRF 상수


def _rrf_score(rank: int, weight: float) -> float:
    """Reciprocal Rank Fusion 점수."""
    return weight / (_RRF_K + rank)


# ──────────────────────────────────────────────
# BM25 Strong Signal Boost
# ──────────────────────────────────────────────

_BM25_STRONG_THRESHOLD = 15.0   # BM25 raw score 임계값
_BM25_BOOST_TOP_N = 3           # boost 대상 상위 N개
_BM25_MAX_BOOST = 0.5           # 최대 50% boost


def _apply_bm25_boost(
    merged: dict[str, HybridSearchResult],
    bm25_results: list,
) -> None:
    """BM25 1위 raw score가 임계값 이상이면 상위 결과에 boost 적용.

    한국어 RFP 문서처럼 키워드가 정확히 매칭되는 경우,
    Vector 검색에서 누락되더라도 최종 순위에서 밀리지 않도록 보정합니다.
    """
    if not bm25_results:
        return

    top_bm25_score = bm25_results[0].score
    if top_bm25_score < _BM25_STRONG_THRESHOLD:
        return

    # boost 강도: raw score 비례 (15→0.1, 30→0.5 캡)
    boost = min((top_bm25_score - _BM25_STRONG_THRESHOLD) / 30.0, _BM25_MAX_BOOST)

    for bm25_res in bm25_results[:_BM25_BOOST_TOP_N]:
        cid = bm25_res.chunk_id
        if cid in merged:
            original = merged[cid].score
            merged[cid].score = original * (1.0 + boost)


# ──────────────────────────────────────────────
# HybridSearchEngine
# ──────────────────────────────────────────────

class HybridSearchEngine:
    """BM25 + Vector + (optional) Graph를 RRF로 결합하는 하이브리드 검색 엔진."""

    def __init__(
        self,
        keyword_engine: KeywordSearchEngine,
        vector_engine: VectorSearchEngine,
        graph_engine=None,
    ):
        self.keyword_engine = keyword_engine
        self.vector_engine = vector_engine
        self.graph_engine = graph_engine

    def search(
        self,
        query: str,
        top_k: int = SEARCH_TOP_K,
        where: dict | None = None,
        mode: str = "basic",
        metadata_filter: dict | None = None,
        entities: list[str] | None = None,
        use_cypher: bool = False,
    ) -> list[HybridSearchResult]:
        """하이브리드 검색을 수행합니다.

        Args:
            query: 검색 쿼리
            top_k: 반환할 결과 수
            where: ChromaDB 메타데이터 필터
            mode: "basic" (2-way) 또는 "3way" (3-way)
            metadata_filter: 미사용 (하위 호환)
            entities: Graph 검색에 사용할 엔티티 이름 리스트
            use_cypher: LangChain NL→Cypher 사용 여부

        Returns:
            HybridSearchResult 리스트 (score 내림차순)
        """
        # overfetch: RRF 결합 시 충분한 후보 확보
        fetch_k = top_k * 3

        # ── 1) BM25 키워드 검색 ──
        bm25_results = self.keyword_engine.search(query, top_k=fetch_k)

        # ── 2) Vector 의미 검색 ──
        vec_results = self.vector_engine.search(query, top_k=fetch_k, where=where)

        # ── 3) Graph 관계 검색 (3-way 모드일 때만) ──
        graph_results = []
        if mode == "3way" and self.graph_engine is not None:
            if use_cypher and hasattr(self.graph_engine, 'cypher_available') and self.graph_engine.cypher_available:
                try:
                    from src.search.langchain_graph import LangChainGraphSearch
                    lc_search = LangChainGraphSearch(self.graph_engine)
                    graph_results = lc_search.search(query)
                except Exception as e:
                    print(f"[GRAPH] Cypher 검색 실패, entity-hop fallback: {e}")
                    if entities:
                        graph_results = self.graph_engine.search_entities(
                            entities, max_hops=GRAPH_MAX_HOPS
                        )
            elif entities:
                graph_results = self.graph_engine.search_entities(
                    entities, max_hops=GRAPH_MAX_HOPS
                )

        # ── 4) RRF 융합 ──
        merged: dict[str, HybridSearchResult] = {}

        # BM25 순위
        for rank, res in enumerate(bm25_results, start=1):
            s = _rrf_score(rank, HYBRID_KEYWORD_WEIGHT)
            if res.chunk_id not in merged:
                merged[res.chunk_id] = HybridSearchResult(
                    chunk_id=res.chunk_id,
                    content=res.content,
                    score=0.0,
                    metadata=res.metadata,
                )
            merged[res.chunk_id].score += s
            merged[res.chunk_id].keyword_score = s

        # Vector 순위
        for rank, res in enumerate(vec_results, start=1):
            s = _rrf_score(rank, HYBRID_VECTOR_WEIGHT)
            if res.chunk_id not in merged:
                merged[res.chunk_id] = HybridSearchResult(
                    chunk_id=res.chunk_id,
                    content=res.content,
                    score=0.0,
                    metadata=res.metadata,
                )
            merged[res.chunk_id].score += s
            merged[res.chunk_id].vector_score = s

        # Graph 순위 (3-way)
        if graph_results:
            for rank, res in enumerate(graph_results, start=1):
                s = _rrf_score(rank, HYBRID_GRAPH_WEIGHT)
                if res.chunk_id not in merged:
                    merged[res.chunk_id] = HybridSearchResult(
                        chunk_id=res.chunk_id,
                        content=res.content,
                        score=0.0,
                        metadata=res.metadata,
                    )
                merged[res.chunk_id].score += s
                merged[res.chunk_id].graph_score = s

        # ── 5) BM25 강신호 보정 ──
        _apply_bm25_boost(merged, bm25_results)

        # ── 6) TOC성 청크 페널티 ──
        # header_path가 "목 차"로 시작하면서 content가 짧은 청크는 목차 항목일 가능성 높음
        for res in merged.values():
            hp = res.metadata.get("header_path", "")
            if hp.startswith("목 차") and len(res.content) < 100:
                res.score *= 0.5  # 50% 감쇠

        # ── 7) 정렬 & top_k ──
        results = sorted(merged.values(), key=lambda r: r.score, reverse=True)
        return results[:top_k]
