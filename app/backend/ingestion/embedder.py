import asyncio
import logging

from openai import AsyncAzureOpenAI, RateLimitError

from ingestion.models import DocumentChunk

logger = logging.getLogger(__name__)

# 16 texts per API call stays well within Azure OpenAI batch limits
# while minimising round-trips for large document sets.
_BATCH_SIZE = 16
_MAX_RETRIES = 3
_RETRY_BASE_SECONDS = 2


async def embed_chunks(
    client: AsyncAzureOpenAI,
    chunks: list[DocumentChunk],
    deployment: str,
) -> list[DocumentChunk]:
    """
    Generates embeddings for all chunks in batches.
    Retries each batch up to _MAX_RETRIES times on rate-limit errors
    using exponential backoff (2s, 4s, 8s).
    """
    for batch_start in range(0, len(chunks), _BATCH_SIZE):
        batch = chunks[batch_start : batch_start + _BATCH_SIZE]
        texts = [c.content for c in batch]

        for attempt in range(_MAX_RETRIES):
            try:
                response = await client.embeddings.create(
                    input=texts,
                    model=deployment,
                )
                for i, embedding_data in enumerate(response.data):
                    batch[i].embedding = embedding_data.embedding
                break

            except RateLimitError:
                if attempt == _MAX_RETRIES - 1:
                    logger.error(
                        "Embedding batch %d-%d failed after %d retries",
                        batch_start,
                        batch_start + len(batch),
                        _MAX_RETRIES,
                    )
                    raise

                wait = _RETRY_BASE_SECONDS ** (attempt + 1)
                logger.warning(
                    "Rate limit hit on embedding batch %d-%d, retrying in %ds (attempt %d/%d)",
                    batch_start,
                    batch_start + len(batch),
                    wait,
                    attempt + 1,
                    _MAX_RETRIES,
                )
                await asyncio.sleep(wait)

    return chunks
