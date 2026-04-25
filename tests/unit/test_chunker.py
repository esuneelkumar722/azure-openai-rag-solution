import pytest

from ingestion.chunker import MAX_CHUNK_TOKENS, OVERLAP_TOKENS, _ENCODING, chunk_pages
from ingestion.models import DocumentPage


def _make_pages(texts: list[str]) -> list[DocumentPage]:
    return [DocumentPage(page_number=i + 1, content=t) for i, t in enumerate(texts)]


def test_short_text_produces_single_chunk():
    pages = _make_pages(["This is a short sentence."])
    chunks = chunk_pages(pages, title="test.pdf", source_url="https://example.com/test.pdf", doc_id="abc")
    assert len(chunks) == 1
    assert chunks[0].content == "This is a short sentence."


def test_long_text_is_split_into_multiple_chunks():
    # Generate text that is clearly longer than MAX_CHUNK_TOKENS
    long_text = " ".join(["word"] * (MAX_CHUNK_TOKENS * 3))
    pages = _make_pages([long_text])
    chunks = chunk_pages(pages, title="long.pdf", source_url="https://example.com/long.pdf", doc_id="xyz")
    assert len(chunks) > 1


def test_each_chunk_fits_within_token_limit():
    long_text = " ".join(["word"] * (MAX_CHUNK_TOKENS * 4))
    pages = _make_pages([long_text])
    chunks = chunk_pages(pages, title="big.pdf", source_url="https://example.com/big.pdf", doc_id="big")
    for chunk in chunks:
        token_count = len(_ENCODING.encode(chunk.content))
        assert token_count <= MAX_CHUNK_TOKENS


def test_chunks_have_overlap():
    # With overlap, adjacent chunks should share some tokens
    long_text = " ".join([f"word{i}" for i in range(MAX_CHUNK_TOKENS * 2)])
    pages = _make_pages([long_text])
    chunks = chunk_pages(pages, title="overlap.pdf", source_url="https://example.com/overlap.pdf", doc_id="ov")
    assert len(chunks) >= 2
    # The end of chunk 0 and start of chunk 1 should overlap by ~OVERLAP_TOKENS
    tokens_0 = _ENCODING.encode(chunks[0].content)
    tokens_1 = _ENCODING.encode(chunks[1].content)
    shared = set(tokens_0[-OVERLAP_TOKENS:]) & set(tokens_1[:OVERLAP_TOKENS])
    assert len(shared) > 0


def test_chunk_ids_are_unique():
    pages = _make_pages(["Page one content.", "Page two content."])
    chunks = chunk_pages(pages, title="multi.pdf", source_url="https://example.com/multi.pdf", doc_id="multi")
    ids = [c.id for c in chunks]
    assert len(ids) == len(set(ids)), "Chunk IDs must be unique"


def test_chunk_metadata_is_set():
    pages = _make_pages(["Some content here."])
    chunks = chunk_pages(pages, title="meta.pdf", source_url="https://example.com/meta.pdf", doc_id="meta")
    chunk = chunks[0]
    assert chunk.title == "meta.pdf"
    assert chunk.source_url == "https://example.com/meta.pdf"
    assert chunk.page_number == 1
    assert chunk.user_id == ""  # empty = shared by default


def test_same_doc_id_produces_same_chunk_ids():
    """Re-ingesting the same document must produce identical chunk IDs for upsert to work."""
    pages = _make_pages(["Stable content."])
    chunks_a = chunk_pages(pages, title="doc.pdf", source_url="https://example.com/doc.pdf", doc_id="stable")
    chunks_b = chunk_pages(pages, title="doc.pdf", source_url="https://example.com/doc.pdf", doc_id="stable")
    assert [c.id for c in chunks_a] == [c.id for c in chunks_b]
