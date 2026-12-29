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
    )
    should = q["bool"]["should"]
    assert should[0]["multi_match"]["fuzziness"] == "AUTO"
    assert should[0]["multi_match"]["prefix_length"] == 1
    assert should[1]["multi_match"]["type"] == "phrase_prefix"
    assert {"term": {"year": 1944}} in q["bool"]["filter"]
    assert {"term": {"is_mcu_canon": False}} in q["bool"]["filter"]


class _StubCache:
    async def get_embedding(self, query: str) -> list[float] | None:
        return [0.1] * 768

    async def set_embedding(self, query: str, vector: list[float]) -> None:
        return None


class _StubQdrant:
    def search(
        self, vector: list[float], filters: QueryFilters | None, top_k: int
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

    def search(self, query: str, filters: QueryFilters | None, top_k: int) -> list[RetrievalHit]:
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


class _StrongQdrant(_StubQdrant):
    def search(
        self, vector: list[float], filters: QueryFilters | None, top_k: int
    ) -> list[RetrievalHit]:
        hits = super().search(vector, filters, top_k)
        hits[0].score = 0.9
        return hits


class _StrongOpenSearch(_StubOpenSearch):
    def suggest_correction(self, query: str) -> str | None:
        raise AssertionError("Correction must not run when initial retrieval is strong")

    def search(self, query: str, filters: QueryFilters | None, top_k: int) -> list[RetrievalHit]:
        self.queries.append(query)
        return [
            RetrievalHit(
                doc_id="cap-1944",
                text="Title: Captain America (1944)",
                metadata={"title": "Captain America", "year": 1944, "doc_type": "title_overview"},
                score=2.0,
                backend="opensearch",
            )
        ]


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

    docs, typo_corrected, corrected_query = await retriever.ahybrid_search_with_correction(
        "Captian Amreica"
    )
    assert typo_corrected is True
    assert corrected_query == "Captain America"
    assert os_stub.queries == ["Captian Amreica", "Captain America"]
    assert docs[0].metadata["doc_id"] == "cap-1944"



@pytest.mark.asyncio
async def test_hybrid_retriever_skips_typo_fallback_when_retrieval_is_strong() -> None:
    os_stub = _StrongOpenSearch()
    retriever = HybridMarvelRetriever(
        settings=Settings(),
        qdrant=_StrongQdrant(),  # type: ignore[arg-type]
        opensearch=os_stub,  # type: ignore[arg-type]
        cache=_StubCache(),  # type: ignore[arg-type]
        top_k=5,
    )
    retriever._embed_query = AsyncMock(return_value=[0.1] * 768)  # type: ignore[method-assign]

    docs, typo_corrected, corrected_query = await retriever.ahybrid_search_with_correction(
        "Captain America"
    )
    assert typo_corrected is False
    assert corrected_query is None
    assert os_stub.queries == ["Captain America"]
    assert docs[0].metadata["doc_id"] == "cap-1944"


class _ConcurrentCorrectionOpenSearch(_StubOpenSearch):
    def search(self, query: str, filters: QueryFilters | None, top_k: int) -> list[RetrievalHit]:
        self.queries.append(query)
        score = 0.5 if query in {"Captian Amreica", "Zoki"} else 6.0
        return [
            RetrievalHit(
                doc_id=query,
                text=query,
                metadata={"title": query, "year": 2000, "doc_type": "title_overview"},
                score=score,
                backend="opensearch",
            )
        ]

    def suggest_correction(self, query: str) -> str | None:
        return {"Captian Amreica": "Captain America", "Zoki": "Loki"}.get(query)


@pytest.mark.asyncio
async def test_concurrent_searches_keep_typo_corrections_request_scoped() -> None:
    import asyncio

    retriever = HybridMarvelRetriever(
        settings=Settings(),
        qdrant=_StubQdrant(),  # type: ignore[arg-type]
        opensearch=_ConcurrentCorrectionOpenSearch(),  # type: ignore[arg-type]
        cache=_StubCache(),  # type: ignore[arg-type]
        top_k=5,
    )
    retriever._embed_query = AsyncMock(return_value=[0.1] * 768)  # type: ignore[method-assign]

    first, second = await asyncio.gather(
        retriever.ahybrid_search_with_correction("Captian Amreica"),
        retriever.ahybrid_search_with_correction("Zoki"),
    )

    assert first[1:] == (True, "Captain America")
    assert second[1:] == (True, "Loki")


class _SuggestClient:
    def __init__(self, suggestion: str) -> None:
        self.suggestion = suggestion
        self.body: dict[str, object] | None = None

    def search(self, index: str, body: dict[str, object]) -> dict[str, object]:
        self.body = body
        return {
            "suggest": {
                "title_phrase": [
                    {"options": [{"text": self.suggestion}]}
                ]
            }
        }


def test_phrase_suggester_allows_first_character_correction() -> None:
    from app.rag.opensearch_store import OpenSearchStore

    client = _SuggestClient("loki")
    store = OpenSearchStore(Settings(), client=client)  # type: ignore[arg-type]

    assert store.suggest_correction("zoki") == "loki"
    assert client.body is not None
    direct_generator = client.body["suggest"]["title_phrase"]["phrase"]["direct_generator"]  # type: ignore[index]
    assert direct_generator == [
        {"field": "document", "suggest_mode": "always", "prefix_length": 0}
    ]



def test_generation_question_explains_applied_typo_correction() -> None:
    from app.rag.chain import _generation_question

    question = _generation_question("Zoki", "Loki")

    assert '"Zoki"' in question
    assert '"Loki"' in question
    assert "Answer about the corrected term" in question


def test_generation_question_preserves_original_when_not_corrected() -> None:
    from app.rag.chain import _generation_question

    assert _generation_question("Who is Loki?", None) == "Who is Loki?"
