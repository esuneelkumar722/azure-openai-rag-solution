import asyncio

from azure.search.documents.aio import SearchClient
from azure.search.documents.models import QueryType, VectorizedQuery
from core.config import Settings
from models.chat import RAGOverrides
from models.search import IndexFields, SearchResult, odata_quote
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
            # JWT oid and groups claims are GUIDs from Entra ID today, but optional
            # claims and federated identity providers can extend the claim set with
            # arbitrary text. Escaping here keeps the filter safe regardless of source.
            conditions = [
                f"user_id eq '{odata_quote(user_id)}'",
                "user_id eq ''",
            ]
            for group_id in (user_groups or []):
                conditions.append(f"groups/any(g: g eq '{odata_quote(group_id)}')")
            params["filter"] = " or ".join(conditions)

        results: list[SearchResult] = []
        # Timeout prevents cascading hangs when Azure AI Search has latency spikes.
        try:
            response = await asyncio.wait_for(self._search.search(**params), timeout=15.0)
        except TimeoutError:
            raise TimeoutError("Azure AI Search did not respond within 15 seconds")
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

    async def search_multi_query(
        self,
        queries: list[str],
        overrides: RAGOverrides,
        user_id: str = "",
        user_groups: list[str] | None = None,
        query_embeddings: list[list[float] | None] | None = None,
    ) -> list[SearchResult]:
        """
        Runs one search per query in parallel and fuses results with Reciprocal Rank Fusion.

        query_embeddings: optional per-query pre-computed embeddings (same length as queries).
                          None entries are computed inline. Pass the HyDE embedding at index 0
                          for the original query and None for variations.
        """
        embeddings = query_embeddings or [None] * len(queries)

        # Embed variation queries that don't have a pre-computed embedding.
        # Pre-computed embeddings (e.g. from HyDE) are wrapped in a coroutine
        # so asyncio.gather can handle the mixed list uniformly.
        async def _pass_through(v: list[float]) -> list[float]:
            return v

        embed_tasks = [
            self._embed(q) if emb is None else _pass_through(emb)
            for q, emb in zip(queries, embeddings)
        ]
        computed = await asyncio.gather(*embed_tasks)

        # Run all searches in parallel, each with its own embedding
        search_tasks = [
            self.search(q, overrides, user_id, user_groups, query_embedding=emb)
            for q, emb in zip(queries, computed)
        ]
        all_results = await asyncio.gather(*search_tasks)

        return _rrf_merge(list(all_results), top_k=overrides.top_k)

    async def embed_query(self, text: str) -> list[float]:
        """Embeds a text string using the configured embedding model."""
        return await self._embed(text)

    async def _embed(self, text: str) -> list[float]:
        response = await self._openai.embeddings.create(
            input=text,
            model=self._settings.azure_openai_embedding_deployment,
        )
        return response.data[0].embedding


def _rrf_merge(
    result_lists: list[list[SearchResult]],
    top_k: int,
    k: int = 60,
) -> list[SearchResult]:
    """
    Reciprocal Rank Fusion across multiple ranked result lists.

    RRF score(doc) = Σ_per_query_list  1 / (k + rank_in_list + 1)

    k=60 is the standard smoothing constant — prevents very high-ranked
    documents from dominating results from a single query.

    Documents that appear in multiple lists accumulate scores from each,
    naturally surfacing results with broad relevance across query phrasings.
    The best reranker_score seen for each document across all lists is kept
    for display in citations.
    """
    fused_scores: dict[str, float] = {}
    best_result: dict[str, SearchResult] = {}

    for result_list in result_lists:
        for rank, result in enumerate(result_list):
            fused_scores[result.id] = fused_scores.get(result.id, 0.0) + 1.0 / (k + rank + 1)

            # Keep the result with the highest reranker_score for display
            if result.id not in best_result:
                best_result[result.id] = result
            elif (
                result.reranker_score is not None
                and (
                    best_result[result.id].reranker_score is None
                    or result.reranker_score > best_result[result.id].reranker_score  # type: ignore[operator]
                )
            ):
                best_result[result.id] = result

    sorted_ids = sorted(fused_scores, key=lambda x: fused_scores[x], reverse=True)
    return [best_result[i] for i in sorted_ids[:top_k]]
