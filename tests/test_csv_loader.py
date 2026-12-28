from pathlib import Path

from app.ingest.csv_loader import compute_dataset_version, load_normalized_documents

ROOT = Path(__file__).resolve().parent.parent


def test_load_normalized_documents_deterministic_and_unique() -> None:
    v1 = compute_dataset_version(ROOT)
    v2 = compute_dataset_version(ROOT)
    assert v1 == v2
    assert v1.startswith("v-")

    docs = load_normalized_documents(ROOT, cast_chunk_size=15, dataset_version=v1)
    overview_docs = [d for d in docs if d.doc_type == "title_overview"]
    cast_docs = [d for d in docs if d.doc_type == "cast_roster"]

    assert len(overview_docs) == 161
    assert len(cast_docs) >= 115  # 161 - 46 titles without marvel_cast rows

    # Even titles sharing tmdb_id (1977/1978 Spider-Man) must get unique IDs
    doc_ids = [d.doc_id for d in docs]
    point_uuids = [d.point_uuid for d in docs]
    assert len(doc_ids) == len(set(doc_ids))
    assert len(point_uuids) == len(set(point_uuids))


def test_captain_america_1944_cast_enrichment() -> None:
    docs = load_normalized_documents(ROOT, cast_chunk_size=15)
    cap_cast = [
        d
        for d in docs
        if d.doc_type == "cast_roster"
        and d.metadata["title"] == "Captain America"
        and d.metadata["year"] == 1944
    ]
    assert cap_cast
    joined_text = "\n".join(d.text for d in cap_cast)
    assert "Lionel Atwill as Cyrus Maldor" in joined_text
    assert "Dick Purcell" in joined_text
