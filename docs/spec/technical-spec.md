# MKG Chatbot - 기능 상세 기술서

## 1. 시스템 아키텍처 개요

### 1.1 전체 구조

```
[Build-Time]                              [Run-Time]
PDF → MD + meta.json                      User Query
         ↓                                    ↓
  markdown_parser.py                     server.py (FastAPI)
         ↓                                    ↓
mechanical_extractor.py              ┌── Hybrid Search (2-way RRF)
         ↓                           │     BM25 + Vector
   indexer.py (ChromaDB)             │         ↓
         ↓                           │   Confidence 판정
metadata_store.py (JSON)             │     low → Query Rewriting
                                     │         ↓
                                     │   Answer Generator
                                     │     (Sliding Window)
                                     │         ↓
                                     └── Response + Sources
```

### 1.2 기술 스택

| 구분 | 기술 | 버전 |
|------|------|------|
| 웹 프레임워크 | FastAPI + Uvicorn | - |
| 벡터 DB | ChromaDB (PersistentClient) | ≥0.5.0 |
| BM25 | rank-bm25 (BM25Okapi) | ≥0.2.2 |
| 한국어 형태소 | kiwipiepy | ≥0.18.0 |
| 임베딩 | intfloat/multilingual-e5-large (로컬) | 1024차원 |
| LLM API | OpenRouter (통합) | OpenAI SDK 호환 |
| 템플릿 | Jinja2 (FastAPI 내장) | - |
| 캐싱 | 파일 기반 JSON (자체 구현) | - |

---

## 2. Build-Time 파이프라인

### 2.1 데이터 소스 및 로드

**실행 명령:**
```bash
# 마크다운 직접 파싱
python -m scripts.ingest --data-dir data/markdown

# meta.json 기반 (PDF→MD 변환 시 생성된 메타데이터 활용)
python -m scripts.ingest --data-dir data/markdown --from-meta

# 증분 업데이트
python -m scripts.ingest --data-dir data/markdown --incremental

# LLM 메타데이터만 추가
python -m scripts.ingest --add-llm-only --llm-models gpt-4o-mini
```

**2가지 로드 방식:**

| 방식 | 함수 | 설명 |
|------|------|------|
| 마크다운 파싱 | `load_all_markdown()` | `*.md` → 헤더 기반 청킹 |
| meta.json | `load_all_meta_json()` | `*.meta.json` → 사전 청킹 + 메타데이터 |

### 2.2 마크다운 파서 (`markdown_parser.py`)

**청킹 전략:**
- 헤더(`# ~ ######`) 단위로 분할
- 헤더 스택: 현재 레벨보다 하위 헤더는 자동 제거
- `<br>` → 줄바꿈, `&nbsp;` → 공백 전처리

**Chunk 데이터 구조:**
```python
@dataclass
class Chunk:
    chunk_id: str           # "{source_file}_{counter}"
    content: str            # 청크 본문
    headers: list[str]      # 계층적 헤더 경로 (예: ["# 소개", "## 기능"])
    source_file: str        # 파일명
    source_path: str        # 절대 경로
    start_line: int         # 시작 줄 번호
    end_line: int           # 끝 줄 번호
    prev_id: str | None     # 이전 청크 ID (Sliding Window용)
    next_id: str | None     # 다음 청크 ID (Sliding Window용)
    metadata: dict          # 추출된 메타데이터
```

**대형 청크 분할 (`_split_large_chunk`):**
- 기본 최대 크기: `CHUNK_MAX_CHARS = 2000`
- 분할 우선순위:
  1. 요구사항 테이블 경계 (`| 요구사항번호`)
  2. 한국어 번호 패턴 (`가)`, `(1)`, `1)`, `①` 등)
  3. 줄바꿈 기반 크기 분할 (폴백)

**인접 관계 설정 (`link_adjacent_chunks`):**
- 같은 `source_file` 내에서만 `prev_id`/`next_id` 연결
- Sliding Window 문맥 확장에 사용

