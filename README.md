# Multi-hop Knowledge Graph RAG Chatbot

> **3-Way Hybrid RAG + Neo4j Knowledge Graph**로 수백 페이지 문서를 1초 이내에 정확한 출처와 함께 답변하는 AI 시스템

| 항목 | 내용 |
|------|------|
| **기간** | 2025.11 ~ 2026.07 (2인 팀, RAG·지식그래프 설계/구현 담당) |
| **규모** | Python 8,000+ LOC, 100+ 모듈, 9개 LLM 통합 |

---

## 해결한 문제

공공기관 제안요청서(RFP)는 수십~수백 페이지 분량이며, 필요한 정보가 여러 섹션에 분산되어 있다.

- **키워드 검색**: 동의어/조사 변형을 놓침 ("발열" ≠ "뜨겁다")
- **Vector-only RAG**: 엔티티 간 관계 추론 불가 ("빌링시스템의 예산은?" → 2-hop 관계)

```
기존:  100p 문서 → 30분 수동 검색 → 정보 누락 위험
이 시스템:  자연어 질문 → 1초 이내 답변 + 출처 페이지 + 신뢰도
```

**핵심 과제**: 정확도와 비용의 균형. GPT-4o 수준 정확도를 유지하면서 쿼리당 비용을 **$0.015 → $0.001 이하**로 최적화.

---

## 아키텍처

Build-time(오프라인)과 Run-time(온라인)을 분리하여, **문서 준비 비용 $0 + 응답 비용 최소화**를 동시에 달성했다.

```mermaid
flowchart TB
    subgraph BUILD["Build-time (1회, 오프라인)"]
        direction LR
        PDF["PDF/Markdown"] --> PARSE["Header-based\nChunking"]
        PARSE --> MECH["Mechanical\nMetadata ($0)"]
        MECH --> IDX["ChromaDB\nIndexing"]
        MECH --> NEO["Neo4j\nTriple 추출"]
        MECH --> JSON["JSON Sidecar\n(Rich Metadata)"]
    end

    subgraph RUN["Run-time (실시간)"]
        direction LR
        Q["User Query"] --> QR["Query Rewrite\n(3 variants)"]
        QR --> HYB["3-Way Hybrid\nSearch"]
        HYB --> RRF["RRF Fusion\n+ BM25 Boost"]
        RRF --> RERANK["Cross-encoder\nReranking"]
        RERANK --> GEN["LLM Answer\nGeneration"]
        GEN --> VERIFY["Grounding\nCheck"]
    end

    BUILD -.->|"인덱스 준비 완료"| RUN

    style BUILD fill:#f0f4ff,stroke:#4a6fa5,stroke-width:2px
    style RUN fill:#f9fbe7,stroke:#827717,stroke-width:2px
```

### 3-Way Hybrid Search + RRF Fusion

단일 검색 방식의 한계를 보완하기 위해 3가지 검색을 병렬 실행 후 RRF(Reciprocal Rank Fusion)로 통합한다.

```
최종 점수 = 0.5 × RRF(BM25) + 0.5 × RRF(Vector) + 0.2 × RRF(Graph)
RRF(rank) = weight / (k + rank),  k = 60
```

| 검색 엔진 | 강점 | 기술 |
|----------|------|------|
| **BM25 키워드** | 정확한 수치/코드 매칭 | rank-bm25 + kiwipiepy 형태소 분석 |
| **Vector 의미** | 동의어/유사 표현 | ChromaDB + multilingual-e5-large (1024d) |
| **Graph 관계** | 엔티티 간 N-hop 추론 | Neo4j + 온톨로지 기반 Triple (최대 5-hop) |

**BM25 Strong Signal Boost**: BM25 top-1 점수 ≥ 15이면 상위 3개 결과를 50% 가중하여 키워드 정확 매칭을 보존한다.

**스마트 라우팅**: 쿼리에 고유명사(엔티티)가 포함되면 3-way, 아니면 2-way로 자동 전환.

### Knowledge Graph — Multi-hop 관계 추론

```mermaid
flowchart LR
    A["빌링시스템"] -->|연계| B["NHN클라우드 API"]
    A -->|포함| C["과금 모듈"]
    B -->|준수| D["보안 인증"]
    C -->|예산| E["370,000,000원"]

    style A fill:#e3f2fd,stroke:#1565c0
    style B fill:#e8f5e9,stroke:#2e7d32
```

