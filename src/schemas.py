"""Pydantic request/response models for MKG Chatbot API."""
from pydantic import BaseModel


class ChatRequest(BaseModel):
    message: str
    model: str = "gemini-2.0-flash"
    use_cache: bool = True   # 캐싱 사용 여부
    use_cypher: bool = False  # LangChain Cypher 검색 사용 여부
    session_id: str | None = None  # Multi-turn 세션 ID (없으면 단발 질문)


class FeedbackRequest(BaseModel):
    query: str
    answer: str
    model: str
    feedback: str  # "positive" or "negative"
    comment: str = ""


class CypherRequest(BaseModel):
    query: str


class SearchTestRequest(BaseModel):
    query: str
    top_k: int = 10
    use_cypher: bool = False


class QATestRequest(BaseModel):
    model: str = "qwen3.5-35b-dgx"
    question_ids: list[str] | None = None  # None이면 전체 실행


class BuildRequest(BaseModel):
    mode: str = "full"  # "full" | "incremental"
    from_meta: bool = False
    llm_models: list[str] = []
    data_dir: str = "data/markdown"


class GraphExtractRequest(BaseModel):
    graph_model: str = "qwen3-32b"
    data_dir: str = "data/markdown"


class RetryFailedRequest(BaseModel):
    data_dir: str = "data/markdown"
    graph_model: str = "qwen3-vl-32b-dgx"
    chunk_ids: list[str] = []  # 빈 리스트면 자동 감지
