"""
Integration tests for the /chat/stream endpoint.
Azure services are mocked so no real Azure subscription is needed.
Tests verify the NDJSON streaming contract and error handling.
"""

import json
from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app import create_app
from core.config import Settings


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_settings(monkeypatch) -> Settings:
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://test.openai.azure.com/")
    monkeypatch.setenv("AZURE_SEARCH_ENDPOINT", "https://test.search.windows.net")
    monkeypatch.setenv("AZURE_STORAGE_ACCOUNT", "teststorage")
    monkeypatch.setenv("AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT", "https://test.cognitiveservices.azure.com/")
    return Settings()


@pytest.fixture
async def client(mock_settings):
    """FastAPI test client with all Azure services mocked."""

    # Mock search results
    mock_search_result = {
        "id": "chunk-001",
        "content": "Northwind Health Plus covers medical, dental, and vision.",
        "title": "benefits.pdf",
        "source_url": "https://teststorage.blob.core.windows.net/documents/benefits.pdf",
        "page_number": 1,
        "@search.score": 0.95,
        "@search.reranker_score": 1.8,
    }

    async def _mock_search(*args, **kwargs):
        async def _iter():
            yield mock_search_result
        return _iter()

    # Mock streaming chat completion
    mock_delta = MagicMock()
    mock_delta.content = "This is a test answer."
    mock_choice = MagicMock()
    mock_choice.delta = mock_delta
    mock_chunk = MagicMock()
    mock_chunk.choices = [mock_choice]

    async def _mock_stream(*args, **kwargs):
        yield mock_chunk

    mock_stream_response = AsyncMock()
    mock_stream_response.__aiter__ = lambda self: _mock_stream()

    mock_openai = AsyncMock()
    mock_openai.chat.completions.create = AsyncMock(return_value=mock_stream_response)
    mock_openai.embeddings.create = AsyncMock(return_value=MagicMock(
        data=[MagicMock(embedding=[0.1] * 3072)]
    ))

    mock_search_client = AsyncMock()
    mock_search_client.search = AsyncMock(side_effect=_mock_search)

    mock_blob_client = AsyncMock()

    app = create_app()

    # Override app state directly after lifespan would populate it
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        app.state.settings = mock_settings
        app.state.openai_client = mock_openai
        app.state.search_client = mock_search_client
        app.state.blob_client = mock_blob_client
        yield ac


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_health_endpoint(client):
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_config_endpoint_returns_feature_flags(client):
    response = await client.get("/config")
    assert response.status_code == 200
    data = response.json()
    assert "use_vectors" in data
    assert "use_semantic_ranker" in data
    assert "use_authentication" in data
    # Authentication is off by default
    assert data["use_authentication"] is False


@pytest.mark.asyncio
async def test_chat_stream_returns_ndjson(client):
    payload = {"messages": [{"role": "user", "content": "What are the health benefits?"}]}
    response = await client.post("/chat/stream", json=payload)
    assert response.status_code == 200
    assert "ndjson" in response.headers["content-type"]


@pytest.mark.asyncio
async def test_chat_stream_emits_thoughts_then_delta_then_citations(client):
    payload = {"messages": [{"role": "user", "content": "What are the health benefits?"}]}
    response = await client.post("/chat/stream", json=payload)

    lines = [l for l in response.text.strip().split("\n") if l.strip()]
    chunk_types = [json.loads(l)["type"] for l in lines]

    assert "thoughts" in chunk_types
    assert "delta" in chunk_types
    assert "citations" in chunk_types
    # thoughts always comes before delta
    assert chunk_types.index("thoughts") < chunk_types.index("delta")


@pytest.mark.asyncio
async def test_chat_stream_rejects_empty_messages(client):
    response = await client.post("/chat/stream", json={"messages": []})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_chat_stream_citations_contain_source_url(client):
    payload = {"messages": [{"role": "user", "content": "Tell me about benefits."}]}
    response = await client.post("/chat/stream", json=payload)

    lines = [l for l in response.text.strip().split("\n") if l.strip()]
    citations_line = next((l for l in lines if json.loads(l)["type"] == "citations"), None)
    assert citations_line is not None

    citations = json.loads(citations_line)["citations"]
    assert len(citations) > 0
    assert "url" in citations[0]
    assert "title" in citations[0]
