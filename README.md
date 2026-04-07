# MKG Chatbot - LLM 정확도/비용 최적화 시스템

LLM 모델 변경에 따른 **정확도(Accuracy)**와 **비용(Cost)**의 상관관계를 예측하고 최적 모델을 산출하는 RAG 시스템입니다.

## 아키텍처

**Build-Run 분리형** 구조로, 데이터 처리 비용은 낮추고(기계적 추출) 검색 정확도는 높입니다(하이브리드 검색).

```
User → AI Chatbot
         ├─ Keyword Search (BM25: '갤럭시', '발열')
         ├─ Vector Search  (Semantic: '뜨겁다')
         └─ Hybrid Fusion (Filter + Rank)
              └─ LLM (답변 생성)
                   └─ 응답 전송

Build-time: PDF/Markdown → 기계적 추출 + LLM 가공 → Metadata 통합 DB
```

## 프로젝트 구조

```
mkg_chatbot/
├── config/
│   └── settings.py                  # 모델 설정, API 키, 토큰 단가
├── data/
│   └── markdown/                    # 마크다운 파일 저장소
├── src/
│   ├── llm/                         # LLM 프로바이더 통합 레이어
│   │   ├── base.py                  # 추상 클래스 + 토큰/비용 자동 추적
│   │   ├── openrouter_provider.py   # OpenAI/Anthropic (OpenRouter 경유)
│   │   └── google_provider.py       # Gemini (Google API 직접)
│   ├── ingestion/                   # Build-time: 데이터 수집/가공
│   │   ├── markdown_parser.py       # 헤더 기반 청킹
│   │   ├── mechanical_extractor.py  # 룰 기반 메타데이터 (비용 $0)
│   │   ├── llm_extractor.py         # LLM 메타데이터 (요약, 분류)
│   │   └── indexer.py               # ChromaDB 인덱싱
│   ├── search/                      # Run-time: 검색
│   │   ├── keyword_search.py        # BM25 키워드 매칭
│   │   ├── vector_search.py         # ChromaDB 벡터 유사도
│   │   └── hybrid_fusion.py         # RRF 기반 하이브리드 결합
│   ├── generation/                  # Run-time: 답변 생성
│   │   └── answer_generator.py      # 컨텍스트 주입 답변 생성
│   └── evaluation/                  # 벤치마크 & 평가
│       ├── benchmark.py             # 7개 시나리오 자동 테스트
│       ├── metrics.py               # ROUGE, LLM-as-Judge
│       └── report.py                # 비용-정확도 비교 리포트
├── scripts/
│   ├── ingest.py                    # Build-time 실행
│   ├── search.py                    # 단일 질의 테스트
│   └── benchmark.py                 # 전체 벤치마크 실행
└── tests/
    └── test_data/
        └── qa_pairs.json            # 벤치마크용 Q&A 테스트셋
```

## 기술 스택

| 영역 | 기술 |
|------|------|
| Language | Python 3.11+ |
| LLM (OpenAI/Anthropic) | OpenRouter API |
| LLM (Google) | Google GenAI SDK |
| Vector DB | ChromaDB |
| Embedding | OpenAI text-embedding-3-small (OpenRouter 경유) |
| 키워드 검색 | BM25 (rank-bm25) |
| 평가 | ROUGE, LLM-as-Judge |

## 지원 모델

| 모델명 | 프로바이더 | 용도 | 비용 (Input/Output per 1M tokens) |
|--------|-----------|------|----------------------------------|
| gpt-4o | OpenRouter | 고성능 답변/메타 | $2.50 / $10.00 |
| gpt-4o-mini | OpenRouter | 저비용 답변/메타 | $0.15 / $0.60 |
| claude-sonnet | OpenRouter | 고성능 답변/메타 | $3.00 / $15.00 |
| claude-haiku | OpenRouter | 저비용 답변/메타 | $0.80 / $4.00 |
| gemini-pro | Google | 저비용 답변/메타 | $0.10 / $0.40 |
| gemini-flash | Google | 최저비용 답변 | $0.075 / $0.30 |

## 설치 및 설정

