from __future__ import annotations

import time
from typing import Any

from opensearchpy import OpenSearch

from app.common.config import Settings
from app.common.models import NormalizedDocEvent, QueryFilters
from app.common.security import (
    MAX_FILTER_STR_CHARS,
    MAX_QUERY_CHARS,
    sanitize_metadata,
    sanitize_untrusted_text,
)
from app.common.telemetry import RAG_RETRIEVAL_DURATION
from app.rag.qdrant_store import RetrievalHit

INDEX_DEFINITION: dict[str, Any] = {
    "settings": {
        "number_of_shards": 1,
        "number_of_replicas": 0,
        "analysis": {
            "filter": {
                "marvel_synonyms": {
                    "type": "synonym_graph",
                    "synonyms": [
                        "cap, captain america",
                        "spidey, spider-man, spiderman",
                        "im, iron man",
                        "mcu, marvel cinematic universe",
                    ],
                },
                "autocomplete_filter": {
                    "type": "edge_ngram",
                    "min_gram": 3,
                    "max_gram": 15,
                },
            },
            "analyzer": {
                "marvel_text": {
                    "tokenizer": "standard",
                    "filter": ["lowercase", "asciifolding", "marvel_synonyms"],
                },
                "marvel_ngram": {
                    "tokenizer": "standard",
                    "filter": ["lowercase", "asciifolding", "autocomplete_filter"],
                },
            },
        },
    },
    "mappings": {
        "properties": {
            "doc_id": {"type": "keyword"},
            "doc_type": {"type": "keyword"},
            "title": {
                "type": "text",
                "analyzer": "marvel_text",
                "fields": {
                    "ngram": {"type": "text", "analyzer": "marvel_ngram"},
                    "kw": {"type": "keyword"},
                },
            },
            "actors": {
                "type": "text",
                "analyzer": "marvel_text",
                "fields": {"ngram": {"type": "text", "analyzer": "marvel_ngram"}},
            },
            "characters": {
                "type": "text",
                "analyzer": "marvel_text",
                "fields": {"ngram": {"type": "text", "analyzer": "marvel_ngram"}},
            },
            "plot": {"type": "text", "analyzer": "marvel_text"},
            "document": {"type": "text", "analyzer": "marvel_text"},
            "year": {"type": "integer"},
            "universe": {"type": "keyword"},
            "mcu_phase": {"type": "keyword"},
            "type": {"type": "keyword"},
            "is_mcu_canon": {"type": "boolean"},
            "imdb_rating": {"type": "float"},
            "dataset_version": {"type": "keyword"},
        }
    },
}


def build_typo_tolerant_query(query: str, filters: QueryFilters | None = None) -> dict[str, Any]:
    """Construct OpenSearch fuzzy + edge-ngram query with optional metadata filters.

    All user input is passed as structured JSON values (never string concatenation),
    and no script or query_string clauses are emitted.
    """
    safe_query = sanitize_untrusted_text(str(query), MAX_QUERY_CHARS)
    filter_clauses: list[dict[str, Any]] = []
    if filters:
        if filters.year is not None and 1800 <= filters.year <= 2100:
            filter_clauses.append({"term": {"year": int(filters.year)}})
        if filters.universe is not None:
            filter_clauses.append(
                {"term": {"universe": str(filters.universe)[:MAX_FILTER_STR_CHARS]}}
            )
        if filters.mcu_phase is not None:
            filter_clauses.append(
                {"term": {"mcu_phase": str(filters.mcu_phase)[:MAX_FILTER_STR_CHARS]}}
            )
        if filters.is_mcu_canon is not None:
            filter_clauses.append({"term": {"is_mcu_canon": bool(filters.is_mcu_canon)}})
        if filters.doc_type is not None and filters.doc_type in {"title_overview", "cast_roster"}:
            filter_clauses.append({"term": {"doc_type": filters.doc_type}})

    return {
        "bool": {
            "should": [
                {
                    "multi_match": {
                        "query": safe_query,
                        "fields": ["title^4", "characters^3", "actors^3", "plot^1.5", "document"],
                        "type": "best_fields",
                        "fuzziness": "AUTO",
                        "prefix_length": 1,
                        "max_expansions": 50,
                    }
                },
                {
                    "multi_match": {
                        "query": safe_query,
                        "fields": ["title.ngram^2", "actors.ngram^2", "characters.ngram^2"],
                        "type": "phrase_prefix",
                    }
                },
            ],
            "minimum_should_match": 1,
            "filter": filter_clauses,
        }
    }


