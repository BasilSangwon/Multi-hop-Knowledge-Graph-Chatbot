"""공통 유틸리티 함수 — JSON 파싱·파일 I/O 중복 제거용.

여러 모듈에서 반복되던 LLM 응답 JSON 파싱, JSON 파일 읽기/쓰기 패턴을
하나로 통합합니다.
"""
from __future__ import annotations

import json
import re
from pathlib import Path


def parse_llm_json(
    text: str,
    *,
    strip_thinking: bool = False,
    extract_array: bool = False,
    default=None,
):
    """LLM 응답 텍스트에서 JSON을 안전하게 추출합니다.

    Args:
        text: LLM 원본 응답 텍스트
        strip_thinking: ``<think>...</think>`` 태그 제거 여부 (Qwen 등)
        extract_array: ``[...]`` 배열만 추출할지 여부
        default: 파싱 실패 시 반환할 기본값 (None 이면 None)

    Returns:
        파싱된 Python 객체, 또는 *default*
    """
    if not text:
        return default

    text = text.strip()

    # 1) <think>...</think> 제거
    if strip_thinking:
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()

    # 2) 마크다운 코드블록 제거 (```json ... ``` 또는 ``` ... ```)
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if fence_match:
        text = fence_match.group(1).strip()

    # 3) 배열 추출 모드
    if extract_array:
        arr_match = re.search(r"\[.*\]", text, flags=re.DOTALL)
        if not arr_match:
            return default
        text = arr_match.group(0)

    # 4) json.loads 시도
    try:
        return json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return default


def save_json(path: str | Path, data, *, ensure_dir: bool = False) -> None:
    """Python 객체를 JSON 파일로 저장합니다.

    Args:
        path: 저장 경로 (str 또는 Path)
        data: JSON 직렬화 가능한 객체
        ensure_dir: True 이면 부모 디렉토리를 자동 생성
    """
    path = Path(path)
    if ensure_dir:
        path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def load_json(path: str | Path, default=None):
    """JSON 파일을 읽어 Python 객체로 반환합니다.

    Args:
        path: 읽을 파일 경로 (str 또는 Path)
        default: 파일이 없거나 파싱 실패 시 반환할 값 (None 이면 {})

    Returns:
        파싱된 Python 객체, 또는 *default* (혹은 {})
    """
    if default is None:
        default = {}
    path = Path(path)
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, ValueError, IOError):
        return default
