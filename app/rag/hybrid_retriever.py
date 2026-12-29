from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from typing import Any

import httpx
from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from pydantic import ConfigDict, SkipValidation

from app.common.config import Settings
from app.common.models import QueryFilters
from app.common.telemetry import (
    RAG_EMBEDDING_DURATION,
    RAG_TYPO_FALLBACKS,
    RAG_TYPO_SUGGEST_DURATION,
    setup_telemetry,
)
from app.rag.cache import RedisCache
from app.rag.opensearch_store import OpenSearchStore
from app.rag.qdrant_store import QdrantStore, RetrievalHit


def reciprocal_rank_fusion(
    ranked_lists: list[list[RetrievalHit]],
    rrf_k: int = 60,
    top_k: int = 5,
    weights: list[float] | None = None,
) -> list[tuple[RetrievalHit, float, list[str]]]:
    """Fuse ranked RetrievalHit lists using Reciprocal Rank Fusion (RRF)."""
    scores: dict[str, float] = defaultdict(float)
    best_hit: dict[str, RetrievalHit] = {}
    sources: dict[str, list[str]] = defaultdict(list)

    list_weights = weights or [1.0] * len(ranked_lists)
    for weight, hit_list in zip(list_weights, ranked_lists, strict=True):
        for rank_idx, hit in enumerate(hit_list, start=1):
            scores[hit.doc_id] += weight / (rrf_k + rank_idx)
            if hit.doc_id not in best_hit or len(hit.text) > len(best_hit[hit.doc_id].text):
                best_hit[hit.doc_id] = hit
            if hit.backend not in sources[hit.doc_id]:
                sources[hit.doc_id].append(hit.backend)

    ordered_ids = sorted(scores.keys(), key=lambda doc_id: scores[doc_id], reverse=True)[:top_k]
    return [(best_hit[doc_id], scores[doc_id], sources[doc_id]) for doc_id in ordered_ids]


class HybridMarvelRetriever(BaseRetriever):
    """LangChain retriever combining Qdrant dense vectors + OpenSearch fuzzy search via RRF."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    settings: Settings
    qdrant: SkipValidation[QdrantStore]
    opensearch: SkipValidation[OpenSearchStore]
    cache: SkipValidation[RedisCache]
    filters: QueryFilters | None = None
    top_k: int = 5

    async def _embed_query(self, query: str) -> list[float]:
        cached = await self.cache.get_embedding(query)
        if cached is not None:
            return cached

        async with httpx.AsyncClient(
            base_url=self.settings.ollama_base_url,
            timeout=self.settings.ollama_timeout_sec,
        ) as client:
            resp = await client.post(
                "/api/embeddings",
                json={
                    "model": self.settings.ollama_embed_model,
                    "prompt": f"search_query: {query}",
                },
            )
            resp.raise_for_status()
            vector = list(resp.json()["embedding"])
        await self.cache.set_embedding(query, vector)
        return vector

    async def ahybrid_search(
        self,
        query: str,
        filters: QueryFilters | None = None,
        top_k: int | None = None,
    ) -> tuple[list[Document], bool]:
        """Compatibility wrapper returning documents and correction status."""
        docs, corrected, _ = await self.ahybrid_search_with_correction(query, filters, top_k)
        return docs, corrected

    async def ahybrid_search_with_correction(
        self,
        query: str,
        filters: QueryFilters | None = None,
        top_k: int | None = None,
    ) -> tuple[list[Document], bool, str | None]:
        """Return retrieval results with request-scoped typo-correction metadata."""
        tracer = setup_telemetry(
            self.settings.otel_service_name, self.settings.otel_exporter_otlp_endpoint
        )
        effective_filters = filters or self.filters
        final_k = top_k or self.top_k
        per_store_k = self.settings.retrieval_top_k_per_store
        typo_corrected = False
        suggestion: str | None = None

        embed_started = time.perf_counter()
        try:
            with tracer.start_as_current_span("rag.embed.ollama") as embed_span:
                embed_span.set_attribute("model", self.settings.ollama_embed_model)
                query_vector = await self._embed_query(query)
        finally:
            RAG_EMBEDDING_DURATION.observe(time.perf_counter() - embed_started)

        async def _run_qdrant() -> list[RetrievalHit]:
            with tracer.start_as_current_span("rag.retrieve.qdrant") as span:
                hits = await asyncio.to_thread(
                    self.qdrant.search, query_vector, effective_filters, per_store_k
                )
                span.set_attribute("hit_count", len(hits))
                span.set_attribute("max_score", hits[0].score if hits else 0.0)
                return hits

        async def _run_opensearch(q_text: str) -> list[RetrievalHit]:
            with tracer.start_as_current_span("rag.retrieve.opensearch") as span:
                hits = await asyncio.to_thread(
                    self.opensearch.search, q_text, effective_filters, per_store_k
                )
                span.set_attribute("hit_count", len(hits))
                span.set_attribute("max_score", hits[0].score if hits else 0.0)
                return hits

        qdrant_hits, os_hits = await asyncio.gather(_run_qdrant(), _run_opensearch(query))

        top_os_score = os_hits[0].score if os_hits else 0.0
        top_qd_score = qdrant_hits[0].score if qdrant_hits else 0.0
        if (
            top_os_score < self.settings.typo_fallback_os_score_threshold
            and top_qd_score < self.settings.typo_fallback_qdrant_score_threshold
        ):
            suggest_started = time.perf_counter()
            try:
                suggestion = await asyncio.to_thread(self.opensearch.suggest_correction, query)
            finally:
                RAG_TYPO_SUGGEST_DURATION.observe(time.perf_counter() - suggest_started)
            if suggestion:
                typo_corrected = True
                RAG_TYPO_FALLBACKS.inc()
                os_hits = await _run_opensearch(suggestion)

        with tracer.start_as_current_span("rag.fusion.rrf") as fusion_span:
            fused = reciprocal_rank_fusion(
                [qdrant_hits, os_hits],
                rrf_k=self.settings.rrf_k,
                top_k=final_k,
            )
            fusion_span.set_attribute("fused_count", len(fused))

        docs: list[Document] = []
        for hit, rrf_score, backends in fused:
            meta: dict[str, Any] = {
                **hit.metadata,
                "doc_id": hit.doc_id,
                "rrf_score": round(rrf_score, 6),
                "sources": backends,
            }
            docs.append(Document(page_content=hit.text, metadata=meta))

        return docs, typo_corrected, suggestion if typo_corrected else None

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        docs, _, _ = asyncio.run(self.ahybrid_search_with_correction(query))
        return docs

    async def _aget_relevant_documents(
        self, query: str, *, run_manager: Any = None
    ) -> list[Document]:
        docs, _, _ = await self.ahybrid_search_with_correction(query)
        return docs
