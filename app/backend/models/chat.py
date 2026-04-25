from typing import Literal

from pydantic import BaseModel, Field


class Message(BaseModel):
    role: Literal["user", "assistant", "system"]
    content: str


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


class ThoughtsStreamChunk(BaseModel):
    type: Literal["thoughts"] = "thoughts"
    thoughts: list[ThoughtStep]


class DeltaStreamChunk(BaseModel):
    type: Literal["delta"] = "delta"
    content: str


class CitationsStreamChunk(BaseModel):
    type: Literal["citations"] = "citations"
    citations: list[Citation]


class ErrorStreamChunk(BaseModel):
    type: Literal["error"] = "error"
    message: str
