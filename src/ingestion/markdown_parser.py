"""마크다운 파일을 파싱하고 헤더 기반으로 청킹합니다."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Chunk:
    """파싱된 문서 청크."""
    chunk_id: str
    content: str
    headers: list[str]          # 계층적 헤더 경로 (예: ["# 소개", "## 기능"])
    source_file: str
    source_path: str = ""       # 파일 절대 경로 (파일 속성 추출용)
    start_line: int = 0
    end_line: int = 0
    prev_id: str | None = None  # 이전 청크 ID (Sliding Window용)
    next_id: str | None = None  # 다음 청크 ID (Sliding Window용)
    metadata: dict = field(default_factory=dict)


def parse_markdown_file(file_path: str | Path) -> list[Chunk]:
    """마크다운 파일을 헤더 기반으로 청킹합니다."""
    file_path = Path(file_path)
    text = file_path.read_text(encoding="utf-8")
    return parse_markdown_text(text, source_file=file_path.name, source_path=str(file_path.resolve()))


def _preprocess_table_cells(text: str) -> str:
    """테이블 셀 내 <br> 태그를 개행으로 변환합니다.

    RFP 문서의 마크다운 테이블에서 <br> 태그로 압축된 내용을
    개행으로 분리하여 검색 품질을 개선합니다.
    """
    # <br> 또는 <br/> 태그를 개행으로 변환
    text = re.sub(r'<br\s*/?>', '\n', text, flags=re.IGNORECASE)
    # &nbsp; 를 공백으로 변환
    text = re.sub(r'&nbsp;', ' ', text, flags=re.IGNORECASE)
    return text


def parse_markdown_text(text: str, source_file: str = "unknown", source_path: str = "") -> list[Chunk]:
    """마크다운 텍스트를 헤더 기반으로 청킹합니다."""
    # 전처리: 테이블 셀 내 <br> 태그를 개행으로 변환
    text = _preprocess_table_cells(text)
    lines = text.split("\n")
    chunks: list[Chunk] = []

    # 현재 헤더 스택 (레벨별)
    header_stack: dict[int, str] = {}
    current_lines: list[str] = []
    current_start = 0
    chunk_counter = 0

    for i, line in enumerate(lines):
        header_match = re.match(r"^(#{1,6})\s+(.+)$", line)

        if header_match:
            # 이전 청크 저장
            if current_lines:
                content = "\n".join(current_lines).strip()
                if content:
                    chunk_counter += 1
                    headers = [header_stack[k] for k in sorted(header_stack.keys())]
                    chunks.append(Chunk(
                        chunk_id=f"{source_file}_{chunk_counter}",
                        content=content,
                        headers=list(headers),
                        source_file=source_file,
                        source_path=source_path,
                        start_line=current_start,
                        end_line=i - 1,
                    ))

            # 헤더 스택 업데이트
            level = len(header_match.group(1))
            header_text = header_match.group(2).strip()
            header_stack[level] = f"{'#' * level} {header_text}"

            # 현재 레벨보다 하위 헤더 제거
            for k in list(header_stack.keys()):
                if k > level:
                    del header_stack[k]

            current_lines = [line]
            current_start = i
        else:
            current_lines.append(line)

    # 마지막 청크 저장
    if current_lines:
        content = "\n".join(current_lines).strip()
        if content:
            chunk_counter += 1
            headers = [header_stack[k] for k in sorted(header_stack.keys())]
            chunks.append(Chunk(
                chunk_id=f"{source_file}_{chunk_counter}",
                content=content,
                headers=list(headers),
                source_file=source_file,
                source_path=source_path,
                start_line=current_start,
                end_line=len(lines) - 1,
            ))

    return chunks


def _split_large_chunk(chunk: Chunk, max_chars: int = 6000) -> list[Chunk]:
    """대형 청크를 요구사항 테이블 경계 또는 일정 크기로 분할합니다.

    Args:
        chunk: 분할할 청크
        max_chars: 최대 청크 크기

    Returns:
        분할된 청크 리스트 (1개 이상)
    """
    if len(chunk.content) <= max_chars:
        return [chunk]

    content = chunk.content
    parts: list[str] = []

    # 분할 우선순위: 요구사항 테이블 → 한국어 번호 패턴 → 줄바꿈
    split_patterns = [
        # 1순위: 요구사항 테이블 경계
        re.compile(r'\n(?=\|\s*요구사항번호)', re.MULTILINE),
        # 2순위: 한국어 문서 번호 패턴 (줄 시작)
        re.compile(
            r'\n(?='
            r'[가나다라마바사아자차카타파하]\)\s'  # 가), 나), ...
            r'|\(\d+\)\s'                          # (1), (2), ...
            r'|\d+\)\s'                            # 1), 2), ...
            r'|[①②③④⑤⑥⑦⑧⑨⑩]\s'               # ①, ②, ...
            r')',
            re.MULTILINE,
        ),
    ]

    for pattern in split_patterns:
        potential_parts = pattern.split(content)
        if len(potential_parts) > 1:
            current_part = ""
            for part in potential_parts:
                if len(current_part) + len(part) > max_chars and current_part:
                    parts.append(current_part.strip())
                    current_part = part
                else:
                    current_part += ("\n" if current_part else "") + part
            if current_part.strip():
                parts.append(current_part.strip())
            break
    else:
        # 모든 패턴 매칭 실패 → 크기 기반 분할 (줄바꿈 경계에서)
        start = 0
        while start < len(content):
            end = min(start + max_chars, len(content))
            if end < len(content):
                newline_pos = content.rfind('\n', start, end)
                if newline_pos > start:
                    end = newline_pos + 1
            parts.append(content[start:end].strip())
            start = end

    # 분할된 청크 생성
    result_chunks = []
    for idx, part in enumerate(parts):
        if not part:
            continue
        new_chunk = Chunk(
            chunk_id=f"{chunk.chunk_id}_p{idx+1}" if len(parts) > 1 else chunk.chunk_id,
            content=part,
            headers=chunk.headers.copy(),
            source_file=chunk.source_file,
            source_path=chunk.source_path,
            start_line=chunk.start_line,
            end_line=chunk.end_line,
            metadata=chunk.metadata.copy(),
        )
        result_chunks.append(new_chunk)

    return result_chunks if result_chunks else [chunk]


def split_large_chunks(chunks: list[Chunk], max_chars: int = 6000) -> list[Chunk]:
    """모든 대형 청크를 분할합니다."""
    result = []
    for chunk in chunks:
        result.extend(_split_large_chunk(chunk, max_chars))
    return result


def link_adjacent_chunks(chunks: list[Chunk]) -> list[Chunk]:
    """청크 간 인접 관계를 설정합니다 (prev_id, next_id).

    같은 source_file 내에서만 연결합니다.
    """
    if not chunks:
        return chunks

    # source_file별로 그룹화
    by_file: dict[str, list[Chunk]] = {}
    for chunk in chunks:
        by_file.setdefault(chunk.source_file, []).append(chunk)

    # 각 파일 내에서 순서대로 연결
    for file_chunks in by_file.values():
        for i, chunk in enumerate(file_chunks):
            if i > 0:
                chunk.prev_id = file_chunks[i - 1].chunk_id
            if i < len(file_chunks) - 1:
                chunk.next_id = file_chunks[i + 1].chunk_id

    return chunks


def load_all_markdown(directory: str | Path, max_chunk_chars: int | None = None) -> list[Chunk]:
    """디렉토리 내 모든 마크다운 파일을 파싱합니다.

    Args:
        directory: 마크다운 파일 디렉토리
        max_chunk_chars: 청크 최대 크기 (초과 시 분할). None이면 settings.CHUNK_MAX_CHARS 사용.
    """
    if max_chunk_chars is None:
        from config.settings import CHUNK_MAX_CHARS
        max_chunk_chars = CHUNK_MAX_CHARS
    directory = Path(directory)
    all_chunks: list[Chunk] = []

    for md_file in sorted(directory.glob("**/*.md")):
        chunks = parse_markdown_file(md_file)
        all_chunks.extend(chunks)

    # 대형 청크 분할
    all_chunks = split_large_chunks(all_chunks, max_chars=max_chunk_chars)

    # 인접 관계 설정
    link_adjacent_chunks(all_chunks)

    return all_chunks


# ═══════════════════════════════════════════════════
# meta.json 기반 로드
# ═══════════════════════════════════════════════════

def load_from_meta_json(file_path: str | Path, max_chunk_chars: int | None = None) -> list[Chunk]:
    """meta.json 파일에서 청크를 로드합니다.

    PDF→MD 변환 시 생성된 meta.json의 chunks를 Chunk 객체로 변환합니다.
    header_path, keywords, entities, intent, page_range를 metadata에 사전 저장합니다.
    """
    file_path = Path(file_path)
    data = json.loads(file_path.read_text(encoding="utf-8"))

    doc_meta = data.get("doc_meta", {})
    raw_chunks = data.get("chunks", [])
    source_file = file_path.stem  # meta.json 파일명 (확장자 제외)

    # 대응하는 .md 파일 경로 (파일 속성 추출용)
    md_path = file_path.with_suffix(".md")
    source_path = str(md_path.resolve()) if md_path.exists() else ""

    chunks: list[Chunk] = []
    for raw in raw_chunks:
        content = raw.get("content", "").strip()
        if not content:
            continue

        chunk_id = f"{source_file}_{raw['chunk_id']}"
        chunk = Chunk(
            chunk_id=chunk_id,
            content=content,
            headers=[],  # meta.json 사용 시 headers 불필요 (header_path 직접 제공)
            source_file=source_file,
            source_path=source_path,
            metadata={
                # meta.json 제공 필드 (mechanical_extractor가 덮어쓰지 않음)
                "header_path": raw.get("header_path", ""),
                "title": raw.get("section_title", ""),
                "page_range": raw.get("page_range", ""),
                "intent": raw.get("intent", ""),
                "meta_keywords": raw.get("keywords", []),
                "meta_entities": raw.get("entities", {}),
            },
        )
        chunks.append(chunk)

    # 대형 청크 분할
    if max_chunk_chars is None:
        from config.settings import CHUNK_MAX_CHARS
        max_chunk_chars = CHUNK_MAX_CHARS
    chunks = split_large_chunks(chunks, max_chars=max_chunk_chars)

    # 인접 관계 설정
    link_adjacent_chunks(chunks)

    return chunks


def load_all_meta_json(directory: str | Path, max_chunk_chars: int | None = None) -> list[Chunk]:
    """디렉토리 내 모든 meta.json 파일에서 청크를 로드합니다."""
    directory = Path(directory)
    all_chunks: list[Chunk] = []

    for meta_file in sorted(directory.glob("**/*.meta.json")):
        chunks = load_from_meta_json(meta_file, max_chunk_chars=max_chunk_chars)
        all_chunks.extend(chunks)
        print(f"  {meta_file.name}: {len(chunks)} chunks")

    return all_chunks
