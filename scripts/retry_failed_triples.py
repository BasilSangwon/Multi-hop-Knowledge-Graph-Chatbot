"""실패한 청크의 트리플을 재추출하여 triples.json + Neo4j에 반영합니다.

Usage:
    python -m scripts.retry_failed_triples --graph-model qwen3-vl-32b-dgx
"""
import argparse
import sys
import os
import json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.ingestion.markdown_parser import load_all_meta_json, Chunk
from src.ingestion.relation_extractor import extract_triples
from src.ingestion.metadata_store import (
    load_mechanical_metadata, load_graph_triples, save_graph_triples,
)
from src.llm import get_provider
from src.llm.base import UsageTracker


def find_failed_chunks(chunks: list[Chunk], triples_data: dict, chunk_ids: list[str] | None = None) -> list[Chunk]:
    """에러로 실패한 청크만 찾습니다.

    chunk_ids가 지정되면 해당 ID만, 아니면 트리플 추출 시 에러가 발생했을
    가능성이 높은 청크(본문 있는데 트리플 0개)를 찾되 엄격하게 필터링.
    """
    if chunk_ids:
        # 명시적으로 지정된 chunk_id만
        id_set = set(chunk_ids)
        return [c for c in chunks if c.chunk_id in id_set]

    # 트리플이 있는 chunk_id 집합
    has_triples = set()
    for t in triples_data.get("triples", []):
        has_triples.add(t["chunk_id"])

    failed = []
    for chunk in chunks:
        if chunk.chunk_id not in has_triples:
            # 본문 300자 이상인데 트리플이 없으면 실패 가능성 높음
            if len(chunk.content.strip()) > 300:
                failed.append(chunk)

    return failed


def main():
    parser = argparse.ArgumentParser(description="실패한 트리플 재추출")
    parser.add_argument("--data-dir", default="data/markdown")
    parser.add_argument("--graph-model", default="qwen3-vl-32b-dgx")
    parser.add_argument("--max-retries", type=int, default=3)
    parser.add_argument("--chunk-ids", nargs="*", default=[], help="재시도할 chunk_id 목록 (미지정시 자동 감지)")
    args = parser.parse_args()

    # 1. 기존 데이터 로드
    print("[1/4] Loading existing data...")
    chunks = load_all_meta_json(args.data_dir)
    triples_data = load_graph_triples()
    mech_meta = load_mechanical_metadata() or {}

    if not triples_data:
        print("  No triples.json found. Run extract-graph first.")
        return

    print(f"  Chunks: {len(chunks)}, Existing triples: {len(triples_data.get('triples', []))}")

    # 2. 실패 청크 찾기
    chunk_ids = args.chunk_ids or []

    # chunk_ids 미지정 시 failed_chunks.json에서 자동 로드
    if not chunk_ids:
        failed_path = os.path.join("data", "metadata", "graph", "failed_chunks.json")
        if os.path.exists(failed_path):
            with open(failed_path, "r", encoding="utf-8") as f:
                chunk_ids = json.load(f)
            print(f"  Auto-loaded {len(chunk_ids)} failed chunk IDs from {failed_path}")

    failed = find_failed_chunks(chunks, triples_data, chunk_ids or None)
    print(f"\n[2/4] Failed chunks (no triples, content > 50 chars): {len(failed)}")

    if not failed:
        print("  No failed chunks to retry!")
        return

    for c in failed:
        print(f"  - {c.chunk_id} ({len(c.content)} chars)")

    # 3. 재추출
    print(f"\n[3/4] Retrying with {args.graph_model} (max_retries={args.max_retries})...")
    provider = get_provider(args.graph_model)
    tracker = UsageTracker()
    new_triples = []

    for i, chunk in enumerate(failed, 1):
        chunk_meta = mech_meta.get(chunk.chunk_id)
        triples, _, _ = extract_triples(chunk, provider, tracker, chunk_meta)

        for t in triples:
            new_triples.append({
                "subject": t["s"],
                "predicate": t["p"],
                "object": t["o"],
                "chunk_id": chunk.chunk_id,
                "source_file": chunk.source_file,
            })

        print(f"  [{i}/{len(failed)}] {chunk.chunk_id}: {len(triples)} triples")

    print(f"\n  New triples extracted: {len(new_triples)}")

    if not new_triples:
        print("  No new triples. Done.")
        return

    # 4. triples.json 업데이트 + Neo4j 적재
    print(f"\n[4/4] Updating triples.json and Neo4j...")

    # triples.json에 추가
    triples_data["triples"].extend(new_triples)
    # failed_chunk_ids 키 제거 (JSON 직렬화 불가 방지)
    triples_data.pop("failed_chunk_ids", None)

    # entities 업데이트
    for t in new_triples:
        for ent in [t["subject"], t["object"]]:
            if ent not in triples_data["entities"]:
                triples_data["entities"][ent] = {
                    "type": "unknown",
                    "aliases": [],
                    "chunk_ids": [],
                }
            cids = triples_data["entities"][ent].get("chunk_ids", [])
            # set → list 변환
            if isinstance(cids, set):
                cids = sorted(cids)
                triples_data["entities"][ent]["chunk_ids"] = cids
            if t["chunk_id"] not in cids:
                cids.append(t["chunk_id"])

    # 모든 entities의 chunk_ids가 list인지 확인
    for ent_data in triples_data["entities"].values():
        if isinstance(ent_data.get("chunk_ids"), set):
            ent_data["chunk_ids"] = sorted(ent_data["chunk_ids"])

    path = save_graph_triples(triples_data)
    print(f"  Saved: {path} ({len(triples_data['triples'])} total triples)")

    # Neo4j 적재
    try:
        from src.search.graph_search import GraphSearchEngine
        engine = GraphSearchEngine()
        if engine.available:
            engine.load_triples(triples_data)
            h = engine.health_check()
            print(f"  Neo4j: Entities={h.get('entities',0)}, Relations={h.get('relations',0)}, Chunks={h.get('chunks',0)}")
            engine.close()
        else:
            print("  Neo4j not available. Triples saved to JSON only.")
    except Exception as e:
        print(f"  Neo4j load error: {e}")

    print("\nDone!")


if __name__ == "__main__":
    main()