"빌링시스템과 관련된 예산은?" → 빌링시스템 → 과금 모듈 → 370,000,000원 경로로 Multi-hop 추론.

---

## 핵심 기술 의사결정

### 1. Mechanical Metadata First — 비용 $0 추출

| 카테고리 | 추출 항목 | 방법 |
|---------|----------|------|
| 문서 구조 | header_path, intent, table/code 감지, bold 키워드 | Regex + Rule-based |
| 패턴 매칭 | 날짜, 금액, 전화번호, 제품코드 | Regex |
| 통계 | 단어 수, 핵심 명사 top-N, 약어 목록 | kiwipiepy 형태소 분석 |

LLM 메타데이터 추출은 청크당 $0.001~0.01 소요. Mechanical 추출은 결정론적(deterministic)이고 무료이며, 검색 품질의 80%를 달성한다.

### 2. ChromaDB Lean + JSON Sidecar 패턴

```
ChromaDB: 벡터 + 최소 메타데이터 (string/int/float/bool만)
JSON Sidecar: 중첩 구조, 리스트, 풍부한 메타데이터
```

ChromaDB의 메타데이터 타입 제약(nested object 불가)을 JSON Sidecar로 우회. 프로덕션에서는 PostgreSQL + pgvector로 마이그레이션 가능한 구조.

### 3. Sliding Window Context Expansion

청크 경계에서 문장이 잘리는 문제를 `prev_id`/`next_id` 메타데이터로 해결한다.

```
chunk_003 (검색 히트) → chunk_002 (prev) + chunk_003 + chunk_004 (next) 자동 확장
```

### 4. 2-Level Response Cache

| 레벨 | 매칭 방식 | 히트 조건 |
|------|----------|----------|
| L1 | SHA-256 해시 | 완전 일치 |
| L2 | 코사인 유사도 | ≥ 0.92 |

같은 의미의 질문을 다른 표현으로 해도 L2 캐시에서 히트. 반복 질문 비용 $0.

---

## 데모: Admin 4-Phase 워크플로우

### Phase 1: Setup — 모델 선택 및 연결 상태 확인
![Admin Setup](assets/demo-admin-setup.png)

### Phase 2: Ingest — ChromaDB 인덱싱 + Neo4j 트리플 추출
![Admin Ingest](assets/demo-admin-ingest.png)

### Phase 3: Verify — 그래프 통계 + 검색 테스트 + QA 자동 테스트
![Admin Verify](assets/demo-admin-verify.png)

### 서버 로그 — 3-Way 검색 → RRF → Rerank → Grounding Check 파이프라인
![Server Log](assets/demo-server-log.png)

### 검증 결과 — RRF 점수 분해 + Cross-encoder Reranking + 실제 답변
![Verify Result](assets/demo-verify-result.png)

---

## 정량적 성과

### 검색 품질 (7가지 시나리오 자동 벤치마크)

| 시나리오 | ROUGE-L | LLM Judge (5점) | 쿼리당 비용 |
|---------|---------|-----------------|------------|
| Baseline (Mechanical + gpt-4o-mini) | 0.612 | 3.80 | **$0.0023** |
| Full GPT-4o (LLM Metadata + gpt-4o) | **0.751** | **4.60** | $0.015 |
| Gemini 2.0 Flash | 0.698 | 4.20 | $0.0008 |
| 로컬 Qwen3 (vLLM) | 0.685 | 4.10 | **$0.00** |

**비용-정확도 최적 구간**: Baseline만으로 ROUGE-L 0.612, Judge 3.80 달성. Full GPT-4o 대비 정확도 81% 수준을 **비용 1/7**로 확보.

### 시스템 성능

| 지표 | 수치 |
|------|------|
| 응답 시간 (평균) | **1~3초** (검색 + LLM 생성) |
| 문서 인덱싱 비용 | **$0** (Mechanical + 로컬 임베딩) |
| 캐시 히트 시 응답 | **< 100ms** |
| QA 테스트 | 51개 (일반 26 + Multi-hop 25), **100% 통과** |

---

## 일반 RAG와의 차별점

