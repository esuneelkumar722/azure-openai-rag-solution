import hashlib

import tiktoken
from ingestion.models import DocumentChunk, DocumentPage

# cl100k_base matches the tokenizer used by text-embedding-3-large and gpt-5.1
_ENCODING = tiktoken.get_encoding("cl100k_base")

# Standard chunking (use_parent_child_chunking=false):
#   Each 512-token chunk is both embedded and sent to the LLM.
MAX_CHUNK_TOKENS = 512
OVERLAP_TOKENS = 50

# Parent-child chunking (use_parent_child_chunking=true):
#   CHILD chunks (128 tokens) are embedded → precise retrieval vectors.
#   PARENT chunks (512 tokens) are stored as parent_content → richer LLM context.
#   Retrieval finds the right child; the LLM reads the full parent passage.
CHILD_CHUNK_TOKENS = 128
PARENT_CHUNK_TOKENS = 512
PARENT_OVERLAP_TOKENS = 50  # overlap between adjacent parents, same as standard


def chunk_pages(
    pages: list[DocumentPage],
    title: str,
    source_url: str,
    doc_id: str,
    parent_child: bool = False,
) -> list[DocumentChunk]:
    """
    Splits document pages into token chunks with deterministic IDs.

    parent_child=False (default): 512-token chunks, same text embedded and sent to LLM.
    parent_child=True:  128-token child chunks each carrying their 512-token parent text.
                        Embedding uses child text (precise); LLM sees parent text (contextual).
    """
    if parent_child:
        return _chunk_hierarchical(pages, title, source_url, doc_id)
    return _chunk_flat(pages, title, source_url, doc_id)


def _chunk_flat(
    pages: list[DocumentPage],
    title: str,
    source_url: str,
    doc_id: str,
) -> list[DocumentChunk]:
    """Original behavior: 512-token chunks with 50-token overlap."""
    chunks: list[DocumentChunk] = []
    chunk_idx = 0

    for page in pages:
        tokens = _ENCODING.encode(page.content)
        start = 0
        while start < len(tokens):
            end = min(start + MAX_CHUNK_TOKENS, len(tokens))
            chunks.append(
                DocumentChunk(
                    id=_chunk_id(doc_id, chunk_idx),
                    content=_ENCODING.decode(tokens[start:end]),
                    title=title,
                    source_url=source_url,
                    page_number=page.page_number,
                )
            )
            chunk_idx += 1
            start += MAX_CHUNK_TOKENS - OVERLAP_TOKENS

    return chunks


def _chunk_hierarchical(
    pages: list[DocumentPage],
    title: str,
    source_url: str,
    doc_id: str,
) -> list[DocumentChunk]:
    """
    Two-level chunking: 512-token parents with 128-token children.

    For each parent window, we create non-overlapping 128-token children.
    Each child stores the full parent text in parent_content so the retriever
    can return the richer passage to the LLM after finding the right child.

    Parent overlap (50 tokens) ensures sentence boundaries between parents
    don't cause context loss.
    """
    chunks: list[DocumentChunk] = []
    chunk_idx = 0

    for page in pages:
        tokens = _ENCODING.encode(page.content)
        parent_start = 0

        while parent_start < len(tokens):
            parent_end = min(parent_start + PARENT_CHUNK_TOKENS, len(tokens))
            parent_text = _ENCODING.decode(tokens[parent_start:parent_end])

            # Slice the parent into non-overlapping 128-token children
            child_start = parent_start
            while child_start < parent_end:
                child_end = min(child_start + CHILD_CHUNK_TOKENS, parent_end)
                child_text = _ENCODING.decode(tokens[child_start:child_end])

                chunks.append(
                    DocumentChunk(
                        id=_chunk_id(doc_id, chunk_idx),
                        content=child_text,          # embedded for retrieval precision
                        parent_content=parent_text,  # returned to LLM for richer context
                        title=title,
                        source_url=source_url,
                        page_number=page.page_number,
                    )
                )
                chunk_idx += 1
                child_start += CHILD_CHUNK_TOKENS  # no overlap within a parent

            parent_start += PARENT_CHUNK_TOKENS - PARENT_OVERLAP_TOKENS

    return chunks


def _chunk_id(doc_id: str, chunk_idx: int) -> str:
    """
    Stable ID: hash of (doc_id + chunk_index).
    Short and URL-safe for Azure AI Search document keys.
    Re-ingesting the same document produces the same IDs → upsert, not duplicate.
    """
    raw = f"{doc_id}-chunk-{chunk_idx}"
    return hashlib.md5(raw.encode()).hexdigest()[:16] + f"-{chunk_idx}"
