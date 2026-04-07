"""수동으로 추가한 브리지 트리플을 Neo4j에 적재."""
import sys, json
sys.path.insert(0, ".")

from src.search.graph_search import GraphSearchEngine

engine = GraphSearchEngine()
if not engine.available:
    print("Neo4j 연결 실패")
    sys.exit(1)

print("Neo4j 연결 OK")

with open("data/metadata/graph/triples.json", encoding="utf-8") as f:
    data = json.load(f)

cnt = len(data["triples"])
print(f"트리플 {cnt}개, 엔티티 {len(data['entities'])}개 적재 중...")
engine.load_triples(data)
print("적재 완료")

h = engine.health_check()
print(f"Neo4j: entities={h['entities']}, relations={h['relations']}, chunks={h['chunks']}")
engine.close()
