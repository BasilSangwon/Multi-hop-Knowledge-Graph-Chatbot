"""Knowledge Graph 검색 엔진 (Neo4j).

Neo4j에서 엔티티 기반 N홉 탐색을 수행하고,
연결된 chunk_id를 반환하여 하이브리드 검색에 통합.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from config.settings import (
    NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD, NEO4J_DATABASE,
    GRAPH_MAX_HOPS, GRAPH_CYPHER_ENABLED, GRAPH_CYPHER_MODEL,
)

logger = logging.getLogger(__name__)


@dataclass
class GraphSearchResult:
    """그래프 검색 결과."""
    chunk_id: str
    score: float          # 그래프 거리 기반 점수 (1홉=1.0, 2홉=0.5, ...)
    content: str = ""
    metadata: dict = field(default_factory=dict)
    path: list[str] = field(default_factory=list)  # 탐색 경로 (entity names)


class GraphSearchEngine:
    """Neo4j 기반 그래프 검색 엔진."""

    def __init__(self):
        self._driver = None
        self._available = False
        self._langchain_search = None  # Lazy init
        self._connect()

    def _connect(self):
        """Neo4j 드라이버 초기화. 연결 실패 시 graceful fallback."""
        try:
            from neo4j import GraphDatabase
            self._driver = GraphDatabase.driver(
                NEO4J_URI,
                auth=(NEO4J_USER, NEO4J_PASSWORD),
            )
            # 연결 테스트
            with self._driver.session(database=NEO4J_DATABASE) as session:
                session.run("RETURN 1")
            self._available = True
            logger.info("Neo4j connected: %s", NEO4J_URI)
        except ImportError:
            logger.warning("neo4j package not installed. Graph search disabled.")
            self._available = False
        except Exception as e:
            logger.warning("Neo4j connection failed: %s. Graph search disabled.", e)
            self._available = False

    @property
    def available(self) -> bool:
        """Neo4j 연결 가능 여부."""
        return self._available

    def close(self):
        """드라이버 종료."""
        if self._driver:
            self._driver.close()

    # ──────────────────────────────────────────
    # Schema Setup
    # ──────────────────────────────────────────

    def setup_schema(self):
        """Neo4j 인덱스 및 제약조건 생성."""
        if not self._available:
            return

        queries = [
            "CREATE INDEX entity_name IF NOT EXISTS FOR (e:Entity) ON (e.name)",
            "CREATE INDEX chunk_id IF NOT EXISTS FOR (c:Chunk) ON (c.chunk_id)",
            "CREATE INDEX document_file IF NOT EXISTS FOR (d:Document) ON (d.source_file)",
        ]
        with self._driver.session(database=NEO4J_DATABASE) as session:
            for q in queries:
                session.run(q)
        logger.info("Neo4j schema indexes created.")

    # ──────────────────────────────────────────
    # Data Loading
    # ──────────────────────────────────────────

    def load_triples(self, triples_data: dict):
        """triples.json 데이터를 Neo4j에 적재합니다.

        MERGE 기반 upsert으로 중복 방지.
        """
        if not self._available:
            logger.warning("Neo4j not available. Skipping triple loading.")
            return

        triples = triples_data.get("triples", [])
        entities = triples_data.get("entities", {})

        with self._driver.session(database=NEO4J_DATABASE) as session:
            # 1. Entity 노드 생성
            for name, info in entities.items():
                session.run(
                    """
                    MERGE (e:Entity {name: $name})
                    SET e.type = $type, e.aliases = $aliases
                    """,
                    name=name,
                    type=info.get("type", "unknown"),
                    aliases=info.get("aliases", []),
                )

            # 2. 트리플 적재 (Entity → Entity 관계 + Chunk 연결)
            for t in triples:
                session.run(
                    """
                    MERGE (s:Entity {name: $subject})
                    MERGE (o:Entity {name: $object})
                    MERGE (s)-[r:RELATED {predicate: $predicate}]->(o)
                    SET r.chunk_id = $chunk_id, r.source_file = $source_file

                    MERGE (c:Chunk {chunk_id: $chunk_id})
                    SET c.source_file = $source_file
                    MERGE (s)-[:MENTIONED_IN]->(c)
                    MERGE (o)-[:MENTIONED_IN]->(c)
                    """,
                    subject=t["subject"],
                    object=t["object"],
                    predicate=t["predicate"],
                    chunk_id=t["chunk_id"],
                    source_file=t.get("source_file", ""),
                )

        logger.info("Loaded %d triples, %d entities into Neo4j.", len(triples), len(entities))

    def clear_graph(self):
        """Neo4j 그래프 전체 삭제."""
        if not self._available:
            return
        with self._driver.session(database=NEO4J_DATABASE) as session:
            session.run("MATCH (n) DETACH DELETE n")
        logger.info("Neo4j graph cleared.")

    # ──────────────────────────────────────────
    # Search
    # ──────────────────────────────────────────

    # 엔티티당 최대 반환 chunk 수. 홉이 깊을수록 결과 폭발 방지.
    _MAX_CHUNKS_PER_ENTITY = 50

    def search_entities(
        self,
        entity_names: list[str],
        max_hops: int = GRAPH_MAX_HOPS,
    ) -> list[GraphSearchResult]:
        """엔티티 이름들로 N홉 탐색하여 관련 chunk_id를 반환합니다.

        Args:
            entity_names: 검색할 엔티티 이름 리스트
            max_hops: 최대 탐색 홉 수 (1~5, settings.GRAPH_MAX_HOPS 기본값)

        Returns:
            GraphSearchResult 리스트 (점수 내림차순)

        Score decay: 1/distance
            1홉=1.0, 2홉=0.5, 3홉=0.33, 4홉=0.25, 5홉=0.20
            (1/2^(d-1) 대비 완만한 감쇠 → 5홉 정보도 의미있게 유지)
        """
        if not self._available or not entity_names:
            return []

        # 안전 clamp: 호출자가 잘못된 값을 넘겨도 쿼리 폭발 방지
        max_hops = max(1, min(5, max_hops))

        chunk_scores: dict[str, float] = {}
        chunk_paths: dict[str, list[str]] = {}

        with self._driver.session(database=NEO4J_DATABASE) as session:
            for entity_name in entity_names:
                # 엔티티 존재 확인 (별칭 포함)
                result = session.run(
                    """
                    MATCH (e:Entity)
                    WHERE e.name = $name OR $name IN e.aliases
                    RETURN e.name AS name
                    LIMIT 1
                    """,
                    name=entity_name,
                )
                record = result.single()
                if not record:
                    continue

                canonical_name = record["name"]

                # 0홉: start entity 자체의 MENTIONED_IN chunk (가장 직접적 연관)
                zero_hop = session.run(
                    """
                    MATCH (start:Entity {name: $name})-[:MENTIONED_IN]->(c:Chunk)
                    RETURN c.chunk_id AS chunk_id
                    """,
                    name=canonical_name,
                )
                for rec in zero_hop:
                    cid = rec["chunk_id"]
                    # 0홉 = 최고 점수 2.0 (1홉 1.0보다 높게)
                    if cid not in chunk_scores or 2.0 > chunk_scores[cid]:
                        chunk_scores[cid] = 2.0
                        chunk_paths[cid] = [canonical_name]

                # N홉 탐색 (1~max_hops)
                hop_result = session.run(
                    f"""
                    MATCH path = (start:Entity {{name: $name}})-[:RELATED*1..{max_hops}]-(neighbor:Entity)
                    MATCH (neighbor)-[:MENTIONED_IN]->(c:Chunk)
                    WITH c.chunk_id AS chunk_id,
                         min(length(path)) AS distance,
                         head(collect([n IN nodes(path) | n.name])) AS path_nodes
                    RETURN chunk_id, distance, path_nodes
                    ORDER BY distance ASC
                    LIMIT $limit
                    """,
                    name=canonical_name,
                    limit=self._MAX_CHUNKS_PER_ENTITY,
                )

                for rec in hop_result:
                    cid = rec["chunk_id"]
                    distance = rec["distance"]
                    path_nodes = rec["path_nodes"]

                    # score = 1/distance: 1홉=1.0, 2홉=0.5, 3홉=0.33, 4홉=0.25, 5홉=0.20
                    score = 1.0 / distance

                    # 동일 chunk는 최고 점수(최단 경로)로 유지
                    if cid not in chunk_scores or score > chunk_scores[cid]:
                        chunk_scores[cid] = score
                        chunk_paths[cid] = path_nodes or []

        results = [
            GraphSearchResult(
                chunk_id=cid,
                score=score,
                path=chunk_paths.get(cid, []),
            )
            for cid, score in chunk_scores.items()
        ]
        results.sort(key=lambda r: r.score, reverse=True)
        return results

    def get_entity_relations(self, entity_name: str) -> list[dict]:
        """특정 엔티티의 직접 연결 관계를 반환합니다 (디버그/시각화용)."""
        if not self._available:
            return []

        with self._driver.session(database=NEO4J_DATABASE) as session:
            result = session.run(
                """
                MATCH (e:Entity {name: $name})-[r:RELATED]-(other:Entity)
                RETURN e.name AS from, r.predicate AS relation,
                       other.name AS to, r.chunk_id AS chunk_id
                """,
                name=entity_name,
            )
            return [dict(record) for record in result]

    # ──────────────────────────────────────────
    # LangChain Cypher Search (자연어 → Cypher)
    # ──────────────────────────────────────────

    def _get_langchain_search(self):
        """LangChain 그래프 검색 엔진 lazy 초기화."""
        if self._langchain_search is None and GRAPH_CYPHER_ENABLED:
            try:
                from src.search.langchain_graph import LangChainGraphSearch
                self._langchain_search = LangChainGraphSearch(GRAPH_CYPHER_MODEL)
            except ImportError:
                logger.warning("langchain-neo4j not installed. Cypher search disabled.")
            except Exception as e:
                logger.warning("LangChain graph init failed: %s", e)
        return self._langchain_search

    @property
    def cypher_available(self) -> bool:
        """LangChain Cypher 검색 가능 여부."""
        lc = self._get_langchain_search()
        return lc is not None and lc.available

    def search_cypher(self, query: str) -> list[GraphSearchResult]:
        """자연어 → Cypher → chunk_id 검색.

        LangChain GraphCypherQAChain을 사용하여 질문에 맞는
        Cypher를 LLM이 생성하고 실행합니다.

        Args:
            query: 사용자 자연어 질문

        Returns:
            GraphSearchResult 리스트 (entity-hop과 동일 포맷)
        """
        lc = self._get_langchain_search()
        if not lc or not lc.available:
            return []

        cypher_results = lc.search(query)

        # CypherSearchResult → GraphSearchResult 변환
        return [
            GraphSearchResult(
                chunk_id=r.chunk_id,
                score=r.score,
                content=r.content,
                metadata={**r.metadata, "cypher_query": r.cypher_query},
                path=[],  # Cypher 검색은 entity path 없음
            )
            for r in cypher_results
        ]

    def search_cypher_raw(self, query: str) -> dict:
        """디버깅용: LangChain chain 전체 결과 반환."""
        lc = self._get_langchain_search()
        if not lc or not lc.available:
            return {"error": "LangChain Cypher search not available"}
        return lc.search_raw(query)

    def get_graph_schema(self) -> str:
        """Neo4j 그래프 스키마 반환 (디버깅용)."""
        lc = self._get_langchain_search()
        if not lc:
            return ""
        return lc.get_schema()

    def health_check(self) -> dict:
        """Neo4j 상태 확인."""
        if not self._available:
            return {"status": "disconnected", "uri": NEO4J_URI}

        try:
            with self._driver.session(database=NEO4J_DATABASE) as session:
                result = session.run(
                    """
                    MATCH (e:Entity) WITH count(e) AS entities
                    MATCH ()-[r:RELATED]->() WITH entities, count(r) AS relations
                    MATCH (c:Chunk) WITH entities, relations, count(c) AS chunks
                    RETURN entities, relations, chunks
                    """
                )
                record = result.single()
                if record:
                    return {
                        "status": "connected",
                        "uri": NEO4J_URI,
                        "entities": record["entities"],
                        "relations": record["relations"],
                        "chunks": record["chunks"],
                    }
            return {"status": "connected", "uri": NEO4J_URI,
                    "cypher_available": self.cypher_available}
        except Exception as e:
            return {"status": "error", "uri": NEO4J_URI, "error": str(e)}
