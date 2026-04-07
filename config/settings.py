import os
from dotenv import load_dotenv

load_dotenv(override=True)

# ──────────────────────────────────────────────
# API Keys
# ──────────────────────────────────────────────
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "")

# ──────────────────────────────────────────────
# LLM 모델 정의 & 토큰 단가 (USD per 1M tokens)
# ──────────────────────────────────────────────
MODEL_CONFIGS = {
    # OpenAI (via OpenRouter)
    "gpt-4o": {
        "provider": "openrouter",
        "model_id": "openai/gpt-4o",
        "input_cost_per_1m": 2.50,
        "output_cost_per_1m": 10.00,
    },
    "gpt-4o-mini": {
        "provider": "openrouter",
        "model_id": "openai/gpt-4o-mini",
        "input_cost_per_1m": 0.15,
        "output_cost_per_1m": 0.60,
    },
    # Anthropic (via OpenRouter)
    "claude-sonnet": {
        "provider": "openrouter",
        "model_id": "anthropic/claude-sonnet-4",
        "input_cost_per_1m": 3.00,
        "output_cost_per_1m": 15.00,
    },
    "claude-haiku": {
        "provider": "openrouter",
        "model_id": "anthropic/claude-haiku-4",
        "input_cost_per_1m": 0.80,
        "output_cost_per_1m": 4.00,
    },
    # Google (직접 API)
    # Google (via OpenRouter)
    "gemini-2.0-flash": {
        "provider": "openrouter",
        "model_id": "google/gemini-2.0-flash-001",
        "input_cost_per_1m": 0.10,
        "output_cost_per_1m": 0.40,
    },
    "gemini-2.0-flash-lite": {
        "provider": "openrouter",
        "model_id": "google/gemini-2.0-flash-lite-001",
        "input_cost_per_1m": 0.075,
        "output_cost_per_1m": 0.30,
    },
    # Qwen3 (via OpenRouter Free)
    # OpenRouter Qwen3-32B (API)
    "qwen3-32b": {
        "provider": "openrouter",
        "model_id": "qwen/qwen3-32b",
        "input_cost_per_1m": 0.08,
        "output_cost_per_1m": 0.24,
    },
    # DGX vLLM Qwen3-VL-32B (직접 연결)
    "qwen3-vl-32b-dgx": {
        "provider": "openrouter",  # OpenAI-compatible API
        "model_id": "Qwen3-VL-32B-Instruct-NVFP4",
        "input_cost_per_1m": 0.0,
        "output_cost_per_1m": 0.0,
        "api_base": os.getenv("VLLM_BASE_URL", ""),
        "max_context_tokens": 16384,  # vLLM --max-model-len 16384
    },
    # DGX vLLM Qwen3.5-35B-A3B (MoE, SSH 터널 3004 포트)
    "qwen3.5-35b-dgx": {
        "provider": "openrouter",  # OpenAI-compatible API
        "model_id": "Qwen/Qwen3.5-35B-A3B",
        "input_cost_per_1m": 0.0,
        "output_cost_per_1m": 0.0,
        "api_base": os.getenv("VLLM_BASE_URL", ""),
        "max_context_tokens": 16384,
    },
}

# ──────────────────────────────────────────────
# Embedding 설정 (로컬 HuggingFace 모델 - 한국어 최적화)
# ──────────────────────────────────────────────
EMBEDDING_MODEL = "intfloat/multilingual-e5-large"  # 한국어 포함 다국어 최적화
EMBEDDING_PROVIDER = "huggingface"  # "huggingface" or "openrouter"

# Legacy (OpenRouter 사용 시)
EMBEDDING_API_BASE = "https://openrouter.ai/api/v1"

# ──────────────────────────────────────────────
# 데이터 디렉토리
# ──────────────────────────────────────────────
DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")

# ──────────────────────────────────────────────
# ChromaDB 설정
# ──────────────────────────────────────────────
CHROMA_PERSIST_DIR = os.path.join(DATA_DIR, "chroma_db")

# ──────────────────────────────────────────────
# 청킹 설정
# ──────────────────────────────────────────────
CHUNK_MAX_TOKENS = 512
CHUNK_OVERLAP_TOKENS = 50
CHUNK_MAX_CHARS = 2000  # 4000 → 2000: Vector 검색 정확도 향상

# ──────────────────────────────────────────────
# Neo4j 설정
# ──────────────────────────────────────────────
NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "password")
NEO4J_DATABASE = os.getenv("NEO4J_DATABASE", "neo4j")

# ──────────────────────────────────────────────
# 검색 설정
# ──────────────────────────────────────────────
SEARCH_TOP_K = int(os.getenv("SEARCH_TOP_K", "10"))

# MVC (Minimum Viable Context): rerank_score 이 값 미만인 청크는 컨텍스트에서 제외
# Cross-encoder logit 기준 (보통 -10 ~ +10 범위)
CONTEXT_RERANK_MIN_SCORE = float(os.getenv("CONTEXT_RERANK_MIN_SCORE", "-2.0"))
# 최소 보장 청크 수 (필터링 후에도 이 수만큼은 유지)
CONTEXT_MIN_CHUNKS = int(os.getenv("CONTEXT_MIN_CHUNKS", "3"))
HYBRID_KEYWORD_WEIGHT = float(os.getenv("HYBRID_KEYWORD_WEIGHT", "0.5"))  # 0.7→0.5: BM25 과잉 가중 완화 (Vector가 의미적으로 정확해도 BM25 rank에 밀리는 문제)
HYBRID_VECTOR_WEIGHT = float(os.getenv("HYBRID_VECTOR_WEIGHT", "0.5"))    # 0.3→0.5: Vector 의미 검색 비중 강화
HYBRID_GRAPH_WEIGHT = float(os.getenv("HYBRID_GRAPH_WEIGHT", "0.2"))  # 3-way RRF (0.05→0.2: Graph 0홉 도입으로 정확도 향상, 비중 복원)
GRAPH_MAX_HOPS = max(1, min(5, int(os.getenv("GRAPH_MAX_HOPS", "5"))))  # 기본 5홉, 범위 1~5 clamp

# LangChain Graph Cypher (자연어 → Cypher 생성)
GRAPH_CYPHER_ENABLED = os.getenv("GRAPH_CYPHER_ENABLED", "true").lower() == "true"
GRAPH_CYPHER_MODEL = os.getenv("GRAPH_CYPHER_MODEL", "qwen3-32b")  # NL→Cypher LLM
GRAPH_CYPHER_MAX_HOPS = int(os.getenv("GRAPH_CYPHER_MAX_HOPS", "5"))     # Cypher 최대 홉

# ──────────────────────────────────────────────
# 벤치마크 설정
# ──────────────────────────────────────────────
BENCHMARK_RESULTS_DIR = os.path.join(DATA_DIR, "benchmark_results")

# ──────────────────────────────────────────────
# 시작 시 필수 환경변수 경고
# ──────────────────────────────────────────────
import warnings as _warnings

_online_mode = bool(OPENROUTER_API_KEY or GOOGLE_API_KEY)
_local_mode = bool(os.getenv("VLLM_BASE_URL"))

if not _online_mode and not _local_mode:
    _warnings.warn(
        "No LLM API configured. Set OPENROUTER_API_KEY, GOOGLE_API_KEY, or VLLM_BASE_URL in .env",
        RuntimeWarning,
        stacklevel=2,
    )
