from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

from confluent_kafka import Producer

from app.common.config import Settings, get_settings
from app.common.telemetry import inject_trace_headers, setup_telemetry
from app.ingest.csv_loader import (
    REQUIRED_FILES,
    compute_dataset_version,
    load_normalized_documents,
)

logger = logging.getLogger(__name__)


def publish_dataset(settings: Settings | None = None) -> tuple[str, int]:
    """Publish one ordered dataset batch followed by its completion marker."""
    cfg = settings or get_settings()
    tracer = setup_telemetry("marvel-rag-producer", cfg.otel_exporter_otlp_endpoint)

    with tracer.start_as_current_span("ingest.publish_dataset") as span:
        version = compute_dataset_version(cfg.csv_dir)
        docs = load_normalized_documents(
            cfg.csv_dir,
            cast_chunk_size=cfg.cast_chunk_size,
            dataset_version=version,
        )
        span.set_attribute("dataset.version", version)
        span.set_attribute("dataset.doc_count", len(docs))

        delivery_errors: list[str] = []

        def on_delivery(err: object, msg: object) -> None:
            if err is not None:
                delivery_errors.append(str(err))
                logger.error("Kafka delivery failed: %s", err)

        producer = Producer({"bootstrap.servers": cfg.kafka_bootstrap_servers})
        headers = inject_trace_headers()

        manifest = {
            "dataset_version": version,
            "files": list(REQUIRED_FILES),
            "doc_count": len(docs),
            "triggered_at": datetime.now(UTC).isoformat(),
        }
        producer.produce(
            topic=cfg.kafka_topic_raw,
            key=version.encode("utf-8"),
            value=json.dumps(manifest).encode("utf-8"),
            headers=headers,
            on_delivery=on_delivery,
        )

        # All batch records share one partition so lifecycle markers cannot
        # overtake document events, even if the topic later gains partitions.
        start_event = {
            "event_type": "dataset_start",
            "dataset_version": version,
            "doc_count": len(docs),
        }
        producer.produce(
            topic=cfg.kafka_topic_normalized,
            partition=0,
            key=f"start:{version}".encode("utf-8"),
            value=json.dumps(start_event).encode("utf-8"),
            headers=headers,
            on_delivery=on_delivery,
        )

        for doc in docs:
            producer.produce(
                topic=cfg.kafka_topic_normalized,
                partition=0,
                key=doc.doc_id.encode("utf-8"),
                value=doc.model_dump_json().encode("utf-8"),
                headers=headers,
                on_delivery=on_delivery,
            )
            producer.poll(0)

        completion = {
            "event_type": "dataset_complete",
            "dataset_version": version,
            "doc_count": len(docs),
        }
        producer.produce(
            topic=cfg.kafka_topic_normalized,
            partition=0,
            key=f"complete:{version}".encode("utf-8"),
            value=json.dumps(completion).encode("utf-8"),
            headers=headers,
            on_delivery=on_delivery,
        )

        remaining = producer.flush(timeout=30.0)
        if remaining > 0:
            raise RuntimeError(f"Kafka flush timed out with {remaining} undelivered messages")
        if delivery_errors:
            raise RuntimeError(
                f"Kafka reported {len(delivery_errors)} delivery failure(s): "
                + "; ".join(delivery_errors[:5])
            )

        logger.info("Published %d documents and completion marker for dataset %s", len(docs), version)
        return version, len(docs)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    ver, count = publish_dataset()
    print(f"Published dataset_version={ver}, docs={count}")
