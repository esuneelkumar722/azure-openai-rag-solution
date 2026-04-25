from azure.search.documents.aio import SearchClient
from azure.search.documents.models import VectorizedQuery, QueryType
from openai import AsyncAzureOpenAI

from core.config import Settings
from models.chat import RAGOverrides
from models.search import IndexFields, SearchResult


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
        self, query: str, overrides: RAGOverrides, user_id: str = ""
    ) -> list[SearchResult]:
        use_vectors = overrides.retrieval_mode in ("hybrid", "vectors")
        use_text = overrides.retrieval_mode in ("hybrid", "text")
        use_semantic = (
            overrides.use_semantic_ranker
            if overrides.use_semantic_ranker is not None
            else self._settings.use_semantic_ranker
        )

        vector_queries: list[VectorizedQuery] = []
        if use_vectors and self._settings.use_vectors:
            embedding = await self._embed(query)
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
                IndexFields.TITLE,
                IndexFields.SOURCE_URL,
                IndexFields.PAGE_NUMBER,
            ],
        }

        if use_semantic and self._settings.use_semantic_ranker:
            params["query_type"] = QueryType.SEMANTIC
            params["semantic_configuration_name"] = "default"

        # ACL filter: when enforce_access_control is on, a user sees only:
        #   (a) their own uploaded documents (user_id matches), OR
        #   (b) shared/org documents (user_id is empty string)
        if self._settings.enforce_access_control and user_id:
            params["filter"] = f"user_id eq '{user_id}' or user_id eq ''"

        results: list[SearchResult] = []
        response = await self._search.search(**params)
        async for doc in response:
            results.append(
                SearchResult(
                    id=doc[IndexFields.ID],
                    content=doc[IndexFields.CONTENT],
                    title=doc.get(IndexFields.TITLE, ""),
                    source_url=doc.get(IndexFields.SOURCE_URL, ""),
                    page_number=doc.get(IndexFields.PAGE_NUMBER, 0),
                    score=doc.get("@search.score", 0.0),
                    reranker_score=doc.get("@search.reranker_score"),
                )
            )

        return results

    async def _embed(self, text: str) -> list[float]:
        response = await self._openai.embeddings.create(
            input=text,
            model=self._settings.azure_openai_embedding_deployment,
        )
        return response.data[0].embedding
