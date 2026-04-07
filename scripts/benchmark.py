"""전체 벤치마크 실행 스크립트.

다양한 답변 모델을 비교하고 리포트를 생성합니다.
검색은 2-way RRF (BM25 + 벡터)로 통일.

Usage:
    # 전체 벤치마크 실행
    python -m scripts.benchmark

    # 특정 시나리오만 실행
    python -m scripts.benchmark --scenarios gpt4o_mini,gemini_2_0_flash

    # Judge 없이 빠르게 실행
    python -m scripts.benchmark --no-judge

    # 사용 가능한 시나리오 목록
    python -m scripts.benchmark --list
"""
import argparse
import json
import sys
import os
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config.settings import BENCHMARK_RESULTS_DIR
from src.search.keyword_search import KeywordSearchEngine
from src.ingestion.indexer import get_collection
from src.evaluation.benchmark import BenchmarkConfig, BenchmarkRunner
from src.evaluation.report import print_report


# ── 벤치마크 시나리오 정의 ──
# 검색: 2-way RRF (BM25 + 벡터)
# 답변: 모델별 비교

SCENARIOS = {
    "gpt4o_mini": BenchmarkConfig(
        name="gpt4o_mini",
        answer_model="gpt-4o-mini",
    ),
    "gemini_2_0_flash": BenchmarkConfig(
        name="gemini_2_0_flash",
        answer_model="gemini-2.0-flash",
    ),
    "gpt4o": BenchmarkConfig(
        name="gpt4o",
        answer_model="gpt-4o",
    ),
}

# 기본 실행 시나리오 (gpt-4o 제외 - 비용 절감)
DEFAULT_SCENARIOS = [
    "gpt4o_mini",
    "gemini_2_0_flash",
]


def main():
    parser = argparse.ArgumentParser(description="답변 모델 벤치마크")
    parser.add_argument("--qa-file", default="tests/test_data/qa_pairs.json", help="Q&A 테스트셋 파일")
    parser.add_argument("--scenarios", default=None, help="실행할 시나리오 (쉼표 구분)")
    parser.add_argument("--collection", default="documents", help="ChromaDB 컬렉션 이름")
    parser.add_argument("--no-judge", action="store_true", help="LLM-as-Judge 평가 건너뛰기")
    parser.add_argument("--list", action="store_true", help="사용 가능한 시나리오 목록 출력")
    args = parser.parse_args()

    if args.list:
        print("Available scenarios:")
        for name, config in SCENARIOS.items():
            print(f"  {name:25s} | {config.answer_model}")
        return

    # Q&A 테스트셋 로드
    qa_path = Path(args.qa_file)
    if not qa_path.exists():
        print(f"Error: Q&A file not found: {qa_path}")
        print("Create a Q&A test file first. See tests/test_data/qa_pairs.json for format.")
        return

    qa_pairs = json.loads(qa_path.read_text(encoding="utf-8"))
    print(f"Loaded {len(qa_pairs)} Q&A pairs from {qa_path}")

    # 카테고리 분포 출력
    categories = {}
    for qa in qa_pairs:
        cat = qa.get("category", "unknown")
        categories[cat] = categories.get(cat, 0) + 1
    print(f"  Categories: {categories}")

    # 시나리오 선택
    if args.scenarios:
        scenario_names = [s.strip() for s in args.scenarios.split(",")]
    else:
        scenario_names = DEFAULT_SCENARIOS
        print(f"  (gpt-4o excluded by default. Use --scenarios gpt4o to include)")

    configs = []
    for name in scenario_names:
        if name in SCENARIOS:
            configs.append(SCENARIOS[name])
        else:
            print(f"  Warning: Unknown scenario '{name}', skipping")

    if not configs:
        print("No valid scenarios to run.")
        return

    # 컬렉션 업데이트
    for config in configs:
        config.collection_name = args.collection

    print(f"\nScenarios to run: {[c.name for c in configs]}")

    # BM25 키워드 엔진 빌드
    print("\nBuilding keyword search index...")
    collection = get_collection(args.collection)
    all_docs = collection.get(include=["documents", "metadatas"])

    keyword_engine = KeywordSearchEngine()
    docs_for_bm25 = [
        {"chunk_id": id_, "content": doc, "metadata": meta}
        for id_, doc, meta in zip(all_docs["ids"], all_docs["documents"], all_docs["metadatas"])
    ]
    keyword_engine.build_index(docs_for_bm25)
    print(f"  -> BM25 index built with {len(docs_for_bm25)} documents")

    # 벤치마크 실행
    runner = BenchmarkRunner(keyword_engine)
    results = runner.run(configs, qa_pairs, run_judge=not args.no_judge)

    # 리포트 생성
    print("\n\nGenerating report...")
    results_dir = Path(BENCHMARK_RESULTS_DIR)
    latest_file = max(results_dir.glob("benchmark_*.json"), key=os.path.getmtime)
    print_report(latest_file)


if __name__ == "__main__":
    main()
