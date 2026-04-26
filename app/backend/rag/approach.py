import logging
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import TYPE_CHECKING

from azure.search.documents.aio import SearchClient
from core.config import Settings
from jinja2 import Environment, FileSystemLoader, select_autoescape
from models.chat import (
    Citation,
    CitationsStreamChunk,
    DeltaStreamChunk,
    ErrorStreamChunk,
    Message,
    RAGOverrides,
    ThoughtsStreamChunk,
    ThoughtStep,
)
from models.search import SearchResult
from openai import AsyncAzureOpenAI
from opentelemetry import trace
from rag.query_rewriter import QueryRewriter
from rag.retriever import Retriever

if TYPE_CHECKING:
    from chat_history.cosmos import CosmosConversationStore

logger = logging.getLogger(__name__)
_tracer = trace.get_tracer(__name__)
_PROMPTS_DIR = Path(__file__).parent / "prompts"


class RAGApproach:
    """
    Orchestrates the full RAG pipeline:
      1. Load conversation history from Cosmos DB (if session_id provided + feature enabled)
      2. Rewrite the user query (if multi-turn and feature enabled)
      3. Retrieve relevant chunks from Azure AI Search
      4. Build a grounded system prompt with retrieved sources
      5. Stream the response from Azure OpenAI
      6. Emit citations
      7. Save the new turn to Cosmos DB
    """

    def __init__(
        self,
        search_client: SearchClient,
        openai_client: AsyncAzureOpenAI,
        settings: Settings,
        user_id: str = "",
        user_groups: list[str] | None = None,
        session_id: str | None = None,
        conversation_store: "CosmosConversationStore | None" = None,
    ) -> None:
        self._retriever = Retriever(search_client, openai_client, settings)
        self._query_rewriter = QueryRewriter(openai_client, settings)
        self._openai = openai_client
        self._settings = settings
        self._user_id = user_id
        self._user_groups = user_groups or []
        self._session_id = session_id
        self._conversation_store = conversation_store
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
            span.set_attribute("rag.has_session", str(bool(self._session_id)))
        try:
            # --- Step 1: Load conversation history from Cosmos DB ---
            # If session_id is provided and Cosmos is enabled, prepend stored turns
            # so GPT has full conversation context even across page refreshes.
            if (
                self._session_id
                and self._conversation_store is not None
                and self._settings.use_chat_history_cosmos
            ):
                stored = await self._conversation_store.get_history(self._session_id)
                if stored:
                    # Prepend stored history before the current messages
                    messages = stored + list(messages)
                    logger.info(
                        "Loaded %d stored messages for session %s",
                        len(stored),
                        self._session_id,
                    )

            thoughts: list[ThoughtStep] = []

            # --- Step 2: Query rewriting ---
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

            yield ThoughtsStreamChunk(thoughts=thoughts).model_dump_json() + "\n"

            # --- Step 3: Retrieve ---
            # user_groups enables group-based ACL: a user sees documents tagged
            # with any group they belong to, plus their own uploads and shared docs.
            search_results: list[SearchResult] = await self._retriever.search(
                query, overrides, user_id=self._user_id, user_groups=self._user_groups
            )
            logger.info("Retrieved %d chunks for query: %s", len(search_results), query[:80])

            thoughts_with_sources = thoughts + [
                ThoughtStep(
                    title="Retrieved sources",
                    description=f"{len(search_results)} chunks retrieved from Azure AI Search",
                )
            ]
            yield ThoughtsStreamChunk(thoughts=thoughts_with_sources).model_dump_json() + "\n"

            # --- Step 4: Build grounded system prompt ---
            system_prompt = self._jinja_env.get_template("system.jinja2").render(
                sources=search_results
            )

            # --- Step 5: Stream GPT response ---
            openai_messages = [{"role": "system", "content": system_prompt}]
            openai_messages += [{"role": m.role, "content": m.content} for m in messages]

            stream = await self._openai.chat.completions.create(
                model=self._settings.azure_openai_chat_deployment,
                messages=openai_messages,
                temperature=overrides.temperature,
                stream=True,
                # Request token usage in the final stream chunk for App Insights tracking
                stream_options={"include_usage": True},
            )

            full_response = ""
            async for chunk in stream:
                if chunk.choices and chunk.choices[0].delta.content:
                    delta = chunk.choices[0].delta.content
                    full_response += delta
                    yield DeltaStreamChunk(content=delta).model_dump_json() + "\n"

                # Last chunk carries usage stats — record as custom span attributes
                if chunk.usage:
                    span.set_attribute("openai.prompt_tokens", chunk.usage.prompt_tokens)
                    span.set_attribute("openai.completion_tokens", chunk.usage.completion_tokens)
                    span.set_attribute("openai.total_tokens", chunk.usage.total_tokens)
                    logger.info(
                        "Token usage — prompt: %d, completion: %d, total: %d",
                        chunk.usage.prompt_tokens,
                        chunk.usage.completion_tokens,
                        chunk.usage.total_tokens,
                    )

            # --- Step 6: Emit citations ---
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

            # --- Step 7: Save turn to Cosmos DB ---
            if (
                self._session_id
                and self._conversation_store is not None
                and self._settings.use_chat_history_cosmos
                and full_response
            ):
                await self._conversation_store.save_turn(
                    session_id=self._session_id,
                    user_message=messages[-1].content,
                    assistant_message=full_response,
                )
                logger.debug("Saved turn to Cosmos DB session %s", self._session_id)

        except Exception as exc:
            yield ErrorStreamChunk(message=str(exc)).model_dump_json() + "\n"
