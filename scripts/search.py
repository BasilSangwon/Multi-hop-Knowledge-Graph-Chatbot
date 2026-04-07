"""Run-time: 단일 질의 테스트 스크립트.

Usage:
    python -m scripts.search --query "갤럭시 S24 발열 해결 방법" --model gpt-4o-mini
    python -m scripts.search --query "배터리 절약 방법" --model claude-haiku --top-k 3
    python -m scripts.search --query "이 사업의 예산은?" --mode enhanced --metadata-model gpt-4o-mini
"""
import argparse
import json
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.llm import get_provider
from src.llm.base import UsageTracker
from src.search.keyword_search import KeywordSearchEngine
from src.search.vector_search import VectorSearchEngine
from src.search.hybrid_fusion import HybridSearchEngine
from src.generation.answer_generator import AnswerGenerator
from src.ingestion.indexer import get_collection


def main():
    parser = argparse.ArgumentParser(description="Run-time: 단일 질의 테스트")
    parser.add_argument("--query", required=True, help="검색 질의")
    parser.add_argument("--model", default="gpt-4o-mini", help="답변 생성 모델")
    parser.add_argument("--collection", default="documents", help="ChromaDB 컬렉션 이름")
    parser.add_argument("--top-k", type=int, default=5, help="검색 결과 수")
    parser.add_argument("--mode", default="basic", choices=["basic", "enhanced"], help="검색 모드")
    parser.add_argument("--metadata-model", default="gpt-4o-mini", help="Enhanced 모드 메타데이터 모델")
    parser.add_argument("--search-only", action="store_true", help="검색만 수행 (답변 생성 없음)")
    args = parser.parse_args()

    # 컬렉션에서 문서 로드 → BM25 인덱스 빌드
    print(f"Loading collection: {args.collection}")
    collection = get_collection(args.collection)
    all_docs = collection.get(include=["documents", "metadatas"])

    keyword_engine = KeywordSearchEngine()
    docs_for_bm25 = [
        {"chunk_id": id_, "content": doc, "metadata": meta}
        for id_, doc, meta in zip(all_docs["ids"], all_docs["documents"], all_docs["metadatas"])
    ]
    keyword_engine.build_index(docs_for_bm25)

    # 하이브리드 검색
    vector_engine = VectorSearchEngine(collection_name=args.collection)
    hybrid_engine = HybridSearchEngine(keyword_engine, vector_engine)

    print(f"\nQuery: {args.query}")
    print(f"Mode: {args.mode}" + (f" (metadata: {args.metadata_model})" if args.mode == "enhanced" else ""))
    print(f"{'='*60}")

    search_results = hybrid_engine.search(
        args.query, top_k=args.top_k,
        mode=args.mode, metadata_model=args.metadata_model,
    )

    print(f"\n[Search Results] ({len(search_results)} results)")
    for i, result in enumerate(search_results, 1):
        header = result.metadata.get("header_path", "N/A")
        print(f"\n  [{i}] Score: {result.score:.4f} (KW: {result.keyword_score:.4f}, Vec: {result.vector_score:.4f})")
        print(f"      Header: {header}")
        print(f"      Content: {result.content[:150]}...")

    if args.search_only:
        return

    # 답변 생성
    print(f"\n{'='*60}")
    print(f"[Answer Generation] Model: {args.model}")

    tracker = UsageTracker()
    provider = get_provider(args.model)
    generator = AnswerGenerator(provider, tracker)

    use_metadata = (args.mode == "enhanced")
    response = generator.generate(
        args.query, search_results,
        use_metadata=use_metadata, metadata_model=args.metadata_model,
    )

    print(f"\nAnswer:\n{response.text}")
    print(f"\n--- Stats ---")
    print(f"  Model: {response.model_name}")
    print(f"  Tokens: {response.input_tokens} in / {response.output_tokens} out")
    print(f"  Cost: ${response.total_cost:.6f}")
    print(f"  Latency: {response.latency_ms:.0f}ms")


if __name__ == "__main__":
    main()