class OpenSearchStore:
    """OpenSearch client for BM25, fuzzy typo tolerance, and phrase suggestions."""

    def __init__(self, settings: Settings, client: OpenSearch | None = None) -> None:
        self.settings = settings
        self.index = settings.opensearch_index
        if client is not None:
            self.client = client
        else:
            auth = (
                (settings.opensearch_username, settings.opensearch_password)
                if settings.opensearch_username
                else None
            )
            self.client = OpenSearch(
                hosts=[settings.opensearch_url],
                http_auth=auth,
                verify_certs=settings.opensearch_verify_certs,
                ssl_show_warn=False,
            )

    def ping(self) -> bool:
        try:
            return bool(self.client.ping())
        except Exception:
            return False

    def ensure_index(self) -> None:
        if not self.client.indices.exists(index=self.index):
            self.client.indices.create(index=self.index, body=INDEX_DEFINITION)

    def index_document(self, event: NormalizedDocEvent) -> None:
        # Canonical fields are applied last so untrusted metadata cannot override them.
        body = {
            **event.metadata,
            "doc_id": event.doc_id,
            "doc_type": event.doc_type,
            "document": event.text,
            "dataset_version": event.dataset_version,
        }
        self.client.index(index=self.index, id=event.doc_id, body=body, refresh=False)

    def search(
        self,
        query: str,
        filters: QueryFilters | None = None,
        top_k: int = 15,
    ) -> list[RetrievalHit]:
        t0 = time.perf_counter()
        try:
            body = {
                "size": max(1, min(int(top_k), 20)),
                "query": build_typo_tolerant_query(query, filters),
            }
            resp = self.client.search(index=self.index, body=body)
            hits: list[RetrievalHit] = []
            for item in resp.get("hits", {}).get("hits", []):
                src = dict(item.get("_source", {}))
                doc_id = str(src.get("doc_id") or item.get("_id"))[:64]
                text = sanitize_untrusted_text(str(src.pop("document", "")))
                hits.append(
                    RetrievalHit(
                        doc_id=doc_id,
                        text=text,
                        metadata=sanitize_metadata(src),
                        score=float(item.get("_score") or 0.0),
                        backend="opensearch",
                    )
                )
            return hits
        finally:
            RAG_RETRIEVAL_DURATION.labels(backend="opensearch").observe(time.perf_counter() - t0)

    def suggest_correction(self, query: str) -> str | None:
        """Use OpenSearch phrase suggester as fallback when fuzzy hits are weak."""
        body = {
            "size": 0,
            "suggest": {
                "text": sanitize_untrusted_text(str(query), MAX_QUERY_CHARS),
                "title_phrase": {
                    "phrase": {
                        "field": "document",
                        "size": 1,
                        "gram_size": 2,
                        "direct_generator": [
                            {"field": "document", "suggest_mode": "always", "prefix_length": 0}
                        ],
                    }
                },
            },
        }
        try:
            resp = self.client.search(index=self.index, body=body)
            options = resp.get("suggest", {}).get("title_phrase", [{}])[0].get("options", [])
            if options:
                suggestion = str(options[0].get("text", "")).strip()
                if suggestion and suggestion.lower() != query.lower():
                    return suggestion
        except Exception:
            return None
        return None
