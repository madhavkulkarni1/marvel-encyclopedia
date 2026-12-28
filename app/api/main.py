from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.common.config import Settings, get_settings
from app.common.models import (
    IngestTriggerRequest,
    IngestTriggerResponse,
    QueryRequest,
    QueryResponse,
)
from app.common.telemetry import setup_telemetry
from app.ingest.producer import publish_dataset
from app.rag.cache import RedisCache
from app.rag.chain import MarvelRAGService
from app.rag.opensearch_store import OpenSearchStore
from app.rag.qdrant_store import QdrantStore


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
    FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz,readyz,metrics")

    async def _enforce_rate_limit(request: Request) -> None:
        client_id = request.headers.get("x-api-key") or (
            request.client.host if request.client else "unknown"
        )
        allowed = await request.app.state.cache.check_rate_limit(client_id)
        if not allowed:
            raise HTTPException(status_code=429, detail="Rate limit exceeded")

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
    async def trigger_ingest(body: IngestTriggerRequest) -> IngestTriggerResponse:
        if body.source != "local_csv":
            raise HTTPException(
                status_code=400, detail="Only local_csv trigger is enabled in this build"
            )
        version, count = publish_dataset(cfg)
        return IngestTriggerResponse(dataset_version=version, queued_docs=count)

    return app


app = create_app()
