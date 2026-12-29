from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from prometheus_client import Counter, Histogram

_PROPAGATOR = TraceContextTextMapPropagator()

# Prometheus metrics for RAG SLIs and golden signals
RAG_REQUEST_DURATION = Histogram(
    "rag_request_duration_seconds",
    "End-to-end RAG query duration in seconds",
    labelnames=("endpoint", "cache_hit"),
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0),
)
RAG_EMBEDDING_DURATION = Histogram(
    "rag_embedding_duration_seconds",
    "Query embedding generation duration in seconds",
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0),
)
RAG_TYPO_SUGGEST_DURATION = Histogram(
    "rag_typo_suggest_duration_seconds",
    "OpenSearch phrase suggestion duration in seconds",
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)
RAG_LLM_GENERATION_DURATION = Histogram(
    "rag_llm_generation_duration_seconds",
    "Full Ollama answer generation duration in seconds",
    buckets=(0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 20.0, 30.0, 60.0, 120.0),
)
RAG_RETRIEVAL_DURATION = Histogram(
    "rag_retrieval_duration_seconds",
    "Retrieval backend query duration in seconds",
    labelnames=("backend",),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5),
)
RAG_CACHE_REQUESTS = Counter(
    "rag_cache_requests_total",
    "Redis cache lookup outcomes",
    labelnames=("cache_type", "result"),
)
RAG_TYPO_FALLBACKS = Counter(
    "rag_typo_fallback_total",
    "Number of queries that triggered OpenSearch phrase suggester fallback",
)
RAG_OLLAMA_TTFT = Histogram(
    "rag_ollama_ttft_seconds",
    "Time to first token from Ollama chat model",
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0),
)
RAG_OLLAMA_TOKENS = Counter(
    "rag_ollama_tokens_total",
    "Total tokens processed by Ollama generation",
    labelnames=("direction",),
)
RAG_EMPTY_CONTEXT = Counter(
    "rag_empty_context_total",
    "Queries that returned zero fused documents",
)
RAG_SECURITY_BLOCKS = Counter(
    "rag_security_blocks_total",
    "Outputs or requests rejected by security guardrails",
    labelnames=("reason",),
)
RAG_INJECTION_SIGNALS = Counter(
    "rag_injection_signals_total",
    "Untrusted inputs carrying heuristic prompt-injection signals",
    labelnames=("surface",),
)
INGEST_DOCS_PROCESSED = Counter(
    "rag_ingest_docs_total",
    "Documents processed by Kafka ingestion consumer",
    labelnames=("status",),
)


def setup_telemetry(service_name: str, otlp_endpoint: str = "") -> trace.Tracer:
    """Configure OpenTelemetry TracerProvider with optional OTLP gRPC exporter."""
    provider = trace.get_tracer_provider()
    if not isinstance(provider, TracerProvider):
        resource = Resource.create({SERVICE_NAME: service_name})
        provider = TracerProvider(resource=resource)
        if otlp_endpoint:
            exporter = OTLPSpanExporter(endpoint=otlp_endpoint, insecure=True)
            provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)
    return trace.get_tracer(service_name)


def get_current_trace_id() -> str:
    span = trace.get_current_span()
    ctx = span.get_span_context()
    if ctx and ctx.is_valid:
        return format(ctx.trace_id, "032x")
    return ""


def inject_trace_headers(
    headers: list[tuple[str, str | bytes | None]] | None = None,
) -> list[tuple[str, str | bytes | None]]:
    """Inject active W3C traceparent/tracestate into Kafka message headers."""
    carrier: dict[str, str] = {}
    _PROPAGATOR.inject(carrier)
    merged: list[tuple[str, str | bytes | None]] = list(headers or [])
    for key, val in carrier.items():
        merged.append((key, val.encode("utf-8")))
    return merged


def extract_trace_context(
    headers: dict[str, str | bytes | None] | Iterable[tuple[str, str | bytes | None]] | None,
) -> Any:
    """Extract W3C trace context from Kafka headers for span linking/parenting."""
    carrier: dict[str, str] = {}
    if isinstance(headers, dict):
        items: Iterable[tuple[str, str | bytes | None]] = headers.items()
    else:
        items = headers or ()
    for key, raw_val in items:
        if raw_val is None:
            continue
        carrier[key] = raw_val.decode("utf-8") if isinstance(raw_val, bytes) else str(raw_val)
    return _PROPAGATOR.extract(carrier)
