"""JSON 사이드카 메타데이터 저장소.

ChromaDB와 분리된 리치 메타데이터 관리:
- data/metadata/mechanical.json: 기계적 추출 메타데이터
- data/metadata/llm/{model}.json: LLM 추출 메타데이터 (모델별)
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from src.utils import save_json, load_json

METADATA_DIR = Path(__file__).parent.parent.parent / "data" / "metadata"


def _ensure_dirs():
    """메타데이터 디렉토리 구조를 생성합니다."""
    METADATA_DIR.mkdir(parents=True, exist_ok=True)
    (METADATA_DIR / "llm").mkdir(exist_ok=True)
    (METADATA_DIR / "graph").mkdir(exist_ok=True)


def content_hash(content: str) -> str:
    """청크 콘텐츠의 SHA-256 해시 (증분 업데이트 변경 감지용)."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]


# ──────────────────────────────────────────
# Mechanical Metadata
# ──────────────────────────────────────────

def save_mechanical_metadata(data: dict[str, dict]) -> Path:
    """기계적 메타데이터를 저장합니다.

    Args:
        data: {chunk_id: {metadata dict}, ...}
    """
    _ensure_dirs()
    path = METADATA_DIR / "mechanical.json"
    save_json(path, data)
    return path


def load_mechanical_metadata() -> dict[str, dict]:
    """기계적 메타데이터를 로드합니다."""
    path = METADATA_DIR / "mechanical.json"
    return load_json(path)


# ──────────────────────────────────────────
# LLM Metadata
# ──────────────────────────────────────────

def save_llm_metadata(data: dict[str, dict], model_name: str) -> Path:
    """LLM 메타데이터를 모델별로 저장합니다.

    Args:
        data: {chunk_id: {summary, entities, category, ...}, ...}
        model_name: 모델 이름 (예: "gpt-4o-mini")
    """
    _ensure_dirs()
    safe_name = model_name.replace("-", "_")
    path = METADATA_DIR / "llm" / f"{safe_name}.json"
    save_json(path, data)
    return path


def load_llm_metadata(model_name: str) -> dict[str, dict]:
    """특정 모델의 LLM 메타데이터를 로드합니다."""
    safe_name = model_name.replace("-", "_")
    path = METADATA_DIR / "llm" / f"{safe_name}.json"
    return load_json(path)


def list_available_llm_models() -> list[str]:
    """저장된 LLM 메타데이터 모델 목록을 반환합니다."""
    llm_dir = METADATA_DIR / "llm"
    if not llm_dir.exists():
        return []
    return [p.stem for p in llm_dir.glob("*.json")]


# ──────────────────────────────────────────
# Graph Triples
# ──────────────────────────────────────────

def save_graph_triples(data: dict) -> Path:
    """그래프 트리플 데이터를 저장합니다.

    Args:
        data: {"version", "model", "triples": [...], "entities": {...}}
    """
    _ensure_dirs()
    path = METADATA_DIR / "graph" / "triples.json"
    save_json(path, data)
    return path


def load_graph_triples() -> dict:
    """그래프 트리플 데이터를 로드합니다.

    Returns:
        {"version", "model", "triples": [...], "entities": {...}} 또는 빈 dict
    """
    path = METADATA_DIR / "graph" / "triples.json"
    return load_json(path)


def get_chunk_metadata(chunk_id: str, model_name: str | None = None) -> dict:
    """단일 청크의 기계적 + LLM 메타데이터를 병합하여 반환합니다."""
    mech = load_mechanical_metadata()
    result = dict(mech.get(chunk_id, {}))
    if model_name:
        llm = load_llm_metadata(model_name)
        llm_meta = llm.get(chunk_id, {})
        prefix = model_name.replace("-", "_")
        for key, value in llm_meta.items():
            result[f"{prefix}_{key}"] = value
    return result
