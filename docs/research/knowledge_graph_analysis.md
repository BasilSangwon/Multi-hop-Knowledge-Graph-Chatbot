# Knowledge Graph 도입 분석

**작성일**: 2026-03-10

---

## 1. 현재 시스템의 멀티홉 검색 한계

### 현재 2홉까지 가능한 이유

| 홉 | 방법 |
|----|------|
| **1홉** | 직접 검색 (BM25 + Vector → 관련 청크) |
| **2홉** | Query Rewriting + Sliding Window (`prev_id`/`next_id`) → 인접 청크까지 도달 |

### 3홉 이상이 필요한 예시

**"빌링시스템의 예산을 승인한 기관의 관련 법령은?"**

```
빌링시스템 → 예산(370,000,000원) → AICA → 전자정부법 제54조
    1홉              2홉              3홉
```

이런 교차 엔티티 추론은 현재 벡터+키워드 검색만으로는 불가능하며, **Knowledge Graph**가 필요하다.

---

## 2. Knowledge Graph 구현 방식: Graph DB vs In-Memory Graph

### "그래프 자료구조"와 "그래프 DB"는 다르다

| | Graph DB (Neo4j 등) | In-Memory Graph (NetworkX) |
|---|---|---|
| **본질** | 서버 프로세스 + 디스크 영속성 | Python dict/set 기반 자료구조 |
| **쿼리** | Cypher/GQL 언어 | Python API (`nx.neighbors()`) |
| **3홉 탐색** | `MATCH (a)-[*1..3]->(b)` | `nx.single_source_shortest_path(G, node, cutoff=3)` |
| **성능** | 수백만 노드도 OK | 수만 노드까지 충분 |
| **운영 부담** | 서버 설치/관리 필요 | pip install 끝 |

### Graph DB 없이도 3홉 이상 가능

NetworkX는 홉 수 제한이 없다. `cutoff` 값만 변경하면 된다.

```python
nx.single_source_shortest_path(G, "AICA", cutoff=3)   # 3홉
nx.single_source_shortest_path(G, "AICA", cutoff=5)   # 5홉
nx.single_source_shortest_path(G, "AICA", cutoff=10)  # 10홉
```

#### 홉 수 vs 탐색 범위 (노드당 평균 연결 5개 가정)

| 홉 수 | 탐색 노드 수 | 소요 시간 (10만 트리플) |
|------|------------|---------------------|
| 1홉 | ~5 | < 1ms |
| 2홉 | ~25 | < 1ms |
| 3홉 | ~125 | ~1ms |
| 4홉 | ~625 | ~5ms |
| 5홉 | ~3,125 | ~20ms |
| 6홉 | ~15,000+ | ~100ms+ |

실용적으로 5~6홉까지 문제없으나, **4홉 이상은 관련성이 떨어져 노이즈가 더 많아진다.** RAG에서는 보통 3홉이면 충분.

---

## 3. NetworkX의 정확한 한계점

### 3-1. 메모리 (가장 큰 문제)

NetworkX는 노드/엣지를 **Python dict 객체**로 저장. 오버헤드가 크다.

```
노드 1개 ≈ 300~500 bytes (속성 포함)
엣지 1개 ≈ 200~400 bytes (관계명, chunk_id 등)
```

#### 문서 용량 기준 (마크다운 변환 후)

| 총 문서 용량 | 예상 청크 | 예상 트리플 | NetworkX 메모리 | 판정 |
|-------------|----------|-----------|----------------|------|
| ~10 MB | ~5,000 | ~30,000 | ~20 MB | 여유 |
| ~50 MB | ~25,000 | ~150,000 | ~100 MB | 괜찮음 |
| ~200 MB | ~100,000 | ~600,000 | ~400 MB | 부담 |
| ~500 MB | ~250,000 | ~1,500,000 | **~1 GB** | 한계선 |
| ~1 GB+ | ~500,000 | ~3,000,000+ | **~2 GB+** | Graph DB 필요 |

> 마크다운 기준 용량. 원본 PDF는 이미지 포함으로 훨씬 크지만, 파싱 후 텍스트만 따지면 보통 PDF 용량의 10~30%.

### 3-2. 서버 시작 시간

`triples.json` → NetworkX 로드를 매 서버 기동마다 해야 한다.

| 트리플 수 | 로드 시간 |
|----------|----------|
| 25,000 | ~1초 |
| 250,000 | ~10초 |
| 1,000,000 | ~40~60초 |
| 5,000,000 | 수 분 |

Graph DB는 디스크 기반이라 서버 시작 = 즉시 쿼리 가능.

### 3-3. 영속성 없음

- 인메모리 전용 → 프로세스 죽으면 전부 소멸
- 매번 JSON에서 재구축하거나 pickle로 직렬화해야 함
- 문서 1개 추가할 때도 전체 그래프를 다시 저장해야 함 (incremental update 불편)

