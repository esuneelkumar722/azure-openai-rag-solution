from azure.search.documents.aio import SearchClient
from azure.search.documents.models import QueryType, VectorizedQuery
from core.config import Settings
from models.chat import RAGOverrides
from models.search import IndexFields, SearchResult
from openai import AsyncAzureOpenAI


class Retriever:
    """Queries Azure AI Search using hybrid (BM25 + vector) search with optional semantic ranking."""

    def __init__(
        self,
        search_client: SearchClient,
        openai_client: AsyncAzureOpenAI,
        settings: Settings,
    ) -> None:
        self._search = search_client
        self._openai = openai_client
        self._settings = settings

    async def search(
        self,
        query: str,
        overrides: RAGOverrides,
        user_id: str = "",
        user_groups: list[str] | None = None,
        query_embedding: list[float] | None = None,
    ) -> list[SearchResult]:
        """
        Executes hybrid search (BM25 + vector) against the Azure AI Search index.

        query_embedding: pre-computed embedding to use for the vector query instead of
                         embedding `query` inline. Pass the HyDE embedding here when
                         use_hyde=true — BM25 still uses the original `query` text.
                         When None, the retriever embeds `query` itself.
        """
        use_vectors = overrides.retrieval_mode in ("hybrid", "vectors")
        use_text = overrides.retrieval_mode in ("hybrid", "text")
        use_semantic = (
            overrides.use_semantic_ranker
            if overrides.use_semantic_ranker is not None
            else self._settings.use_semantic_ranker
        )

        vector_queries: list[VectorizedQuery] = []
        if use_vectors and self._settings.use_vectors:
            # Use the pre-computed embedding (e.g. from HyDE) when provided,
            # otherwise embed the query text directly.
            embedding = query_embedding if query_embedding is not None else await self._embed(query)
            vector_queries.append(
                VectorizedQuery(
                    vector=embedding,
                    k_nearest_neighbors=overrides.top_k * 2,
                    fields=IndexFields.EMBEDDING,
                )
            )

        params: dict = {
            "search_text": query if use_text else "*",
            "vector_queries": vector_queries,
            "top": overrides.top_k,
            "select": [
                IndexFields.ID,
                IndexFields.CONTENT,
                IndexFields.PARENT_CONTENT,   # retrieved for LLM context (parent-child feature)
                IndexFields.TITLE,
                IndexFields.SOURCE_URL,
                IndexFields.PAGE_NUMBER,
            ],
        }

        if use_semantic and self._settings.use_semantic_ranker:
            params["query_type"] = QueryType.SEMANTIC
            params["semantic_configuration_name"] = "default"

        # ACL filter — applied when enforce_access_control=true.
        # A user can see a document if ANY of these is true:
        #   1. The document is shared (user_id = "" AND groups = [])
        #   2. The document belongs directly to this user (user_id = oid)
        #   3. The document is restricted to a group the user belongs to
        if self._settings.enforce_access_control and user_id:
            conditions = [
                f"user_id eq '{user_id}'",
                "user_id eq ''",
            ]
            for group_id in (user_groups or []):
                conditions.append(f"groups/any(g: g eq '{group_id}')")
            params["filter"] = " or ".join(conditions)

        results: list[SearchResult] = []
        response = await self._search.search(**params)
        async for doc in response:
            results.append(
                SearchResult(
                    id=doc[IndexFields.ID],
                    content=doc[IndexFields.CONTENT],
                    parent_content=doc.get(IndexFields.PARENT_CONTENT, "") or "",
                    title=doc.get(IndexFields.TITLE, ""),
                    source_url=doc.get(IndexFields.SOURCE_URL, ""),
                    page_number=doc.get(IndexFields.PAGE_NUMBER, 0),
                    score=doc.get("@search.score", 0.0),
                    reranker_score=doc.get("@search.reranker_score"),
                )
            )

        return results

    async def embed_query(self, text: str) -> list[float]:
        """Embeds a text string using the configured embedding model."""
        return await self._embed(text)

    async def _embed(self, text: str) -> list[float]:
        response = await self._openai.embeddings.create(
            input=text,
            model=self._settings.azure_openai_embedding_deployment,
        )
        return response.data[0].embedding
