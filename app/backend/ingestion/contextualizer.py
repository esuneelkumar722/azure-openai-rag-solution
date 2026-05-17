"""
Contextual Retrieval — Anthropic technique for richer chunk embeddings.

Without context, many chunks are ambiguous in isolation:
  "The limit is $500 per quarter."     → limit for WHAT? which policy? which year?
  "The Chairman stated that..."        → which Chairman? which company? which meeting?
  "Revenue increased 12% year-over-year." → appears 3 times in different sections

Because the embedding captures only the chunk text, these chunks produce similar
vectors to unrelated chunks about the same surface-level topic. Retrieval quality
suffers: wrong chunks match, right chunks are missed.

The fix: before embedding each chunk, ask the LLM to write a 1–2 sentence description
of WHERE the chunk fits in its document — its section, topic, and broader context.
This description is prepended to the chunk text before embedding.

Result: the embedding vector now captures both the specific content AND its document
context, making retrieval dramatically more precise for ambiguous or repeated content.

This runs during ingestion (one LLM call per chunk). The cost is paid once per document,
not per query. Approximate cost: ~$0.005 per 100 chunks using the configured chat model.
"""

import asyncio
import copy
import logging

from core.config import Settings
from ingestion.models import DocumentChunk
from openai import AsyncAzureOpenAI

logger = logging.getLogger(__name__)

# Max concurrent LLM calls during contextualisation.
# Keeps us within Azure OpenAI rate limits for large documents.
_MAX_CONCURRENT = 20

# How much of the full document to pass as context to the LLM.
# 3000 chars (~750 tokens) gives the LLM enough context without blowing the window.
_DOC_CONTEXT_CHARS = 3000


_SYSTEM_PROMPT = (
    "You are a document analysis assistant. Your task is to write a single concise "
    "sentence (max 30 words) describing where a text chunk fits within a larger document. "
    "Mention the document section or topic it belongs to. Be specific. Output ONLY the sentence."
)


class ChunkContextualizer:
    """
    Enriches each DocumentChunk with a brief document-position description
    before embedding, so the embedding vector captures both content and context.
    """

    def __init__(self, openai_client: AsyncAzureOpenAI, settings: Settings) -> None:
        self._openai = openai_client
        self._settings = settings
        self._semaphore = asyncio.Semaphore(_MAX_CONCURRENT)

    async def enrich(
        self,
        chunks: list[DocumentChunk],
        document_text: str,
        title: str,
    ) -> list[DocumentChunk]:
        """
        Returns a new list of chunks with their content field prepended by a
        1-sentence context description generated from the surrounding document.

        The original chunk text is preserved after the context prefix so the
        full enriched text is: "[context sentence]\n\n[original chunk text]".
        This is what gets embedded — both the LLM prompt and citations still use
        this enriched text, which actually helps the LLM answer more accurately.
        """
        # Trim full document text to avoid overwhelming the context window
        doc_excerpt = document_text[:_DOC_CONTEXT_CHARS]

        tasks = [
            self._enrich_one(chunk, doc_excerpt, title)
            for chunk in chunks
        ]
        return list(await asyncio.gather(*tasks))

    async def _enrich_one(
        self,
        chunk: DocumentChunk,
        doc_excerpt: str,
        title: str,
    ) -> DocumentChunk:
        """Generates a context sentence for a single chunk and prepends it to content."""
        async with self._semaphore:
            user_prompt = (
                f"Document title: {title}\n\n"
                f"Document excerpt:\n{doc_excerpt}\n\n"
                f"Chunk to contextualise:\n{chunk.content}\n\n"
                "Write a single sentence describing where this chunk fits in the document."
            )

            try:
                response = await self._openai.chat.completions.create(
                    model=self._settings.azure_openai_chat_deployment,
                    messages=[
                        {"role": "system", "content": _SYSTEM_PROMPT},
                        {"role": "user",   "content": user_prompt},
                    ],
                    temperature=0,
                    max_completion_tokens=60,  # one sentence is enough
                )
                content = response.choices[0].message.content
                context_sentence = content.strip() if content else ""
            except Exception as exc:
                # If the LLM call fails for any chunk, keep the original text
                # rather than failing the whole ingestion.
                logger.warning(
                    "Contextualisation failed for chunk '%s': %s — using original text.",
                    chunk.id, exc,
                )
                return chunk

        # Prepend the context sentence to the chunk content.
        # The enriched version is what gets embedded AND what the LLM reads.
        enriched = copy.copy(chunk)
        enriched.content = f"{context_sentence}\n\n{chunk.content}"
        return enriched
