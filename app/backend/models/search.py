from pydantic import BaseModel


class IndexFields:
    """Azure AI Search index field names — single source of truth."""
    ID = "id"
    CONTENT = "content"
    TITLE = "title"
    SOURCE_URL = "source_url"
    PAGE_NUMBER = "page_number"
    EMBEDDING = "embedding"
    USER_ID = "user_id"  # for per-user ACL when authentication is enabled


class SearchResult(BaseModel):
    id: str
    content: str
    title: str
    source_url: str
    page_number: int = 0
    score: float = 0.0
    reranker_score: float | None = None
