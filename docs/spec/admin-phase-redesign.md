# Admin 4-Phase 리디자인 기획서

**작성일**: 2026-03-31
**상태**: 승인됨, 구현 대기

---

## 개요

Admin 페이지를 4-Phase 워크플로우 기반으로 리뉴얼한다.
`admin.html` 하나에 Phase 탭으로 통합.

## Phase 구조

| Phase | 이름 | 핵심 |
|-------|------|------|
| 1. Setup | 설정 | 모델 선택, 연결 확인 |
| 2. Ingest | 데이터 구축 | 인덱싱(ChromaDB/BM25) + 트리플 추출(Neo4j) 통합 |
| 3. Verify | 검증 | 그래프 통계, QA 테스트, 품질 샘플링 |
| 4. Chat | 채팅 | 메인 채팅 화면으로 이동 (index.html) |

---

## Phase 1: Setup

### UI
- 답변 생성 모델 드롭다운 (Gemini, GPT, Claude, Qwen 등)
- 추출 모델 드롭다운 (qwen3.5-35b-local, gemini-flash 등)
- 연결 상태 표시:
  - vLLM (DGX): 연결됨/끊김 + 속도
  - Neo4j: 연결됨/끊김 + 엔티티 수
  - ChromaDB: 연결됨/끊김 + 청크 수

### API
- `GET /api/health` — vLLM, Neo4j, ChromaDB 연결 상태
- `GET /api/models` — 사용 가능한 모델 목록

---

## Phase 2: Ingest

### UI
- Step 1: 인덱싱 (ChromaDB + BM25)
  - 모드: 전체 재빌드 / 증분 업데이트
  - [인덱싱 시작] 버튼
  - 진행 바 (N/전체)
- Step 2: 트리플 추출 (Neo4j)
  - 모델 선택 드롭다운
  - 모드: 전체 재추출 / 증분 / 실패만
  - [추출 시작] 버튼
  - 진행 바 (N/전체, 실패 수)
  - [실패 재시도] 버튼

### API
- `POST /api/admin/ingest/index` — ChromaDB+BM25 인덱싱 (백그라운드)
- `POST /api/admin/ingest/graph` — 트리플 추출 (백그라운드)
- `POST /api/admin/ingest/graph/retry` — 실패 청크 재시도
- `GET /api/admin/task/{task_id}` — 태스크 진행 상태

### 백그라운드 태스크
- 기존 `src/admin/task_manager.py` 활용 (확인 필요)
- SSE 또는 폴링으로 진행 상태 전달

---

## Phase 3: Verify

### UI
- 그래프 통계 카드 (엔티티/관계/청크 수, 마지막 추출 모델+일시)
- 샘플 검수: 랜덤 청크 + 추출된 트리플 표시 → [정확]/[부정확] 피드백
- QA 자동 테스트: docs/질문지.md 기반 자동 실행 → 정답률 표시
- 개별 QA 결과 리스트 (통과/실패 + 사유)

### API
- `GET /api/admin/graph/stats` — 그래프 통계
- `GET /api/admin/graph/sample` — 랜덤 청크 + 트리플
- `POST /api/admin/graph/sample/feedback` — 피드백 저장
- `POST /api/admin/verify/qa` — 질문지 테스트 (백그라운드)
- `GET /api/admin/verify/qa/{task_id}` — QA 결과

---

## Phase 4: Chat

Phase 3에서 [채팅으로 이동 →] 클릭 시 `/` (index.html)로 이동. 별도 구현 불필요.

---

## UI 참고

- **참고 프로젝트**: `E:\src\uspto_patent_predictor\client`
- **재활용 패턴**:
  - 파이프라인 진행 바 (step-dot: done/active/wait)
  - 좌측 설정 패널 + 우측 로그 레이아웃
  - 탭 전환 (switchTab)
  - 환경 토글 (로컬/DGX)
  - SSE 로그 스트리밍
  - auto-fit 카드 그리드
- **스타일**: 현재 index.html의 indigo 컬러 시스템 유지

---

## 구현 순서

1. 백엔드 API 추가 (server.py)
2. Admin UI 전면 리뉴얼 (admin.html)
3. 테스트 + 리뷰

---

## 파일 영향 범위

| 파일 | 변경 |
|------|------|
| `templates/admin.html` | 전면 리뉴얼 |
| `src/server.py` | API 엔드포인트 추가 |
| `src/admin/task_manager.py` | 확인 후 보강 |
| `docs/질문지.md` | QA 테스트 데이터로 활용 |
