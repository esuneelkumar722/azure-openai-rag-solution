"""
Unit tests for core/content_safety.py.

All Azure SDK calls are mocked — no real Content Safety resource needed.
Tests verify: safe pass-through, blocking on threshold, fail-open on errors.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest
from core.content_safety import check_text


def _make_client(category_scores: list[tuple[str, int]]) -> AsyncMock:
    """
    Build a mock ContentSafetyClient that returns the given category scores.

    Args:
        category_scores: list of (category_name, severity) tuples.
    """
    items = []
    for cat, severity in category_scores:
        item = MagicMock()
        item.category = cat
        item.severity = severity
        items.append(item)

    mock_response = MagicMock()
    mock_response.categories_analysis = items

    client = AsyncMock()
    client.analyze_text = AsyncMock(return_value=mock_response)
    return client


@pytest.mark.asyncio
async def test_safe_text_returns_is_safe_true():
    """Normal text that scores 0 across all categories should pass."""
    client = _make_client([("Hate", 0), ("Violence", 0), ("Sexual", 0), ("SelfHarm", 0)])

    result = await check_text(client, "What is the PTO policy?", block_threshold=4)

    assert result.is_safe is True
    assert result.flagged_category == ""


@pytest.mark.asyncio
async def test_text_above_threshold_is_blocked():
    """Text scoring at or above block_threshold in any category should be blocked."""
    client = _make_client([("Hate", 0), ("Violence", 4), ("Sexual", 0), ("SelfHarm", 0)])

    result = await check_text(client, "Some violent content.", block_threshold=4)

    assert result.is_safe is False
    assert "Violence" in result.flagged_category
    assert result.severity == 4


@pytest.mark.asyncio
async def test_text_below_threshold_is_not_blocked():
    """Text scoring below block_threshold should pass even if non-zero."""
    client = _make_client([("Hate", 2), ("Violence", 0), ("Sexual", 0), ("SelfHarm", 0)])

    result = await check_text(client, "Mild content.", block_threshold=4)

    assert result.is_safe is True


@pytest.mark.asyncio
async def test_strict_threshold_blocks_low_severity():
    """With threshold=2, even low-severity content (score=2) is blocked."""
    client = _make_client([("Hate", 2), ("Violence", 0), ("Sexual", 0), ("SelfHarm", 0)])

    result = await check_text(client, "Borderline content.", block_threshold=2)

    assert result.is_safe is False
    assert result.severity == 2


@pytest.mark.asyncio
async def test_empty_text_skips_api_call():
    """Empty or whitespace-only text should return safe without calling the API."""
    client = AsyncMock()

    result = await check_text(client, "   ", block_threshold=4)

    assert result.is_safe is True
    client.analyze_text.assert_not_called()


@pytest.mark.asyncio
async def test_fails_open_on_http_error():
    """An HTTP error from the Content Safety API should return is_safe=True (fail-open)."""
    from azure.core.exceptions import HttpResponseError

    client = AsyncMock()
    client.analyze_text = AsyncMock(
        side_effect=HttpResponseError(message="Service unavailable", response=MagicMock(status_code=503))
    )

    result = await check_text(client, "Some message.", block_threshold=4)

    assert result.is_safe is True


@pytest.mark.asyncio
async def test_fails_open_on_unexpected_exception():
    """Any unexpected exception should return is_safe=True (fail-open)."""
    client = AsyncMock()
    client.analyze_text = AsyncMock(side_effect=RuntimeError("unexpected"))

    result = await check_text(client, "Some message.", block_threshold=4)

    assert result.is_safe is True


@pytest.mark.asyncio
async def test_fail_closed_raises_on_http_error():
    """With fail_open=False, an HTTP error should propagate as an exception."""
    from azure.core.exceptions import HttpResponseError

    client = AsyncMock()
    client.analyze_text = AsyncMock(
        side_effect=HttpResponseError(message="Service unavailable", response=MagicMock(status_code=503))
    )

    with pytest.raises(HttpResponseError):
        await check_text(client, "Some message.", block_threshold=4, fail_open=False)


@pytest.mark.asyncio
async def test_fail_closed_raises_on_unexpected_exception():
    """With fail_open=False, any unexpected exception should propagate."""
    client = AsyncMock()
    client.analyze_text = AsyncMock(side_effect=RuntimeError("unexpected"))

    with pytest.raises(RuntimeError):
        await check_text(client, "Some message.", block_threshold=4, fail_open=False)


@pytest.mark.asyncio
async def test_long_text_is_truncated_to_10000_chars():
    """Text longer than 10,000 characters must be truncated before the API call."""
    client = _make_client([("Hate", 0), ("Violence", 0), ("Sexual", 0), ("SelfHarm", 0)])
    long_text = "a" * 20_000

    await check_text(client, long_text, block_threshold=4)

    call_args = client.analyze_text.call_args
    sent_text = call_args[0][0].text
    assert len(sent_text) == 10_000
