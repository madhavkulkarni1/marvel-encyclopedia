from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any

from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.documents import Document
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_ollama import ChatOllama

from app.common.config import Settings
from app.common.models import Citation, QueryRequest, QueryResponse
from app.common.telemetry import (
    RAG_EMPTY_CONTEXT,
    RAG_OLLAMA_TOKENS,
    RAG_OLLAMA_TTFT,
    RAG_REQUEST_DURATION,
    get_current_trace_id,
    setup_telemetry,
)
from app.rag.cache import RedisCache
from app.rag.hybrid_retriever import HybridMarvelRetriever
from app.rag.opensearch_store import OpenSearchStore
from app.rag.qdrant_store import QdrantStore

SYSTEM_PROMPT = """You are the Marvel Encyclopedia assistant.
Answer the user's question strictly using the provided context documents from the Marvel dataset.
Rules:
1. Cite every factual claim inline as [Title (Year)], using exact Title and Year from context.
2. If the provided context does not contain enough information, state clearly that you do not
   have enough information in the Marvel dataset.
3. Never invent actors, characters, box office numbers, or ratings."""

HUMAN_PROMPT = """Context:
{context}

Question: {question}"""


class OllamaTelemetryCallback(AsyncCallbackHandler):
    """Records Time-To-First-Token (TTFT) and token counts to Prometheus."""

    def __init__(self) -> None:
        self._start_time: float = 0.0
        self._first_token_seen: bool = False
        self.output_tokens: int = 0

    async def on_llm_start(
        self, serialized: dict[str, Any], prompts: list[str], **kwargs: Any
    ) -> None:
        self._start_time = time.perf_counter()
        self._first_token_seen = False
        self.output_tokens = 0

    async def on_llm_new_token(
        self, token: str | list[str | dict[str, Any]], **kwargs: Any
    ) -> None:
        if not self._first_token_seen and self._start_time > 0:
            self._first_token_seen = True
            RAG_OLLAMA_TTFT.observe(time.perf_counter() - self._start_time)
        self.output_tokens += 1
        RAG_OLLAMA_TOKENS.labels(direction="output").inc()


def format_context(docs: list[Document]) -> str:
    blocks = []
    for idx, doc in enumerate(docs, start=1):
        title = doc.metadata.get("title", "Unknown")
        year = doc.metadata.get("year", "?")
        doc_type = doc.metadata.get("doc_type", "unknown")
        blocks.append(f"[{idx}] ({doc_type}) {title} ({year}):\n{doc.page_content}")
    return "\n\n---\n\n".join(blocks)


def docs_to_citations(docs: list[Document]) -> list[Citation]:
    citations: list[Citation] = []
    for doc in docs:
        citations.append(
            Citation(
                doc_id=str(doc.metadata.get("doc_id", "")),
                title=str(doc.metadata.get("title", "Unknown")),
                year=doc.metadata.get("year"),
                doc_type=str(doc.metadata.get("doc_type", "title_overview")),
                score=float(doc.metadata.get("rrf_score", 0.0)),
                source=",".join(doc.metadata.get("sources", [])),
            )
        )
    return citations


