from dataclasses import dataclass, field


@dataclass
class DocumentPage:
    """A single page extracted from a document by Document Intelligence."""
    page_number: int
    content: str  # plain text + tables converted to pipe-delimited text


@dataclass
class DocumentChunk:
    """A chunk ready to be embedded and indexed into Azure AI Search."""
    id: str           # "{doc_id}-chunk-{n}" — stable, deterministic
    content: str      # text embedded for retrieval (child text when parent-child is on)
    title: str        # original filename — shown in citations
    source_url: str   # blob URL — used by frontend "view source" link
    page_number: int
    embedding: list[float] = field(default_factory=list)
    user_id: str = ""              # empty = shared org document; set to oid when auth+ACL is on
    groups: list[str] = field(default_factory=list)  # Azure AD group IDs allowed to access
    # Full parent passage used for LLM generation (parent-child chunking feature).
    # Empty when use_parent_child_chunking=false — retriever falls back to content.
    parent_content: str = ""
