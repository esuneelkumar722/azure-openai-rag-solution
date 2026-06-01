"""
Runtime content safety filtering using Azure AI Content Safety.

Two gates protect every chat request:
  Gate 1 (input):  user message checked before the RAG pipeline runs.
  Gate 2 (output): assembled LLM response checked before citations are emitted.

Severity scores returned by the service are 0–6:
  0 = safe,  2 = low,  4 = medium,  6 = high

Requests are blocked when any category score meets or exceeds block_threshold.
Default threshold is 4 (medium) — set CONTENT_SAFETY_BLOCK_THRESHOLD=2 to be
stricter or 6 to only block the most severe content.

Fail-open on service errors (default): if the Content Safety API is unreachable,
the request is allowed through and a warning is logged. This prevents a Content
Safety outage from taking down the entire chat service.

Set CONTENT_SAFETY_FAIL_OPEN=false for fail-closed behaviour — the check raises
an exception on service errors, blocking the request. Use this when compliance
requires every message to be screened, even at the cost of availability.
"""

import logging

from azure.ai.contentsafety.aio import ContentSafetyClient
from azure.ai.contentsafety.models import AnalyzeTextOptions, TextCategory
from azure.core.exceptions import HttpResponseError

logger = logging.getLogger(__name__)

_CATEGORIES: list[str | TextCategory] = [
    TextCategory.HATE,
    TextCategory.SELF_HARM,
    TextCategory.SEXUAL,
    TextCategory.VIOLENCE,
]

# Azure Content Safety accepts up to 10,000 characters per request.
_MAX_INPUT_CHARS = 10_000


class ContentSafetyResult:
    __slots__ = ("is_safe", "flagged_category", "severity")

    def __init__(self, is_safe: bool, flagged_category: str = "", severity: int = 0) -> None:
        self.is_safe = is_safe
        self.flagged_category = flagged_category
        self.severity = severity


async def check_text(
    client: ContentSafetyClient,
    text: str,
    block_threshold: int,
    fail_open: bool = True,
) -> ContentSafetyResult:
    """
    Analyzes text across all four content categories.
    Returns ContentSafetyResult with is_safe=False if any category
    meets or exceeds block_threshold.

    Long text is truncated to _MAX_INPUT_CHARS before sending -- the
    Content Safety service enforces this limit and raises a 400 otherwise.

    When fail_open=True (default), service errors return is_safe=True so a
    Content Safety outage does not block all chat requests.
    When fail_open=False, service errors re-raise and propagate as HTTP 500s.
    """
    if not text or not text.strip():
        return ContentSafetyResult(is_safe=True)

    truncated = text[:_MAX_INPUT_CHARS]

    try:
        response = await client.analyze_text(
            AnalyzeTextOptions(text=truncated, categories=_CATEGORIES)
        )
        for item in response.categories_analysis:
            severity = item.severity if item.severity is not None else 0
            if severity >= block_threshold:
                logger.warning(
                    "Content Safety blocked request: category=%s severity=%d threshold=%d",
                    item.category,
                    severity,
                    block_threshold,
                )
                return ContentSafetyResult(
                    is_safe=False,
                    flagged_category=str(item.category),
                    severity=severity,
                )
        return ContentSafetyResult(is_safe=True)

    except HttpResponseError as exc:
        logger.error("Content Safety API error (HTTP %s): %s", exc.status_code, exc.message)
        if not fail_open:
            raise
        return ContentSafetyResult(is_safe=True)

    except Exception:
        logger.exception("Content Safety check failed unexpectedly.")
        if not fail_open:
            raise
        return ContentSafetyResult(is_safe=True)
