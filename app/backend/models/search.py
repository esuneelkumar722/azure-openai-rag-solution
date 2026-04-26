from pydantic import BaseModel


class IndexFields:
    """Azure AI Search index field names — single source of truth."""
    ID = "id"
    CONTENT = "content"
    TITLE = "title"
    SOURCE_URL = "source_url"
    PAGE_NUMBER = "page_number"
    EMBEDDING = "embedding"
    USER_ID = "user_id"    # per-user ACL: oid of the uploader (empty = shared)
    GROUPS = "groups"      # group-based ACL: list of Azure AD group IDs that can access


class SearchResult(BaseModel):
    id: str
    content: str
    title: str
    source_url: str
    page_number: int = 0
    score: float = 0.0
    reranker_score: float | None = None