### 2.3 meta.json 로드 (`load_from_meta_json`)

PDF→MD 변환 시 생성된 `*.meta.json` 파일에서 직접 로드:
- `header_path`, `section_title`, `page_range`, `intent`, `keywords`, `entities` 보존
- 마크다운 재파싱 불필요 → 메타데이터 품질 향상

### 2.4 기계적 메타데이터 추출 (`mechanical_extractor.py`)

LLM 비용 $0. 4가지 카테고리로 분류:

**카테고리 1: 문서 구조 기반**
| 필드 | 설명 |
|------|------|
| `header_path` | 헤더 계층 경로 (50자 초과 시 truncate) |
| `title` | 최하위 헤더 |
| `header_level` | 헤더 레벨 (1~6) |
| `page_range` | 페이지 범위 (meta.json 제공) |
| `intent` | 문서 의도 (meta.json 제공) |
| `has_table` | 테이블 포함 여부 |
| `has_code` | 코드 블록 포함 여부 |
| `bold_keywords` | 굵은 글씨 키워드 (최대 20개) |
| `list_item_count` | 리스트 항목 수 |

**카테고리 2: 패턴 매칭 기반**
| 필드 | 설명 |
|------|------|
| `product_codes` | 제품 코드 (SM-XXXX, A2-1234 등) |
| `dates` | 날짜 (2024년 1월, 2024-01-01 등) |
| `emails` | 이메일 주소 |
| `phone_numbers` | 전화번호 (한국 형식) |
| `currencies` | 화폐 금액 |
| `units` | 단위 (kg, GB, 초, 명 등) |
| `error_codes` | 에러/오류 코드 |

**카테고리 3: 파일 속성 기반**
| 필드 | 설명 |
|------|------|
| `source_file` | 소스 파일명 |
| `start_line` / `end_line` | 줄 범위 |
| `file_size_bytes` | 파일 크기 |
| `file_modified_at` | 수정 시각 (ISO) |

**카테고리 4: 통계 기반**
| 필드 | 설명 |
|------|------|
| `char_count` | 문자 수 |
| `word_count` | 단어 수 |
| `sentence_count` | 문장 수 |
| `top_nouns` | 빈출 명사 Top 10 (kiwipiepy) |
| `top_abbreviations` | 영문 약어 빈도 |

### 2.5 메타데이터 저장 구조

**ChromaDB (Lean, 5필드만):**
```python
{
    "header_path": str,      # 헤더 경로
    "source_file": str,      # 소스 파일명
    "content_hash": str,     # SHA-256[:16] (증분 감지)
    "page_range": str,       # 페이지 범위
    "intent": str,           # 문서 의도
}
```

**JSON 사이드카 (리치 메타데이터):**
```
data/metadata/
├── mechanical.json          # 기계적 추출 (전 청크)
└── llm/
    ├── gpt_4o_mini.json     # LLM 추출 (모델별)
    └── gemini_2.0_flash.json
```

### 2.6 ChromaDB 인덱싱 (`indexer.py`)

| 파라미터 | 값 | 설명 |
|----------|-----|------|
| 거리 함수 | cosine | `hnsw:space = "cosine"` |
| 임베딩 모델 | `intfloat/multilingual-e5-large` | 1024차원, 로컬 실행 |
| 배치 크기 | 500 | 한 번에 추가하는 청크 수 |
| 콘텐츠 최대 | 8000자 | 초과 시 truncate |

**인덱싱 모드:**
- `index_chunks(overwrite=True)`: 컬렉션 삭제 후 재생성
- `upsert_chunks()`: content_hash 비교 → 변경분만 추가/업데이트

---

## 3. Run-Time 검색 파이프라인

### 3.1 API 엔드포인트 (`server.py`)

| 엔드포인트 | 메서드 | 설명 |
|-----------|--------|------|
| `/` | GET | 웹 UI (index.html) |
| `/api/chat` | POST | 질문 → 답변 |
| `/api/feedback` | POST | 사용자 피드백 저장 |
| `/api/cache/stats` | GET | 캐시 통계 조회 |
| `/api/cache` | DELETE | 캐시 초기화 |

