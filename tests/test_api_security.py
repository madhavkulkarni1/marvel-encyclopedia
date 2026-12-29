from __future__ import annotations

from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api.main import create_app
from app.common.config import Settings
from tests.security_helpers import StubCache, make_rag_service

ADMIN_TOKEN = "test-only-admin-token"


def _client(cache: StubCache | None = None, token: str = ADMIN_TOKEN) -> TestClient:
    cache = cache or StubCache()
    service, _, _ = make_rag_service("Lionel Atwill [Captain America (1944)].")
    app = create_app(
        settings=Settings(rag_admin_token=token),
        cache=cache,  # type: ignore[arg-type]
        rag_service=service,  # type: ignore[arg-type]
    )
    return TestClient(app)


def test_ingest_trigger_requires_admin_token() -> None:
    with _client() as client:
        no_token = client.post("/api/v1/ingest/trigger", json={"source": "local_csv"})
        assert no_token.status_code == 401
        assert (
            client.post(
                "/api/v1/ingest/trigger",
                json={"source": "local_csv"},
                headers={"X-Admin-Token": "wrong-token"},
            ).status_code
            == 401
        )
        with patch("app.api.main.publish_dataset", return_value=("v-afa1c6a12089", 276)):
            ok = client.post(
                "/api/v1/ingest/trigger",
                json={"source": "local_csv"},
                headers={"X-Admin-Token": ADMIN_TOKEN},
            )
        assert ok.status_code == 202
        assert ok.json() == {"dataset_version": "v-afa1c6a12089", "queued_docs": 276}


def test_ingest_trigger_disabled_when_no_token_configured() -> None:
    with _client(token="") as client:
        r = client.post("/api/v1/ingest/trigger", json={"source": "local_csv"})
        assert r.status_code == 403
        assert "RAG_ADMIN_TOKEN" in r.json()["detail"]


def test_request_schema_validation_and_body_size_limit() -> None:
    with _client() as client:
        assert client.post("/api/v1/query", json={"query": ""}).status_code == 422
        assert client.post("/api/v1/query", json={"query": "A" * 1001}).status_code == 422
        assert client.post("/api/v1/query", json={"query": "bad\x00query"}).status_code == 422
        assert (
            client.post("/api/v1/query", json={"query": "Iron Man", "top_k": 0}).status_code == 422
        )
        assert (
            client.post("/api/v1/query", json={"query": "Iron Man", "top_k": 99}).status_code == 422
        )
        assert (
            client.post(
                "/api/v1/query",
                json={"query": "Iron Man", "filters": {"doc_type": "system_prompt"}},
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/v1/query",
                json={"query": "Iron Man", "filters": {"year": 99999}},
            ).status_code
            == 422
        )
        oversized = client.post(
            "/api/v1/query",
            json={"query": "Iron Man", "padding": "A" * 20000},
        )
        assert oversized.status_code == 413


def test_rate_limit_cannot_be_bypassed_via_x_api_key_rotation() -> None:
    cache = StubCache()
    cache.rate_limit_allowed = False
    with _client(cache=cache) as client:
        for key in ("attacker-1", "attacker-2", "attacker-3"):
            r = client.post(
                "/api/v1/query",
                json={"query": "Iron Man"},
                headers={"x-api-key": key},
            )
            assert r.status_code == 429
    assert len(set(cache.rate_limit_calls)) == 1  # bound to peer address, not header


def test_no_cors_headers_by_default() -> None:
    with _client() as client:
        r = client.post(
            "/api/v1/query",
            json={"query": "Iron Man"},
            headers={"Origin": "https://evil.example"},
        )
        assert r.status_code == 200
        assert "access-control-allow-origin" not in r.headers


def test_unhandled_errors_do_not_leak_internal_details() -> None:
    service, _, _ = make_rag_service("Lionel Atwill [Captain America (1944)].")

    async def _boom(req: object) -> None:
        raise RuntimeError("database password=hunter2 in traceback")

    service.answer_query = _boom  # type: ignore[method-assign]
    app = create_app(
        settings=Settings(rag_admin_token=ADMIN_TOKEN),
        cache=StubCache(),  # type: ignore[arg-type]
        rag_service=service,  # type: ignore[arg-type]
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        r = client.post("/api/v1/query", json={"query": "Iron Man"})
        assert r.status_code == 500
        assert r.json() == {"detail": "Internal server error"}
        assert "hunter2" not in r.text
