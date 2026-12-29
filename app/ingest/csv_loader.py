from __future__ import annotations

import csv
import hashlib
import io
import logging
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Any
from uuid import UUID

from app.common.models import DocType, NormalizedDocEvent
from app.common.security import (
    MAX_CSV_FILE_BYTES,
    MAX_CSV_ROWS,
    MAX_DOC_TEXT_CHARS,
    MAX_METADATA_FIELD_CHARS,
    count_injection_signals,
    redact_secret_material,
    sanitize_untrusted_text,
)

logger = logging.getLogger(__name__)

REQUIRED_FILES = (
    "marvel_master.csv",
    "marvel_rag.csv",
    "marvel_cast.csv",
    "marvel_ratings.csv",
)


def _safe_int(val: str | None) -> int | None:
    if val is None:
        return None
    cleaned = val.strip()
    if not cleaned or cleaned.upper() in {"N/A", "NONE", "NAN"}:
        return None
    try:
        return int(float(cleaned))
    except ValueError:
        return None


def _safe_float(val: str | None) -> float | None:
    if val is None:
        return None
    cleaned = val.strip()
    if not cleaned or cleaned.upper() in {"N/A", "NONE", "NAN"}:
        return None
    try:
        return float(cleaned.replace(",", ""))
    except ValueError:
        return None


def _safe_bool(val: str | None) -> bool:
    return (val or "").strip() in {"1", "true", "True", "TRUE", "yes"}


def _clean_str(val: str | None) -> str:
    if not val:
        return ""
    cleaned = val.strip()
    if cleaned.upper() in {"N/A", "NONE"}:
        return ""
    cleaned = redact_secret_material(cleaned)
    return sanitize_untrusted_text(cleaned, MAX_METADATA_FIELD_CHARS)


def _validate_csv_file(path: Path) -> bytes:
    """Read a fixed-name CSV with strict UTF-8 decoding and size limits."""
    if not path.is_file():
        raise FileNotFoundError(f"Missing required CSV file: {path}")
    size = path.stat().st_size
    if size == 0 or size > MAX_CSV_FILE_BYTES:
        raise ValueError(f"CSV file size outside allowed bounds: {path.name}")
    return path.read_bytes()


def compute_dataset_version(csv_dir: Path) -> str:
    """Compute a deterministic short version hash across all 4 Marvel CSV files."""
    hasher = hashlib.sha256()
    for name in REQUIRED_FILES:
        file_path = csv_dir / name
        raw = _validate_csv_file(file_path)
        hasher.update(name.encode("utf-8"))
        hasher.update(raw)
    return f"v-{hasher.hexdigest()[:12]}"


def make_doc_ids(
    doc_type: DocType,
    master_id: str,
    tmdb_id: str,
    title: str,
    year: int | None,
    chunk_idx: int,
) -> tuple[str, UUID]:
    """Return deterministic (32-char hex doc_id, UUID for Qdrant)."""
    raw = f"{doc_type}|{master_id}|{tmdb_id}|{title}|{year or ''}|{chunk_idx}"
    doc_id = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
    return doc_id, uuid.UUID(doc_id)


def _read_csv(path: Path) -> list[dict[str, str]]:
    raw = _validate_csv_file(path)
    text = raw.decode("utf-8", errors="strict")
    rows = list(csv.DictReader(io.StringIO(text, newline="")))
    if len(rows) > MAX_CSV_ROWS:
        raise ValueError(f"CSV row count exceeds limit of {MAX_CSV_ROWS}: {path.name}")
    signals = sum(
        count_injection_signals(" ".join(str(v or "") for v in row.values())) for row in rows
    )
    if signals:
        logger.warning(
            "Heuristic injection signals observed in %s (count=%d); treating content as untrusted",
            path.name,
            signals,
        )
    return rows


