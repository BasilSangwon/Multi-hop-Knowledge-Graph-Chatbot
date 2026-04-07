"""룰 기반 메타데이터 추출 (LLM 비용 0).

4가지 카테고리의 기계적 메타데이터를 추출합니다:
1. 문서 구조 기반 (Document Structure)
2. 패턴 매칭 기반 (Pattern Matching / Regex)
3. 파일 속성 기반 (File Attributes)
4. 통계 기반 (Statistics)
"""
from __future__ import annotations

import os
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

from kiwipiepy import Kiwi

from src.ingestion.markdown_parser import Chunk

# 형태소 분석기 (싱글턴)
_kiwi: Kiwi | None = None


def _get_kiwi() -> Kiwi:
    global _kiwi
    if _kiwi is None:
        _kiwi = Kiwi()
    return _kiwi


# ═══════════════════════════════════════════════════
# 1. 문서 구조 기반 (Document Structure)
# ═══════════════════════════════════════════════════

def _extract_document_structure(chunk: Chunk, content: str) -> dict:
    """문서 구조 기반 메타데이터를 추출합니다."""
    meta: dict = {}

    # meta.json에서 이미 제공된 경우 덮어쓰지 않음
    existing = chunk.metadata

    # Header Hierarchy (h1 > h2 > h3 경로)
    def _truncate_header(h: str, max_len: int = 50) -> str:
        text = h.lstrip("#").strip()
        return text[:max_len] + "..." if len(text) > max_len else text

    if existing.get("header_path"):
        meta["header_path"] = existing["header_path"]
    else:
        meta["header_path"] = " > ".join(
            _truncate_header(h) for h in chunk.headers
        ) if chunk.headers else ""

    # 최하위 헤더 (제목)
    if existing.get("title"):
        meta["title"] = existing["title"]
    else:
        meta["title"] = _truncate_header(chunk.headers[-1]) if chunk.headers else ""

    # 헤더 레벨
    if chunk.headers:
        last_header = chunk.headers[-1]
        match = re.match(r"^(#+)", last_header)
        meta["header_level"] = len(match.group(1)) if match else 0
    else:
        meta["header_level"] = 0

    # meta.json 전용 필드 보존
    for key in ("page_range", "intent", "meta_keywords", "meta_entities"):
        if key in existing:
            meta[key] = existing[key]

    # Table/Figure Caption
    table_captions = re.findall(
        r"(?:^|\n)\s*(?:\*\*|__)?(?:\[?(?:표|Table|table|그림|Figure|figure|Fig\.)\s*[\d\-\.]+\]?\s*[:\.]?\s*.+?)(?:\*\*|__)?\s*(?:\n|$)",
        content,
    )
    meta["table_figure_captions"] = [c.strip() for c in table_captions]
    meta["has_table"] = bool(re.search(r"\|.+\|.+\|", content))

    # Font Style: 굵은 글씨 (**text** 또는 __text__)
    bold_keywords = re.findall(r"\*\*([^*]+)\*\*|__([^_]+)__", content)
    meta["bold_keywords"] = list(set(
        kw.strip() for pair in bold_keywords for kw in pair if kw.strip()
    ))[:20]

    # Font Style: 기울임 (*text* 또는 _text_) — **bold**와 구분
    italic_keywords = re.findall(
        r"(?<!\*)\*(?!\*)([^*]+)(?<!\*)\*(?!\*)|(?<!_)_(?!_)([^_]+)(?<!_)_(?!_)",
        content,
    )
    meta["italic_keywords"] = list(set(
        kw.strip() for pair in italic_keywords for kw in pair if kw.strip()
    ))[:20]

    # 코드 블록 존재 여부 및 언어
    code_blocks = re.findall(r"```(\w*)", content)
    meta["has_code"] = len(code_blocks) > 0
    meta["code_languages"] = list(set(lang for lang in code_blocks if lang))

    # 인라인 코드 (`text`)
    inline_codes = re.findall(r"`([^`]+)`", content)
    meta["inline_code_terms"] = list(set(inline_codes))[:15]

    # 리스트 항목 수
    list_items = re.findall(r"^\s*[-*+]\s+", content, re.MULTILINE)
    numbered_items = re.findall(r"^\s*\d+\.\s+", content, re.MULTILINE)
    meta["list_item_count"] = len(list_items) + len(numbered_items)

    return meta


