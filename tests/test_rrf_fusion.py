from app.rag.hybrid_retriever import reciprocal_rank_fusion
from app.rag.qdrant_store import RetrievalHit


def _hit(doc_id: str, backend: str, score: float, text: str = "sample") -> RetrievalHit:
    return RetrievalHit(
        doc_id=doc_id,
        text=text,
        metadata={"title": f"Title {doc_id}", "year": 2020, "doc_type": "title_overview"},
        score=score,
        backend=backend,
    )


def test_rrf_boosts_documents_present_in_both_backends() -> None:
    qdrant_hits = [_hit("a", "qdrant", 0.9), _hit("b", "qdrant", 0.8)]
    os_hits = [_hit("b", "opensearch", 8.5), _hit("c", "opensearch", 7.0)]

    fused = reciprocal_rank_fusion([qdrant_hits, os_hits], rrf_k=60, top_k=3)
    assert [item[0].doc_id for item in fused] == ["b", "a", "c"]
    assert fused[0][2] == ["qdrant", "opensearch"]
    assert fused[0][1] > fused[1][1] > fused[2][1]


def test_rrf_respects_top_k() -> None:
    hits = [_hit(str(i), "qdrant", 1.0 - i * 0.05) for i in range(10)]
    fused = reciprocal_rank_fusion([hits], rrf_k=60, top_k=4)
    assert len(fused) == 4
