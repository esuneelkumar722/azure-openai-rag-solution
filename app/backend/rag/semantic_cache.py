"""
Semantic response cache backed by Azure AI Search.

Uses a dedicated 'rag-cache' index on the existing AI Search service — no new
Azure resource needed. Each entry stores a question's embedding vector alongside
the assembled response and citations. Lookups are pure vector similarity searches:
if the closest cached question scores above the threshold and is within TTL, the
cached response is returned and the full RAG pipeline is skipped.

Why AI Search instead of Redis:
  - Zero new infrastructure or cost (same service already provisioned)
  - Native vector similarity search (same HNSW engine used for documents)
  - Persistent across Container App restarts and shared across replicas
  - TTL enforced via a cached_at timestamp field checked in application code

Cache is bypassed when:
  - Session ID is present (multi-turn history makes every request unique)
  - ACL enforcement is on for the user (each user sees different documents)
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from azure.core.credentials_async import AsyncTokenCredential
from azure.core.exceptions import ResourceNotFoundError
from azure.search.documents.aio import SearchClient
from azure.search.documents.indexes.aio import SearchIndexClient
from azure.search.documents.indexes.models import (
    HnswAlgorithmConfiguration,
    SearchField,
    SearchFieldDataType,
    SearchIndex,
    SimpleField,
    VectorSearch,
    VectorSearchProfile,
)
from azure.search.documents.models import VectorizedQuery
from models.search import EMBEDDING_DIMENSIONS

logger = logging.getLogger(__name__)

_CACHE_INDEX = "rag-cache"


@dataclass
class CacheEntry:
    response_text: str
    citations_json: str   # JSON-serialised list[Citation] dicts


class SemanticCache:
    """
    Semantic response cache using Azure AI Search vector similarity.

    Lookup returns the cached response if:
      1. A stored question embedding has cosine similarity >= similarity_threshold
      2. The entry was cached within the last ttl_seconds
    """

    def __init__(
        self,
        index_client: SearchIndexClient,
        search_endpoint: str,
        credential: AsyncTokenCredential,
        similarity_threshold: float,
        ttl_seconds: int,
    ) -> None:
        self._index_client = index_client
        self._search_endpoint = search_endpoint
        self._credential = credential
        self._threshold = similarity_threshold
        self._ttl = timedelta(seconds=ttl_seconds)

    def _search_client(self) -> SearchClient:
        return SearchClient(
            endpoint=self._search_endpoint,
            index_name=_CACHE_INDEX,
            credential=self._credential,
        )

    async def ensure_index(self) -> None:
        """Creates the rag-cache index if it does not already exist."""
        try:
            await self._index_client.get_index(_CACHE_INDEX)
            logger.info("Semantic cache index '%s' already exists.", _CACHE_INDEX)
            return
        except ResourceNotFoundError:
            pass

        fields = [
            SimpleField(name="cache_id", type=SearchFieldDataType.STRING, key=True),
            SimpleField(name="question", type=SearchFieldDataType.STRING),
            SimpleField(name="response_text", type=SearchFieldDataType.STRING),
            SimpleField(name="citations_json", type=SearchFieldDataType.STRING),
            SimpleField(
                name="cached_at",
                type=SearchFieldDataType.DATE_TIME_OFFSET,
                filterable=True,
            ),
            SearchField(
                name="question_embedding",
                type=SearchFieldDataType.Collection(SearchFieldDataType.SINGLE),  # type: ignore[operator]
                searchable=True,
                vector_search_dimensions=EMBEDDING_DIMENSIONS,
                vector_search_profile_name="cache-hnsw-profile",
            ),
        ]

        index = SearchIndex(
            name=_CACHE_INDEX,
            fields=fields,
            vector_search=VectorSearch(
                algorithms=[HnswAlgorithmConfiguration(name="cache-hnsw")],
                profiles=[VectorSearchProfile(
                    name="cache-hnsw-profile",
                    algorithm_configuration_name="cache-hnsw",
                )],
            ),
        )

        await self._index_client.create_index(index)
        logger.info("Created semantic cache index '%s'.", _CACHE_INDEX)

    async def lookup(self, question_embedding: list[float]) -> CacheEntry | None:
        """
        Searches for a semantically similar cached question.
        Returns CacheEntry on hit, None on miss or expired entry.

        The score from a pure vector search in Azure AI Search is cosine
        similarity (0–1). We return None if score < similarity_threshold.
        """
        try:
            async with self._search_client() as client:
                results = await client.search(
                    search_text=None,
                    vector_queries=[
                        VectorizedQuery(
                            vector=question_embedding,
                            k_nearest_neighbors=1,
                            fields="question_embedding",
                        )
                    ],
                    select=["response_text", "citations_json", "cached_at"],
                    top=1,
                )

                async for doc in results:
                    score: float = doc.get("@search.score", 0.0)

                    if score < self._threshold:
                        logger.debug(
                            "Cache miss: best score %.3f below threshold %.3f.",
                            score, self._threshold,
                        )
                        return None

                    cached_at: datetime | None = doc.get("cached_at")
                    if cached_at and datetime.now(UTC) - cached_at > self._ttl:
                        logger.debug("Cache entry expired (score=%.3f) — treating as miss.", score)
                        return None

                    logger.info("Semantic cache HIT (cosine similarity=%.3f).", score)
                    return CacheEntry(
                        response_text=doc["response_text"],
                        citations_json=doc.get("citations_json", "[]"),
                    )

        except Exception:
            # Fail open — a cache error must never break the chat pipeline.
            logger.exception("Semantic cache lookup failed — treating as miss.")

        return None

    async def store(
        self,
        question: str,
        question_embedding: list[float],
        response_text: str,
        citations_json: str,
    ) -> None:
        """Upserts a Q&A pair into the cache index."""
        try:
            async with self._search_client() as client:
                await client.upload_documents(documents=[{
                    "cache_id": str(uuid.uuid4()),
                    "question": question,
                    "question_embedding": question_embedding,
                    "response_text": response_text,
                    "citations_json": citations_json,
                    "cached_at": datetime.now(UTC).isoformat(),
                }])
                logger.debug("Stored semantic cache entry for: %s", question[:80])
        except Exception:
            # Fail silently — a store failure must not affect the response already sent.
            logger.warning("Failed to store response in semantic cache.", exc_info=True)
