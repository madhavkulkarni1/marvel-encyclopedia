from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

from redis.asyncio import Redis

from app.common.config import Settings
from app.common.models import QueryFilters, QueryResponse
from app.common.telemetry import RAG_CACHE_REQUESTS

logger = logging.getLogger(__name__)

_DATASET_VERSION_KEY = "dataset:version"


def normalize_query_text(query: str) -> str:
    return " ".join(query.strip().lower().split())


def _hash_text(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class RedisCache:
    """Async Redis wrapper for embedding cache, response cache, and rate limiting."""

    def __init__(self, settings: Settings, client: Redis | None = None) -> None:
        self.settings = settings
        self.client: Redis = client or Redis.from_url(settings.redis_url, decode_responses=True)

    async def close(self) -> None:
        await self.client.aclose()

    async def ping(self) -> bool:
        try:
            return bool(await self.client.ping())
        except Exception:
            return False

    async def get_dataset_version(self) -> str:
        try:
            val = await self.client.get(_DATASET_VERSION_KEY)
            return str(val) if val else "v-init"
        except Exception as exc:
            logger.warning("Redis get_dataset_version failed: %s", exc)
            return "v-init"

    async def set_dataset_version(self, version: str) -> None:
        # Activation is a correctness boundary: Redis failures must propagate.
        await self.client.set(_DATASET_VERSION_KEY, version)

    async def begin_dataset_ingestion(self, version: str) -> None:
        await self.client.delete(f"ingest:{version}:indexed", f"ingest:{version}:failed")

    async def record_dataset_document(self, version: str, doc_id: str) -> None:
        await self.client.sadd(f"ingest:{version}:indexed", doc_id)

    async def mark_dataset_failed(self, version: str) -> None:
        await self.client.set(f"ingest:{version}:failed", "1")

    async def get_dataset_progress(self, version: str) -> tuple[int, bool]:
        indexed = int(await self.client.scard(f"ingest:{version}:indexed"))
        failed = bool(await self.client.exists(f"ingest:{version}:failed"))
        return indexed, failed

    async def get_embedding(self, query: str) -> list[float] | None:
        key = f"emb:nomic:{_hash_text(normalize_query_text(query))}"
        try:
            raw = await self.client.get(key)
            if raw:
                RAG_CACHE_REQUESTS.labels(cache_type="embedding", result="hit").inc()
                return list(json.loads(raw))
        except Exception as exc:
            logger.warning("Redis get_embedding failed: %s", exc)
        RAG_CACHE_REQUESTS.labels(cache_type="embedding", result="miss").inc()
        return None

    async def set_embedding(self, query: str, vector: list[float]) -> None:
        key = f"emb:nomic:{_hash_text(normalize_query_text(query))}"
        try:
            await self.client.set(key, json.dumps(vector), ex=self.settings.redis_embed_ttl_sec)
        except Exception as exc:
            logger.warning("Redis set_embedding failed: %s", exc)

    def _response_key(
        self, dataset_version: str, query: str, filters: QueryFilters | None, top_k: int
    ) -> str:
        filter_dict: dict[str, Any] = filters.model_dump(exclude_none=True) if filters else {}
        canonical = json.dumps(
            {"q": normalize_query_text(query), "f": filter_dict, "k": top_k},
            sort_keys=True,
        )
        return f"resp:{dataset_version}:{_hash_text(canonical)}"

    async def get_response(
        self, query: str, filters: QueryFilters | None, top_k: int
    ) -> QueryResponse | None:
        version = await self.get_dataset_version()
        key = self._response_key(version, query, filters, top_k)
        try:
            raw = await self.client.get(key)
            if raw:
                RAG_CACHE_REQUESTS.labels(cache_type="response", result="hit").inc()
                resp = QueryResponse.model_validate_json(raw)
                resp.cache_hit = True
                return resp
        except Exception as exc:
            logger.warning("Redis get_response failed: %s", exc)
        RAG_CACHE_REQUESTS.labels(cache_type="response", result="miss").inc()
        return None

    async def set_response(
        self, query: str, filters: QueryFilters | None, top_k: int, response: QueryResponse
    ) -> None:
        version = await self.get_dataset_version()
        key = self._response_key(version, query, filters, top_k)
        try:
            await self.client.set(
                key, response.model_dump_json(), ex=self.settings.redis_resp_ttl_sec
            )
        except Exception as exc:
            logger.warning("Redis set_response failed: %s", exc)

    async def check_rate_limit(self, client_id: str) -> bool:
        """Return True if request is allowed, False if rate limit exceeded."""
        key = f"rl:{client_id}"
        try:
            count = await self.client.incr(key)
            if count == 1:
                await self.client.expire(key, self.settings.rate_limit_window_sec)
            return int(count) <= self.settings.rate_limit_requests
        except Exception as exc:
            logger.warning("Redis rate-limit check failed (failing open): %s", exc)
            return True
