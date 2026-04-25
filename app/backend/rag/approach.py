import logging
from collections.abc import AsyncGenerator
from pathlib import Path

from opentelemetry import trace

logger = logging.getLogger(__name__)
_tracer = trace.get_tracer(__name__)

from azure.search.documents.aio import SearchClient
from jinja2 import Environment, FileSystemLoader, select_autoescape
from openai import AsyncAzureOpenAI

from core.config import Settings
from models.chat import (
    Citation,
    CitationsStreamChunk,
    DeltaStreamChunk,
    ErrorStreamChunk,
    Message,
    RAGOverrides,
    ThoughtStep,
    ThoughtsStreamChunk,
)
from models.search import SearchResult
from rag.query_rewriter import QueryRewriter
from rag.retriever import Retriever

_PROMPTS_DIR = Path(__file__).parent / "prompts"


class RAGApproach:
    """
    Orchestrates the full RAG pipeline:
      1. Rewrite the user query (if multi-turn and feature enabled)
      2. Retrieve relevant chunks from Azure AI Search
      3. Build a grounded system prompt with retrieved sources
      4. Stream the response from Azure OpenAI
      5. Emit citations
    """

    def __init__(
        self,
        search_client: SearchClient,
        openai_client: AsyncAzureOpenAI,
        settings: Settings,
        user_id: str = "",
    ) -> None:
        self._retriever = Retriever(search_client, openai_client, settings)
        self._query_rewriter = QueryRewriter(openai_client, settings)
        self._openai = openai_client
        self._settings = settings
        self._user_id = user_id
        self._jinja_env = Environment(
            loader=FileSystemLoader(str(_PROMPTS_DIR)),
            autoescape=select_autoescape(),
        )

    async def run(
        self, messages: list[Message], overrides: RAGOverrides
    ) -> AsyncGenerator[str, None]:
        with _tracer.start_as_current_span("rag.run") as span:
            span.set_attribute("rag.retrieval_mode", overrides.retrieval_mode)
            span.set_attribute("rag.top_k", overrides.top_k)
            span.set_attribute("rag.use_semantic_ranker", str(overrides.use_semantic_ranker))
        try:
            thoughts: list[ThoughtStep] = []

            # --- Step 1: Query rewriting ---
            use_rewriting = (
                overrides.use_query_rewriting
                if overrides.use_query_rewriting is not None
                else self._settings.use_query_rewriting
            )
            if use_rewriting and len(messages) > 1:
                query = await self._query_rewriter.rewrite(messages)
                thoughts.append(ThoughtStep(title="Rewritten search query", description=query))
            else:
                query = messages[-1].content

            thoughts.append(
                ThoughtStep(title="Original user question", description=messages[-1].content)
            )

            # Emit thoughts before the response starts — frontend shows these in the analysis panel
            yield ThoughtsStreamChunk(thoughts=thoughts).model_dump_json() + "\n"

            # --- Step 2: Retrieve (passes user_id for ACL filtering when enforce_access_control=true) ---
            search_results: list[SearchResult] = await self._retriever.search(
                query, overrides, user_id=self._user_id
            )
            logger.info("Retrieved %d chunks for query: %s", len(search_results), query[:80])

            thoughts_with_sources = thoughts + [
                ThoughtStep(
                    title="Retrieved sources",
                    description=f"{len(search_results)} chunks retrieved from Azure AI Search",
                )
            ]
            yield ThoughtsStreamChunk(thoughts=thoughts_with_sources).model_dump_json() + "\n"

            # --- Step 3: Build grounded system prompt ---
            system_prompt = self._jinja_env.get_template("system.jinja2").render(
                sources=search_results
            )

            # --- Step 4: Stream GPT response ---
            openai_messages = [{"role": "system", "content": system_prompt}]
            openai_messages += [{"role": m.role, "content": m.content} for m in messages]

            stream = await self._openai.chat.completions.create(
                model=self._settings.azure_openai_chat_deployment,
                messages=openai_messages,
                temperature=overrides.temperature,
                stream=True,
            )

            async for chunk in stream:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield DeltaStreamChunk(
                        content=chunk.choices[0].delta.content
                    ).model_dump_json() + "\n"

            # --- Step 5: Emit citations ---
            citations = [
                Citation(
                    id=r.id,
                    title=r.title,
                    url=r.source_url,
                    snippet=r.content[:300],
                )
                for r in search_results
            ]
            yield CitationsStreamChunk(citations=citations).model_dump_json() + "\n"

        except Exception as exc:
            yield ErrorStreamChunk(message=str(exc)).model_dump_json() + "\n"
