import hashlib
import logging
from pathlib import Path

from azure.ai.documentintelligence.aio import DocumentIntelligenceClient
from azure.search.documents.aio import SearchClient
from azure.search.documents.indexes.aio import SearchIndexClient
from azure.storage.blob.aio import BlobServiceClient
from openai import AsyncAzureOpenAI

from core.config import Settings
from ingestion.blob_manager import BlobManager
from ingestion.chunker import chunk_pages
from ingestion.document_parser import DocumentParser
from ingestion.embedder import embed_chunks
from ingestion.indexer import ensure_index, upsert_chunks

logger = logging.getLogger(__name__)


class IngestionPipeline:
    """
    Orchestrates the full document ingestion flow:

      1. Upload raw file to Blob Storage (so the frontend can serve it as a source link)
      2. Parse with Azure Document Intelligence → list of DocumentPage
      3. Chunk each page into token-sized pieces → list of DocumentChunk
      4. Generate embeddings for every chunk (batched, with retry)
      5. Upsert chunks into Azure AI Search

    Each step is deliberately separate so failures are easy to diagnose and retry.
    """

    def __init__(
        self,
        blob_client: BlobServiceClient,
        doc_intel_client: DocumentIntelligenceClient,
        openai_client: AsyncAzureOpenAI,
        search_client: SearchClient,
        index_client: SearchIndexClient,
        settings: Settings,
    ) -> None:
        self._blob_manager = BlobManager(blob_client, settings.azure_storage_container)
        self._parser = DocumentParser(doc_intel_client)
        self._openai = openai_client
        self._search_client = search_client
        self._index_client = index_client
        self._settings = settings

    async def ingest_file(self, file_path: Path, user_id: str = "") -> int:
        """
        Ingests a single file end-to-end.
        Returns the number of chunks indexed.
        user_id: if set, chunks are only retrievable by that user (ACL).
                 Empty string means the document is shared / visible to all.
        """
        filename = file_path.name
        logger.info("Starting ingestion for '%s'", filename)

        # Step 1 — Upload to blob storage
        file_bytes = file_path.read_bytes()
        source_url = await self._blob_manager.upload(filename, file_bytes)

        # Stable document ID derived from filename (not content) so that
        # re-ingesting the same file produces the same chunk IDs → upsert, not duplicate.
        doc_id = hashlib.md5(filename.encode()).hexdigest()[:12]

        # Step 2 — Parse
        logger.info("Parsing '%s' with Document Intelligence", filename)
        pages = await self._parser.parse(file_bytes)
        logger.info("Extracted %d pages from '%s'", len(pages), filename)

        # Step 3 — Chunk
        chunks = chunk_pages(
            pages=pages,
            title=filename,
            source_url=source_url,
            doc_id=doc_id,
        )
        for chunk in chunks:
            chunk.user_id = user_id
        logger.info("Created %d chunks from '%s'", len(chunks), filename)

        # Step 4 — Embed
        logger.info("Generating embeddings for %d chunks", len(chunks))
        chunks = await embed_chunks(
            client=self._openai,
            chunks=chunks,
            deployment=self._settings.azure_openai_embedding_deployment,
        )

        # Step 5 — Ensure index exists, then upsert
        await ensure_index(self._index_client, self._settings.azure_search_index_name)
        await upsert_chunks(self._search_client, chunks)

        logger.info("Ingestion complete for '%s': %d chunks indexed.", filename, len(chunks))
        return len(chunks)