```bash
# 1. 의존성 설치
pip install -r requirements.txt

# 2. 환경변수 설정
cp .env.example .env
# .env 파일에 API 키 입력
```

`.env` 파일:
```
OPENROUTER_API_KEY=sk-or-your-openrouter-api-key
GOOGLE_API_KEY=your-google-api-key
```

## 사용 방법

### 1. 데이터 준비

`data/markdown/` 폴더에 마크다운 파일을 넣습니다.

### 2. 인덱스 빌드 (Build-time)

```bash
# 기계적 메타데이터만 (LLM 비용 $0)
python -m scripts.ingest --data-dir data/markdown

# 특정 LLM으로 메타데이터 추가 생성
python -m scripts.ingest --data-dir data/markdown --llm-models gpt-4o-mini claude-haiku

# 전체 모델로 메타데이터 생성 (비교용)
python -m scripts.ingest --data-dir data/markdown --llm-models all
```

### 3. 단일 질의 테스트 (Run-time)

```bash
# 기본 (gpt-4o-mini)
python -m scripts.search --query "질문 내용"

# 모델 지정
python -m scripts.search --query "질문 내용" --model claude-haiku

# 검색만 (답변 생성 없이)
python -m scripts.search --query "질문 내용" --search-only
```

### 4. 벤치마크 실행

```bash
# 전체 벤치마크 (7개 시나리오)
python -m scripts.benchmark --qa-file tests/test_data/qa_pairs.json

# 특정 시나리오만
python -m scripts.benchmark --scenarios baseline,full_gpt4o

# LLM-as-Judge 없이 빠르게
python -m scripts.benchmark --no-judge
```

## 벤치마크 시나리오

| 시나리오 | Build 메타데이터 | Run 답변 생성 | 비교 포인트 |
|---------|----------------|--------------|-----------|
| baseline | 기계적 추출만 | gpt-4o-mini | 최저 비용 기준선 |
| llm_meta_gpt4o | gpt-4o 요약 | gpt-4o-mini | LLM 메타 효과 |
| llm_meta_claude_haiku | claude-haiku 요약 | gpt-4o-mini | 저비용 LLM 메타 |
| full_gpt4o | gpt-4o | gpt-4o | 최고 성능 기준선 |
| full_claude_sonnet | claude-sonnet | claude-sonnet | Claude 전체 성능 |
| gemini_pro | gemini-pro | gemini-pro | Gemini 성능 |
| gemini_2_0_flash | 기계적 추출만 | gemini-2.0-flash | 최저비용 Gemini |

## 리포트 출력 예시

```
================================================================================
MODEL COMPARISON REPORT
================================================================================

[1] Summary by Configuration
+---------------------+--------------+------------+--------+--------+--------+
| Config              | Answer Model | Meta Model | ROUGE-1| ROUGE-L| Judge  |
+---------------------+--------------+------------+--------+--------+--------+
| baseline            | gpt-4o-mini  | mechanical | 0.654  | 0.612  | 3.80   |
| llm_meta_gpt4o      | gpt-4o-mini  | gpt-4o     | 0.721  | 0.689  | 4.20   |
| full_gpt4o          | gpt-4o       | gpt-4o     | 0.785  | 0.751  | 4.60   |
+---------------------+--------------+------------+--------+--------+--------+

[3] Recommendations
  Best Cost-Efficiency : llm_meta_gpt4o
  Highest Accuracy     : full_gpt4o
  Lowest Cost          : baseline
```

## Q&A 테스트셋 형식

`tests/test_data/qa_pairs.json`:

```json
[
    {
        "question": "질문 내용",
        "answer": "기대하는 정답"
    }
]
```

## 다른 PC에서 실행하기

### 사전 요구사항

| 항목 | 필수 여부 | 설명 |
|------|----------|------|
| Python 3.11+ | 필수 | Anaconda/Miniconda 권장 |
| Docker Desktop | 필수 | Neo4j 실행용 |
| Git | 필수 | 코드 클론 |
| NVIDIA GPU | 선택 | vLLM 로컬 LLM 사용 시만 필요 |

### Step 1: 코드 클론 및 의존성 설치

