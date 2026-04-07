# 아키텍처 진단 보고서

> **일자**: 2026-03-25
> **범위**: mkg_chatbot 프로젝트 전체 (src/, config/, scripts/)
> **결론**: search/llm/ingestion 구조는 양호. **server.py(1,075줄) 분리가 최우선 과제.**

---

## 1. 구조 요약

| 항목 | 값 |
|------|-----|
| 모듈 수 | 6개 (search, ingestion, generation, llm, admin, evaluation) |
| 총 파일 | 25개 (src/ 내 .py) |
| 총 라인 | ~4,900줄 |
| 핵심 의존 허브 | `config/settings.py` (11곳), `src/llm/base.py` (7곳) |
| 순환 의존성 | **없음** |

---

## 2. 파일별 규모

### God Module (300줄+)

| 파일 | 줄 수 | 책임 |
|------|------:|------|
| `src/server.py` | 1,075 | FastAPI 서버, 채팅/스트리밍, 어드민, 검색 오케스트레이션 |
| `src/search/hybrid_fusion.py` | 395 | 2-way/3-way RRF, 멀티쿼리 퓨전, 스코어 부스팅 |
| `src/search/graph_search.py` | 349 | Neo4j 연결, 엔티티 검색, N-hop 탐색, Cypher |
| `src/ingestion/relation_extractor.py` | 327 | LLM 기반 관계 트리플 추출 |
| `src/ingestion/markdown_parser.py` | 315 | 마크다운 파싱, 청크 생성, 메타데이터 추출 |

### Medium (200~300줄)

| 파일 | 줄 수 | 책임 |
|------|------:|------|
| `src/ingestion/mechanical_extractor.py` | 295 | 기계적 메타데이터 (prev/next, 형태소) |
| `src/search/langchain_graph.py` | 286 | LangChain Cypher 체인 |
| `src/cache.py` | 248 | 응답 캐싱 + 시맨틱 검색 |
| `src/search/query_rewriter.py` | 231 | 쿼리 분해 & 리라이팅 |
| `src/generation/answer_generator.py` | 229 | 답변 생성 + 슬라이딩 윈도우 |
| `src/evaluation/benchmark.py` | 227 | 멀티 모델 벤치마크 |

---

## 3. 의존성 맵

```
config/settings.py ← (전체가 의존, 내부 import 없음)
    ↓
llm/base.py ← (provider, extractor, rewriter, generator, benchmark)
    ├─ llm/openrouter_provider.py
    └─ llm/google_provider.py
        ↓
server.py (1,075줄) ★ 모든 모듈을 직접 import
    ├─ search/hybrid_fusion.py (395줄) — RRF 오케스트레이터
    │   ├─ search/keyword_search.py (108줄)
    │   └─ search/vector_search.py (64줄)
    ├─ search/graph_search.py (349줄) — Optional
    │   └─ search/langchain_graph.py (286줄)
    ├─ search/query_rewriter.py (231줄)
    ├─ generation/answer_generator.py (229줄)
    │   └─ ingestion/metadata_store.py (125줄)
    ├─ cache.py (248줄)
    ├─ session.py (147줄)
    └─ admin/task_manager.py (180줄)
```

### Import 빈도 순위

| 순위 | 모듈 | Import 횟수 | 역할 |
|:----:|------|:-----------:|------|
| 1 | `config/settings.py` | 11+ | 전역 설정, API 키, 모델 정의 |
| 2 | `src/llm/base.py` | 7 | LLM 추상 클래스 |
| 3 | `src/ingestion/indexer.py` | 6 | ChromaDB 클라이언트 팩토리 |
| 4 | `src/ingestion/metadata_store.py` | 5 | JSON 메타데이터 I/O |
| 5 | `src/search/hybrid_fusion.py` | 4 | 검색 오케스트레이션 |
| 6 | `src/ingestion/markdown_parser.py` | 4 | 청크 데이터 구조 |

---

## 4. 발견된 문제

### [high] server.py — God Module (1,075줄, 5+ 책임)

- **위치**: `src/server.py`
- **증상**: 한 파일에 채팅 API, 스트리밍, 어드민 대시보드, 빌드 트리거, 벤치마크 실행, 파일 업로드가 전부 들어있음
- **근거**:
  - `/api/chat` 핸들러만 **291줄** (라인 235~488) — 캐시 조회, 라우팅, 분해, 리라이팅, 리랭킹, 생성, 세션 저장이 한 함수에
  - 어드민 엔드포인트 8개 (빌드, 그래프 추출, 리트라이, Neo4j 로드, 태스크 모니터링, 파일 업로드, 평가, 벤치마크)
  - 유틸 함수 (`calculate_confidence`, `_extract_query_entities`, `_should_use_graph`)가 서버 파일에 혼재
- **영향**: 새 기능 추가 시 server.py만 계속 비대해짐. 테스트 불가능 (엔드포인트와 비즈니스 로직이 결합)