**Chat Request:**
```json
{
    "message": "사업 예산은 얼마인가요?",
    "model": "gemini-2.0-flash",
    "use_cache": true
}
```

**Chat Response:**
```json
{
    "answer": "...",
    "sources": [
        {
            "chunk_id": "file_1",
            "header": "사업 개요 > 사업 예산",
            "page_range": "5-6",
            "score": 0.0156,
            "content": "..."
        }
    ],
    "confidence": {
        "score": 0.9,
        "level": "high",
        "label": "확실함"
    },
    "related_sections": [...],
    "config": {"model": "gemini-2.0-flash"},
    "stats": {
        "input_tokens": 1200,
        "output_tokens": 300,
        "cost": 0.000156,
        "latency": 1500,
        "cached": false,
        "rewritten": false,
        "rewrite_queries": null
    }
}
```

### 3.2 처리 흐름

```
1. 캐시 확인 → HIT면 즉시 반환 (비용 $0)
      ↓ MISS
2. Hybrid Search (2-way RRF)
      ↓
3. 신뢰도 판정
      ↓ low
4. Query Rewriting (gemini-2.0-flash-lite)
   → 3개 멀티쿼리로 재검색
   → 결과 합산 + 신뢰도 재계산
      ↓
5. 관련 섹션 추출 (상위 5개)
      ↓
6. Answer Generation (Sliding Window)
      ↓
7. 캐시 저장 → 응답 반환
```

### 3.3 하이브리드 검색 (`hybrid_fusion.py`)

**Basic 모드 (2-way RRF):**

| 파라미터 | 값 | 설명 |
|----------|-----|------|
| `HYBRID_KEYWORD_WEIGHT` | 0.7 | BM25 가중치 |
| `HYBRID_VECTOR_WEIGHT` | 0.3 | 벡터 가중치 |
| `RRF k` | 60 | RRF 상수 |
| `fetch_k` | `top_k × 3` | 오버페치 배수 |
| `SEARCH_TOP_K` | 10 | 최종 반환 수 |

**RRF 점수 계산:**
```
rrf_score = 0.7 × (1 / (60 + bm25_rank)) + 0.3 × (1 / (60 + vector_rank))
```

**BM25 강신호 보정:**
- 조건: BM25 top score ≥ 15.0
- 대상: BM25 상위 3개 결과
- 보정: `rrf_score *= (1.0 + boost)`, 최대 50% 추가
- 목적: 키워드 매칭이 강한데 벡터에서 누락된 결과 보호

**Enhanced 모드 (Multi-Query RRF):**
- 멀티쿼리(3개) × 2-way RRF → Weighted RRF 통합
- 가중치: 원본 쿼리 `W_ORIGIN=1.0`, 생성 쿼리 `W_GENERATED=0.5`
- Fallback: 필터 결과 < `MIN_RESULTS=3` 이면 필터 제거 후 재검색

### 3.4 BM25 키워드 검색 (`keyword_search.py`)

**형태소 분석 (kiwipiepy):**
- 추출 품사: `NNG`(일반명사), `NNP`(고유명사), `NNB`(의존명사), `VV`(동사), `VA`(형용사), `MAG`(일반부사), `SL`(외국어), `SN`(숫자), `SH`(한자)
- 조사/어미 자동 분리: "사업의 예산은" → ["사업", "예산"]
- 영문 소문자 통일

**BM25 알고리즘:** BM25Okapi (rank_bm25 라이브러리)

### 3.5 벡터 검색 (`vector_search.py`)

- ChromaDB `.query()` 사용
- 거리 → 유사도 변환: `similarity = 1.0 - distance` (cosine)
- 메타데이터 필터 지원: `where` 파라미터

### 3.6 신뢰도 판정 (`calculate_confidence`)

| 레벨 | 조건 | 라벨 |
|------|------|------|
| high | top_score ≥ 0.06 AND score_gap ≥ 0.01 | 확실함 |
| medium | top_score ≥ 0.03 | 보통 |
| low | top_score < 0.03 | 불확실함 |