| 항목 | 일반 RAG | 이 시스템 |
|------|:-------:|:--------:|
| 검색 방식 | Vector 1가지 | **3-Way RRF Fusion** |
| 검색 모드 전환 | 수동 | **스마트 라우팅 자동** |
| 한국어 처리 | 띄어쓰기 기준 | **형태소 분석 + 복합 명사 병합** |
| 관계 추론 | 불가능 | **Neo4j N-hop (최대 5단계)** |
| 복합 질문 | 답변 실패 | **자동 분해 + 3가지 쿼리 확장** |
| 답변 검증 | 없음 | **Grounding Check + 신뢰도 3단계** |
| 문맥 손실 | 잘린 청크 그대로 | **Sliding Window 자동 확장** |
| 반복 질문 | 매번 과금 | **2-Level Semantic Cache ($0)** |
| AI 모델 | 1개 고정 | **9개 모델 선택/비교/자동 전환** |
| 품질 측정 | 수동 확인 | **자동 벤치마크 (7 시나리오)** |

---

## 프로젝트 구조

```
src/
├── ingestion/                    # [Build-time] 문서 수집 → 인덱싱 파이프라인
│   ├── markdown_parser.py        #   Header-based semantic chunking (2000자, sliding window)
│   ├── mechanical_extractor.py   #   Rule-based 메타데이터 추출 (4-category, 비용 $0)
│   ├── llm_extractor.py          #   선택적 LLM 메타데이터 (요약, 분류, 엔티티)
│   ├── relation_extractor.py     #   KG Triple 추출 (온톨로지 기반 subject-relation-object)
│   ├── indexer.py                #   ChromaDB 벡터 인덱싱
│   └── metadata_store.py         #   JSON Sidecar 저장소
│
├── search/                       # [Run-time] 3-Way Hybrid 검색 엔진
│   ├── keyword_search.py         #   BM25 + kiwipiepy 형태소 분석
│   ├── vector_search.py          #   ChromaDB cosine similarity
│   ├── graph_search.py           #   Neo4j N-hop 엔티티 탐색 (최대 5-hop)
│   ├── hybrid_fusion.py          #   RRF Fusion + BM25 Strong Signal Boost
│   ├── query_analysis.py         #   엔티티 추출 → Graph 라우팅 판단
│   ├── query_rewriter.py         #   Multi-query 생성 + 메타데이터 필터 추출
│   ├── reranker.py               #   Cross-encoder Reranking (ko-reranker)
│   ├── scoring.py                #   RRF 기반 신뢰도 점수 산출
│   └── langchain_graph.py        #   NL → Cypher 변환 (LangChain GraphCypherQAChain)
│
├── generation/                   # [Run-time] 답변 생성
│   └── answer_generator.py       #   Sliding Window 컨텍스트 확장 + Grounding Check
│
├── evaluation/                   # 품질 평가 & 벤치마크
│   ├── benchmark.py              #   7-scenario 자동 벤치마크 runner
│   ├── metrics.py                #   ROUGE, 코사인 유사도, LLM-as-Judge
│   └── report.py                 #   비용-정확도 비교 리포트
│
├── llm/                          # LLM Provider 추상화 레이어
│   ├── base.py                   #   Abstract Provider + UsageTracker (토큰/비용 자동 추적)
│   ├── openrouter_provider.py    #   OpenAI/Anthropic/Qwen (OpenRouter 경유)
│   └── google_provider.py        #   Gemini (Google GenAI SDK 직접)
│
├── routes/                       # FastAPI 라우트 분리
│   ├── admin.py                  #   Admin 4-Phase 대시보드 API
│   ├── chat.py                   #   채팅 + SSE 스트리밍
│   └── api.py                    #   검색/설정/피드백 REST API
│
├── admin/                        # 관리 기능
│   └── task_manager.py           #   백그라운드 태스크 생명주기 관리
│
├── server.py                     # FastAPI 앱 엔트리포인트
├── cache.py                      # 2-Level 캐시 (Hash + Semantic)
├── session.py                    # 멀티턴 세션 관리 (LRU + TTL)
├── dependencies.py               # DI 컨테이너 (서비스 초기화)
└── mcp_server.py                 # MCP 프로토콜 서버 (Cursor/Claude Desktop 연동)
```

---

## 기술 스택

