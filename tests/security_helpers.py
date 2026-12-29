from __future__ import annotations

from typing import Any

from langchain_core.documents import Document
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from app.common.config import Settings
from app.common.models import QueryFilters, QueryResponse
from app.rag.chain import MarvelRAGService

CAPTAIN_AMERICA_1944 = Document(
    page_content=(
        "Title: Captain America (1944)\n"
        "Universe: Pre-MCU | MCU Phase: Pre-MCU\n"
        "Cast Roster (Part 1/1): Lionel Atwill as Cyrus Maldor; Dick Purcell as Captain America"
    ),
    metadata={
        "doc_id": "9b187906cb32cae147a554cacccf0735",
        "title": "Captain America",
        "year": 1944,
        "doc_type": "cast_roster",
        "rrf_score": 0.032522,
        "sources": ["qdrant", "opensearch"],
    },
)


class StubCache:
    def __init__(self) -> None:
        self.responses: dict[str, QueryResponse] = {}
        self.embeddings: dict[str, list[float]] = {}
        self.rate_limit_allowed = True
        self.rate_limit_calls: list[str] = []

    async def close(self) -> None:
        return None

    async def ping(self) -> bool:
        return True

    async def get_dataset_version(self) -> str:
        return "v-afa1c6a12089"

    async def check_rate_limit(self, client_id: str) -> bool:
        self.rate_limit_calls.append(client_id)
        return self.rate_limit_allowed

    async def get_embedding(self, query: str) -> list[float] | None:
        return self.embeddings.get(query)

    async def set_embedding(self, query: str, vector: list[float]) -> None:
        self.embeddings[query] = vector

    async def get_response(
        self, query: str, filters: QueryFilters | None, top_k: int
    ) -> QueryResponse | None:
        return self.responses.get(query)

    async def set_response(
        self, query: str, filters: QueryFilters | None, top_k: int, resp: QueryResponse
    ) -> None:
        self.responses[query] = resp


class StubRetriever:
    def __init__(self, docs: list[Document]) -> None:
        self.docs = docs

    async def ahybrid_search(
        self,
        query: str,
        filters: QueryFilters | None = None,
        top_k: int | None = None,
    ) -> tuple[list[Document], bool]:
        return self.docs, False


def make_rag_service(
    answer: str,
    docs: list[Document] | None = None,
    settings: Settings | None = None,
) -> tuple[MarvelRAGService, StubCache, list[Any]]:
    """Build a MarvelRAGService with a deterministic fake LLM that records prompts."""
    cfg = settings or Settings()
    cache = StubCache()
    service = MarvelRAGService(
        settings=cfg,
        cache=cache,  # type: ignore[arg-type]
        qdrant=None,  # type: ignore[arg-type]
        opensearch=None,  # type: ignore[arg-type]
    )
    service.retriever = StubRetriever(docs if docs is not None else [CAPTAIN_AMERICA_1944])  # type: ignore[assignment]

    captured: list[Any] = []

    def _fake_llm(messages: Any) -> AIMessage:
        captured.append(messages)
        return AIMessage(content=answer)

    service.llm = RunnableLambda(_fake_llm)
    return service, cache, captured