- `score_gap`: 1위와 2위의 점수 차이 (명확한 정답 여부)
- `low`일 때만 Query Rewriting 트리거

### 3.7 Query Rewriting (`query_rewriter.py`)

| 파라미터 | 값 |
|----------|-----|
| 모델 | `gemini-2.0-flash-lite` |
| max_tokens | 512 |
| 비용 | ~$0.00015/쿼리 |

**출력 형식:**
```json
{
    "queries": [
        "원본 질문 재작성",
        "세부 정보 관점 쿼리",
        "관련 문맥 관점 쿼리"
    ],
    "filters": {
        "header_path": "섹션 경로 또는 null",
        "has_table": true/false/null
    }
}
```

**Graceful Degradation:** LLM 호출 실패 시 원본 쿼리만 반환 (시스템 중단 없음)

### 3.8 답변 생성 (`answer_generator.py`)

**System Prompt:**
- 제공된 컨텍스트에서만 답변
- 정보 부족 시 명시적 언급
- 질문 언어로 답변
- 출처 섹션 인용

**Context 구성:**
```
[1] Header Path
{chunk content}

---

[2] Header Path
{chunk content}
```

**Sliding Window:**
- `mechanical.json`에서 `prev_id`/`next_id` 로드
- 검색된 청크의 앞뒤 청크를 `[이전 문맥]`/`[다음 문맥]` 태그로 추가
- 중복 방지: `seen_chunk_ids` set 관리
- 목적: 문맥 단절 보완 (문장이 청크 경계에서 잘린 경우)

**답변 max_tokens:** 1024

---

## 4. 캐싱 시스템 (`cache.py`)

| 파라미터 | 값 |
|----------|-----|
| 캐시 키 | `sha256(query.lower() \| model)[:16]` |
| TTL | 24시간 |
| 저장 위치 | `data/cache/responses.json` |
| 방식 | 파일 기반 JSON, 싱글톤 인스턴스 |

**캐시 HIT 시:**
- 비용: $0 (LLM 호출 없음)
- confidence: `{"level": "high", "label": "확실함 (캐시)"}` 고정
- `original_cost` 필드로 원래 비용 표시

**통계:**
- `total_entries`: 캐시된 항목 수
- `total_hits`: 누적 히트 수
- `total_cost_saved`: 절약 비용 합계

---

## 5. LLM 모델 구성

### 5.1 지원 모델

| 표시명 | 실제 모델 ID | 입력 단가 | 출력 단가 | 용도 |
|--------|-------------|-----------|-----------|------|
| gpt-4o | openai/gpt-4o | $2.50/1M | $10.00/1M | 고품질 답변 |
| gpt-4o-mini | openai/gpt-4o-mini | $0.15/1M | $0.60/1M | 경제적 답변 |
| claude-sonnet | anthropic/claude-sonnet-4 | $3.00/1M | $15.00/1M | 고품질 답변 |
| claude-haiku | anthropic/claude-haiku-4 | $0.80/1M | $4.00/1M | 경제적 답변 |
| gemini-2.0-flash | google/gemini-2.0-flash-001 | $0.10/1M | $0.40/1M | 기본 답변 |
| gemini-2.0-flash-lite | google/gemini-2.0-flash-lite-preview | $0.075/1M | $0.30/1M | Query Rewriting 전용 |

### 5.2 API 라우팅

- **OpenRouter**: gpt-4o, gpt-4o-mini, claude-sonnet, claude-haiku, gemini-2.0-flash, gemini-2.0-flash-lite
- 모든 모델이 OpenRouter 경유 (OpenAI SDK 호환 인터페이스)

### 5.3 임베딩

| 항목 | 값 |
|------|-----|
| 모델 | `intfloat/multilingual-e5-large` |
| 실행 | 로컬 (SentenceTransformer) |
| 차원 | 1024 |
| 비용 | $0 (로컬 실행) |
| 한국어 | 다국어 최적화 |

