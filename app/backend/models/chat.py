from typing import Literal

from pydantic import BaseModel, Field


class Message(BaseModel):
    role: Literal["user", "assistant", "system"]
    # 32 000 chars ≈ 8 000 tokens — generous limit that covers any reasonable question
    # while blocking multi-MB payloads that waste compute on token counting and regex.
    content: str = Field(..., min_length=1, max_length=32_000)


class RAGOverrides(BaseModel):
    retrieval_mode: Literal["hybrid", "text", "vectors"] = "hybrid"
    # None means "use the app-level feature flag default"
    use_semantic_ranker: bool | None = None
    use_query_rewriting: bool | None = None
    top_k: int = Field(default=5, ge=1, le=50)
    temperature: float = Field(default=0.3, ge=0.0, le=2.0)
    minimum_search_score: float = Field(default=0.0, ge=0.0)


class ChatRequest(BaseModel):
    messages: list[Message] = Field(..., min_length=1)
    overrides: RAGOverrides = RAGOverrides()
    session_id: str | None = None


# ---------- Streaming response chunk types ----------

class ThoughtStep(BaseModel):
    title: str
    description: str


class Citation(BaseModel):
    id: str
    title: str
    url: str
    snippet: str = ""
    # Relevance percentage (0–100) derived from the semantic reranker score.
    # 0 means no reranker score available (text-only search).
    # Helps users see which sources are most directly relevant to their question.
    relevance_pct: int = 0


class ThoughtsStreamChunk(BaseModel):
    type: Literal["thoughts"] = "thoughts"
    thoughts: list[ThoughtStep]


class DeltaStreamChunk(BaseModel):
    type: Literal["delta"] = "delta"
    content: str


class CitationsStreamChunk(BaseModel):
    type: Literal["citations"] = "citations"
    citations: list[Citation]


class UsageStreamChunk(BaseModel):
    """
    Emitted as the final chunk in every chat/stream response.
    Gives the caller full token and cost visibility per request.

    Azure OpenAI pricing used for estimation (update when pricing changes):
      gpt-5.1: $3.75 / 1M prompt tokens, $15.00 / 1M completion tokens
      (GPT-4o was retired 2026-03-31 — do NOT use the old $2.50/$10.00 constants)
    Embedding costs are tracked separately and are typically <1% of chat costs.

    In App Insights these values are also emitted as custom OTel metrics so
    you can build cost dashboards without parsing every response.
    """
    type: Literal["usage"] = "usage"
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    # Estimated USD cost for this single request (chat tokens only)
    estimated_cost_usd: float
    # Number of chunks the retriever found — useful for tuning top_k
    chunks_retrieved: int


class ErrorStreamChunk(BaseModel):
    type: Literal["error"] = "error"
    message: str
