"""
CRAG — Corrective RAG.

Standard RAG passes all retrieved chunks to the LLM regardless of how relevant they
are. Azure AI Search always returns top_k results — even when the best match has a
near-zero relevance score. Feeding low-quality chunks to the LLM causes it to either
hallucinate or produce confusing answers that mix unrelated topics.

CRAG adds a relevance gate between retrieval and generation:
  - Score the best retrieved result on a 0–1 scale
  - If the best score < crag_min_score → return a clear "no relevant info" message
  - If the best score ≥ threshold → proceed with generation as normal

The threshold is configurable via CRAG_MIN_SCORE (default 0.25 / 1.0):
  - Below threshold: the retrieved documents are tangentially related at best
  - Above threshold: at least one document directly addresses the query

Score normalisation:
  - Semantic reranker score (0–4) → divided by 4 → 0.0–1.0
  - Raw search score (BM25 + vector RRF): may exceed 1.0, so clamped to 0.0–1.0
  When semantic ranking is enabled, reranker_score is preferred — it is more
  reliable than the raw RRF score for measuring actual passage relevance.
"""

import logging

from models.search import SearchResult

logger = logging.getLogger(__name__)

# Semantic reranker max (Azure AI Search cross-encoder outputs 0–4)
_RERANKER_MAX = 4.0


def normalise_score(result: SearchResult) -> float:
    """
    Returns a 0–1 relevance score for a single search result.
    Prefers reranker_score (cross-encoder, more accurate) over raw search score.
    """
    if result.reranker_score is not None:
        return min(result.reranker_score / _RERANKER_MAX, 1.0)
    # Raw RRF / BM25 scores can exceed 1.0 — clamp to 0–1 range
    return min(max(result.score, 0.0), 1.0)


def evaluate_relevance(
    results: list[SearchResult],
    min_score: float,
) -> tuple[bool, float]:
    """
    Checks whether the retrieved results are relevant enough to answer the query.

    Returns:
        (is_relevant, best_score)
        is_relevant: True when best_score >= min_score — proceed with generation
        best_score:  normalised 0–1 score of the top-ranked result — used for logging
    """
    if not results:
        return False, 0.0

    best_score = max(normalise_score(r) for r in results)
    is_relevant = best_score >= min_score

    if not is_relevant:
        logger.warning(
            "CRAG gate: best relevance score %.3f is below threshold %.3f — "
            "blocking generation to prevent low-quality or hallucinated response.",
            best_score, min_score,
        )

    return is_relevant, best_score