def load_normalized_documents(
    csv_dir: Path,
    cast_chunk_size: int = 15,
    dataset_version: str | None = None,
) -> list[NormalizedDocEvent]:
    """Join all 4 Marvel CSVs into deterministic title_overview and cast_roster chunks."""
    version = dataset_version or compute_dataset_version(csv_dir)

    master_rows = _read_csv(csv_dir / "marvel_master.csv")
    rag_rows = _read_csv(csv_dir / "marvel_rag.csv")
    cast_rows = _read_csv(csv_dir / "marvel_cast.csv")
    ratings_rows = _read_csv(csv_dir / "marvel_ratings.csv")

    rag_by_id: dict[str, dict[str, str]] = {row["id"]: row for row in rag_rows}

    cast_by_key: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for row in cast_rows:
        cast_by_key[(row["title"], row["year"])].append(row)
    for entries in cast_by_key.values():
        entries.sort(key=lambda r: _safe_int(r.get("cast_order")) or 9999)

    ratings_by_key: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
    for row in ratings_rows:
        score = _clean_str(row.get("score"))
        if score:
            ratings_by_key[(row["title"], row["year"])][row["source"]] = score

    docs: list[NormalizedDocEvent] = []

    for master in master_rows:
        master_id = _clean_str(master.get("id"))[:64]
        title = _clean_str(master.get("title"))
        year_str = _clean_str(master.get("year"))[:16]
        year = _safe_int(year_str)
        tmdb_id = _clean_str(master.get("tmdb_id"))
        universe = _clean_str(master.get("universe")) or "Unknown"
        mcu_phase = _clean_str(master.get("mcu_phase")) or "Unknown"
        media_type = _clean_str(master.get("type")) or "movie"
        is_mcu_canon = _safe_bool(master.get("is_mcu_canon"))
        is_animated = _safe_bool(master.get("is_animated"))
        imdb_rating = _safe_float(master.get("imdb_rating"))
        tmdb_rating = _safe_float(master.get("tmdb_rating"))
        plot = _clean_str(master.get("plot"))
        director = _clean_str(master.get("director")) or _clean_str(master.get("directors"))
        actors = _clean_str(master.get("actors"))
        top5_cast = _clean_str(master.get("top5_cast"))

        rag_row = rag_by_id.get(master_id, {})
        base_doc = sanitize_untrusted_text(
            redact_secret_material(rag_row.get("document") or ""), MAX_DOC_TEXT_CHARS
        )

        title_ratings = ratings_by_key.get((title, year_str), {})
        ratings_line = _clean_str(
            ", ".join(f"{src}: {val}" for src, val in sorted(title_ratings.items()))
        )
        cast_entries = cast_by_key.get((title, year_str), [])
        character_names = [
            _clean_str(c.get("character")) for c in cast_entries if _clean_str(c.get("character"))
        ]
        actor_names = [
            _clean_str(c.get("actor_name")) for c in cast_entries if _clean_str(c.get("actor_name"))
        ]
        combined_actors = ", ".join(dict.fromkeys(actor_names)) or actors or top5_cast
        combined_chars = ", ".join(dict.fromkeys(character_names))

        overview_parts = (
            [base_doc]
            if base_doc
            else [f"Title: {title}\nYear: {year_str}\nPlot: {plot}"]
        )
        if ratings_line:
            overview_parts.append(f"Normalized Ratings: {ratings_line}")
        overview_parts.append(f"MCU Canon: {'Yes' if is_mcu_canon else 'No'} | Type: {media_type}")
        overview_text = sanitize_untrusted_text("\n".join(overview_parts), MAX_DOC_TEXT_CHARS)

        doc_id, point_uuid = make_doc_ids("title_overview", master_id, tmdb_id, title, year, 0)
        overview_meta: dict[str, Any] = {
            "master_id": master_id,
            "tmdb_id": tmdb_id,
            "title": title,
            "year": year,
            "universe": universe,
            "mcu_phase": mcu_phase,
            "type": media_type,
            "is_mcu_canon": is_mcu_canon,
            "is_animated": is_animated,
            "imdb_rating": imdb_rating,
            "tmdb_rating": tmdb_rating,
            "director": director,
            "actors": combined_actors,
            "characters": combined_chars,
            "plot": plot,
            "doc_type": "title_overview",
        }
        docs.append(
            NormalizedDocEvent(
                doc_id=doc_id,
                point_uuid=point_uuid,
                doc_type="title_overview",
                text=overview_text,
                metadata=overview_meta,
                dataset_version=version,
            )
        )

        # Build chunked cast_roster documents for full cast/character retrieval
        if cast_entries:
            total_chunks = (len(cast_entries) + cast_chunk_size - 1) // cast_chunk_size
            for chunk_idx in range(total_chunks):
                start = chunk_idx * cast_chunk_size
                batch = cast_entries[start : start + cast_chunk_size]
                pairs = []
                batch_actors = []
                batch_chars = []
                for entry in batch:
                    actor = _clean_str(entry.get("actor_name"))
                    char = _clean_str(entry.get("character"))
                    if actor:
                        batch_actors.append(actor)
                    if char:
                        batch_chars.append(char)
                    if actor and char:
                        pairs.append(f"{actor} as {char}")
                    elif actor:
                        pairs.append(actor)

                cast_text = sanitize_untrusted_text(
                    f"Title: {title} ({year_str})\n"
                    f"Universe: {universe} | MCU Phase: {mcu_phase}\n"
                    f"Cast Roster (Part {chunk_idx + 1}/{total_chunks}): "
                    + "; ".join(pairs),
                    MAX_DOC_TEXT_CHARS,
                )
                c_doc_id, c_uuid = make_doc_ids(
                    "cast_roster", master_id, tmdb_id, title, year, chunk_idx
                )
                cast_meta: dict[str, Any] = {
                    "master_id": master_id,
                    "tmdb_id": tmdb_id,
                    "title": title,
                    "year": year,
                    "universe": universe,
                    "mcu_phase": mcu_phase,
                    "type": media_type,
                    "is_mcu_canon": is_mcu_canon,
                    "is_animated": is_animated,
                    "imdb_rating": imdb_rating,
                    "tmdb_rating": tmdb_rating,
                    "actors": ", ".join(batch_actors),
                    "characters": ", ".join(batch_chars),
                    "plot": "",
                    "doc_type": "cast_roster",
                }
                docs.append(
                    NormalizedDocEvent(
                        doc_id=c_doc_id,
                        point_uuid=c_uuid,
                        doc_type="cast_roster",
                        text=cast_text,
                        metadata=cast_meta,
                        dataset_version=version,
                    )
                )

    return docs
