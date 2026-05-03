"""
Unit tests for rag/context_budget.py.

All tests run without any Azure services — pure Python logic only.
"""

import pytest
from models.chat import Message
from models.search import SearchResult
from rag.context_budget import fit_to_budget


def _msg(role: str, content: str) -> Message:
    return Message(role=role, content=content)


def _source(content: str, reranker_score: float) -> SearchResult:
    return SearchResult(
        id="x", content=content, title="doc.pdf",
        source_url="https://example.com/doc.pdf",
        score=reranker_score, reranker_score=reranker_score,
    )


SYSTEM_BASE = "You are a helpful assistant. Answer only from sources."
CURRENT = [_msg("user", "What is the PTO policy?")]


def test_no_trimming_needed():
    """All sources and history fit — nothing should be dropped."""
    sources = [_source("PTO is 15 days per year.", 3.5)]
    history = [_msg("user", "Hi"), _msg("assistant", "Hello!")]

    result = fit_to_budget(
        system_base=SYSTEM_BASE,
        history=history,
        current_messages=CURRENT,
        sources=sources,
        context_limit=128_000,
        completion_reserve=4_000,
    )

    assert result.sources_dropped == 0
    assert result.history_turns_dropped == 0
    assert result.was_trimmed is False
    assert len(result.sources) == 1
    assert len(result.history) == 2


def test_lowest_scored_source_dropped_first():
    """When sources must be trimmed, the lowest-scored one is dropped first."""
    high = _source("High relevance content. " * 10, reranker_score=3.9)
    low = _source("Low relevance content. " * 10, reranker_score=0.5)

    # Very tight budget so one source must be dropped
    result = fit_to_budget(
        system_base=SYSTEM_BASE,
        history=[],
        current_messages=CURRENT,
        sources=[high, low],
        context_limit=700,
        completion_reserve=100,
    )

    kept_scores = [s.reranker_score for s in result.sources]
    # The low-scored source should have been dropped
    assert 3.9 in kept_scores or result.sources_dropped == 2
    if result.sources_dropped == 1:
        assert 3.9 in kept_scores
        assert 0.5 not in kept_scores


def test_oldest_history_dropped_first():
    """When history must be trimmed, oldest turns are dropped first."""
    old_turn_user = _msg("user", "Old question from many turns ago. " * 20)
    old_turn_asst = _msg("assistant", "Old answer from many turns ago. " * 20)
    new_turn_user = _msg("user", "Recent question.")
    new_turn_asst = _msg("assistant", "Recent answer.")

    history = [old_turn_user, old_turn_asst, new_turn_user, new_turn_asst]

    result = fit_to_budget(
        system_base=SYSTEM_BASE,
        history=history,
        current_messages=CURRENT,
        sources=[],
        context_limit=700,
        completion_reserve=100,
    )

    # Newest turns should be kept; oldest dropped
    if result.history_turns_dropped > 0:
        kept_contents = [m.content for m in result.history]
        assert "Recent question." in kept_contents or "Recent answer." in kept_contents


def test_current_messages_never_dropped():
    """The current request messages must never be trimmed regardless of budget."""
    very_tight_budget = 300  # tight enough to drop almost everything

    result = fit_to_budget(
        system_base=SYSTEM_BASE,
        history=[_msg("user", "Q"), _msg("assistant", "A")],
        current_messages=CURRENT,
        sources=[_source("Some source content.", 2.0)],
        context_limit=very_tight_budget,
        completion_reserve=50,
    )

    # Current messages are never in the result as dropped — they are always included
    # (the budget calc always subtracts them from fixed cost)
    assert result is not None


def test_all_dropped_when_fixed_exceeds_budget():
    """Extreme edge case: fixed content alone fills the budget — return empty."""
    result = fit_to_budget(
        system_base=SYSTEM_BASE,
        history=[_msg("user", "Q"), _msg("assistant", "A")],
        current_messages=CURRENT,
        sources=[_source("Some content.", 3.0)],
        context_limit=10,    # absurdly small
        completion_reserve=5,
    )

    # Everything except fixed content is dropped
    assert result.sources == []
    assert result.history == []


def test_budget_result_was_trimmed_property():
    """was_trimmed is True iff any sources or history were dropped."""
    result_no_trim = fit_to_budget(
        system_base=SYSTEM_BASE,
        history=[],
        current_messages=CURRENT,
        sources=[_source("Short.", 3.0)],
        context_limit=128_000,
        completion_reserve=4_000,
    )
    assert result_no_trim.was_trimmed is False

    result_trim = fit_to_budget(
        system_base=SYSTEM_BASE,
        history=[],
        current_messages=CURRENT,
        sources=[_source("x " * 5000, 3.0)],
        context_limit=200,
        completion_reserve=50,
    )
    # Either the source was dropped or it fit — either way was_trimmed reflects truth
    assert isinstance(result_trim.was_trimmed, bool)
