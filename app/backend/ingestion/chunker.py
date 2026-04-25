import hashlib

import tiktoken

from ingestion.models import DocumentChunk, DocumentPage

# cl100k_base is the tokenizer used by text-embedding-3-large and text-embedding-3-small
_ENCODING = tiktoken.get_encoding("cl100k_base")

# 512 tokens per chunk gives good retrieval granularity.
# text-embedding-3-large supports up to 8191 tokens, but smaller chunks
# produce more focused embeddings and better search precision.
MAX_CHUNK_TOKENS = 512
OVERLAP_TOKENS = 50


def chunk_pages(
    pages: list[DocumentPage],
    title: str,
    source_url: str,
    doc_id: str,
) -> list[DocumentChunk]:
    """
    Splits document pages into fixed-size token chunks with overlap.
    Each chunk is assigned a stable deterministic ID so re-ingesting a document
    upserts existing chunks rather than creating duplicates.
    """
    chunks: list[DocumentChunk] = []
    chunk_idx = 0

    for page in pages:
        tokens = _ENCODING.encode(page.content)

        start = 0
        while start < len(tokens):
            end = min(start + MAX_CHUNK_TOKENS, len(tokens))
            chunk_text = _ENCODING.decode(tokens[start:end])

            chunks.append(
                DocumentChunk(
                    id=_chunk_id(doc_id, chunk_idx),
                    content=chunk_text,
                    title=title,
                    source_url=source_url,
                    page_number=page.page_number,
                )
            )

            chunk_idx += 1
            # Move forward by (MAX - OVERLAP) so the next chunk re-uses the last
            # OVERLAP_TOKENS tokens — this prevents context loss at chunk boundaries.
            start += MAX_CHUNK_TOKENS - OVERLAP_TOKENS

    return chunks


def _chunk_id(doc_id: str, chunk_idx: int) -> str:
    """
    Stable ID: hash of doc_id + chunk index.
    Using a hash keeps IDs short and URL-safe for Azure AI Search keys.
    """
    raw = f"{doc_id}-chunk-{chunk_idx}"
    return hashlib.md5(raw.encode()).hexdigest()[:16] + f"-{chunk_idx}"
