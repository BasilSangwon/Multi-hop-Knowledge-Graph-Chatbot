"""응답 캐싱 시스템.

동일한 질문에 대해 LLM 호출 없이 캐시된 응답을 반환합니다.
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Optional

from config.settings import DATA_DIR
from src.utils import save_json, load_json


@dataclass
class CachedResponse:
    """캐시된 응답 데이터."""
    answer: str
    sources: list[dict]
    model: str
    input_tokens: int
    output_tokens: int
    total_cost: float
    latency_ms: float
    cached_at: float  # timestamp
    hit_count: int = 0


class ResponseCache:
    """질문-응답 캐시.

    캐시 키: hash(query + model)
    저장 위치: data/cache/responses.json
    """

    def __init__(self, cache_dir: Optional[Path] = None, ttl_hours: int = 24):
        """캐시 초기화.

        Args:
            cache_dir: 캐시 저장 디렉토리
            ttl_hours: 캐시 유효 시간 (기본 24시간)
        """
        self.cache_dir = cache_dir or Path(DATA_DIR) / "cache"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_file = self.cache_dir / "responses.json"
        self.ttl_seconds = ttl_hours * 3600
        self._cache: dict[str, dict] = {}
        self._load()

    def _make_key(self, query: str, model: str) -> str:
        """캐시 키 생성."""
        content = f"{query.strip().lower()}|{model}"
        return hashlib.sha256(content.encode()).hexdigest()[:16]

    def _load(self) -> None:
        """파일에서 캐시 로드."""
        self._cache = load_json(self.cache_file, default={})

    def _save(self) -> None:
        """캐시를 파일에 저장."""
        save_json(self.cache_file, self._cache)

    def get(self, query: str, model: str) -> Optional[CachedResponse]:
        """캐시에서 응답 조회 (1차: 정확 매칭, 2차: 시맨틱 유사도).

        Returns:
            캐시된 응답 또는 None (미스 또는 만료)
        """
        # 1차: 정확 매칭
        key = self._make_key(query, model)
        if key in self._cache:
            entry = self._cache[key]
            if time.time() - entry.get("cached_at", 0) <= self.ttl_seconds:
                entry["hit_count"] = entry.get("hit_count", 0) + 1
                self._save()
                return CachedResponse(**entry)
            else:
                del self._cache[key]
                self._save()

        # 2차: 시맨틱 유사도 (Lazy 초기화)
        semantic_result = self._semantic_lookup(query, model)
        if semantic_result:
            return semantic_result

        return None

    def _semantic_lookup(self, query: str, model: str) -> Optional[CachedResponse]:
        """시맨틱 유사도 기반 캐시 조회 (코사인 > 0.92)."""
        if not self._cache:
            return None

        try:
            collection = self._get_semantic_collection()
            if collection.count() == 0:
                return None

            results = collection.query(
                query_texts=[query],
                n_results=1,
                where={"model": model},
            )

            if not results["distances"] or not results["distances"][0]:
                return None

            # hnsw:space=cosine → ChromaDB가 코사인 거리(1-similarity) 반환
            distance = results["distances"][0][0]
            similarity = 1 - distance

            if similarity >= 0.92:
                cache_key = results["ids"][0][0]
                if cache_key in self._cache:
                    entry = self._cache[cache_key]
                    if time.time() - entry.get("cached_at", 0) <= self.ttl_seconds:
                        entry["hit_count"] = entry.get("hit_count", 0) + 1
                        self._save()
                        print(f"[CACHE] Semantic HIT (similarity={similarity:.3f})")
                        return CachedResponse(**entry)
        except Exception as e:
            print(f"[CACHE] Semantic lookup failed: {e}")

        return None

    def _get_semantic_collection(self):
        """시맨틱 캐시용 ChromaDB 컬렉션 (Lazy 초기화)."""
        if not hasattr(self, "_semantic_collection") or self._semantic_collection is None:
            from src.ingestion.indexer import get_chroma_client, get_embedding_function
            client = get_chroma_client()
            ef = get_embedding_function()
            self._semantic_collection = client.get_or_create_collection(
                name="cache_queries",
                embedding_function=ef,
                metadata={"hnsw:space": "cosine"},
            )
        return self._semantic_collection

    def _get_old(self, query: str, model: str) -> Optional[CachedResponse]:
        """기존 정확 매칭 전용 조회 (내부용)."""
        key = self._make_key(query, model)
        if key not in self._cache:
            return None

        entry = self._cache[key]
        cached_at = entry.get("cached_at", 0)

        # TTL 체크
        if time.time() - cached_at > self.ttl_seconds:
            del self._cache[key]
            self._save()
            return None

        # hit_count 증가
        entry["hit_count"] = entry.get("hit_count", 0) + 1
        self._save()

        return CachedResponse(**entry)

    def set(
        self,
        query: str,
        model: str,
        answer: str,
        sources: list[dict],
        input_tokens: int,
        output_tokens: int,
        total_cost: float,
        latency_ms: float,
    ) -> None:
        """응답을 캐시에 저장 (정확 매칭 + 시맨틱 인덱스)."""
        key = self._make_key(query, model)
        entry = CachedResponse(
            answer=answer,
            sources=sources,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_cost=total_cost,
            latency_ms=latency_ms,
            cached_at=time.time(),
            hit_count=0,
        )
        self._cache[key] = asdict(entry)
        self._save()

        # 시맨틱 컬렉션에도 등록
        try:
            collection = self._get_semantic_collection()
            collection.upsert(
                ids=[key],
                documents=[query],
                metadatas=[{"model": model, "cached_at": time.time()}],
            )
        except Exception as e:
            print(f"[CACHE] Semantic index failed: {e}")

    def stats(self) -> dict:
        """캐시 통계 반환."""
        total_entries = len(self._cache)
        total_hits = sum(e.get("hit_count", 0) for e in self._cache.values())
        total_saved = sum(e.get("total_cost", 0) * e.get("hit_count", 0) for e in self._cache.values())

        return {
            "total_entries": total_entries,
            "total_hits": total_hits,
            "total_cost_saved": round(total_saved, 6),
        }

    def clear(self) -> int:
        """캐시 초기화. 삭제된 항목 수 반환."""
        count = len(self._cache)
        self._cache = {}
        self._save()
        return count

    def cleanup_expired(self) -> int:
        """만료된 항목 정리. 삭제된 항목 수 반환."""
        now = time.time()
        expired_keys = [
            k for k, v in self._cache.items()
            if now - v.get("cached_at", 0) > self.ttl_seconds
        ]
        for k in expired_keys:
            del self._cache[k]
        if expired_keys:
            self._save()
        return len(expired_keys)


# 싱글톤 인스턴스
_cache_instance: Optional[ResponseCache] = None


def get_cache() -> ResponseCache:
    """캐시 싱글톤 반환."""
    global _cache_instance
    if _cache_instance is None:
        _cache_instance = ResponseCache()
    return _cache_instance