# ═══════════════════════════════════════════════════
# 2. 패턴 매칭 기반 (Pattern Matching / Regex)
# ═══════════════════════════════════════════════════

def _extract_patterns(content: str) -> dict:
    """정규식 기반 패턴 매칭 메타데이터를 추출합니다."""
    meta: dict = {}

    # 모델명 / 제품코드
    product_codes = re.findall(
        r"\b(?:SM|GT|SCH|SHV|EK|NX)-[A-Z0-9]{3,10}\b",
        content,
    )
    model_names = re.findall(
        r"\b(?:Galaxy|갤럭시|iPhone|아이폰|iPad|Pixel)\s*[A-Za-z0-9]+(?:\s*[A-Za-z0-9]+)?\b",
        content,
    )
    generic_codes = re.findall(
        r"\b[A-Z]{2,4}-\d{3,6}\b",
        content,
    )
    meta["product_codes"] = list(set(product_codes + generic_codes))[:15]
    meta["model_names"] = list(set(model_names))[:10]

    # 에러 코드
    error_codes = re.findall(
        r"\b(?:E|ERR|ERROR|에러|오류)[-\s]?\d{2,6}\b",
        content, re.IGNORECASE,
    )
    hex_codes = re.findall(r"\b0x[0-9A-Fa-f]{3,8}\b", content)
    meta["error_codes"] = list(set(error_codes + hex_codes))[:10]

    # 날짜 / 시간
    dates_kr = re.findall(r"\d{4}년\s*\d{1,2}월(?:\s*\d{1,2}일)?", content)
    dates_iso = re.findall(r"\b\d{4}[-/.]\d{1,2}[-/.]\d{1,2}\b", content)
    dates_other = re.findall(r"\b\d{1,2}[-/.]\d{1,2}[-/.]\d{4}\b", content)
    meta["dates"] = list(set(dates_kr + dates_iso + dates_other))[:10]

    # 이메일
    emails = re.findall(
        r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b",
        content,
    )
    meta["emails"] = list(set(emails))[:5]

    # 전화번호 (한국 형식)
    phones = re.findall(
        r"\b(?:02|0\d{1,2})[-.\s]?\d{3,4}[-.\s]?\d{4}\b"
        r"|\b1(?:544|588|566|577|600|644|688|800|899)\s*[-.]?\s*\d{4}\b"
        r"|\b\d{3}[-.\s]\d{3,4}[-.\s]\d{4}\b",
        content,
    )
    meta["phone_numbers"] = list(set(phones))[:5]

    # URL (마크다운 링크 + raw URL)
    urls_md = re.findall(r"\[([^\]]*)\]\(([^)]+)\)", content)
    urls_raw = re.findall(r"(?<!\()\bhttps?://[^\s)\]]+", content)
    meta["links"] = [{"text": text, "url": url} for text, url in urls_md[:10]]
    meta["raw_urls"] = list(set(urls_raw))[:10]
    meta["has_links"] = len(urls_md) > 0 or len(urls_raw) > 0

    # 화폐
    currencies = re.findall(
        r"[\d,]+(?:\.\d+)?\s*(?:원|달러|USD|\$|€|₩|엔|위안)",
        content,
    )
    currency_symbol = re.findall(
        r"(?:\$|₩|€|¥)\s*[\d,]+(?:\.\d+)?",
        content,
    )
    meta["currencies"] = list(set(currencies + currency_symbol))[:10]

    # 단위
    units = re.findall(
        r"[\d,]+(?:\.\d+)?\s*(?:kg|g|mg|km|m|cm|mm|GB|MB|TB|KB|Hz|MHz|GHz|mAh|W|kW|V|A|°C|°F|%|초|분|시간|일|개|건|명|회|px|dpi|fps|bps|Mbps|Gbps)",
        content,
    )
    meta["units"] = list(set(units))[:15]

    return meta