class MarvelRAGService:
    """Orchestrates Redis caching, Hybrid RRF retrieval, and qwen3.5:4b generation."""

    def __init__(
        self,
        settings: Settings,
        cache: RedisCache,
        qdrant: QdrantStore,
        opensearch: OpenSearchStore,
        llm: Any | None = None,
    ) -> None:
        self.settings = settings
        self.cache = cache
        self.qdrant = qdrant
        self.opensearch = opensearch
        self.tracer = setup_telemetry(
            settings.otel_service_name, settings.otel_exporter_otlp_endpoint
        )
        self.retriever = HybridMarvelRetriever(
            settings=settings,
            qdrant=qdrant,
            opensearch=opensearch,
            cache=cache,
            top_k=settings.retrieval_final_top_k,
        )
        self.prompt = ChatPromptTemplate.from_messages(
            [("system", SYSTEM_PROMPT), ("human", HUMAN_PROMPT)]
        )
        self.llm = llm or ChatOllama(
            model=settings.ollama_chat_model,
            base_url=settings.ollama_base_url,
            temperature=settings.ollama_temperature,
            num_ctx=settings.ollama_num_ctx,
            reasoning=settings.ollama_reasoning,
        )

    async def answer_query(self, req: QueryRequest) -> QueryResponse:
        t0 = time.perf_counter()
        with self.tracer.start_as_current_span("rag.cache.lookup") as cache_span:
            cached = await self.cache.get_response(req.query, req.filters, req.top_k)
            cache_span.set_attribute("cache.hit", cached is not None)

        if cached is not None:
            cached.trace_id = get_current_trace_id()
            cached.latency_ms = round((time.perf_counter() - t0) * 1000, 2)
            RAG_REQUEST_DURATION.labels(endpoint="/api/v1/query", cache_hit="true").observe(
                time.perf_counter() - t0
            )
            return cached

        docs, typo_corrected = await self.retriever.ahybrid_search(
            req.query, filters=req.filters, top_k=req.top_k
        )
        if not docs:
            RAG_EMPTY_CONTEXT.inc()
            resp = QueryResponse(
                answer="I do not have enough information in the Marvel dataset to answer that.",
                citations=[],
                cache_hit=False,
                typo_corrected=typo_corrected,
                trace_id=get_current_trace_id(),
                latency_ms=round((time.perf_counter() - t0) * 1000, 2),
            )
            RAG_REQUEST_DURATION.labels(endpoint="/api/v1/query", cache_hit="false").observe(
                time.perf_counter() - t0
            )
            return resp

        context_str = format_context(docs)
        cb = OllamaTelemetryCallback()
        chain = self.prompt | self.llm | StrOutputParser()

        with self.tracer.start_as_current_span("rag.generate.ollama") as gen_span:
            gen_span.set_attribute("model", self.settings.ollama_chat_model)
            answer_text = await chain.ainvoke(
                {"context": context_str, "question": req.query},
                config={"callbacks": [cb]},
            )
            gen_span.set_attribute("tokens.out", cb.output_tokens)

        resp = QueryResponse(
            answer=answer_text.strip(),
            citations=docs_to_citations(docs),
            cache_hit=False,
            typo_corrected=typo_corrected,
            trace_id=get_current_trace_id(),
            latency_ms=round((time.perf_counter() - t0) * 1000, 2),
        )
        await self.cache.set_response(req.query, req.filters, req.top_k, resp)
        RAG_REQUEST_DURATION.labels(endpoint="/api/v1/query", cache_hit="false").observe(
            time.perf_counter() - t0
        )
        return resp

    async def stream_query(self, req: QueryRequest) -> AsyncIterator[str]:
        cached = await self.cache.get_response(req.query, req.filters, req.top_k)
        if cached is not None:
            citations_json = json.dumps([c.model_dump() for c in cached.citations])
            done_json = json.dumps({"cache_hit": True, "trace_id": get_current_trace_id()})
            yield f"event: token\ndata: {json.dumps({'token': cached.answer})}\n\n"
            yield f"event: citations\ndata: {citations_json}\n\n"
            yield f"event: done\ndata: {done_json}\n\n"
            return

        docs, typo_corrected = await self.retriever.ahybrid_search(
            req.query, filters=req.filters, top_k=req.top_k
        )
        if not docs:
            RAG_EMPTY_CONTEXT.inc()
            msg = "I do not have enough information in the Marvel dataset to answer that."
            done_json = json.dumps({"cache_hit": False, "typo_corrected": typo_corrected})
            yield f"event: token\ndata: {json.dumps({'token': msg})}\n\n"
            yield f"event: done\ndata: {done_json}\n\n"
            return

        context_str = format_context(docs)
        cb = OllamaTelemetryCallback()
        chain = self.prompt | self.llm | StrOutputParser()
        chunks: list[str] = []

        with self.tracer.start_as_current_span("rag.generate.ollama.stream") as gen_span:
            gen_span.set_attribute("model", self.settings.ollama_chat_model)
            async for chunk in chain.astream(
                {"context": context_str, "question": req.query},
                config={"callbacks": [cb]},
            ):
                chunks.append(chunk)
                yield f"event: token\ndata: {json.dumps({'token': chunk})}\n\n"

        citations = docs_to_citations(docs)
        yield f"event: citations\ndata: {json.dumps([c.model_dump() for c in citations])}\n\n"

        full_resp = QueryResponse(
            answer="".join(chunks).strip(),
            citations=citations,
            cache_hit=False,
            typo_corrected=typo_corrected,
            trace_id=get_current_trace_id(),
        )
        await self.cache.set_response(req.query, req.filters, req.top_k, full_resp)
        done_payload = json.dumps(
            {
                "cache_hit": False,
                "typo_corrected": typo_corrected,
                "trace_id": full_resp.trace_id,
            }
        )
        yield f"event: done\ndata: {done_payload}\n\n"
