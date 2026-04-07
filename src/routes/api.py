"""기본 API 라우트: /, feedback, cache, graph, restart."""
import os
import json
import time

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse

from src.schemas import FeedbackRequest, CypherRequest
from src.dependencies import get_templates, get_graph_engine, get_feedback_file
from src.cache import get_cache
from src.admin.task_manager import get_task_manager

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
async def read_root(request: Request):
    templates = get_templates()
    return templates.TemplateResponse("index.html", {"request": request})


@router.post("/api/feedback")
async def feedback_endpoint(request: FeedbackRequest):
    """사용자 피드백 저장."""
    try:
        feedback_file = get_feedback_file()
        feedback_data = json.loads(feedback_file.read_text(encoding="utf-8"))
        feedback_data.append({
            "query": request.query,
            "answer": request.answer[:500],
            "model": request.model,
            "feedback": request.feedback,
            "comment": request.comment,
            "timestamp": time.time(),
        })
        feedback_file.write_text(json.dumps(feedback_data, ensure_ascii=False, indent=2), encoding="utf-8")
        return JSONResponse({"status": "ok", "total_feedback": len(feedback_data)})
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


@router.get("/api/cache/stats")
async def cache_stats():
    """캐시 통계 조회."""
    cache = get_cache()
    return JSONResponse(cache.stats())


@router.delete("/api/cache")
async def clear_cache():
    """캐시 초기화."""
    cache = get_cache()
    count = cache.clear()
    return JSONResponse({"status": "ok", "cleared": count})


@router.get("/api/graph/health")
async def graph_health():
    """Neo4j Graph DB 상태 확인."""
    graph_engine = get_graph_engine()
    return JSONResponse(graph_engine.health_check())


@router.post("/api/graph/cypher")
async def graph_cypher(request: CypherRequest):
    """자연어 → Cypher 검색 테스트 (디버깅용)."""
    graph_engine = get_graph_engine()
    if not graph_engine.cypher_available:
        return JSONResponse(
            {"error": "LangChain Cypher search not available"},
            status_code=503,
        )
    result = graph_engine.search_cypher_raw(request.query)
    return JSONResponse(result)


@router.get("/api/graph/schema")
async def graph_schema():
    """Neo4j 그래프 스키마 조회."""
    graph_engine = get_graph_engine()
    schema = graph_engine.get_graph_schema()
    return JSONResponse({"schema": schema})


@router.post("/api/restart")
async def restart_server():
    """서버 프로세스 재시작. 자식 프로세스를 먼저 정리한 후 종료."""
    import signal
    tm = get_task_manager()
    tm.cleanup()
    os.kill(os.getpid(), signal.SIGTERM)
    return JSONResponse({"status": "restarting"})
