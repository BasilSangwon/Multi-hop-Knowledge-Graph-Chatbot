"""Build-time: 마크다운 데이터 수집 → 인덱스 빌드 스크립트.

Usage:
    # 기계적 메타데이터만 (LLM 비용 0)
    python -m scripts.ingest --data-dir data/markdown

    # meta.json 기반 인제스트 (PDF→MD 변환 시 생성된 메타데이터 활용)
    python -m scripts.ingest --data-dir data/markdown --from-meta

    # 특정 LLM으로 메타데이터 추가 생성
    python -m scripts.ingest --data-dir data/markdown --llm-models gpt-4o-mini

    # 증분 업데이트 (변경된 청크만 재인덱싱)
    python -m scripts.ingest --data-dir data/markdown --incremental

    # 기존 인덱스에 LLM 메타데이터만 추가 (재인덱싱 없음)
    python -m scripts.ingest --add-llm-only --llm-models gemini-2.0-flash
"""
import argparse
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config.settings import MODEL_CONFIGS
from src.ingestion.markdown_parser import load_all_markdown, load_all_meta_json, Chunk
from src.ingestion.mechanical_extractor import extract_all_mechanical
from src.ingestion.llm_extractor import extract_all_llm
from src.ingestion.indexer import index_chunks, upsert_chunks, get_collection
from src.ingestion.metadata_store import (
    save_mechanical_metadata, save_llm_metadata,
    load_llm_metadata, load_mechanical_metadata,
    save_graph_triples, load_graph_triples,
    content_hash,
)
from src.llm import get_provider
from src.llm.base import UsageTracker


def add_llm_metadata_only(llm_models: list[str], collection_name: str = "documents"):
    """기존 인덱스에 LLM 메타데이터만 추가합니다 (재인덱싱 없음)."""
    print(f"\n[1/3] Loading existing docs from ChromaDB (collection: {collection_name})")
    collection = get_collection(collection_name)
    all_docs = collection.get(include=["documents", "metadatas"])

    total = len(all_docs["ids"])
    print(f"  -> {total} docs loaded")

    if total == 0:
        print("  No documents found. Run full ingest first.")
        return

    # ChromaDB docs → Chunk objects
    chunks = []
    for id_, doc, meta in zip(all_docs["ids"], all_docs["documents"], all_docs["metadatas"]):
        chunks.append(Chunk(
            chunk_id=id_,
            content=doc,
            headers=[],
            source_file=meta.get("source_file", ""),
            metadata=dict(meta),
        ))

    # LLM 메타데이터 추출 + JSON 사이드카 저장
    print(f"\n[2/3] Extracting LLM metadata with: {llm_models}")
    for model_name in llm_models:
        prefix = model_name.replace("-", "_")

        existing = load_llm_metadata(model_name)
        if existing:
            existing_count = len(existing)
            print(f"\n  WARNING: '{model_name}' metadata already exists ({existing_count} chunks)")
            answer = input(f"  Overwrite? (y/N): ").strip().lower()
            if answer != "y":
                print(f"  Skipping {model_name}.")
                continue

        print(f"\n  Processing with: {model_name}")
        tracker = UsageTracker()
        provider = get_provider(model_name)
        chunks = extract_all_llm(chunks, provider, tracker, prefix=prefix)

        summary = tracker.summary_by_model()
        for model, stats in summary.items():
            print(f"    Calls: {stats['calls']} | "
                  f"Tokens: {stats['input_tokens']+stats['output_tokens']} | "
                  f"Cost: ${stats['total_cost']:.6f}")

        # JSON 사이드카 저장
        llm_data = {}
        for chunk in chunks:
            llm_data[chunk.chunk_id] = {
                k.replace(f"{prefix}_", "", 1): v
                for k, v in chunk.metadata.items()
                if k.startswith(f"{prefix}_")
            }
        path = save_llm_metadata(llm_data, model_name)
        print(f"  -> Saved to {path}")

    print(f"\n[3/3] Done! Restart server to use updated metadata.")


