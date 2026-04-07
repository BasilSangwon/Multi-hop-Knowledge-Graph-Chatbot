"""전역 의존성 초기화 및 싱글턴 접근자.

서버 시작 시 한 번 초기화되는 검색 엔진, 템플릿, 컬렉션 등을 관리한다.
라우트 모듈에서 get_*() 함수를 통해 접근한다.
"""
import os
from pathlib import Path

from fastapi.templating import Jinja2Templates

from src.ingestion.indexer import get_collection
from src.search.keyword_search import KeywordSearchEngine
from src.search.vector_search import VectorSearchEngine
from src.search.hybrid_fusion import HybridSearchEngine
from src.search.graph_search import GraphSearchEngine
from config.settings import DATA_DIR, GRAPH_CYPHER_ENABLED

# ── 모듈 레벨 싱글턴 (initialize()에서 채워짐) ──
_base_dir: str = ""
_templates: Jinja2Templates | None = None
_collection = None
_keyword_engine: KeywordSearchEngine | None = None
_vector_engine: VectorSearchEngine | None = None
_graph_engine: GraphSearchEngine | None = None
_hybrid_engine: HybridSearchEngine | None = None
_chunk_contents: dict = {}
_feedback_file: Path | None = None
_initialized = False


def initialize():
    """검색 엔진 및 전역 리소스를 초기화한다. 서버 시작 시 한 번 호출."""
    global _base_dir, _templates, _collection, _keyword_engine, _vector_engine
    global _graph_engine, _hybrid_engine, _chunk_contents, _feedback_file, _initialized

    if _initialized:
        return

    # Base dir & Templates
    _base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    templates_dir = os.path.join(_base_dir, "templates")
    os.makedirs(templates_dir, exist_ok=True)
    _templates = Jinja2Templates(directory=templates_dir)

    # ChromaDB
    print("Initializing Search Engine...")
    _collection = get_collection("documents")
    all_docs = _collection.get(include=["documents", "metadatas"])

    # BM25
    _keyword_engine = KeywordSearchEngine()
    docs_for_bm25 = [
        {"chunk_id": id_, "content": doc, "metadata": meta}
        for id_, doc, meta in zip(all_docs["ids"], all_docs["documents"], all_docs["metadatas"])
    ]
    if docs_for_bm25:
        _keyword_engine.build_index(docs_for_bm25)

    # Vector
    _vector_engine = VectorSearchEngine(collection_name="documents")

    # Graph (Neo4j) — 연결 실패 시 자동 비활성화
    _graph_engine = GraphSearchEngine()
    if _graph_engine.available:
        print(f"  Graph Search: enabled (Neo4j connected)")
        if GRAPH_CYPHER_ENABLED and _graph_engine.cypher_available:
            print(f"  Graph Cypher: enabled (LangChain NL→Cypher)")
        else:
            print(f"  Graph Cypher: disabled (entity-hop only)")
    else:
        print(f"  Graph Search: disabled (Neo4j not available, 2-way RRF fallback)")

    # Hybrid
    _hybrid_engine = HybridSearchEngine(
        _keyword_engine, _vector_engine,
        graph_engine=_graph_engine if _graph_engine.available else None,
    )

    # Chunk contents for sliding window
    _chunk_contents = {
        id_: doc for id_, doc in zip(all_docs["ids"], all_docs["documents"])
    }

    # Feedback storage
    _feedback_file = Path(DATA_DIR) / "feedback" / "responses.json"
    _feedback_file.parent.mkdir(parents=True, exist_ok=True)
    if not _feedback_file.exists():
        _feedback_file.write_text("[]", encoding="utf-8")

    print("Search Engine Ready.")
    _initialized = True


# ── Accessor 함수 ──

def get_base_dir() -> str:
    return _base_dir


def get_templates() -> Jinja2Templates:
    return _templates


def get_collection_instance():
    return _collection


def get_keyword_engine() -> KeywordSearchEngine:
    return _keyword_engine


def get_vector_engine() -> VectorSearchEngine:
    return _vector_engine


def get_graph_engine() -> GraphSearchEngine:
    return _graph_engine


def get_hybrid_engine() -> HybridSearchEngine:
    return _hybrid_engine


def get_chunk_contents() -> dict:
    return _chunk_contents


def get_feedback_file() -> Path:
    return _feedback_file
