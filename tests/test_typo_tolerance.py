from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from app.common.config import Settings
from app.common.models import QueryFilters
from app.rag.hybrid_retriever import HybridMarvelRetriever
from app.rag.opensearch_store import build_typo_tolerant_query
from app.rag.qdrant_store import RetrievalHit


def test_build_typo_tolerant_query_includes_fuzzy_ngram_and_filters() -> None:
    q = build_typo_tolerant_query(
        "Captian Amreica",
        filters=QueryFilters(year=1944, is_mcu_canon=False),
        dataset_version="v-test123",
    )
    should = q["bool"]["should"]
    assert should[0]["multi_match"]["fuzziness"] == "AUTO"
    assert should[0]["multi_match"]["prefix_length"] == 1
    assert should[1]["multi_match"]["type"] == "phrase_prefix"
    assert {"term": {"year": 1944}} in q["bool"]["filter"]
    assert {"term": {"is_mcu_canon": False}} in q["bool"]["filter"]
    assert {"term": {"dataset_version": "v-test123"}} in q["bool"]["filter"]


class _StubCache:
    async def get_dataset_version(self) -> str:
        return "v-test123"

    async def get_embedding(self, query: str) -> list[float] | None:
        return [0.1] * 768

    async def set_embedding(self, query: str, vector: list[float]) -> None:
        return None


class _StubQdrant:
    def search(
        self,
        vector: list[float],
        filters: QueryFilters | None,
        top_k: int,
        dataset_version: str | None = None,
    ) -> list[RetrievalHit]:
        return [
            RetrievalHit(
                doc_id="cap-1944",
                text="Title: Captain America (1944)",
                metadata={"title": "Captain America", "year": 1944, "doc_type": "title_overview"},
                score=0.41,
                backend="qdrant",
            )
        ]


class _StubOpenSearch:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def search(
        self,
        query: str,
        filters: QueryFilters | None,
        top_k: int,
        dataset_version: str | None = None,
    ) -> list[RetrievalHit]:
        self.queries.append(query)
        if query == "Captian Amreica":
            return [
                RetrievalHit(
                    doc_id="other",
                    text="weak hit",
                    metadata={"title": "Other", "year": 2000, "doc_type": "title_overview"},
                    score=0.8,
                    backend="opensearch",
                )
            ]
        return [
            RetrievalHit(
                doc_id="cap-1944",
                text="Title: Captain America (1944) - Cyrus Maldor",
                metadata={"title": "Captain America", "year": 1944, "doc_type": "title_overview"},
                score=6.2,
                backend="opensearch",
            )
        ]

    def suggest_correction(self, query: str) -> str | None:
        return "Captain America"


@pytest.mark.asyncio
async def test_hybrid_retriever_triggers_typo_fallback_on_weak_scores() -> None:
    os_stub = _StubOpenSearch()
    retriever = HybridMarvelRetriever(
        settings=Settings(),
        qdrant=_StubQdrant(),  # type: ignore[arg-type]
        opensearch=os_stub,  # type: ignore[arg-type]
        cache=_StubCache(),  # type: ignore[arg-type]
        top_k=5,
    )
    retriever._embed_query = AsyncMock(return_value=[0.1] * 768)  # type: ignore[method-assign]

    docs, typo_corrected = await retriever.ahybrid_search("Captian Amreica")
    assert typo_corrected is True
    assert os_stub.queries == ["Captian Amreica", "Captain America"]
    assert docs[0].metadata["doc_id"] == "cap-1944"
