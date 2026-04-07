# Phase B: 검색 엔진

> 목표: 멀티홉 질문에 정확한 청크를 찾는 하이브리드 검색
> 상태: ✅ 완료

---

## 개요

BM25(키워드) + Vector(의미) + GraphRAG(관계) 3-way 검색을 RRF로 융합하고, Cross-encoder로 재정렬. 쿼리 분해/확장으로 복합 질문 대응.

## 작업 목록

- [x] 벡터 검색 (ChromaDB + `multilingual-e5-large`)
- [x] 키워드 검색 (BM25 + Kiwipiepy 형태소 분석)
- [x] 3-way RRF 융합 (BM25 0.5 + Vector 0.5 + Graph 0.2)
- [x] BM25 강신호 보정 (top-1 >= 15 → 상위 3개 boost)
- [x] Cross-encoder Reranker (`Dongjin-kr/ko-reranker`)
- [x] GraphRAG N-hop (Neo4j, 최대 5홉)
- [x] Graph 0홉 결과 (start entity 직접 MENTIONED_IN, score=2.0)
- [x] 엔티티 stopword 필터링 (32개 일반명사 제거)
- [x] TOC 페널티 (목차성 짧은 청크 50% 감쇠)
- [x] LangChain Cypher (자연어 → Cypher 자동 생성)
- [x] 쿼리 확장 (LLM 기반 동의어/공식용어/섹션명)
- [x] 질문 분해 (복합 질문 → 서브쿼리 자동 분해)
- [x] 신뢰도 기반 에스컬레이션 (low → 3-way 전환)

## 관련 파일

- `src/search/hybrid_fusion.py` — RRF 융합 + TOC 페널티
- `src/search/keyword_search.py` — BM25
- `src/search/vector_search.py` — ChromaDB 벡터 검색
- `src/search/graph_search.py` — Neo4j 0홉+N홉 탐색
- `src/search/reranker.py` — Cross-encoder
- `src/search/query_rewriter.py` — 쿼리 확장/분해
- `config/settings.py` — 가중치/임계값 설정
