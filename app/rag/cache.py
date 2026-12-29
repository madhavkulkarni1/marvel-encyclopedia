from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

from redis.asyncio import Redis

from app.common.config import Settings
from app.common.models import QueryFilters, QueryResponse
from app.common.security import (
    sanitize_dataset_version,
    validate_embedding_vector,
)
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
            return sanitize_dataset_version(val)
        except Exception as exc:
            logger.warning("Redis get_dataset_version failed: %s", exc)
            return "v-init"

    async def set_dataset_version(self, version: str) -> None:
        safe_version = sanitize_dataset_version(version)
        if safe_version == "v-init" and version != "v-init":
            logger.warning("Rejected malformed dataset version")
            return
        try:
            await self.client.set(_DATASET_VERSION_KEY, safe_version)
        except Exception as exc:
            logger.warning("Redis set_dataset_version failed: %s", exc)

    async def get_embedding(self, query: str) -> list[float] | None:
        key = f"emb:nomic:{_hash_text(normalize_query_text(query))}"
        try:
            raw = await self.client.get(key)
            if raw:
                vector = validate_embedding_vector(
                    json.loads(raw), self.settings.qdrant_vector_size
                )
                RAG_CACHE_REQUESTS.labels(cache_type="embedding", result="hit").inc()
                return vector
        except Exception as exc:
            logger.warning("Redis get_embedding rejected cached vector: %s", type(exc).__name__)
        RAG_CACHE_REQUESTS.labels(cache_type="embedding", result="miss").inc()
        return None

    async def set_embedding(self, query: str, vector: list[float]) -> None:
        key = f"emb:nomic:{_hash_text(normalize_query_text(query))}"
        try:
            safe_vector = validate_embedding_vector(vector, self.settings.qdrant_vector_size)
            await self.client.set(
                key, json.dumps(safe_vector), ex=self.settings.redis_embed_ttl_sec
            )
        except Exception as exc:
            logger.warning("Redis set_embedding failed: %s", type(exc).__name__)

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
        """Return True if request is allowed, False if rate limit exceeded.

        client_id must be an already-hashed, fixed-length client identifier.
        """
        suffix = client_id if len(client_id) == 64 and all(
            c in "0123456789abcdef" for c in client_id
        ) else _hash_text(client_id)
        key = f"rl:{suffix}"
        try:
            count = int(await self.client.incr(key))
            if count == 1:
                await self.client.expire(key, self.settings.rate_limit_window_sec)
            return count <= self.settings.rate_limit_requests
        except Exception as exc:
            logger.warning("Redis rate-limit check failed (failing open): %s", type(exc).__name__)
            return True