```bash
git clone <repository-url>
cd mkg_chatbot

pip install -r requirements.txt
```

### Step 2: 환경변수 설정

```bash
cp .env.example .env
```

`.env` 파일을 열고 API 키를 입력합니다:

```env
# 필수: LLM API 키 (최소 하나 이상)
OPENROUTER_API_KEY=sk-or-your-key-here
GOOGLE_API_KEY=your-google-api-key

# Neo4j (기본값 그대로 사용, 변경 불필요)
NEO4J_URI=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=your_neo4j_password
NEO4J_DATABASE=neo4j

# vLLM 로컬 LLM (없으면 비워두기)
VLLM_BASE_URL=
```

### Step 3: Neo4j 시작 (Docker Desktop)

Docker Desktop이 실행 중인 상태에서:

```bash
docker compose up -d
```

이 한 줄로 Neo4j가 시작됩니다. 확인:

```bash
docker compose ps
```

```
NAME              STATUS    PORTS
chatbot-neo4j     running   0.0.0.0:7474->7474/tcp, 0.0.0.0:7687->7687/tcp
```

> Neo4j Browser UI: http://localhost:7474 (ID: `neo4j` / PW: `.env`에 설정한 비밀번호)

### Step 4: 챗봇 서버 시작

```bash
# Windows
server.bat

# 또는 직접 실행
python -m uvicorn src.server:app --host 0.0.0.0 --port 8090 --reload
```

서버가 시작되면 브라우저에서 http://localhost:8090 접속

### Step 5: Neo4j에 Knowledge Graph 데이터 로드

서버 시작 후 **한 번만** 실행하면 됩니다:

1. http://localhost:8090/admin 접속
2. Phase 2 (Verify) 탭으로 이동
3. **"Neo4j 적재"** 버튼 클릭

또는 API로 직접 호출:

```bash
curl -X POST http://localhost:8090/api/admin/load-neo4j
```

> `data/metadata/graph_triples.json`이 git에 포함되어 있으므로 별도 추출 없이 바로 로드 가능합니다.

### Step 6: 동작 확인

| 확인 항목 | URL | 정상 응답 |
|----------|-----|----------|
| 채팅 페이지 | http://localhost:8090 | 채팅 UI 표시 |
| 어드민 페이지 | http://localhost:8090/admin | 어드민 대시보드 표시 |
| Neo4j 상태 | http://localhost:8090/api/graph/health | `"status": "connected"` |
| 서버 설정 | http://localhost:8090/api/admin/config | JSON 설정값 반환 |

### 종료 및 재시작

```bash
# Neo4j 중지
docker compose down

# Neo4j 중지 + 데이터 삭제 (초기화)
docker compose down -v

# Neo4j 재시작
docker compose up -d
```

> Neo4j 데이터는 Docker volume에 저장되므로 `docker compose down`만 하면 데이터가 유지됩니다. `-v` 옵션을 붙이면 데이터가 삭제됩니다.

### 요약: 다른 PC 최소 실행 순서

```bash
git clone <repo> && cd mkg_chatbot
pip install -r requirements.txt
cp .env.example .env          # API 키 입력
docker compose up -d           # Neo4j 시작
server.bat                     # 챗봇 서버 시작
# http://localhost:8090/admin → "Neo4j 적재" 클릭 (최초 1회)
```

---

## Docker 고급 설정

### NAS 배포 (앱 + Neo4j 통합)

```bash
cd remote
docker-compose -f docker-compose.nas.yml up -d
```

NAS용 compose 파일에는 FastAPI 앱과 Neo4j가 모두 포함되어 있습니다.

### vLLM 로컬 LLM 실행 (GPU 필요)

```bash
cd remote
docker-compose up vllm       # Qwen3.5-35B-A3B (localhost:3004)
```

> vLLM은 NVIDIA GPU가 있는 PC에서만 실행하세요. `.env`에 `VLLM_BASE_URL=http://localhost:3004/v1`을 설정하면 로컬 LLM이 활성화됩니다.

## 라이선스

모든 의존 패키지는 상용화 안전한 허용적 라이선스(MIT, Apache 2.0, BSD)를 사용합니다.
