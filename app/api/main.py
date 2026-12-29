from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.common.config import Settings, get_settings
from app.common.models import (
    IngestTriggerRequest,
    IngestTriggerResponse,
    QueryRequest,
    QueryResponse,
)
from app.common.security import (
    MAX_REQUEST_BODY_BYTES,
    constant_time_equals,
    hash_client_id,
)
from app.common.telemetry import RAG_SECURITY_BLOCKS, setup_telemetry
from app.ingest.producer import publish_dataset
from app.rag.cache import RedisCache
from app.rag.chain import MarvelRAGService
from app.rag.opensearch_store import OpenSearchStore
from app.rag.qdrant_store import QdrantStore

logger = logging.getLogger(__name__)


class MaxBodySizeMiddleware:
    """Reject HTTP request bodies exceeding the configured byte limit (413)."""

    def __init__(self, app: ASGIApp, max_bytes: int = MAX_REQUEST_BODY_BYTES) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        content_length = headers.get(b"content-length")
        if content_length and content_length.isdigit() and int(content_length) > self.max_bytes:
            RAG_SECURITY_BLOCKS.labels(reason="oversized_request").inc()
            await self._reject(send)
            return

        total = 0
        response_started = False

        async def limited_receive() -> Message:
            nonlocal total
            message = await receive()
            if message["type"] == "http.request":
                total += len(message.get("body", b""))
                if total > self.max_bytes:
                    RAG_SECURITY_BLOCKS.labels(reason="oversized_request").inc()
                    raise _BodyTooLarge()
            return message

        async def tracked_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except _BodyTooLarge:
            # The response may already have started; only send a 413 when safe.
            if not response_started:
                await self._reject(send)

    @staticmethod
    async def _reject(send: Send) -> None:
        body = b'{"detail":"Request body too large"}'
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


class _BodyTooLarge(Exception):
    pass


def create_app(
    settings: Settings | None = None,
    cache: RedisCache | None = None,
    qdrant: QdrantStore | None = None,
    opensearch: OpenSearchStore | None = None,
    rag_service: MarvelRAGService | None = None,
) -> FastAPI:
    cfg = settings or get_settings()
    setup_telemetry(cfg.otel_service_name, cfg.otel_exporter_otlp_endpoint)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = cfg
        app.state.cache = cache or RedisCache(cfg)
        app.state.qdrant = qdrant or QdrantStore(cfg)
        app.state.opensearch = opensearch or OpenSearchStore(cfg)
        app.state.rag = rag_service or MarvelRAGService(
            settings=cfg,
            cache=app.state.cache,
            qdrant=app.state.qdrant,
            opensearch=app.state.opensearch,
        )
        yield
        await app.state.cache.close()

    app = FastAPI(title="Marvel Encyclopedia RAG API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(MaxBodySizeMiddleware, max_bytes=cfg.max_request_body_bytes)
    FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz,readyz,metrics")

    @app.exception_handler(TimeoutError)
    async def _timeout_handler(request: Request, exc: TimeoutError) -> JSONResponse:
        logger.warning("Request to downstream dependency timed out on %s", request.url.path)
        return JSONResponse(status_code=504, content={"detail": "Downstream dependency timed out"})

    @app.exception_handler(Exception)
    async def _unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error on %s", request.url.path)
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    def _client_key(request: Request) -> str:
        # Identity is derived from the peer address only; untrusted headers cannot
        # be rotated to bypass rate limits or pollute Redis key space.
        return hash_client_id(request.client.host if request.client else "unknown")

    async def _enforce_rate_limit(request: Request) -> None:
        allowed = await request.app.state.cache.check_rate_limit(_client_key(request))
        if not allowed:
            RAG_SECURITY_BLOCKS.labels(reason="rate_limit").inc()
            raise HTTPException(status_code=429, detail="Rate limit exceeded")

    async def _require_admin(request: Request) -> None:
        await _enforce_rate_limit(request)
        if not cfg.rag_admin_token:
            RAG_SECURITY_BLOCKS.labels(reason="admin_endpoint_disabled").inc()
            raise HTTPException(
                status_code=403,
                detail="Ingestion trigger is disabled: RAG_ADMIN_TOKEN is not configured",
            )
        provided = request.headers.get("x-admin-token", "")
        if not constant_time_equals(cfg.rag_admin_token, provided):
            RAG_SECURITY_BLOCKS.labels(reason="admin_auth_failed").inc()
            logger.warning(
                "Rejected unauthenticated ingestion trigger from %s", _client_key(request)
            )
            raise HTTPException(status_code=401, detail="Unauthorized")

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    async def readyz(request: Request, response: Response) -> dict[str, object]:
        redis_ok = await request.app.state.cache.ping()
        qdrant_ok = request.app.state.qdrant.ping()
        os_ok = request.app.state.opensearch.ping()
        ollama_ok = False
        try:
            async with httpx.AsyncClient(base_url=cfg.ollama_base_url, timeout=3.0) as client:
                r = await client.get("/api/tags")
                ollama_ok = r.status_code == 200
        except Exception:
            ollama_ok = False

        deps = {
            "redis": redis_ok,
            "qdrant": qdrant_ok,
            "opensearch": os_ok,
            "ollama": ollama_ok,
        }
        if not all(deps.values()):
            response.status_code = 503
            return {"status": "degraded", "dependencies": deps}
        return {"status": "ready", "dependencies": deps}

    @app.get("/metrics")
    async def metrics() -> Response:
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.post("/api/v1/query", response_model=QueryResponse)
    async def query_rag(body: QueryRequest, request: Request) -> QueryResponse:
        await _enforce_rate_limit(request)
        return await request.app.state.rag.answer_query(body)

    @app.post("/api/v1/query/stream")
    async def query_rag_stream(body: QueryRequest, request: Request) -> StreamingResponse:
        await _enforce_rate_limit(request)
        return StreamingResponse(
            request.app.state.rag.stream_query(body),
            media_type="text/event-stream",
        )

    @app.post("/api/v1/ingest/trigger", response_model=IngestTriggerResponse, status_code=202)
    async def trigger_ingest(body: IngestTriggerRequest, request: Request) -> IngestTriggerResponse:
        await _require_admin(request)
        if body.source != "local_csv":
            raise HTTPException(
                status_code=400, detail="Only local_csv trigger is enabled in this build"
            )
        version, count = publish_dataset(cfg)
        return IngestTriggerResponse(dataset_version=version, queued_docs=count)

    static_dir = Path(__file__).resolve().parents[1] / "static"
    app.mount("/", StaticFiles(directory=static_dir, html=True), name="frontend")

    return app


app = create_app()
