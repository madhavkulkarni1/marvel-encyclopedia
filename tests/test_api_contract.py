from __future__ import annotations

from fastapi.testclient import TestClient

from app.api.main import create_app
from app.common.config import Settings
from app.common.models import Citation, QueryFilters, QueryRequest, QueryResponse


class _FakeCache:
    def __init__(self, allow_rate_limit: bool = True) -> None:
        self.allow_rate_limit = allow_rate_limit
        self.responses: dict[str, QueryResponse] = {}

    async def close(self) -> None:
        return None

    async def ping(self) -> bool:
        return True

    async def check_rate_limit(self, client_id: str) -> bool:
        return self.allow_rate_limit

    async def get_response(
        self, query: str, filters: QueryFilters | None, top_k: int
    ) -> QueryResponse | None:
        return self.responses.get(query)

    async def set_response(
        self, query: str, filters: QueryFilters | None, top_k: int, resp: QueryResponse
    ) -> None:
        self.responses[query] = resp


class _FakeBackend:
    def __init__(self, ok: bool = True) -> None:
        self.ok = ok

    def ping(self) -> bool:
        return self.ok


class _FakeRAGService:
    def __init__(self, cache: _FakeCache) -> None:
        self.cache = cache

    async def answer_query(self, req: QueryRequest) -> QueryResponse:
        cached = await self.cache.get_response(req.query, req.filters, req.top_k)
        if cached:
            cached.cache_hit = True
            return cached
        resp = QueryResponse(
            answer="Lionel Atwill played Cyrus Maldor [Captain America (1944)].",
            citations=[
                Citation(
                    doc_id="abc123",
                    title="Captain America",
                    year=1944,
                    doc_type="cast_roster",
                    score=0.032,
                    source="qdrant,opensearch",
                )
            ],
            cache_hit=False,
            typo_corrected=True,
            trace_id="0" * 32,
            latency_ms=12.5,
        )
        await self.cache.set_response(req.query, req.filters, req.top_k, resp.model_copy())
        return resp


def test_health_metrics_and_query_cache_flow() -> None:
    cache = _FakeCache()
    app = create_app(
        settings=Settings(),
        cache=cache,  # type: ignore[arg-type]
        qdrant=_FakeBackend(True),  # type: ignore[arg-type]
        opensearch=_FakeBackend(True),  # type: ignore[arg-type]
        rag_service=_FakeRAGService(cache),  # type: ignore[arg-type]
    )
    with TestClient(app) as client:
        assert client.get("/healthz").json() == {"status": "ok"}

        metrics = client.get("/metrics")
        assert metrics.status_code == 200
        assert "rag_request_duration_seconds" in metrics.text

        r1 = client.post("/api/v1/query", json={"query": "Who played Cyrus Maldor?"})
        assert r1.status_code == 200
        assert r1.json()["cache_hit"] is False
        assert r1.json()["citations"][0]["title"] == "Captain America"

        r2 = client.post("/api/v1/query", json={"query": "Who played Cyrus Maldor?"})
        assert r2.status_code == 200
        assert r2.json()["cache_hit"] is True


def test_rate_limit_returns_429() -> None:
    cache = _FakeCache(allow_rate_limit=False)
    app = create_app(
        settings=Settings(),
        cache=cache,  # type: ignore[arg-type]
        qdrant=_FakeBackend(True),  # type: ignore[arg-type]
        opensearch=_FakeBackend(True),  # type: ignore[arg-type]
        rag_service=_FakeRAGService(cache),  # type: ignore[arg-type]
    )
    with TestClient(app) as client:
        r = client.post("/api/v1/query", json={"query": "Iron Man"})
        assert r.status_code == 429


def test_frontend_homepage_is_served() -> None:
    cache = _FakeCache()
    app = create_app(
        settings=Settings(),
        cache=cache,  # type: ignore[arg-type]
        qdrant=_FakeBackend(True),  # type: ignore[arg-type]
        opensearch=_FakeBackend(True),  # type: ignore[arg-type]
        rag_service=_FakeRAGService(cache),  # type: ignore[arg-type]
    )
    with TestClient(app) as client:
        response = client.get("/")
        assert response.status_code == 200
        assert "Marvel Encyclopedia" in response.text
        assert 'id="askForm"' in response.text
