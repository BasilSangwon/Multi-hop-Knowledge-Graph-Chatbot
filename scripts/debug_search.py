"""검색 순위 디버그."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.search.keyword_search import KeywordSearchEngine
from src.search.vector_search import VectorSearchEngine
from src.search.hybrid_fusion import HybridSearchEngine
from src.ingestion.indexer import get_collection

collection = get_collection("documents")
all_docs = collection.get(include=["documents", "metadatas"])
keyword_engine = KeywordSearchEngine()
docs_for_bm25 = [
    {"chunk_id": id_, "content": doc, "metadata": meta}
    for id_, doc, meta in zip(all_docs["ids"], all_docs["documents"], all_docs["metadatas"])
]
keyword_engine.build_index(docs_for_bm25)
vector_engine = VectorSearchEngine(collection_name="documents")
hybrid_engine = HybridSearchEngine(keyword_engine, vector_engine)

def check(label, query, target):
    results = hybrid_engine.search(query, top_k=20, mode="basic")
    rank = next((i+1 for i, r in enumerate(results) if target in r.chunk_id), None)
    print(f"[{label}] '{query[:50]}'")
    print(f"  → {target} 순위: {rank if rank else 'TOP20 밖'}")
    for i, r in enumerate(results[:5]):
        mark = " <<<" if target in r.chunk_id else ""
        print(f"    {i+1}. [{r.score:.4f}] {r.chunk_id[-10:]} {mark}")
    print()

# [03] 포커스 쿼리 테스트
check("[03] 원본", "예산 출연 지자체가 연관된 사업의 데이터 이관 기준 시점은?", "meta_29")
check("[03] 포커스", "데이터 이관 기준 시점", "meta_29")
check("[03] 직접", "이력관리 데이터 이관 21.5월", "meta_29")

# [10] 포커스 쿼리 테스트
check("[10] 원본", "NHN클라우드 API와 연동된 모니터링 기능을 포함한 빌링시스템 전체 요구사항의 합계는?", "meta_21")
check("[10] 포커스", "전체 요구사항 합계", "meta_21")
check("[10] 직접", "요구사항수 합계 46", "meta_21")
