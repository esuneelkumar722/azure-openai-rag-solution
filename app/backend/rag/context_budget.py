"""
Context window budget management for the RAG pipeline.

Ensures the combined token count of (system prompt + sources + history + current message)
never exceeds the model's context limit, which causes a 400 error from Azure OpenAI.

Trim priority (highest → lowest, i.e. last to be dropped):
  1. System base prompt          — never dropped
  2. Current request messages    — never dropped
  3. Retrieved sources           — lowest-scored dropped first
  4. Conversation history        — oldest turns dropped first

Token counting uses cl100k_base — the same encoder used by gpt-4, gpt-5.1, and
text-embedding-3-large. The 4-token per-message overhead matches the ChatML format
that Azure OpenAI uses internally.
"""

import logging
from dataclasses import dataclass

import tiktoken
from models.chat import Message
from models.search import SearchResult

logger = logging.getLogger(__name__)

_ENCODING = tiktoken.get_encoding("cl100k_base")
_TOKENS_PER_MESSAGE = 4   # ChatML framing: <|im_start|>role\n…<|im_end|>\n
_TOKENS_REPLY_PRIME = 2   # <|im_start|>assistant\n added before the model replies


def _token_count(text: str) -> int:
    return len(_ENCODING.encode(text))


def _message_tokens(role: str, content: str) -> int:
    return _TOKENS_PER_MESSAGE + _token_count(role) + _token_count(content)


@dataclass
class BudgetResult:
    sources: list[SearchResult]
    history: list[Message]       # trimmed, oldest-first
    sources_dropped: int
    history_turns_dropped: int   # number of (user + assistant) pairs removed

    @property
    def was_trimmed(self) -> bool:
        return self.sources_dropped > 0 or self.history_turns_dropped > 0


def fit_to_budget(
    system_base: str,
    history: list[Message],
    current_messages: list[Message],
    sources: list[SearchResult],
    context_limit: int,
    completion_reserve: int,
) -> BudgetResult:
    """
    Returns sources and history that fit within the available token budget.

    Budget = context_limit - completion_reserve - reply_prime_tokens.

    Args:
        system_base:        System prompt rendered without sources (for fixed cost baseline).
        history:            Stored conversation turns from Cosmos DB, oldest-first.
        current_messages:   Messages from the current request (last element = user message).
        sources:            Search results to include in the prompt.
        context_limit:      Model's total context window in tokens (e.g. 128_000).
        completion_reserve: Tokens to reserve for the model's reply (e.g. 4_000).
    """
    budget = context_limit - completion_reserve - _TOKENS_REPLY_PRIME

    # Non-negotiable: system base + all current request messages
    fixed_tokens = _message_tokens("system", system_base) + sum(
        _message_tokens(m.role, m.content) for m in current_messages
    )

    if fixed_tokens >= budget:
        # Extremely unlikely — the base prompt + user message alone exceeds budget.
        logger.error(
            "Fixed context (%d tokens) exceeds budget (%d); dropping all sources and history.",
            fixed_tokens,
            budget,
        )
        return BudgetResult(
            sources=[],
            history=[],
            sources_dropped=len(sources),
            history_turns_dropped=len(history) // 2,
        )

    remaining = budget - fixed_tokens

    # --- Fit sources: keep highest-scored, drop lowest first ---
    ranked = sorted(
        sources,
        key=lambda s: s.reranker_score if s.reranker_score is not None else s.score,
        reverse=True,
    )
    kept_sources: list[SearchResult] = []
    for source in ranked:
        # Token cost must match what actually reaches the LLM. When parent-child chunking
        # is enabled, llm_content returns the full parent passage (~512 tokens) rather than
        # the child chunk (~128 tokens). Counting child tokens here would under-budget by ~4x.
        tokens = _token_count(f"[{len(kept_sources) + 1}]: {source.llm_content}\n\n")
        if tokens <= remaining:
            kept_sources.append(source)
            remaining -= tokens

    sources_dropped = len(sources) - len(kept_sources)
    if sources_dropped:
        logger.warning("Context budget: dropped %d low-relevance source(s).", sources_dropped)

    # --- Fit history: keep most-recent turns, drop oldest first ---
    # Iterate history in reverse (newest first) so we preserve the most relevant context.
    kept_history_rev: list[Message] = []
    for msg in reversed(history):
        tokens = _message_tokens(msg.role, msg.content)
        if tokens <= remaining:
            kept_history_rev.append(msg)
            remaining -= tokens
        else:
            # Once a message doesn't fit, older ones definitely won't either.
            break

    kept_history = list(reversed(kept_history_rev))
    history_turns_dropped = (len(history) - len(kept_history)) // 2

    if history_turns_dropped:
        logger.warning(
            "Context budget: dropped %d oldest conversation turn(s).",
            history_turns_dropped,
        )

    return BudgetResult(
        sources=kept_sources,
        history=kept_history,
        sources_dropped=sources_dropped,
        history_turns_dropped=history_turns_dropped,
    )
