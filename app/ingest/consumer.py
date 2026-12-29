from __future__ import annotations

import asyncio
import json
import logging
import signal
from typing import Any

import httpx
from confluent_kafka import Consumer, KafkaError, Producer
from opentelemetry import trace
from opentelemetry.trace import Link
from tenacity import retry, stop_after_attempt, wait_exponential

from app.common.config import Settings, get_settings
from app.common.models import DeadLetterEvent, IndexedDocEvent, NormalizedDocEvent
from app.common.security import (
    MAX_DLQ_ERROR_CHARS,
    MAX_DLQ_PAYLOAD_CHARS,
    redact_secret_material,
    sanitize_untrusted_text,
)
from app.common.telemetry import (
    INGEST_DOCS_PROCESSED,
    extract_trace_context,
    inject_trace_headers,
    setup_telemetry,
)
from app.rag.cache import RedisCache
from app.rag.opensearch_store import OpenSearchStore
from app.rag.qdrant_store import QdrantStore

logger = logging.getLogger(__name__)


class IngestionConsumer:
    """Consumes normalized Marvel docs, embeds via Ollama, and dual-writes Qdrant + OpenSearch."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.tracer = setup_telemetry("marvel-rag-ingestor", settings.otel_exporter_otlp_endpoint)
        self.qdrant = QdrantStore(settings)
        self.opensearch = OpenSearchStore(settings)
        self.cache = RedisCache(settings)
        self.producer = Producer({"bootstrap.servers": settings.kafka_bootstrap_servers})
        self.http = httpx.Client(
            base_url=settings.ollama_base_url,
            timeout=settings.ollama_timeout_sec,
        )
        self._running = True

    def stop(self) -> None:
        self._running = False

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=8),
        reraise=True,
    )
    def _embed_document(self, text: str) -> list[float]:
        resp = self.http.post(
            "/api/embeddings",
            json={
                "model": self.settings.ollama_embed_model,
                "prompt": f"search_document: {text}",
            },
        )
        resp.raise_for_status()
        embedding = resp.json()["embedding"]
        if len(embedding) != self.settings.qdrant_vector_size:
            raise ValueError(
                f"Expected {self.settings.qdrant_vector_size}-d vector, got {len(embedding)}"
            )
        return embedding

    async def _process_event(self, event: NormalizedDocEvent, parent_ctx: Any) -> None:
        links = [Link(trace.get_current_span(parent_ctx).get_span_context())] if parent_ctx else []
        with self.tracer.start_as_current_span("ingest.consume_doc", links=links) as span:
            span.set_attribute("doc.id", event.doc_id[:64])
            span.set_attribute("doc.type", event.doc_type)
            span.set_attribute("dataset.version", event.dataset_version)

            vector = self._embed_document(event.text)
            self.qdrant.upsert_document(event, vector)
            self.opensearch.index_document(event)
            await self.cache.set_dataset_version(event.dataset_version)

            indexed = IndexedDocEvent(
                doc_id=event.doc_id,
                dataset_version=event.dataset_version,
                qdrant_ok=True,
                opensearch_ok=True,
            )
            self.producer.produce(
                topic=self.settings.kafka_topic_indexed,
                key=event.doc_id.encode("utf-8"),
                value=indexed.model_dump_json().encode("utf-8"),
                headers=inject_trace_headers(),
            )
            self.producer.poll(0)
            INGEST_DOCS_PROCESSED.labels(status="success").inc()

    def _send_to_dlq(self, raw_value: str, error: Exception, attempts: int = 3) -> None:
        safe_error = sanitize_untrusted_text(
            redact_secret_material(str(error)), MAX_DLQ_ERROR_CHARS
        )
        safe_payload = sanitize_untrusted_text(
            redact_secret_material(raw_value), MAX_DLQ_PAYLOAD_CHARS
        )
        dlq_event = DeadLetterEvent(
            failed_topic=self.settings.kafka_topic_normalized,
            error=safe_error,
            attempts=attempts,
            raw_payload=safe_payload,
        )
        self.producer.produce(
            topic=self.settings.kafka_topic_dlq,
            value=dlq_event.model_dump_json().encode("utf-8"),
            headers=inject_trace_headers(),
        )
        self.producer.flush(timeout=10.0)
        INGEST_DOCS_PROCESSED.labels(status="dlq").inc()

    async def run_forever(self) -> None:
        self.qdrant.ensure_collection()
        self.opensearch.ensure_index()

        consumer = Consumer(
            {
                "bootstrap.servers": self.settings.kafka_bootstrap_servers,
                "group.id": self.settings.kafka_consumer_group,
                "auto.offset.reset": "earliest",
                "enable.auto.commit": False,
            }
        )
        consumer.subscribe([self.settings.kafka_topic_normalized])
        logger.info("Listening on Kafka topic %s", self.settings.kafka_topic_normalized)

        try:
            while self._running:
                msg = consumer.poll(timeout=1.0)
                if msg is None:
                    continue
                err = msg.error()
                if err is not None:
                    if err.code() == KafkaError._PARTITION_EOF:
                        continue
                    logger.error("Kafka error: %s", err)
                    continue

                raw_str = (msg.value() or b"").decode("utf-8", errors="replace")
                parent_ctx = extract_trace_context(msg.headers())
                try:
                    event = NormalizedDocEvent.model_validate(json.loads(raw_str))
                    await self._process_event(event, parent_ctx)
                except Exception as exc:
                    logger.error(
                        "Failed processing message; routing to DLQ (%s)",
                        type(exc).__name__,
                    )
                    self._send_to_dlq(raw_str, exc)
                finally:
                    consumer.commit(message=msg, asynchronous=False)
        finally:
            self.producer.flush(timeout=10.0)
            consumer.close()
            self.http.close()
            await self.cache.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    worker = IngestionConsumer(settings)

    def _handle_sig(*_: Any) -> None:
        worker.stop()

    signal.signal(signal.SIGINT, _handle_sig)
    signal.signal(signal.SIGTERM, _handle_sig)
    asyncio.run(worker.run_forever())


if __name__ == "__main__":
    main()
