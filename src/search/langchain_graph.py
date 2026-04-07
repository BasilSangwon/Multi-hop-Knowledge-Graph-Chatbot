"""LangChain + Neo4j 기반 자연어 → Cypher 그래프 검색.

사용자 질문을 LLM이 Cypher로 변환하여 Neo4j에서 실행하고,
관련 chunk_id를 반환하여 하이브리드 검색에 통합.

GraphCypherQAChain 패턴 사용 (업계 표준).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from config.settings import (
    OPENROUTER_API_KEY,
    MODEL_CONFIGS,
    NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD, NEO4J_DATABASE,
    GRAPH_CYPHER_MODEL, GRAPH_CYPHER_MAX_HOPS,
)

logger = logging.getLogger(__name__)


@dataclass
class CypherSearchResult:
    """Cypher 검색 결과."""
    chunk_id: str
    score: float
    content: str = ""
    metadata: dict = field(default_factory=dict)
    path: list[str] = field(default_factory=list)
    cypher_query: str = ""  # 생성된 Cypher (디버깅용)


# ──────────────────────────────────────────
# 한국어 Cypher 생성 프롬프트
# ──────────────────────────────────────────

CYPHER_GENERATION_TEMPLATE = """당신은 Neo4j Cypher 전문가입니다.
주어진 그래프 스키마와 사용자 질문을 바탕으로 정확한 Cypher 쿼리를 생성하세요.

그래프 스키마:
{schema}

중요 규칙:
1. RELATED 관계의 `predicate` 속성으로 관계 종류를 필터링하세요.
   예: -[r:RELATED {{predicate: "발주"}}]->
2. Entity 노드의 `name` 속성으로 엔티티를 찾으세요. `aliases` 배열도 확인하세요.
3. Chunk 노드은 MENTIONED_IN 관계로 Entity와 연결됩니다.
4. 최대 {max_hops}홉까지 탐색 가능합니다.
5. 반드시 관련 Chunk의 chunk_id를 반환하세요: RETURN DISTINCT c.chunk_id AS chunk_id
6. Entity→Chunk 연결: MATCH (entity)-[:MENTIONED_IN]->(c:Chunk)
7. 결과는 최대 20개로 제한하세요: LIMIT 20
8. 읽기 전용 쿼리만 생성하세요 (CREATE, DELETE, SET 금지).

질문: {question}

Cypher 쿼리만 출력하세요 (설명 없이):"""

CYPHER_QA_TEMPLATE = """다음은 Neo4j 그래프 데이터베이스에서 조회한 결과입니다.
이 결과를 바탕으로 사용자 질문에 답하세요.

질문: {question}
Cypher 쿼리: {query}
쿼리 결과: {context}