### 3-4. 동시성 / 멀티유저

- Python GIL → 단일 스레드 탐색
- 여러 사용자가 동시에 3홉 쿼리 → 순차 처리

### 3-5. 쿼리 최적화 없음

- N홉 탐색 = 순수 BFS/DFS (인덱스 없음)
- 노드 100만 개에서 3홉 탐색 → 최악의 경우 수만 노드 방문
- Neo4j는 네이티브 그래프 스토리지 + 인덱스 → 같은 쿼리가 수십 배 빠름

---

## 4. NetworkX의 포지션

### 공식 정보

- **공식 명칭**: NetworkX (Python 그래프 분석 라이브러리)
- **현재 버전**: v3.6.1 (2025.12 릴리스) / v3.7 개발 중
- **라이선스**: BSD
- **상태**: Production/Stable, 활발히 유지보수 중

### 업계 포지션

> **"프로토타이핑은 NetworkX, 프로덕션은 Neo4j"**

| | NetworkX | Neo4j |
|---|---|---|
| **용도** | 연구/분석/프로토타입 | 프로덕션 서비스 |
| **GraphRAG 트렌드** | 빠른 실험용 | 업계 표준 |
| **벡터 검색** | 없음 | 내장 (코사인 유사도) |
| **LLM 연동** | 직접 구현 | LangChain/LlamaIndex 공식 지원 |

---

## 5. 2025~2026 GraphRAG 트렌드

### 주류 솔루션

1. **Neo4j + GraphRAG** - 사실상 표준. Knowledge Graph RAG 점유율 1위
2. **LightRAG** (EMNLP 2025) - 경량 GraphRAG 프레임워크, 빠르게 부상 중
3. **FalkorDB** - RedisGraph 후속, 경량 대안
4. **Microsoft GraphRAG** - 오픈소스, 커뮤니티 요약 기반

### 주요 성과

- Knowledge Graph + RAG 조합이 **LLM 정확도를 평균 54.2% 향상**
- 구조화된 형식이 모델의 엔티티 간 허위 연결 생성을 방지

### Neo4j 대안 비교

| 솔루션 | 특징 | 적합한 경우 |
|--------|------|------------|
| **Neo4j** | 가장 성숙, Cypher 쿼리, 벡터 내장 | 엔터프라이즈, 대규모 |
| **FalkorDB** | RedisGraph 후속, 경량 | 빠른 응답 필요 |
| **PostgreSQL AGE** | 기존 PG에 그래프 추가 | PG 이미 사용 중일 때 |
| **LightRAG** | RAG 특화 프레임워크 | 빠른 GraphRAG 구축 |

---

## 6. LLM 필요 여부

### NetworkX 자체는 LLM 불필요

LLM이 필요한 건 **트리플 추출 단계**이며, 이는 어떤 그래프 솔루션이든 동일하다.

| 단계 | LLM 필요? | NetworkX | Neo4j |
|------|----------|----------|-------|
| 트리플 추출 (문서 → 관계) | **필요** | 동일 | 동일 |
| 그래프 저장 | 불필요 | dict/메모리 | 디스크/서버 |
| N홉 탐색 | 불필요 | BFS/DFS | Cypher 쿼리 |

트리플 추출에 드는 LLM 비용은 어떤 그래프 솔루션을 쓰든 동일한 **공통 비용**이다.

---

## 7. 결론 및 권장사항

### 이 프로젝트에 대한 판단

| 기준 | NetworkX | Graph DB (Neo4j) |
|------|----------|-------------------|
| 문서 50개 이하 프로토타입 | 충분 | 과도 |
| 문서 수백 개 이상 운영 | 한계 | 적합 |
| 멀티유저 서비스 | 불가 | 필수 |
| incremental 문서 추가 | 불편 | 자연스러움 |

### 권장 방향

회사 문서 다수를 서비스하는 목표를 고려하면, **처음부터 Neo4j로 가는 것이 적합**하다.

로드맵 Phase B-3에 이미 Neo4j가 포함되어 있으며, 이 방향이 2025~2026 GraphRAG 트렌드와 정확히 일치한다.

---

## 참고 자료

- [Neo4j Trends 2025-2026](https://calmops.com/database/neo4j/neo4j-trends/)
- [Top 5 GraphRAG Frameworks](https://www.edenai.co/post/from-rag-to-graphrag-enhancing-retrieval-with-knowledge-graphs)
- [LightRAG - EMNLP 2025](https://github.com/HKUDS/LightRAG)
- [Knowledge Graphs vs RAG 2026](https://atlan.com/know/knowledge-graphs-vs-rag-for-ai/)
- [FalkorDB vs Neo4j](https://www.falkordb.com/blog/best-database-for-knowledge-graphs-falkordb-neo4j/)
- [NetworkX Documentation](https://networkx.org/documentation/stable/index.html)
