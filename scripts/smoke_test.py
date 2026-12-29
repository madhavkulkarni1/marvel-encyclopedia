
#!/usr/bin/env python3
"""Phase 2 end-to-end smoke test: readiness, ingestion, typo query, cache hit, metrics, Jaeger."""
from __future__ import annotations

import os
import sys
import time
import uuid

import httpx

API_URL = os.getenv("RAG_API_URL", "http://localhost:8001")
QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")
OPENSEARCH_URL = os.getenv("OPENSEARCH_URL", "http://localhost:9200")
JAEGER_URL = os.getenv("JAEGER_URL", "http://localhost:16686")
RAG_ADMIN_TOKEN = os.getenv("RAG_ADMIN_TOKEN", "")


def wait_ready(client: httpx.Client, timeout_sec: int = 90) -> None:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            r = client.get(f"{API_URL}/readyz")
            if r.status_code == 200:
                print("[OK] /readyz:", r.json())
                return
            print("[WAIT] /readyz:", r.status_code, r.text)
        except Exception as exc:
            print("[WAIT] /readyz error:", exc)
        time.sleep(3)
    raise RuntimeError("RAG API did not become ready in time")


def wait_indexed(
    client: httpx.Client, min_docs: int = 276, timeout_sec: int = 180
) -> None:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        q_cnt = client.get(
            f"{QDRANT_URL}/collections/marvel_catalog_v1"
        ).json()["result"]["points_count"]

        os_cnt = client.get(
            f"{OPENSEARCH_URL}/marvel_catalog_v1/_count"
        ).json()["count"]

        print(f"[INDEX] qdrant_points={q_cnt}, opensearch_docs={os_cnt}")

        if q_cnt >= min_docs and os_cnt >= min_docs:
            print(f"[OK] Both stores indexed >= {min_docs} docs")
            return

        time.sleep(3)

    raise RuntimeError("Timed out waiting for Kafka consumer to index documents")


def main() -> int:
    with httpx.Client(timeout=180.0) as client:
        wait_ready(client)

        print("[STEP] Triggering CSV ingestion via Kafka...")
        if not RAG_ADMIN_TOKEN:
            raise RuntimeError(
                "Set RAG_ADMIN_TOKEN in the environment before running the smoke test."
            )
        trig = client.post(
            f"{API_URL}/api/v1/ingest/trigger",
            json={"source": "local_csv"},
            headers={"X-Admin-Token": RAG_ADMIN_TOKEN},
        )
        trig.raise_for_status()
        trig_data = trig.json()
        print("[OK] Triggered:", trig_data)

        wait_indexed(client, min_docs=trig_data["queued_docs"])

        # Refresh OpenSearch so newly indexed docs are immediately searchable.
        client.post(
            f"{OPENSEARCH_URL}/marvel_catalog_v1/_refresh"
        ).raise_for_status()

        # A unique suffix isolates this run from older Redis response-cache entries.
        typo_query = (
            f"Who played Cyris Maldro in Captian Amreica 1944? "
            f"[smoke-test-{uuid.uuid4().hex}]"
        )

        print(f"[STEP] Sending typo query: {typo_query!r}")
        r1 = client.post(
            f"{API_URL}/api/v1/query",
            json={"query": typo_query, "top_k": 5},
        )
        r1.raise_for_status()
        d1 = r1.json()

        print(
            f"[OK] Query 1 (cache_hit={d1['cache_hit']}, "
            f"typo_corrected={d1['typo_corrected']}, "
            f"latency_ms={d1['latency_ms']}, trace_id={d1['trace_id']})"
        )
        print("     Answer:", d1["answer"])
        print(
            "     Citations:",
            [
                (c["title"], c["year"], c["doc_type"], c["source"])
                for c in d1["citations"]
            ],
        )

        assert d1["cache_hit"] is False, (
            "Expected first request to miss the response cache."
        )
        assert "atwill" in d1["answer"].lower(), (
            f"Expected Lionel Atwill in answer: {d1['answer']}"
        )

        print("[STEP] Re-running identical query to verify Redis cache hit...")
        r2 = client.post(
            f"{API_URL}/api/v1/query",
            json={"query": typo_query, "top_k": 5},
        )
        r2.raise_for_status()
        d2 = r2.json()

        print(
            f"[OK] Query 2 (cache_hit={d2['cache_hit']}, "
            f"latency_ms={d2['latency_ms']})"
        )
        assert d2["cache_hit"] is True, (
            "Expected second identical request to hit the response cache."
        )

        print("[STEP] Checking Prometheus /metrics...")
        metrics_resp = client.get(f"{API_URL}/metrics")
        metrics_resp.raise_for_status()
        assert "rag_request_duration_seconds" in metrics_resp.text
        assert "rag_cache_requests_total" in metrics_resp.text
        print("[OK] Prometheus /metrics verified")

        print("[STEP] Checking Jaeger traces for marvel-rag-api...")
        time.sleep(3)

        traces_resp = client.get(
            f"{JAEGER_URL}/api/traces",
            params={"service": "marvel-rag-api", "limit": 5},
        )
        traces_resp.raise_for_status()
        traces = traces_resp.json().get("data", [])

        print(f"[OK] Jaeger returned {len(traces)} trace(s) for marvel-rag-api")
        assert len(traces) >= 1, "Expected at least one Jaeger trace."

    print("\nALL PHASE 2 SMOKE CHECKS PASSED!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