# ═══════════════════════════════════════════════════
# 3. 파일 속성 기반 (File Attributes)
# ═══════════════════════════════════════════════════

def _extract_file_attributes(chunk: Chunk) -> dict:
    """파일 속성 메타데이터를 추출합니다."""
    meta: dict = {}

    meta["source_file"] = chunk.source_file
    meta["start_line"] = chunk.start_line
    meta["end_line"] = chunk.end_line

    if chunk.source_path and os.path.exists(chunk.source_path):
        path = Path(chunk.source_path)
        stat = path.stat()

        meta["file_extension"] = path.suffix
        meta["file_size_bytes"] = stat.st_size
        meta["file_modified_at"] = datetime.fromtimestamp(stat.st_mtime).isoformat()
        meta["file_created_at"] = datetime.fromtimestamp(stat.st_ctime).isoformat()
    else:
        meta["file_extension"] = Path(chunk.source_file).suffix if chunk.source_file else ""
        meta["file_size_bytes"] = 0
        meta["file_modified_at"] = ""
        meta["file_created_at"] = ""

    return meta


# ═══════════════════════════════════════════════════
# 4. 통계 기반 (Statistics)
# ═══════════════════════════════════════════════════

def _extract_statistics(content: str, top_n: int = 10) -> dict:
    """통계 기반 메타데이터를 추출합니다."""
    meta: dict = {}

    # 텍스트 길이
    meta["char_count"] = len(content)
    meta["word_count"] = len(content.split())

    # 문장 수
    sentences = re.split(r"[.!?。]\s+|[.!?。]$", content)
    meta["sentence_count"] = len([s for s in sentences if s.strip()])

    # 형태소 분석 기반 빈출 명사 Top N (kiwipiepy)
    kiwi = _get_kiwi()
    tokens = kiwi.tokenize(content)

    # NNG: 일반명사, NNP: 고유명사 (2글자 이상)
    nouns = [
        token.form for token in tokens
        if token.tag in ("NNG", "NNP") and len(token.form) >= 2
    ]
    noun_counts = Counter(nouns)
    meta["top_nouns"] = [
        {"word": word, "count": count}
        for word, count in noun_counts.most_common(top_n)
    ]
    meta["top_noun_keywords"] = [item["word"] for item in meta["top_nouns"]]

    # 영문 약어 빈도
    abbrs = re.findall(r"\b[A-Z]{2,}\b", content)
    abbr_counts = Counter(abbrs)
    meta["top_abbreviations"] = [
        {"word": word, "count": count}
        for word, count in abbr_counts.most_common(top_n)
    ]

    return meta


# ═══════════════════════════════════════════════════
# 통합 추출 함수
# ═══════════════════════════════════════════════════

def extract_mechanical_metadata(chunk: Chunk) -> dict:
    """청크에서 4가지 카테고리의 룰 기반 메타데이터를 추출합니다.

    1. 문서 구조 기반 (Document Structure)
    2. 패턴 매칭 기반 (Pattern Matching)
    3. 파일 속성 기반 (File Attributes)
    4. 통계 기반 (Statistics)
    """
    content = chunk.content
    metadata: dict = {}

    metadata.update(_extract_document_structure(chunk, content))
    metadata.update(_extract_patterns(content))
    metadata.update(_extract_file_attributes(chunk))
    metadata.update(_extract_statistics(content))

    return metadata


def extract_all_mechanical(chunks: list[Chunk]) -> list[Chunk]:
    """모든 청크에 기계적 메타데이터를 추가합니다."""
    for chunk in chunks:
        chunk.metadata.update(extract_mechanical_metadata(chunk))
    return chunks
