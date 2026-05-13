"""
Unit tests for rag/retriever.py utility functions.

No Azure services needed — tests cover pure Python logic only.
"""

from models.search import SearchResult
from rag.retriever import _rrf_merge


def _result(id: str, score: float = 0.5, reranker_score: float | None = None) -> SearchResult:
    return SearchResult(
        id=id,
        content=f"content-{id}",
        title="doc.pdf",
        source_url="https://example.com",
        score=score,
        reranker_score=reranker_score,
    )


# ── _rrf_merge ────────────────────────────────────────────────────────────────

def test_single_list_returns_top_k():
    results = [_result(f"doc-{i}") for i in range(10)]
    merged = _rrf_merge([results], top_k=5)
    assert len(merged) == 5
    # First result in input should still rank first
    assert merged[0].id == "doc-0"


def test_empty_lists_return_empty():
    merged = _rrf_merge([[], []], top_k=5)
    assert merged == []


def test_document_in_multiple_lists_gets_boosted():
    # doc-A appears in both lists; doc-B only in list 1; doc-C only in list 2
    list1 = [_result("doc-A"), _result("doc-B")]
    list2 = [_result("doc-A"), _result("doc-C")]
    merged = _rrf_merge([list1, list2], top_k=3)
    ids = [r.id for r in merged]
    # doc-A should rank first (appears in both lists)
    assert ids[0] == "doc-A"


def test_deduplication_no_repeated_ids():
    list1 = [_result("doc-A"), _result("doc-B")]
    list2 = [_result("doc-B"), _result("doc-C")]
    merged = _rrf_merge([list1, list2], top_k=5)
    ids = [r.id for r in merged]
    assert len(ids) == len(set(ids)), "Merged results must have unique IDs"


def test_top_k_limits_output():
    list1 = [_result(f"doc-{i}") for i in range(20)]
    list2 = [_result(f"doc-{i}") for i in range(20)]
    merged = _rrf_merge([list1, list2], top_k=7)
    assert len(merged) == 7


def test_best_reranker_score_kept_for_display():
    # doc-A appears in both lists with different reranker scores
    result_low = _result("doc-A", reranker_score=1.0)
    result_high = _result("doc-A", reranker_score=3.5)
    list1 = [result_low]
    list2 = [result_high]
    merged = _rrf_merge([list1, list2], top_k=5)
    doc_a = next(r for r in merged if r.id == "doc-A")
    # Should keep the higher reranker score for display in citations
    assert doc_a.reranker_score == 3.5


def test_preserves_result_metadata():
    result = _result("doc-X")
    merged = _rrf_merge([[result]], top_k=5)
    assert merged[0].content == "content-doc-X"
    assert merged[0].title == "doc.pdf"


def test_single_query_ranking_preserved():
    # Without cross-list boosting, order should match the input list
    results = [_result(f"doc-{i}") for i in range(5)]
    merged = _rrf_merge([results], top_k=5)
    assert [r.id for r in merged] == [r.id for r in results]