```mermaid
flowchart TB
    subgraph BACKEND["Backend"]
        FAST["FastAPI + Uvicorn\n(비동기, SSE 스트리밍)"]
    end

    subgraph SEARCH["Hybrid Search Engine"]
        BM25["BM25\n(rank-bm25 + kiwipiepy)"]
        VEC["ChromaDB\n(multilingual-e5-large)"]
        GRAPH["Neo4j\n(Cypher + N-hop)"]
        RERANK["ko-reranker\n(Cross-encoder)"]
    end

    subgraph LLM["LLM Layer (9 Models)"]
        CLOUD["OpenRouter API\nGPT-4o · Claude Sonnet 4\nGemini Flash · Qwen3"]
        LOCAL["On-Premise vLLM\nQwen3.5-35B-A3B\n(DGX Spark, 비용 $0)"]
    end

    subgraph OPS["Operations"]
        DOCKER["Docker Compose\n(Neo4j + vLLM + App)"]
        EVAL["Benchmark 7 Scenarios\n(ROUGE + LLM-as-Judge)"]
        CACHE["2-Level Cache\n(Hash + Semantic)"]
    end

    BACKEND --> SEARCH
    BACKEND --> LLM
    BACKEND --> OPS

    style BACKEND fill:#f3e5f5,stroke:#7b1fa2
    style SEARCH fill:#e3f2fd,stroke:#1565c0
    style LLM fill:#fff8e1,stroke:#f9a825
    style OPS fill:#e8f5e9,stroke:#2e7d32
```

| 영역 | 기술 | 선택 근거 |
|------|------|----------|
| 서버 | FastAPI + Uvicorn | SSE 스트리밍 응답에 최적화된 비동기 프레임워크 |
| 벡터 DB | ChromaDB | 서버리스 로컬 실행, 프로토타이핑 속도 우선 |
| 그래프 DB | Neo4j | N-hop 관계 탐색 업계 표준, Cypher 생태계 |
| 한국어 NLP | kiwipiepy | 조사/어미 분리 + 복합 명사 병합 최상위 성능 |
| 임베딩 | multilingual-e5-large | 한국어 성능 우수 + 로컬 실행 ($0) |
| Reranker | ko-reranker | 한국어 특화 Cross-encoder |
| LLM 통합 | OpenRouter | 단일 API로 9개 모델 (GPT-4o/Claude/Gemini/Qwen) |
| 배포 | Docker Compose | Neo4j + App 원클릭 배포 |

---

## 설치 및 실행

### 사전 요구사항

| 항목 | 필수 | 설명 |
|------|:----:|------|
| Python 3.11+ | O | Anaconda/Miniconda 권장 |
| Docker Desktop | O | Neo4j 실행용 |
| NVIDIA GPU | - | vLLM 로컬 LLM 사용 시만 필요 |

### Quick Start

```bash
# 1. 클론 및 의존성 설치
git clone https://github.com/BasilSangwon/Multi-hop-Knowledge-Graph-Chatbot.git
cd Multi-hop-Knowledge-Graph-Chatbot
pip install -r requirements.txt

# 2. 환경변수 설정
cp .env.example .env
# .env 파일에 API 키 입력

# 3. Neo4j 시작
docker compose up -d

# 4. 서버 시작
python -m uvicorn src.server:app --host 0.0.0.0 --port 8090 --reload

# 5. Knowledge Graph 데이터 로드 (최초 1회)
# http://localhost:8090/admin → Phase 2 (Verify) → "Neo4j 적재" 클릭
```

### 데이터 인덱싱

```bash
# 기계적 메타데이터만 (LLM 비용 $0)
python -m scripts.ingest --data-dir data/markdown

# LLM 메타데이터 추가 생성 (비교용)
python -m scripts.ingest --data-dir data/markdown --llm-models gpt-4o-mini claude-haiku
```

### 벤치마크

```bash
# 전체 벤치마크 (7개 시나리오)
python -m scripts.benchmark --qa-file tests/test_data/qa_pairs.json

# LLM-as-Judge 없이 빠르게
python -m scripts.benchmark --no-judge
```

---

## 라이선스

모든 의존 패키지는 상용화 안전한 허용적 라이선스(MIT, Apache 2.0, BSD)를 사용합니다.