### [medium] /api/chat 핸들러 — 10단계 파이프라인이 한 함수에

- **위치**: `src/server.py:235-488`
- **증상**: 캐시 → 라우팅 → 검색 → 신뢰도 → 에스컬레이션 → 분해 → 리라이팅 → 리랭킹 → 생성 → 응답 포매팅이 하나의 거대 함수
- **근거**: if/else 분기 10+ 개, 로컬 변수 20+ 개
- **영향**: 파이프라인 중간 단계만 수정하려 해도 전체 함수를 이해해야 함

### [low] 모듈 레벨 초기화 — server.py 상단에서 전역 객체 생성

- **위치**: `src/server.py:42-68`
- **증상**: `keyword_engine`, `vector_engine`, `graph_engine`, `hybrid_engine`이 모듈 레벨에서 직접 생성
- **근거**: import만으로 ChromaDB 연결 + BM25 인덱스 빌드 + Neo4j 연결 시도가 발생
- **영향**: 단위 테스트에서 server를 import하면 전체 인프라가 초기화됨

---

## 5. 긍정적 구조

| 항목 | 설명 |
|------|------|
| 순환 의존성 zero | 의존 그래프가 완전히 단방향 |
| Lazy initialization | graph_search, reranker, semantic cache 모두 lazy |
| LLM 추상화 | `llm/base.py` Protocol → provider 패턴으로 교체 용이 |
| search 모듈 응집도 | hybrid_fusion이 keyword+vector+graph를 깔끔하게 조합 |
| Graceful degradation | Neo4j 없으면 2-way fallback, 에러 없음 |
| JSON Sidecar 패턴 | ChromaDB 경량 유지 + 리치 메타데이터는 JSON으로 분리 |

---

## 6. 아키텍처 패턴 현황

| 패턴 | 적용 파일 | 용도 |
|------|----------|------|
| Singleton Factory | `cache.py`, `session.py`, `llm/__init__.py` | 전역 인스턴스 관리 |
| Lazy Initialization | `cache.py:137`, `server.py:386`, `graph_search.py:264` | 선택 기능 지연 로드 |
| Dependency Injection | 모든 Engine의 `__init__` | 테스트 가능성, 모듈성 |
| Multi-mode Orchestration | `hybrid_fusion.py` (basic/enhanced/3way) | 적응형 검색 라우팅 |
| RRF (Reciprocal Rank Fusion) | `hybrid_fusion.py` | BM25 + Vector + Graph 스코어 결합 |
| JSON Sidecar Metadata | `metadata_store.py` | 경량 ChromaDB + 리치 JSON |
| Signal Boosting | `hybrid_fusion.py:169-172` | BM25 ≥ 15 → top-3 부스팅 |

---

## 7. 외부 의존성 위험도

| 의존성 | 역할 | 위험도 | 비고 |
|--------|------|:------:|------|
| `chromadb` | 벡터 DB | **High** | 검색의 SPOF, 로컬 파일 기반 |
| `neo4j` | 그래프 DB | Low | Optional, 실패 시 자동 fallback |
| `openai` (SDK) | OpenRouter 연결 | Medium | API 제한/비용 |
| `google-genai` | Gemini 직접 연결 | Medium | API 제한 |
| `kiwipiepy` | 한국어 형태소 분석 | Medium | BM25 필수, fallback 없음 |
| `rank-bm25` | BM25 검색 | Medium | In-memory, 대규모 시 병목 |
| `sentence-transformers` | 임베딩 | Low | 로컬 모델, 안정적 |

---

## 8. 권장 조치

| 우선순위 | 문제 | 조치 | 패턴 | 비용 | 효과 |
|:--------:|------|------|------|:----:|:----:|
| 1 | server.py God Module | 라우터 분리: `routes/chat.py`, `routes/admin.py` | Extract Module | 中 | **高** |
| 2 | /api/chat 291줄 함수 | `ChatPipeline` 클래스로 추출 | Extract Class | 中 | **高** |
| 3 | 모듈 레벨 전역 초기화 | FastAPI `lifespan` + `AppState` DI | Replace Global | 低 | 中 |

### 리팩토링 시 목표 구조

```
src/
├─ server.py              → ~50줄 (app 생성 + lifespan + include_router)
├─ routes/
│   ├─ chat.py            → /api/chat, /api/chat/stream
│   ├─ admin.py           → /admin/*, /api/admin/*
│   └─ feedback.py        → /api/feedback
├─ pipeline/
│   └─ chat_pipeline.py   → 10단계 파이프라인 클래스
├─ search/                → (변경 없음)
├─ generation/            → (변경 없음)
├─ llm/                   → (변경 없음)
├─ ingestion/             → (변경 없음)
└─ admin/                 → (변경 없음)
```

> **핵심: server.py 하나만 분리하면 됩니다.** 나머지 모듈은 구조가 잘 잡혀있어서 건드릴 필요 없습니다.
