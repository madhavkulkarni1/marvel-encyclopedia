import csv
from pathlib import Path

from app.ingest.csv_loader import REQUIRED_FILES

ROOT = Path(__file__).resolve().parent.parent


def test_required_csv_files_exist() -> None:
    for filename in REQUIRED_FILES:
        path = ROOT / filename
        assert path.exists(), f"Missing {filename}"
        assert path.stat().st_size > 0


def test_master_and_rag_alignment() -> None:
    with (ROOT / "marvel_master.csv").open(encoding="utf-8", newline="") as f:
        master = list(csv.DictReader(f))
    with (ROOT / "marvel_rag.csv").open(encoding="utf-8", newline="") as f:
        rag = list(csv.DictReader(f))

    assert len(master) == 161
    assert len(rag) == 161
    assert [r["id"] for r in master] == [r["id"] for r in rag]
    assert all(r["document"].strip() for r in rag)


def test_cast_and_ratings_join_to_master() -> None:
    with (ROOT / "marvel_master.csv").open(encoding="utf-8", newline="") as f:
        master_keys = {(r["title"], r["year"]) for r in csv.DictReader(f)}
    with (ROOT / "marvel_cast.csv").open(encoding="utf-8", newline="") as f:
        cast_rows = list(csv.DictReader(f))
    with (ROOT / "marvel_ratings.csv").open(encoding="utf-8", newline="") as f:
        rating_rows = list(csv.DictReader(f))

    assert len(cast_rows) == 1628
    assert len(rating_rows) == 554
    assert all((r["title"], r["year"]) in master_keys for r in cast_rows)
    assert all((r["title"], r["year"]) in master_keys for r in rating_rows)
