# Phase D: RAG 고도화

> 목표: 답변 정확도 85% → 95% 끌어올리기
> 상태: 진행 중

---

## 개요

검색 정밀도와 답변 품질을 동시에 향상. 규칙 기반 개선(D-1, D-2)은 완료, LLM 기반 고도화(D-3, D-4)는 설계 단계.

## 작업 목록

### D-1. MVC 컨텍스트 필터링 ✅ — 난이도: 하, ROI: 높음

rerank_score 임계값 기반 노이즈 청크 제거. 최소 보장 3개.

- [x] rerank_score 기반 필터링
- [ ] 임계값 A/B 테스트 튜닝

### D-2. 답변 자가 검증 ✅ — 난이도: 하, ROI: 높음

답변 후 gemini-flash-lite로 "근거 있는가?" 검증. 실패 시 신뢰도 강등.

- [x] 검증 프롬프트 설계
- [x] 검증 실패 시 confidence 업데이트
- [x] 비용 통계에 검증 비용 포함
- [ ] UI에 검증 결과 배지 표시

### D-3. Agentic RAG 루프 — 난이도: 중, ROI: 높음

하드코딩 에스컬레이션 → LLM 판단 기반 ReAct 루프. "충분한가?" 스스로 판단.

- [ ] ReAct 루프 설계 (Think → Act → Observe → Repeat)
- [ ] 최대 반복 횟수 제한 (비용 제어)
- [ ] 검색 도구 정의 (벡터/BM25/그래프/Cypher 중 선택)
- [ ] LangGraph 또는 직접 구현 평가

### D-4. 멀티모달 RAG (표/도식) — 난이도: 고, ROI: 높음

표와 도식이 핵심인 RFP 문서에서 텍스트 외 정보 활용.

- [ ] 표 → 마크다운 변환 + 별도 인덱싱
- [ ] 도식/이미지 → 비전 모델 설명 생성 후 인덱싱
- [ ] 표 기반 질문 탐지 및 전용 검색 경로

### D-5. Contextual Memory — 난이도: 중, ROI: 낮음 (후순위)

사용자 패턴 학습 기반 검색 개인화.

- [ ] 피드백 데이터 기반 검색 가중치 조정
- [ ] 자주 묻는 질문 패턴 분석

## 완료 후 판단 기준

```
질문지 50개 통과율 측정:
  >= 85% → Phase E로 이동
  < 85%  → D-3 또는 D-4 추가 구현 후 재측정
```

## 관련 파일

- `src/search/hybrid_fusion.py` — TOC 페널티, BM25 boost
- `src/search/graph_search.py` — 0홉 결과
- `src/server.py` — 엔티티 stopword, 에스컬레이션
- `config/settings.py` — CONTEXT_RERANK_MIN_SCORE, HYBRID_GRAPH_WEIGHT