---

## 6. 피드백 시스템

**저장 위치:** `data/feedback/responses.json`

**Feedback Request:**
```json
{
    "query": "원본 질문",
    "answer": "답변 (최대 500자 저장)",
    "model": "gemini-2.0-flash",
    "feedback": "positive | negative",
    "comment": "사용자 코멘트 (선택)"
}
```

각 피드백에 `timestamp` 자동 추가.

---

## 7. 웹 UI (`templates/index.html`)

### 7.1 주요 기능

- 6개 모델 드롭다운 선택
- 비교 보기 (멀티 윈도우)
- 신뢰도 배지 (확실함/보통/불확실함)
- 페이지 번호 표시 (`page_range`)
- 긍정/부정 피드백 버튼
- 캐시 배지 (캐시 HIT 시 표시)
- 비용/토큰/레이턴시 통계 표시
- Query Rewriting 결과 표시

### 7.2 서버 실행

```bash
python -m src.server
# → http://0.0.0.0:8090
```

---

## 8. 설정값 요약 (`config/settings.py`)

| 설정 | 값 | 설명 |
|------|-----|------|
| `CHUNK_MAX_CHARS` | 2000 | 청크 최대 문자 수 |
| `CHUNK_MAX_TOKENS` | 512 | 청크 최대 토큰 수 |
| `CHUNK_OVERLAP_TOKENS` | 50 | 청크 오버랩 |
| `SEARCH_TOP_K` | 10 | 검색 반환 수 |
| `HYBRID_KEYWORD_WEIGHT` | 0.7 | BM25 가중치 |
| `HYBRID_VECTOR_WEIGHT` | 0.3 | 벡터 가중치 |
| `CHROMA_PERSIST_DIR` | `data/chroma_db/` | ChromaDB 저장 위치 |

---

## 9. 디렉토리 구조

```
mkg_chatbot/
├── config/
│   └── settings.py              # 전역 설정
├── data/
│   ├── markdown/                # 소스 마크다운 + meta.json
│   ├── chroma_db/               # ChromaDB 영구 저장 (gitignore)
│   ├── metadata/                # JSON 사이드카 메타데이터
│   │   ├── mechanical.json
│   │   └── llm/
│   ├── cache/                   # 응답 캐시 (gitignore)
│   └── feedback/                # 피드백 로그 (gitignore)
├── scripts/
│   ├── ingest.py                # 빌드 파이프라인
│   ├── benchmark.py             # 벤치마크
│   └── search.py                # CLI 검색 도구
├── src/
│   ├── server.py                # FastAPI 서버
│   ├── cache.py                 # 응답 캐싱
│   ├── llm/                     # LLM 프로바이더
│   │   ├── base.py              # 추상 클래스 + UsageTracker
│   │   ├── openrouter_provider.py
│   │   └── google_provider.py
│   ├── ingestion/               # 빌드타임 모듈
│   │   ├── markdown_parser.py   # 마크다운 파싱 + 청킹
│   │   ├── mechanical_extractor.py  # 룰 기반 메타데이터
│   │   ├── llm_extractor.py     # LLM 기반 메타데이터
│   │   ├── indexer.py           # ChromaDB 인덱싱
│   │   └── metadata_store.py    # JSON 사이드카 관리
│   ├── search/                  # 런타임 검색
│   │   ├── hybrid_fusion.py     # 하이브리드 RRF
│   │   ├── keyword_search.py    # BM25 검색
│   │   ├── vector_search.py     # 벡터 검색
│   │   └── query_rewriter.py    # 쿼리 리라이팅
│   ├── generation/
│   │   └── answer_generator.py  # 답변 생성
│   └── evaluation/              # 평가 모듈
│       ├── metrics.py
│       └── test_cases.py
├── templates/
│   └── index.html               # 웹 UI
├── docs/
│   ├── Roadmap.md
│   ├── licenses.md
│   └── technical-spec.md        # 본 문서
└── requirements.txt
```