결과에 chunk_id가 있으면 그대로 반환하고,
없으면 결과를 요약하여 답하세요."""


class LangChainGraphSearch:
    """LangChain GraphCypherQAChain 기반 그래프 검색 엔진."""

    def __init__(self, model_name: str = GRAPH_CYPHER_MODEL):
        self._available = False
        self._graph = None
        self._chain = None
        self._llm = None
        self._model_name = model_name
        self._initialize(model_name)

    def _initialize(self, model_name: str):
        """LangChain 컴포넌트 초기화. 실패 시 graceful fallback."""
        try:
            from langchain_openai import ChatOpenAI
            from langchain_neo4j import Neo4jGraph, GraphCypherQAChain
            from langchain_core.prompts import PromptTemplate

            # 1. LLM 설정 (OpenRouter = OpenAI-compatible)
            model_config = MODEL_CONFIGS.get(model_name, {})
            model_id = model_config.get("model_id", f"google/gemini-2.0-flash-001")
            api_base = model_config.get("api_base", "https://openrouter.ai/api/v1")

            self._llm = ChatOpenAI(
                model=model_id,
                openai_api_key=OPENROUTER_API_KEY,
                openai_api_base=api_base,
                temperature=0.0,
                max_tokens=1024,
            )

            # 2. Neo4j Graph (스키마 자동 감지)
            self._graph = Neo4jGraph(
                url=NEO4J_URI,
                username=NEO4J_USER,
                password=NEO4J_PASSWORD,
                database=NEO4J_DATABASE,
            )

            # 3. Cypher 생성 프롬프트
            cypher_prompt = PromptTemplate(
                template=CYPHER_GENERATION_TEMPLATE,
                input_variables=["schema", "question"],
                partial_variables={"max_hops": str(GRAPH_CYPHER_MAX_HOPS)},
            )

            qa_prompt = PromptTemplate(
                template=CYPHER_QA_TEMPLATE,
                input_variables=["question", "query", "context"],
            )

            # 4. GraphCypherQAChain 구성
            self._chain = GraphCypherQAChain.from_llm(
                llm=self._llm,
                graph=self._graph,
                cypher_prompt=cypher_prompt,
                qa_prompt=qa_prompt,
                verbose=True,
                return_intermediate_steps=True,
                validate_cypher=True,
                allow_dangerous_requests=True,
            )

            self._available = True
            logger.info(
                "LangChain GraphCypherQAChain initialized: model=%s, neo4j=%s",
                model_id, NEO4J_URI,
            )

        except ImportError as e:
            logger.warning("LangChain packages not installed: %s. Cypher search disabled.", e)
            self._available = False
        except Exception as e:
            logger.warning("LangChain graph init failed: %s. Cypher search disabled.", e)
            self._available = False

    @property
    def available(self) -> bool:
        return self._available

    def get_schema(self) -> str:
        """Neo4j 그래프 스키마 반환 (디버깅용)."""
        if not self._available or not self._graph:
            return ""
        return self._graph.schema

    def search(self, query: str) -> list[CypherSearchResult]:
        """자연어 질문 → Cypher → chunk_id 반환.

        Args:
            query: 사용자 자연어 질문

        Returns:
            CypherSearchResult 리스트 (chunk_id + 점수)
        """
        if not self._available:
            return []

        try:
            # GraphCypherQAChain 실행
            result = self._chain.invoke({"query": query})

            # intermediate_steps에서 Cypher와 결과 추출
            # GraphCypherQAChain의 intermediate_steps 형식:
            #   [{"query": "MATCH ...", "context": [{"chunk_id": ...}, ...]}]
            # 또는 버전에 따라 리스트 of dicts/tuples 가능
            intermediate = result.get("intermediate_steps", [])
            generated_cypher = ""
            cypher_result = []

            if intermediate:
                for step in intermediate:
                    if isinstance(step, dict):
                        if "query" in step:
                            generated_cypher = step["query"]
                        if "context" in step:
                            cypher_result = step["context"]
                    elif isinstance(step, (list, tuple)) and len(step) >= 2:
                        # (key, value) 튜플 형식
                        key, value = step[0], step[1]
                        if key == "query" or (isinstance(value, str) and value.strip().upper().startswith("MATCH")):
                            generated_cypher = value if isinstance(value, str) else str(value)
                        elif key == "context" or isinstance(value, list):
                            cypher_result = value if isinstance(value, list) else []
                    elif isinstance(step, str) and step.strip().upper().startswith("MATCH"):
                        generated_cypher = step

            logger.info("Generated Cypher: %s", generated_cypher)
            logger.info("Cypher result count: %d", len(cypher_result) if isinstance(cypher_result, list) else 0)

            # chunk_id 추출
            return self._extract_results(cypher_result, generated_cypher)

        except Exception as e:
            logger.error("LangChain Cypher search failed: %s", e)
            return []

    def search_raw(self, query: str) -> dict:
        """디버깅용: 전체 chain 결과 반환 (JSON 직렬화 가능)."""
        if not self._available:
            return {"error": "LangChain graph not available"}

        try:
            result = self._chain.invoke({"query": query})
            # intermediate_steps를 JSON 직렬화 가능한 형태로 변환
            raw_steps = result.get("intermediate_steps", [])
            safe_steps = []
            for step in raw_steps:
                if isinstance(step, dict):
                    safe_steps.append(step)
                elif isinstance(step, (list, tuple)):
                    safe_steps.append([str(s) for s in step])
                else:
                    safe_steps.append(str(step))

            return {
                "answer": result.get("result", ""),
                "intermediate_steps": safe_steps,
            }
        except Exception as e:
            return {"error": str(e)}

    def query_cypher(self, cypher: str) -> list[dict]:
        """직접 Cypher 쿼리 실행 (디버깅용)."""
        if not self._available or not self._graph:
            return []
        try:
            return self._graph.query(cypher)
        except Exception as e:
            logger.error("Direct Cypher query failed: %s", e)
            return []

    def _extract_results(
        self,
        cypher_result: list | str,
        generated_cypher: str,
    ) -> list[CypherSearchResult]:
        """Cypher 실행 결과에서 chunk_id를 추출합니다."""
        results = []
        seen_chunks = set()

        if not isinstance(cypher_result, list):
            return results

        for i, record in enumerate(cypher_result):
            if not isinstance(record, dict):
                continue

            chunk_id = record.get("chunk_id")
            if not chunk_id or chunk_id in seen_chunks:
                continue

            seen_chunks.add(chunk_id)

            # 순서 기반 점수 (1위=1.0, 2위=0.9, ...)
            score = max(0.1, 1.0 - (i * 0.05))

            results.append(CypherSearchResult(
                chunk_id=chunk_id,
                score=score,
                content=record.get("content", ""),
                metadata={k: v for k, v in record.items() if k != "chunk_id"},
                cypher_query=generated_cypher,
            ))

        return results

    def refresh_schema(self):
        """Neo4j 스키마 새로고침 (그래프 변경 후 호출)."""
        if self._available and self._graph:
            self._graph.refresh_schema()
            logger.info("Neo4j schema refreshed.")

    def close(self):
        """리소스 정리."""
        # Neo4jGraph는 내부적으로 드라이버를 관리
        self._available = False
