#!/usr/bin/env python3
"""Idempotently initialize Qdrant collection and OpenSearch typo-tolerant index."""
from __future__ import annotations

import logging
import time

from app.common.config import get_settings
from app.rag.opensearch_store import OpenSearchStore
from app.rag.qdrant_store import QdrantStore

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def wait_for_stores(max_wait_sec: int = 90) -> tuple[QdrantStore, OpenSearchStore]:
    cfg = get_settings()
    qdrant = QdrantStore(cfg)
    opensearch = OpenSearchStore(cfg)

    deadline = time.time() + max_wait_sec
    while time.time() < deadline:
        q_ok = qdrant.ping()
        o_ok = opensearch.ping()
        if q_ok and o_ok:
            return qdrant, opensearch
        logger.info("Waiting for backends (qdrant=%s, opensearch=%s)...", q_ok, o_ok)
        time.sleep(3)
    raise TimeoutError("Timed out waiting for Qdrant and OpenSearch to become ready")


def main() -> None:
    qdrant, opensearch = wait_for_stores()
    qdrant.ensure_collection()
    logger.info("Qdrant collection '%s' ready", qdrant.collection)
    opensearch.ensure_index()
    logger.info("OpenSearch index '%s' ready", opensearch.index)


if __name__ == "__main__":
    main()
