from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.common.security import (
    _CONTROL_CHARS,
    _DOC_ID_RE,
    MAX_DOC_TEXT_CHARS,
    MAX_FILTER_STR_CHARS,
    MAX_METADATA_KEYS,
    MAX_QUERY_CHARS,
    sanitize_metadata,
)

DocType = Literal["title_overview", "cast_roster"]


class QueryFilters(BaseModel):
    year: int | None = Field(default=None, ge=1800, le=2100)
    universe: str | None = Field(default=None, max_length=MAX_FILTER_STR_CHARS)
    mcu_phase: str | None = Field(default=None, max_length=MAX_FILTER_STR_CHARS)
    is_mcu_canon: bool | None = None
    doc_type: DocType | None = None


class QueryRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=MAX_QUERY_CHARS)
    filters: QueryFilters | None = None
    top_k: int = Field(default=5, ge=1, le=20)

    @field_validator("query")
    @classmethod
    def _reject_control_chars(cls, value: str) -> str:
        if _CONTROL_CHARS.search(value):
            raise ValueError("Query contains disallowed control characters")
        return value


class Citation(BaseModel):
    doc_id: str
    title: str
    year: int | None = None
    doc_type: str
    score: float
    source: str


class QueryResponse(BaseModel):
    answer: str
    citations: list[Citation] = Field(default_factory=list)
    cache_hit: bool = False
    typo_corrected: bool = False
    trace_id: str = ""
    latency_ms: float = 0.0


class IngestTriggerRequest(BaseModel):
    source: Literal["local_csv", "s3"] = "local_csv"


class IngestTriggerResponse(BaseModel):
    dataset_version: str
    queued_docs: int


class NormalizedDocEvent(BaseModel):
    doc_id: str
    point_uuid: UUID
    doc_type: DocType
    text: str = Field(..., max_length=MAX_DOC_TEXT_CHARS)
    metadata: dict[str, Any] = Field(default_factory=dict, max_length=MAX_METADATA_KEYS)
    dataset_version: str = Field(..., max_length=64, pattern=r"^[A-Za-z0-9._-]+$")

    @field_validator("doc_id")
    @classmethod
    def _validate_doc_id(cls, value: str) -> str:
        if not _DOC_ID_RE.fullmatch(value):
            raise ValueError("doc_id must be a 32-character lowercase hex string")
        return value

    @field_validator("metadata")
    @classmethod
    def _sanitize_metadata(cls, value: dict[str, Any]) -> dict[str, Any]:
        return sanitize_metadata(value)

    @field_validator("text")
    @classmethod
    def _reject_null_bytes(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Document text contains null bytes")
        return value


class IndexedDocEvent(BaseModel):
    doc_id: str
    dataset_version: str
    qdrant_ok: bool
    opensearch_ok: bool


class DeadLetterEvent(BaseModel):
    failed_topic: str
    error: str
    attempts: int
    raw_payload: str
