"""MCP (Model Context Protocol) server for the RAG chatbot.

Exposes search capabilities as tools for Claude Desktop, Cursor, etc.
Runs as a standalone process — not inside the FastAPI server.

Usage:
    python -m src.mcp_server
"""
from __future__ import annotations

import json
import sys
import os

# Ensure project root is on sys.path so "src.*" / "config.*" imports work
# when running as `python -m src.mcp_server` from the project root.
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from mcp.server.fastmcp import FastMCP

from src.ingestion.indexer import get_collection
from src.search.keyword_search import KeywordSearchEngine
from src.search.vector_search import VectorSearchEngine
from src.search.hybrid_fusion import HybridSearchEngine
from src.ingestion.metadata_store import load_mechanical_metadata

# ---------------------------------------------------------------------------
# MCP Server
# ---------------------------------------------------------------------------

mcp = FastMCP(
    name="mkg-chatbot",
    instructions=(
        "RAG chatbot search server. "
        "Use search_documents to find relevant document chunks, "
        "and get_document_metadata to inspect chunk-level metadata."
    ),
)

# ---------------------------------------------------------------------------
# Initialise search engines (runs once on process startup)
# ---------------------------------------------------------------------------

print("MCP Server: Initializing search engines...")
collection = get_collection("documents")
all_docs = collection.get(include=["documents", "metadatas"])

keyword_engine = KeywordSearchEngine()
docs_for_bm25 = [
    {"chunk_id": id_, "content": doc, "metadata": meta}
    for id_, doc, meta in zip(
        all_docs["ids"], all_docs["documents"], all_docs["metadatas"]
    )
]
if docs_for_bm25:
    keyword_engine.build_index(docs_for_bm25)

vector_engine = VectorSearchEngine(collection_name="documents")
hybrid_engine = HybridSearchEngine(keyword_engine, vector_engine)

# Pre-load mechanical metadata for the metadata tool
mechanical_metadata: dict[str, dict] = load_mechanical_metadata()

print(f"MCP Server: Ready  ({len(docs_for_bm25)} chunks indexed)")

# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@mcp.tool()
def search_documents(query: str, top_k: int = 5) -> str:
    """Search the document knowledge base using hybrid keyword + vector search.

    Args:
        query: Natural-language search query (Korean or English).
        top_k: Number of results to return (default 5).

    Returns:
        Formatted search results with chunk ID, score, header path, and
        a content snippet for each match.
    """
    results = hybrid_engine.search(query=query, top_k=top_k, mode="basic")

    if not results:
        return "No results found."

    lines: list[str] = []
    for i, r in enumerate(results, 1):
        header = r.metadata.get("header_path", "N/A")
        source = r.metadata.get("source_file", "N/A")
        snippet = r.content[:500].replace("\n", " ")
        lines.append(
            f"[{i}] chunk_id: {r.chunk_id}\n"
            f"    score: {r.score:.4f} "
            f"(keyword={r.keyword_score:.4f}, vector={r.vector_score:.4f})\n"
            f"    header: {header}\n"
            f"    source: {source}\n"
            f"    content: {snippet}\n"
        )

    return "\n".join(lines)


@mcp.tool()
def get_document_metadata(chunk_id: str) -> str:
    """Retrieve rich metadata for a specific document chunk.

    Loads metadata from the mechanical.json sidecar file.

    Args:
        chunk_id: The chunk identifier (e.g. returned by search_documents).

    Returns:
        JSON-formatted metadata for the chunk, or an error message if not
        found.
    """
    meta = mechanical_metadata.get(chunk_id)
    if meta is None:
        return f"No metadata found for chunk_id: {chunk_id}"
    return json.dumps(meta, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    mcp.run()
