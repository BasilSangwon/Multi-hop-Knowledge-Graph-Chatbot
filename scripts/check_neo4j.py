"""Neo4j DB 내용 확인 스크립트."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from neo4j import GraphDatabase
from config.settings import NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD, NEO4J_DATABASE

driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))

with driver.session(database=NEO4J_DATABASE) as s:
    cnt = s.run("MATCH (e:Entity) RETURN count(e) AS c").single()["c"]
    print(f"Entities: {cnt}")
    cnt = s.run("MATCH ()-[r:RELATED]->() RETURN count(r) AS c").single()["c"]
    print(f"Relations: {cnt}")
    cnt = s.run("MATCH (c:Chunk) RETURN count(c) AS c").single()["c"]
    print(f"Chunks: {cnt}")

    print("\n=== Sample Entities (top 20) ===")
    for r in s.run("MATCH (e:Entity) RETURN e.name AS name LIMIT 20"):
        print(f"  {r['name']}")

    print("\n=== Sample Relations (top 10) ===")
    for r in s.run("MATCH (s:Entity)-[r:RELATED]->(o:Entity) RETURN s.name AS s, r.predicate AS p, o.name AS o LIMIT 10"):
        print(f"  {r['s']} --[{r['p']}]--> {r['o']}")

    print("\n=== Source Files ===")
    for r in s.run("MATCH (c:Chunk) RETURN DISTINCT c.source_file AS f LIMIT 10"):
        print(f"  {r['f']}")

    print("\n=== Document nodes ===")
    for r in s.run("MATCH (d:Document) RETURN d.source_file AS f LIMIT 10"):
        print(f"  {r['f']}")

driver.close()
