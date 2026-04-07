"""ChromaDB 인덱싱 모듈 (Lean).

ChromaDB에는 벡터 + 최소 메타데이터만 저장합니다.
리치 메타데이터는 JSON 사이드카에 별도 저장 (metadata_store.py).
"""
from __future__ import annotations

import chromadb
from chromadb.utils import embedding_functions
from config.settings import (
    CHROMA_PERSIST_DIR,
    EMBEDDING_MODEL,
    EMBEDDING_PROVIDER,
    EMBEDDING_API_BASE,
    OPENROUTER_API_KEY,
)
from src.ingestion.markdown_parser import Chunk
from src.ingestion.metadata_store import content_hash


def get_chroma_client() -> chromadb.PersistentClient:
    """ChromaDB 클라이언트를 반환합니다."""
    return chromadb.PersistentClient(path=CHROMA_PERSIST_DIR)


def get_embedding_function():
    """임베딩 함수를 반환합니다.

    EMBEDDING_PROVIDER 설정에 따라:
    - "huggingface": 로컬 SentenceTransformer (한국어 최적화)
    - "openrouter": OpenRouter API (OpenAI 호환)
    """
    if EMBEDDING_PROVIDER == "huggingface":
        return embedding_functions.SentenceTransformerEmbeddingFunction(
            model_name=EMBEDDING_MODEL,
        )
    else:
        # Legacy: OpenRouter
        return embedding_functions.OpenAIEmbeddingFunction(
            api_key=OPENROUTER_API_KEY,
            api_base=EMBEDDING_API_BASE,
            model_name=EMBEDDING_MODEL,
        )


def _lean_metadata(chunk: Chunk) -> dict:
    """ChromaDB에 저장할 최소 메타데이터를 반환합니다.

    ChromaDB는 str/int/float/bool만 지원하므로 간단한 필드만 저장.
    """
    return {
        "header_path": chunk.metadata.get("header_path", ""),
        "source_file": chunk.source_file,
        "content_hash": content_hash(chunk.content),
        "page_range": chunk.metadata.get("page_range", ""),
        "intent": chunk.metadata.get("intent", ""),
    }


def index_chunks(
    chunks: list[Chunk],
    collection_name: str = "documents",
    overwrite: bool = True,
) -> chromadb.Collection:
    """청크를 ChromaDB에 인덱싱합니다 (lean 메타데이터).

    Args:
        chunks: 인덱싱할 청크 리스트
        collection_name: ChromaDB 컬렉션 이름
        overwrite: True면 기존 컬렉션을 삭제 후 재생성
    """
    client = get_chroma_client()
    ef = get_embedding_function()

    if overwrite:
        try:
            client.delete_collection(name=collection_name)
        except (ValueError, chromadb.errors.NotFoundError):
            pass

    collection = client.get_or_create_collection(
        name=collection_name,
        embedding_function=ef,
        metadata={"hnsw:space": "cosine"},
    )

    MAX_CHARS = 8000
    batch_size = 500
    for i in range(0, len(chunks), batch_size):
        batch = chunks[i:i + batch_size]

        ids = [chunk.chunk_id for chunk in batch]
        documents = []
        truncated_count = 0
        for chunk in batch:
            content = chunk.content
            if len(content) > MAX_CHARS:
                content = content[:MAX_CHARS]
                truncated_count += 1
            documents.append(content)

        metadatas = [_lean_metadata(chunk) for chunk in batch]

        valid_indices = [
            j for j, doc in enumerate(documents)
            if doc and doc.strip()
        ]

        if len(valid_indices) < len(batch):
            skipped = len(batch) - len(valid_indices)
            print(f"    Batch {i//batch_size}: Skipped {skipped} empty, Truncated {truncated_count} large")
        elif truncated_count > 0:
            print(f"    Batch {i//batch_size}: Truncated {truncated_count} large")

        if not valid_indices:
            continue

        collection.add(
            ids=[ids[j] for j in valid_indices],
            documents=[documents[j] for j in valid_indices],
            metadatas=[metadatas[j] for j in valid_indices],
        )

    return collection


def upsert_chunks(
    chunks: list[Chunk],
    collection_name: str = "documents",
) -> tuple[int, int, int]:
    """증분 업데이트: content_hash가 변경된 청크만 추가/업데이트합니다.

    Returns:
        (added, updated, skipped) 카운트
    """
    collection = get_collection(collection_name)
    existing = collection.get(include=["metadatas"])
    existing_hashes = {
        id_: meta.get("content_hash", "")
        for id_, meta in zip(existing["ids"], existing["metadatas"])
    }

    MAX_CHARS = 8000
    added, updated, skipped = 0, 0, 0
    to_upsert_ids, to_upsert_docs, to_upsert_metas = [], [], []

    for chunk in chunks:
        new_hash = content_hash(chunk.content)
        old_hash = existing_hashes.get(chunk.chunk_id)

        if old_hash == new_hash:
            skipped += 1
            continue

        if old_hash is None:
            added += 1
        else:
            updated += 1

        content = chunk.content[:MAX_CHARS] if len(chunk.content) > MAX_CHARS else chunk.content
        if not content.strip():
            skipped += 1
            continue

        to_upsert_ids.append(chunk.chunk_id)
        to_upsert_docs.append(content)
        to_upsert_metas.append(_lean_metadata(chunk))

    # 배치 upsert
    batch_size = 500
    for i in range(0, len(to_upsert_ids), batch_size):
        collection.upsert(
            ids=to_upsert_ids[i:i + batch_size],
            documents=to_upsert_docs[i:i + batch_size],
            metadatas=to_upsert_metas[i:i + batch_size],
        )

    return added, updated, skipped


def get_collection(collection_name: str = "documents") -> chromadb.Collection:
    """ChromaDB 컬렉션을 가져오거나 없으면 생성합니다."""
    client = get_chroma_client()
    ef = get_embedding_function()
    return client.get_or_create_collection(name=collection_name, embedding_function=ef)
