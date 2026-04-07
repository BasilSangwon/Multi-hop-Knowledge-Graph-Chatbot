"""MKG Chatbot — FastAPI 진입점."""
import os
import logging
import uvicorn
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from src.dependencies import initialize as _init_deps, get_base_dir
from src.admin.task_manager import get_task_manager, TaskManager

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: 고아 프로세스 정리
    TaskManager.cleanup_orphans()
    logger.info("Server started — orphan cleanup done")
    try:
        yield
    finally:
        # Shutdown: 실행 중인 태스크 정리
        try:
            tm = get_task_manager()
            tm.cleanup()
            logger.info("Server shutdown — task cleanup done")
        except Exception as e:
            logger.warning("Shutdown cleanup error (safe to ignore): %s", e)


app = FastAPI(title="MKG Chatbot", lifespan=lifespan)

# Initialize all engines and global state
_init_deps()

# Mount static files
static_dir = os.path.join(get_base_dir(), "static")
if os.path.isdir(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

# Register route modules
from src.routes.api import router as api_router
from src.routes.chat import router as chat_router
from src.routes.admin import router as admin_router
app.include_router(api_router)
app.include_router(chat_router)
app.include_router(admin_router)


if __name__ == "__main__":
    uvicorn.run("src.server:app", host="0.0.0.0", port=8090, reload=True)
