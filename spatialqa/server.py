"""FastAPI server — /chat endpoint with SSE streaming support."""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
from queue import Queue, Empty
from typing import Any

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from spatialqa.agent import run_agent, run_agent_stream
from spatialqa.session import SessionManager

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# API Key authentication
# ---------------------------------------------------------------------------
_API_KEY = os.getenv("SPATIALQA_API_KEY", "")

# Paths that don't require authentication
_PUBLIC_PATHS = frozenset({"/", "/health", "/favicon.ico", "/docs", "/openapi.json", "/redoc"})


def _verify_api_key(request: Request) -> bool:
    """Check Bearer token from Authorization header."""
    if not _API_KEY:
        return True  # No key configured → auth disabled (local dev)
    auth = request.headers.get("authorization", "")
    if auth.startswith("Bearer "):
        token = auth[7:]
        return hmac.compare_digest(token, _API_KEY)
    return False

app = FastAPI(
    title="SpatialQA",
    description="城市级空间数据智能问答系统 AI 核心引擎",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    """Reject unauthenticated requests to protected endpoints."""
    path = request.url.path
    # Static assets served by StaticFiles mount are under /static/
    if path in _PUBLIC_PATHS or path.startswith("/static"):
        return await call_next(request)
    if not _verify_api_key(request):
        return JSONResponse({"detail": "Invalid or missing API key"}, status_code=401)
    return await call_next(request)

session_mgr = SessionManager()


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------

class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None
    stream: bool = False


class ChatResponse(BaseModel):
    answer: str
    chart_option: dict[str, Any] | None = None
    geojson: dict[str, Any] | None = None
    scene_control: list[dict[str, Any]] = []
    ui_actions: dict[str, Any] | None = None  # FeiDu protocol
    session_id: str = ""
    tool_calls: list[dict[str, Any]] = []
    tool_results: list[dict[str, Any]] = []
    thinking_trace: list[dict[str, Any]] = []


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.get("/")
async def root():
    """Serve the Demo chat UI."""
    from pathlib import Path
    html = Path(__file__).parent / "static" / "index.html"
    if html.exists():
        return FileResponse(html)
    return {"service": "SpatialQA", "version": "0.1.0", "status": "running"}


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    """Main chat endpoint — synchronous mode.

    Accepts natural language question, returns structured response
    with answer, chart, GeoJSON, and 3D scene control instructions.
    """
    session = session_mgr.get_or_create(req.session_id)
    logger.info("Chat [%s]: %s", session.session_id, req.message[:100])

    if req.stream:
        return EventSourceResponse(_stream_response(req.message, session))

    result = run_agent(req.message, session)

    return ChatResponse(
        answer=result["answer"],
        chart_option=result.get("chart_option"),
        geojson=result.get("geojson"),
        scene_control=result.get("scene_control", []),
        ui_actions=result.get("ui_actions"),
        session_id=result["session_id"],
        tool_calls=result.get("tool_calls", []),
        tool_results=result.get("tool_results", []),
        thinking_trace=result.get("thinking_trace", []),
    )


async def _stream_response(message: str, session):
    """SSE streaming response.

    Uses run_in_executor to run the synchronous agent generator in a
    thread pool, preventing LLM blocking calls from stalling the event loop.
    Events are forwarded to the async generator via a thread-safe Queue.
    """
    q: Queue = Queue()
    _SENTINEL = object()
    loop = asyncio.get_event_loop()
    notify = asyncio.Event()

    def _producer():
        try:
            for item in run_agent_stream(message, session):
                q.put(item)
                loop.call_soon_threadsafe(notify.set)
        except Exception as exc:
            q.put(exc)
            loop.call_soon_threadsafe(notify.set)
        finally:
            q.put(_SENTINEL)
            loop.call_soon_threadsafe(notify.set)

    loop.run_in_executor(None, _producer)

    while True:
        await notify.wait()
        notify.clear()
        while not q.empty():
            item = q.get_nowait()

            if item is _SENTINEL:
                return
            if isinstance(item, Exception):
                yield {"event": "error", "data": json.dumps({"error": str(item)})}
                return

            event = item.get("event", "message")
            payload = item.get("data")
            if event == "answer":
                yield {"event": "answer", "data": payload or ""}
            else:
                yield {"event": event, "data": json.dumps(payload, ensure_ascii=False, default=str)}


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    import uvicorn
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8000"))
    # reload 会 fork 子进程，与 debugpy 冲突 → 调试时设 SPATIALQA_RELOAD=0
    src_dir = os.path.dirname(os.path.abspath(__file__))
    reload = os.getenv("SPATIALQA_RELOAD", "1").lower() not in ("0", "false", "no")
    uvicorn.run(
        "spatialqa.server:app",
        host=host,
        port=port,
        reload=reload,
        reload_dirs=[src_dir] if reload else None,
    )


if __name__ == "__main__":
    main()