def main():
    parser = argparse.ArgumentParser(description="Build-time: 마크다운 → 인덱스 빌드")
    parser.add_argument("--data-dir", default="data/markdown", help="마크다운 파일 디렉토리")
    parser.add_argument("--from-meta", action="store_true", help="meta.json 기반 인제스트 (마크다운 재파싱 건너뜀)")
    parser.add_argument("--llm-models", nargs="*", default=[], help="LLM 메타데이터 모델 (all = 전체)")
    parser.add_argument("--collection", default="documents", help="ChromaDB 컬렉션 이름")
    parser.add_argument("--incremental", action="store_true", help="증분 업데이트 (변경분만)")
    parser.add_argument("--extract-graph", action="store_true", help="Knowledge Graph 트리플 추출 (LLM)")
    parser.add_argument("--graph-model", default="gemini-2.0-flash", help="트리플 추출 LLM 모델 (기본: gemini-2.0-flash)")
    parser.add_argument("--add-llm-only", action="store_true", help="기존 인덱스에 LLM 메타만 추가")
    args = parser.parse_args()

    # LLM 모델 목록
    llm_models = args.llm_models or []
    if llm_models and llm_models[0] == "all":
        llm_models = list(MODEL_CONFIGS.keys())

    # --add-llm-only 모드
    if args.add_llm_only:
        if not llm_models:
            print("Error: --add-llm-only requires --llm-models")
            return
        add_llm_metadata_only(llm_models, args.collection)
        return

    # === 전체/증분 인덱스 빌드 ===

    # 1. 소스 로드 (meta.json 또는 마크다운)
    if args.from_meta:
        print(f"\n[1/5] Loading from meta.json files in: {args.data_dir}")
        chunks = load_all_meta_json(args.data_dir)
    else:
        print(f"\n[1/5] Loading markdown files from: {args.data_dir}")
        chunks = load_all_markdown(args.data_dir)
    print(f"  -> {len(chunks)} chunks loaded")

    if not chunks:
        print("  No markdown files found. Exiting.")
        return

    # 2. 기계적 메타데이터 추출 + JSON 사이드카 저장
    print(f"\n[2/5] Extracting mechanical metadata (LLM cost: $0)")
    chunks = extract_all_mechanical(chunks)
    print(f"  -> Mechanical metadata extracted for {len(chunks)} chunks")

    mech_data = {chunk.chunk_id: chunk.metadata for chunk in chunks}
    mech_path = save_mechanical_metadata(mech_data)
    print(f"  -> Saved to {mech_path}")

    # 3. LLM 메타데이터 추출 + JSON 사이드카 저장
    if llm_models:
        print(f"\n[3/5] Extracting LLM metadata with models: {llm_models}")
        for model_name in llm_models:
            prefix = model_name.replace("-", "_")
            print(f"\n  Processing with: {model_name}")
            tracker = UsageTracker()
            provider = get_provider(model_name)
            chunks = extract_all_llm(chunks, provider, tracker, prefix=prefix)

            summary = tracker.summary_by_model()
            for model, stats in summary.items():
                print(f"    Calls: {stats['calls']} | "
                      f"Tokens: {stats['input_tokens']+stats['output_tokens']} | "
                      f"Cost: ${stats['total_cost']:.6f}")

            # JSON 사이드카 저장
            llm_data = {}
            for chunk in chunks:
                llm_data[chunk.chunk_id] = {
                    k.replace(f"{prefix}_", "", 1): v
                    for k, v in chunk.metadata.items()
                    if k.startswith(f"{prefix}_")
                }
            llm_path = save_llm_metadata(llm_data, model_name)
            print(f"  -> Saved to {llm_path}")
    else:
        print(f"\n[3/5] Skipping LLM metadata (no --llm-models specified)")

    # 3.5. Graph Triple Extraction (if --extract-graph)
    if args.extract_graph:
        from src.ingestion.relation_extractor import extract_all_triples

        print(f"\n[3.5/5] Extracting knowledge graph triples with: {args.graph_model}")
        graph_tracker = UsageTracker()
        graph_provider = get_provider(args.graph_model)

        # 기계적 메타데이터를 엔티티 힌트로 활용
        mech_for_graph = load_mechanical_metadata()

        triples_data = extract_all_triples(
            chunks, graph_provider, graph_tracker,
            mechanical_metadata=mech_for_graph,
        )

        graph_path = save_graph_triples(triples_data)
        triple_count = len(triples_data.get("triples", []))
        entity_count = len(triples_data.get("entities", {}))
        print(f"  -> {triple_count} triples, {entity_count} entities")
        print(f"  -> Saved to {graph_path}")

        graph_summary = graph_tracker.summary_by_model()
        for model, stats in graph_summary.items():
            print(f"    Cost: ${stats['total_cost']:.6f} | "
                  f"Tokens: {stats['input_tokens']+stats['output_tokens']}")
    else:
        print(f"\n[3.5/5] Skipping graph extraction (no --extract-graph)")

    # 4. ChromaDB 인덱싱 (lean)
    if args.incremental:
        print(f"\n[4/5] Incremental upsert to ChromaDB (collection: {args.collection})")
        added, updated, skipped = upsert_chunks(chunks, collection_name=args.collection)
        print(f"  -> Added: {added}, Updated: {updated}, Skipped: {skipped}")
    else:
        print(f"\n[4/5] Indexing {len(chunks)} chunks into ChromaDB (collection: {args.collection})")
        collection = index_chunks(chunks, collection_name=args.collection)
        print(f"  -> Collection '{args.collection}' created with {collection.count()} documents")

    print("\nDone! Index is ready for search.")


if __name__ == "__main__":
    main()
