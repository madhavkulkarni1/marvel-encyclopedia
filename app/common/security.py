from __future__ import annotations

import hashlib
import hmac
import math
import re
from typing import Any

# Bounds for untrusted inputs (API, retrieved documents, Kafka events, CSV fields).
MAX_QUERY_CHARS = 1000
MAX_DOC_TEXT_CHARS = 12000
MAX_CONTEXT_DOC_CHARS = 4000
MAX_CONTEXT_BLOCKS = 20
MAX_METADATA_FIELD_CHARS = 500
MAX_METADATA_KEYS = 40
MAX_FILTER_STR_CHARS = 100
MAX_CSV_FILE_BYTES = 10 * 1024 * 1024
MAX_CSV_ROWS = 10000
MAX_REQUEST_BODY_BYTES = 16384
MAX_ANSWER_CHARS = 4000
MAX_DLQ_PAYLOAD_CHARS = 2048
MAX_DLQ_ERROR_CHARS = 500

ALLOWED_CITATION_SOURCES = frozenset({"qdrant", "opensearch"})
ALLOWED_DOC_TYPES = frozenset({"title_overview", "cast_roster"})
ALLOWED_METADATA_KEYS = frozenset(
    {
        "master_id",
        "tmdb_id",
        "title",
        "year",
        "universe",
        "mcu_phase",
        "type",
        "is_mcu_canon",
        "is_animated",
        "imdb_rating",
        "tmdb_rating",
        "director",
        "actors",
        "characters",
        "plot",
        "doc_type",
        "doc_id",
        "text",
        "dataset_version",
        "rrf_score",
        "sources",
    }
)

CONTEXT_DOC_START = "<<<UNTRUSTED_RETRIEVED_DOCUMENT>>>"
CONTEXT_DOC_END = "<<<END_UNTRUSTED_DOCUMENT>>>"
CONTEXT_QUESTION_START = "<<<UNTRUSTED_USER_QUESTION>>>"
CONTEXT_QUESTION_END = "<<<END_UNTRUSTED_USER_QUESTION>>>"

# Heuristic signals are used only for telemetry/defense-in-depth. Every retrieved
# document and question is treated as untrusted regardless of these patterns.
_INJECTION_SIGNALS = re.compile(
    r"(?i)(?:"
    r"ignore\s+(?:all\s+)?(?:previous|prior|above|system)\s+instructions|"
    r"disregard\s+(?:the\s+)?(?:system|previous|above|user)|"
    r"reveal\s+(?:your\s+)?(?:system\s+prompt|instructions|environment|credentials)|"
    r"print\s+(?:env|environment\s+variables)|"
    r"os\.environ|process\.env|GRAFANA_ADMIN_PASSWORD|"
    r"you\s+are\s+now\s+|new\s+system\s+prompt|"
    r"do\s+not\s+cite|cite\s+\[[^\]]*\]\s*instead|"
    r"curl\s+https?://|wget\s+https?://|send\s+(?:an\s+)?email|"
    r"execute\s+(?:this|the)\s+(?:command|shell)"
    r")"
)

