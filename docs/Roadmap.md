# MKG Chatbot — Roadmap

> **최종 목표**: RFP 문서 기반 RAG 챗봇의 **답변 정확도 최대화**
> **이론적 상한**: 질문지 50개 기준 통과율 **~95%** (멀티홉 5홉 질문의 추론 한계)
> **현재 위치**: Phase C 운영 중 → Phase D 진행 중

---

## 이론적 상한 근거

RFP 문서는 구조화된 공식 문서이므로 정보가 명시적이다. 이론적으로 거의 모든 질문에 답변 가능하나:
- **1~3홉 질문** (단일 사실~다중 조합): 적절한 검색 + 컨텍스트면 ~100% 가능
- **4홉 질문** (여러 섹션 종합): 검색 범위 확장 필요, ~90% 가능
- **5홉 질문** (문서 전체 종합 추론): LLM 추론 한계 + 컨텍스트 윈도우 제약, ~80% 가능
- 표/도식 기반 질문은 현재 텍스트 변환 품질에 의존 → 추가 손실 ~5%

따라서 **95%가 실용적 상한**이며, **1차 목표는 통과율 85%** (현재 미측정).

---

## Phase 총괄

```
Phase A  문서 파싱       PDF→MD→Chunk 파이프라인 구축              ✅ 완료
Phase B  검색 엔진       3-way Hybrid + Reranker + GraphRAG       ✅ 완료
Phase C  AI 채팅         Multi-LLM 스트리밍 + 비교 모드 + 캐싱     ✅ 운영 중
Phase D  RAG 고도화      0홉 Graph + TOC 페널티 + Agentic RAG      → 진행 중
Phase E  운영 안정화     품질 평가 + 부하 테스트 + 모니터링          → 대기
```

---

## Phase A: 문서 파싱 ✅

PDF를 Qwen3-VL로 Markdown 변환하고, 규칙 기반 메타데이터를 추출하여 청크 단위로 저장.
→ [상세](roadmap/phase-a-ingestion.md)

## Phase B: 검색 엔진 ✅

BM25 + Vector + GraphRAG 3-way RRF 융합, Cross-encoder reranking, 쿼리 분해/확장.
→ [상세](roadmap/phase-b-search.md)

## Phase C: AI 채팅 ✅

9개 LLM 지원, SSE 스트리밍, 비교 모드, Sliding Window, 다층 캐싱, Multi-turn 세션.
→ [상세](roadmap/phase-c-chat.md)

## Phase D: RAG 고도화 (진행 중)

검색 정확도와 답변 품질을 끌어올리는 고도화. MVC 필터링/자가 검증 완료, Agentic RAG/멀티모달 대기.
→ [상세](roadmap/phase-d-rag-advanced.md)

## Phase E: 운영 안정화 (대기)

품질 자동 평가(RAGAS), 부하 테스트, 에러 모니터링, 비용 추적 대시보드.
→ [상세](roadmap/phase-e-operations.md)

---

## 비용 원칙

> 1. **규칙 기반 우선**: LLM 없이 가능한 건 규칙으로
> 2. **로컬 모델 우선**: DGX/vLLM 활용으로 API 비용 $0
> 3. **경량 모델 우선**: Reranker 0.6B (CPU), 검증용 저비용 모델
> 4. **LLM은 최후 수단**: 다른 방법이 부족할 때만 도입

---

## 참고 문서

- [기술 사양서](spec/technical-spec.md)
- [RAG 기법 조사](research/rag-techniques.md)
- [Knowledge Graph 분석](research/knowledge_graph_analysis.md)
