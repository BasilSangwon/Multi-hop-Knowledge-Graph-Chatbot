# Phase A: 문서 파싱

> 목표: PDF → Markdown → Chunk 파이프라인 구축
> 상태: ✅ 완료

---

## 개요

RFP PDF 문서를 Qwen3-VL로 Markdown으로 변환하고, 규칙 기반 메타데이터(.meta.json)를 추출하여 ChromaDB에 적재하는 파이프라인.

## 작업 목록

- [x] PDF → Markdown 변환 (Qwen3-VL)
- [x] 메타데이터 추출 (header_path, keywords, entities, intent)
- [x] 대규모 PDF 안정 처리 (1000p+)
- [x] 라이선스 정리 (AGPL 의존성 제거)

## 관련 파일

- `src/ingestion/markdown_parser.py` — meta.json 파싱
- `src/ingestion/indexer.py` — ChromaDB 적재
- `src/ingestion/mechanical_extractor.py` — 기계적 메타데이터 추출
