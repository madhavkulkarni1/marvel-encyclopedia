from typing import Any, Literal

from pydantic import BaseModel, Field

DocType = Literal["title_overview", "cast_roster"]


class QueryFilters(BaseModel):
    year: int | None = None
    universe: str | None = None
    mcu_phase: str | None = None
    is_mcu_canon: bool | None = None
    doc_type: DocType | None = None


class QueryRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=1000)
    filters: QueryFilters | None = None
    top_k: int = Field(default=5, ge=1, le=20)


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
    point_uuid: str
    doc_type: DocType
    text: str
    metadata: dict[str, Any]
    dataset_version: str


class DatasetStartEvent(BaseModel):
    event_type: Literal["dataset_start"] = "dataset_start"
    dataset_version: str
    doc_count: int = Field(ge=0)


class DatasetCompleteEvent(BaseModel):
    event_type: Literal["dataset_complete"] = "dataset_complete"
    dataset_version: str
    doc_count: int = Field(ge=0)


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
