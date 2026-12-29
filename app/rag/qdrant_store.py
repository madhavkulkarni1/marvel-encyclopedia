from __future__ import annotations

import time
from typing import Any

from pydantic import BaseModel, Field, field_validator
from qdrant_client import QdrantClient, models

from app.common.config import Settings
from app.common.models import NormalizedDocEvent, QueryFilters
from app.common.security import (
    MAX_FILTER_STR_CHARS,
    sanitize_metadata,
    sanitize_untrusted_text,
    validate_embedding_vector,
)
from app.common.telemetry import RAG_RETRIEVAL_DURATION


class RetrievalHit(BaseModel):
    doc_id: str = Field(..., max_length=64)
    text: str = Field(..., max_length=12000)
    metadata: dict[str, Any] = Field(default_factory=dict)
    score: float = 0.0
    backend: str = ""

    @field_validator("text", mode="before")
    @classmethod
    def _sanitize_text(cls, value: Any) -> str:
        return sanitize_untrusted_text(str(value or ""))

    @field_validator("metadata")
    @classmethod
    def _sanitize_metadata(cls, value: dict[str, Any]) -> dict[str, Any]:
        clean = sanitize_metadata(value)
        # Canonical identity/text fields belong on the hit itself, not in untrusted metadata.
        for key in ("doc_id", "document", "text", "dataset_version"):
            clean.pop(key, None)
        return clean


class QdrantStore:
    """Qdrant vector store wrapper with payload indexes and metadata pre-filtering."""

    def __init__(self, settings: Settings, client: QdrantClient | None = None) -> None:
        self.settings = settings
        self.client = client or QdrantClient(url=settings.qdrant_url)
        self.collection = settings.qdrant_collection

    def ping(self) -> bool:
        try:
            self.client.get_collections()
            return True
        except Exception:
            return False

    def ensure_collection(self) -> None:
        if not self.client.collection_exists(self.collection):
            self.client.create_collection(
                collection_name=self.collection,
                vectors_config=models.VectorParams(
                    size=self.settings.qdrant_vector_size,
                    distance=models.Distance.COSINE,
                ),
            )
        indexes = [
            ("year", models.PayloadSchemaType.INTEGER),
            ("universe", models.PayloadSchemaType.KEYWORD),
            ("mcu_phase", models.PayloadSchemaType.KEYWORD),
            ("doc_type", models.PayloadSchemaType.KEYWORD),
            ("is_mcu_canon", models.PayloadSchemaType.BOOL),
        ]
        for field_name, field_schema in indexes:
            self.client.create_payload_index(
                collection_name=self.collection,
                field_name=field_name,
                field_schema=field_schema,
            )

    def upsert_document(self, event: NormalizedDocEvent, vector: list[float]) -> None:
        safe_vector = validate_embedding_vector(vector, self.settings.qdrant_vector_size)
        payload = {
            **sanitize_metadata(event.metadata),
            "doc_id": event.doc_id,
            "text": sanitize_untrusted_text(event.text),
            "dataset_version": event.dataset_version,
        }
        self.client.upsert(
            collection_name=self.collection,
            points=[
                models.PointStruct(
                    id=str(event.point_uuid),
                    vector=safe_vector,
                    payload=payload,
                )
            ],
        )

    @staticmethod
    def build_filter(filters: QueryFilters | None) -> models.Filter | None:
        if filters is None:
            return None
        conditions: list[models.Condition] = []
        if filters.year is not None:
            conditions.append(
                models.FieldCondition(key="year", match=models.MatchValue(value=filters.year))
            )
        if filters.universe is not None:
            conditions.append(
                models.FieldCondition(
                    key="universe",
                    match=models.MatchValue(
                        value=sanitize_untrusted_text(
                            str(filters.universe), MAX_FILTER_STR_CHARS
                        )
                    ),
                )
            )
        if filters.mcu_phase is not None:
            conditions.append(
                models.FieldCondition(
                    key="mcu_phase",
                    match=models.MatchValue(
                        value=sanitize_untrusted_text(
                            str(filters.mcu_phase), MAX_FILTER_STR_CHARS
                        )
                    ),
                )
            )
        if filters.is_mcu_canon is not None:
            conditions.append(
                models.FieldCondition(
                    key="is_mcu_canon", match=models.MatchValue(value=filters.is_mcu_canon)
                )
            )
        if filters.doc_type is not None:
            conditions.append(
                models.FieldCondition(
                    key="doc_type", match=models.MatchValue(value=filters.doc_type)
                )
            )
        return models.Filter(must=conditions) if conditions else None

    def search(
        self,
        vector: list[float],
        filters: QueryFilters | None = None,
        top_k: int = 15,
    ) -> list[RetrievalHit]:
        t0 = time.perf_counter()
        try:
            res = self.client.query_points(
                collection_name=self.collection,
                query=validate_embedding_vector(vector, self.settings.qdrant_vector_size),
                query_filter=self.build_filter(filters),
                limit=max(1, min(int(top_k), 20)),
                with_payload=True,
            )
            hits: list[RetrievalHit] = []
            for point in res.points:
                payload = dict(point.payload or {})
                doc_id = str(payload.get("doc_id") or point.id)[:64]
                text = sanitize_untrusted_text(str(payload.pop("text", "")))
                hits.append(
                    RetrievalHit(
                        doc_id=doc_id,
                        text=text,
                        metadata=sanitize_metadata(payload),
                        score=float(point.score),
                        backend="qdrant",
                    )
                )
            return hits
        finally:
            RAG_RETRIEVAL_DURATION.labels(backend="qdrant").observe(time.perf_counter() - t0)