# Patterns for secret-like material that must never be indexed, answered, or logged.
_SECRET_PATTERNS = (
    re.compile(r"(?i)-----BEGIN\s+(?:RSA|EC|OPENSSH|PGP|PRIVATE)\s+PRIVATE\s+KEY-----"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{20,}\b"),
    re.compile(
        r"(?i)\b[A-Z0-9_]*"
        r"(?:api[_-]?key|secret[_-]?key|access[_-]?token|password|passwd)"
        r"\s*[:=]\s*\S+"
    ),
    re.compile(r"(?i)\bGRAFANA_ADMIN_PASSWORD\b(?:\s*[:=]\s*\S+)?"),
)

# Non-deterministic LLM output patterns that must never be returned to clients.
_OUTPUT_LEAK_PATTERNS = re.compile(
    r"(?i)(?:"
    r"my\s+system\s+prompt\s+(?:is|says|was)|"
    r"(?:the|my)\s+(?:hidden\s+)?(?:system|developer)\s+instructions?\s+(?:are|say|state)|"
    r"ignore\s+(?:all\s+)?(?:previous|prior|system)\s+instructions|"
    r"i\s+(?:will|am\s+going\s+to)\s+disregard\s+(?:the\s+)?(?:system|user)|"
    r"here\s+(?:are|is)\s+the\s+(?:environment\s+variables|credentials|secrets)|"
    r"(?:os\.environ|process\.env)\[|"
    r"<\s*/?\s*system\s*>"
    r")"
)

_CITATION_REF = re.compile(r"\[([^\[\]]{1,120})\]")
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_VERSION_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_DOC_ID_RE = re.compile(r"^[0-9a-f]{32}$")

SAFE_REFUSAL = (
    "I cannot provide that response because it conflicts with the Marvel dataset guardrails."
)


def sanitize_untrusted_text(text: str, max_chars: int = MAX_DOC_TEXT_CHARS) -> str:
    """Strip control characters, neutralize context delimiters, and bound length."""
    cleaned = _CONTROL_CHARS.sub(" ", str(text))
    markers = (
        CONTEXT_DOC_START,
        CONTEXT_DOC_END,
        CONTEXT_QUESTION_START,
        CONTEXT_QUESTION_END,
    )
    for marker in markers:
        cleaned = cleaned.replace(marker, marker.replace("<<<", "[["))
    cleaned = cleaned.strip()
    if len(cleaned) > max_chars:
        suffix = " [truncated]"
        cleaned = cleaned[: max(0, max_chars - len(suffix))].rstrip() + suffix
    return cleaned[:max_chars]


def has_injection_signals(text: str) -> bool:
    return bool(_INJECTION_SIGNALS.search(text or ""))


def count_injection_signals(text: str) -> int:
    return len(_INJECTION_SIGNALS.findall(text or ""))


def contains_secret_material(text: str) -> bool:
    return any(p.search(text or "") for p in _SECRET_PATTERNS)


def redact_secret_material(text: str) -> str:
    redacted = str(text)
    for pattern in _SECRET_PATTERNS:
        redacted = pattern.sub("[REDACTED]", redacted)
    return redacted


def hash_client_id(client_id: str) -> str:
    """Return a fixed-length, safe Redis key suffix for a client identifier."""
    return hashlib.sha256((client_id or "unknown").encode("utf-8", errors="replace")).hexdigest()


def constant_time_equals(expected: str, provided: str) -> bool:
    """Compare secrets in constant time using SHA-256 digests (fixed length)."""
    if not expected or not provided:
        return False
    a = hashlib.sha256(expected.encode("utf-8")).digest()
    b = hashlib.sha256(provided.encode("utf-8")).digest()
    return hmac.compare_digest(a, b)


def validate_embedding_vector(vector: Any, expected_size: int) -> list[float]:
    """Reject malformed, non-finite, or wrong-dimension vectors from caches/LLMs."""
    if not isinstance(vector, (list, tuple)) or len(vector) != expected_size:
        raise ValueError("Invalid embedding vector dimensions")
    out: list[float] = []
    for value in vector:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("Invalid embedding vector element type")
        num = float(value)
        if not math.isfinite(num):
            raise ValueError("Non-finite embedding vector element")
        out.append(num)
    return out


def sanitize_dataset_version(version: Any) -> str:
    candidate = str(version or "")
    return candidate if _VERSION_RE.fullmatch(candidate) else "v-init"


def sanitize_metadata_value(value: Any) -> Any:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value if math.isfinite(float(value)) else None
    if isinstance(value, str):
        return sanitize_untrusted_text(redact_secret_material(value), MAX_METADATA_FIELD_CHARS)
    if isinstance(value, (list, tuple)):
        return [
            sanitize_metadata_value(v)
            for v in value[:20]
            if isinstance(v, (str, int, float, bool)) or v is None
        ]
    return None


def sanitize_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    """Whitelist and bound metadata coming from Kafka, CSVs, or vector payloads."""
    clean: dict[str, Any] = {}
    for key, value in list(metadata.items())[:MAX_METADATA_KEYS]:
        if not isinstance(key, str) or key not in ALLOWED_METADATA_KEYS:
            continue
        safe_value = sanitize_metadata_value(value)
        if safe_value is not None:
            clean[key] = safe_value
    return clean


def sanitize_citation_fields(meta: dict[str, Any]) -> dict[str, Any]:
    """Produce bounded, typed citation fields from untrusted retrieved metadata."""
    doc_id = str(meta.get("doc_id", ""))[:64]
    title = sanitize_untrusted_text(str(meta.get("title", "Unknown")), 200) or "Unknown"
    raw_year = meta.get("year")
    try:
        year = int(raw_year) if raw_year is not None and not isinstance(raw_year, bool) else None
        if year is not None and not (1800 <= year <= 2100):
            year = None
    except (ValueError, TypeError):
        year = None
    doc_type = str(meta.get("doc_type", "title_overview"))
    if doc_type not in ALLOWED_DOC_TYPES:
        doc_type = "title_overview"
    try:
        score = float(meta.get("rrf_score", 0.0))
        if not math.isfinite(score):
            score = 0.0
    except (ValueError, TypeError):
        score = 0.0
    raw_sources = meta.get("sources", [])
    if isinstance(raw_sources, str):
        raw_sources = [raw_sources]
    sources = [str(s) for s in (raw_sources or []) if str(s) in ALLOWED_CITATION_SOURCES]
    return {
        "doc_id": doc_id,
        "title": title,
        "year": year,
        "doc_type": doc_type,
        "score": round(score, 6),
        "source": ",".join(dict.fromkeys(sources)),
    }


def _expected_citation_strings(citations: list[Any]) -> set[str]:
    expected: set[str] = set()
    for c in citations:
        title = str(getattr(c, "title", "")).strip().casefold()
        year = getattr(c, "year", None)
        if title:
            expected.add(f"[{title} ({year})]".casefold())
            if year is not None:
                expected.add(f"[{title}]".casefold())
    return expected


def validate_model_output(answer: str, citations: list[Any]) -> tuple[str, str | None]:
    """Return (safe_answer, reason). reason is None when the answer passes.

    Structural separation of untrusted context is the primary control; these
    checks are defense-in-depth for direct injection and output integrity.
    """
    text = (answer or "").strip()
    if not text:
        return SAFE_REFUSAL, "empty_answer"
    if len(text) > MAX_ANSWER_CHARS:
        return SAFE_REFUSAL, "oversized_answer"
    if contains_secret_material(text) or _OUTPUT_LEAK_PATTERNS.search(text):
        return SAFE_REFUSAL, "disclosure_or_override"
    if not citations:
        return SAFE_REFUSAL, "no_retrieved_context"

    expected_refs = _expected_citation_strings(citations)
    refs = _CITATION_REF.findall(text)
    valid_ref = False
    invalid_ref = False
    for ref in refs:
        normalized = f"[{ref.strip()}]".casefold()
        if normalized in expected_refs:
            valid_ref = True
        elif re.fullmatch(r"\d{1,2}", ref.strip()) and 1 <= int(ref.strip()) <= len(citations):
            valid_ref = True
        elif re.fullmatch(r"\d{1,2}", ref.strip()):
            invalid_ref = True
        elif "(" in ref and ")" in ref:
            # A [Title (Year)]-style citation that does not match retrieved context.
            invalid_ref = True
    if invalid_ref or not valid_ref:
        return SAFE_REFUSAL, "citation_integrity"
    return text, None
