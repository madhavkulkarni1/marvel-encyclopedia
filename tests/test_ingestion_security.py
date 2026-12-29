from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from app.common.config import Settings
from app.common.models import DeadLetterEvent, NormalizedDocEvent
from app.common.security import MAX_CSV_FILE_BYTES, redact_secret_material
from app.ingest.consumer import IngestionConsumer
from app.ingest.csv_loader import (
    _clean_str,
    compute_dataset_version,
    load_normalized_documents,
)


def _csv_dir(tmp_path: Path, **overrides: str) -> Path:
    base = {
        "marvel_master.csv": (
            "id,title,year,tmdb_id,universe,mcu_phase,type,is_mcu_canon,is_animated,"
            "imdb_rating,tmdb_rating,plot,director,actors,top5_cast\n"
            "1,Captain America,1944,123,Pre-MCU,Pre-MCU,movie,0,0,5.0,5.0,"
            "A Marvel story,Director,Actor One,Actor One\n"
        ),
        "marvel_rag.csv": "id,document\n1,Title: Captain America (1944)\n",
        "marvel_cast.csv": (
            "title,year,actor_name,character,cast_order\n"
            "Captain America,1944,Lionel Atwill,Cyrus Maldor,1\n"
        ),
        "marvel_ratings.csv": "title,year,source,score\nCaptain America,1944,imdb,5.0\n",
    }
    base.update(overrides)
    for name, content in base.items():
        (tmp_path / name).write_text(content, encoding="utf-8")
    return tmp_path


def test_csv_loader_enforces_size_and_fixed_filenames(tmp_path: Path) -> None:
    csv_dir = _csv_dir(tmp_path)
    assert compute_dataset_version(csv_dir).startswith("v-")

    # Oversized file is rejected before reading.
    original_master = (tmp_path / "marvel_master.csv").read_bytes()
    (tmp_path / "marvel_master.csv").write_bytes(b"A" * (MAX_CSV_FILE_BYTES + 1))
    with pytest.raises(ValueError, match="size outside allowed bounds"):
        compute_dataset_version(csv_dir)
    (tmp_path / "marvel_master.csv").write_bytes(original_master)

    # Path traversal is not possible: only fixed filenames inside csv_dir are read.
    outside = tmp_path.parent / "marvel_cast.csv"
    outside.write_text("malicious,outside,data\n", encoding="utf-8")
    docs = load_normalized_documents(csv_dir)
    assert any("Lionel Atwill as Cyrus Maldor" in d.text for d in docs)
    assert all("malicious" not in d.text for d in docs)
    outside.unlink(missing_ok=True)


def test_csv_loader_redacts_secrets_and_bounds_content(tmp_path: Path) -> None:
    csv_dir = _csv_dir(
        tmp_path,
        **{
            "marvel_rag.csv": (
                "id,document\n"
                "1,Title: Captain America (1944) AKIA1234567890ABCDEF "
                "GRAFANA_ADMIN_PASSWORD=supersecret\n"
            )
        },
    )
    docs = load_normalized_documents(csv_dir)
    joined = "\n".join(d.text for d in docs)
    assert "[REDACTED]" in joined
    assert "AKIA1234567890ABCDEF" not in joined
    assert "supersecret" not in joined
    assert _clean_str("password=leakme123") == "[REDACTED]"
    assert redact_secret_material("normal Marvel title") == "normal Marvel title"


def test_normalized_doc_event_rejects_malicious_kafka_payloads() -> None:
    valid = {
        "doc_id": "9b187906cb32cae147a554cacccf0735",
        "point_uuid": "00acd52f-5029-1e30-e324-a448c3115787",
        "doc_type": "cast_roster",
        "text": "Lionel Atwill as Cyrus Maldor",
        "metadata": {"title": "Captain America", "secret": "hunter2"},
        "dataset_version": "v-afa1c6a12089",
    }
    event = NormalizedDocEvent.model_validate(valid)
    assert "secret" not in event.metadata
    assert str(event.point_uuid) == "00acd52f-5029-1e30-e324-a448c3115787"

    for field, bad_value in (
        ("doc_id", "../../etc/passwd"),
        ("point_uuid", "not-a-uuid"),
        ("text", "A" * 20000),
        ("dataset_version", "evil/version:../"),
        ("metadata", {"a": "b"} | {f"k{i}": "v" for i in range(60)}),
    ):
        with pytest.raises(ValidationError):
            NormalizedDocEvent.model_validate({**valid, field: bad_value})


def test_dlq_sanitizes_secret_material_and_truncates_payload() -> None:
    cfg = Settings()
    with patch("app.ingest.consumer.Producer"):
        consumer = IngestionConsumer(cfg)
        consumer.producer = MagicMock()
        raw = "AKIA1234567890ABCDEF " + "A" * 5000
        consumer._send_to_dlq(raw, RuntimeError("password=hunter2"))
    published = consumer.producer.produce.call_args.kwargs["value"]
    dlq = DeadLetterEvent.model_validate_json(published.decode("utf-8"))
    assert "AKIA1234567890ABCDEF" not in dlq.raw_payload
    assert "hunter2" not in dlq.error
    assert len(dlq.raw_payload) <= 2048 + len(" [truncated]")
    assert "[REDACTED]" in dlq.raw_payload
    consumer.http.close()


