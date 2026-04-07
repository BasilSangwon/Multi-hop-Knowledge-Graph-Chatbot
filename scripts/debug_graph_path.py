"""Graph 경로 탐색 디버그."""
import sys
sys.path.insert(0, ".")

from src.search.graph_search import GraphSearchEngine
from config.settings import GRAPH_MAX_HOPS

engine = GraphSearchEngine()
if not engine.available:
    print("Neo4j 연결 실패")
    sys.exit(1)

print(f"GRAPH_MAX_HOPS: {GRAPH_MAX_HOPS}")
print()

def check_path(label, entities, target_chunk):
    results = engine.search_entities(entities, max_hops=GRAPH_MAX_HOPS)
    found = next((r for r in results if target_chunk in r.chunk_id), None)
    rank = next((i+1 for i, r in enumerate(results) if target_chunk in r.chunk_id), None)
    print(f"[{label}] entities={entities}")
    print(f"  → {target_chunk} 순위: {rank if rank else f'TOP{len(results)} 밖'} / 총 {len(results)}개")
    if found:
        print(f"  → score={found.score:.4f}, path={found.path}")
    for i, r in enumerate(results[:5]):
        mark = " <<<" if target_chunk in r.chunk_id else ""
        print(f"    {i+1}. [{r.score:.4f}] {r.chunk_id[-15:]}{mark}")
    print()

# 4홉-003: 광주광역시 → AICA → 빌링시스템 → SFR-004 → 21.5월 → meta_29
check_path("4hop-003 광주광역시", ["광주광역시"], "meta_29")
check_path("4hop-003 AICA", ["AICA"], "meta_29")

# 5홉-005: NHN클라우드 → 모니터링 → 빌링시스템 → 요구사항합계 → 46 → meta_21
check_path("5hop-005 NHN클라우드", ["NHN클라우드"], "meta_21")
check_path("5hop-005 빌링시스템", ["빌링시스템"], "meta_21")
check_path("5hop-005 모니터링", ["모니터링"], "meta_21")

# 엔티티 관계 확인
print("=== 광주광역시 직접 관계 ===")
for r in engine.get_entity_relations("광주광역시"):
    print(f"  {r['from']} --[{r['relation']}]--> {r['to']}")

print("\n=== NHN클라우드 직접 관계 ===")
for r in engine.get_entity_relations("NHN클라우드"):
    print(f"  {r['from']} --[{r['relation']}]--> {r['to']}")

engine.close()
