from pydantic import BaseModel

# Dimensions produced by text-embedding-3-large.
# The Azure AI Search vector field dimension is immutable after index creation —
# changing this requires deleting and recreating both the main index and the
# semantic cache index (rag-cache), then re-ingesting all documents.
EMBEDDING_DIMENSIONS = 3072


class IndexFields:
    """Azure AI Search index field names — single source of truth."""
    ID = "id"
    CONTENT = "content"
    TITLE = "title"
    SOURCE_URL = "source_url"
    PAGE_NUMBER = "page_number"
    EMBEDDING = "embedding"
    USER_ID = "user_id"       # per-user ACL: oid of the uploader (empty = shared)
    GROUPS = "groups"         # group-based ACL: list of Azure AD group IDs that can access
    # Full parent passage stored alongside each child chunk (parent-child chunking).
    # Empty string for chunks ingested without use_parent_child_chunking.
    PARENT_CONTENT = "parent_content"


class SearchResult(BaseModel):
    id: str
    content: str          # child text (128 tokens when parent-child is on)
    title: str
    source_url: str
    page_number: int = 0
    score: float = 0.0
    reranker_score: float | None = None
    # Full parent passage for LLM context. Empty when parent-child chunking is off
    # or when the document was indexed before the feature was enabled.
    parent_content: str = ""

    @property
    def llm_content(self) -> str:
        """Returns parent_content for LLM generation when available, else content."""
        return self.parent_content if self.parent_content else self.content


def odata_quote(value: str) -> str:
    """
    Escapes a value for safe use inside an OData string literal in a Search filter.

    OData escapes a literal single-quote inside a string by doubling it ('').
    Always wrap the result in single quotes:  f"field eq '{odata_quote(value)}'"

    Without this, any field value embedded in a filter string is an injection
    vector: a value like  x' or '1'='1  ends the literal early and rewrites
    the filter. ACL filters using the user's identity claims and filename
    parameters from the request path are the highest-impact sinks.
    """
    return value.replace("'", "''")
