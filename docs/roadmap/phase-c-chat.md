# Phase C: AI 채팅

> 목표: Multi-LLM 기반 웹 채팅 인터페이스
> 상태: ✅ 운영 중

---

## 개요

FastAPI 기반 웹 채팅 UI. 9개 LLM 모델 지원, SSE 스트리밍, 모델 비교 모드, Sliding Window 문맥 확장, 다층 캐싱, Multi-turn 세션 관리.

## 작업 목록

- [x] 웹 채팅 UI (Vanilla JS SPA)
- [x] Multi-LLM 지원 (Gemini, GPT, Claude, Qwen 등 9개)
- [x] SSE 스트리밍 응답
- [x] 비교 모드 (패널별 모델 선택 + 동적 추가/삭제)
- [x] 소스 인용 ([1], [2] 출처 매핑)
- [x] Sliding Window (인접 청크 자동 확장)
- [x] 다층 캐싱 (정확 매칭 + 시맨틱 유사도 >= 0.92)
- [x] Multi-turn 세션 (LRU + TTL + 토큰 제한)
- [x] 피드백 수집 (도움됨/개선필요)
- [x] Admin 4-Phase 대시보드
- [x] 검색 테스트 (RRF + Reranked + LLM 답변 동시 표시)
- [x] QA 자동 테스트 (질문지 기반 키워드 매칭)
- [x] Hallucination 방지 (시스템 프롬프트 규칙)
- [x] 답변 자가 검증 (gemini-flash-lite)
- [x] MVC 컨텍스트 필터링 (rerank_score 기반)

## 관련 파일

- `src/server.py` — API 엔드포인트
- `src/generation/answer_generator.py` — LLM 답변 생성
- `src/cache.py` — 다층 캐싱
- `src/session.py` — Multi-turn 세션
- `templates/index.html` — 채팅 UI
- `templates/admin.html` — Admin 대시보드
