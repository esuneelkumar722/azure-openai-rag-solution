import hashlib
import logging
from pathlib import Path

from azure.ai.documentintelligence.aio import DocumentIntelligenceClient
from azure.search.documents.aio import SearchClient
from azure.search.documents.indexes.aio import SearchIndexClient
from azure.storage.blob.aio import BlobServiceClient
from core.config import Settings
from ingestion.blob_manager import BlobManager
from ingestion.chunker import chunk_pages
from ingestion.document_parser import DocumentParser, FigureMetadata
from ingestion.embedder import embed_chunks
from ingestion.indexer import ensure_index, upsert_chunks
from ingestion.models import DocumentPage
from ingestion.status_store import IngestionStatusStore
from openai import AsyncAzureOpenAI

logger = logging.getLogger(__name__)


class IngestionPipeline:
    """
    Orchestrates the full document ingestion flow:

      1. Upload raw file to Blob Storage
      2. Parse with Azure Document Intelligence → pages + figure metadata
      3. (Optional) Describe figures via Azure Content Understanding, append to pages
      4. Chunk each page into token-sized pieces
      5. Generate embeddings (batched, with retry)
      6. Upsert chunks into Azure AI Search

    Each step is deliberately separate so failures are easy to diagnose and retry.
    """

    def __init__(
        self,
        blob_client: BlobServiceClient,
        doc_intel_client: DocumentIntelligenceClient,
        openai_client: AsyncAzureOpenAI,
        search_client: SearchClient,
        index_client: SearchIndexClient | None,
        settings: Settings,
        status_store: IngestionStatusStore | None = None,
    ) -> None:
        self._blob_manager = BlobManager(blob_client, settings.azure_storage_container)
        self._parser = DocumentParser(doc_intel_client)
        self._openai = openai_client
        self._search_client = search_client
        self._index_client = index_client
        self._settings = settings
        self._status = status_store  # None when status tracking is not configured

    async def ingest_file(self, file_path: Path, user_id: str = "") -> int:
        """
        Ingests a single file end-to-end.
        Returns the number of chunks indexed.
        """
        filename = file_path.name
        logger.info("Starting ingestion for '%s'", filename)

        if self._status:
            await self._status.set_processing(filename, user_id=user_id)

        try:
            return await self._ingest(file_path, filename, user_id)
        except Exception as exc:
            if self._status:
                await self._status.set_failed(filename, str(exc), user_id=user_id)
            raise

    async def _ingest(self, file_path: Path, filename: str, user_id: str) -> int:
        # Step 1 — Upload to blob storage
        file_bytes = file_path.read_bytes()
        source_url = await self._blob_manager.upload(filename, file_bytes)
        doc_id = hashlib.md5(filename.encode()).hexdigest()[:12]

        # Step 2 — Parse (returns pages AND figure metadata)
        logger.info("Parsing '%s' with Document Intelligence", filename)
        pages, figures = await self._parser.parse(file_bytes)
        logger.info("Extracted %d pages, %d figures from '%s'", len(pages), len(figures), filename)

        # Step 3 — Multimodal: append figure descriptions to page content (feature-flagged)
        if (
            self._settings.use_multimodal
            and self._settings.azure_content_understanding_endpoint
            and figures
        ):
            pages = await self._enrich_with_figures(pages, figures, file_bytes)

        # Step 4 — Chunk
        # use_parent_child_chunking=True → 128-token child chunks each carrying a
        # 512-token parent_content field for richer LLM context after retrieval.
        chunks = chunk_pages(
            pages=pages,
            title=filename,
            source_url=source_url,
            doc_id=doc_id,
            parent_child=self._settings.use_parent_child_chunking,
        )
        for chunk in chunks:
            chunk.user_id = user_id
        logger.info("Created %d chunks from '%s'", len(chunks), filename)

        # Step 4b — Contextual Retrieval (optional)
        # Prepends a 1-sentence document-position description to each chunk's content
        # before embedding, so the vector captures both content and its document context.
        # Makes chunks with ambiguous or repeated text much more retrievable.
        if self._settings.use_contextual_retrieval:
            from ingestion.contextualizer import ChunkContextualizer
            full_doc_text = " ".join(p.content for p in pages)
            contextualizer = ChunkContextualizer(self._openai, self._settings)
            chunks = await contextualizer.enrich(chunks, full_doc_text, filename)
            logger.info("Contextualised %d chunks for '%s'", len(chunks), filename)

        # Step 5 — Embed
        logger.info("Generating embeddings for %d chunks", len(chunks))
        chunks = await embed_chunks(
            client=self._openai,
            chunks=chunks,
            deployment=self._settings.azure_openai_embedding_deployment,
        )

        # Step 6 — Ensure index exists, then upsert
        if self._index_client is not None:
            await ensure_index(self._index_client, self._settings.azure_search_index_name)
        await upsert_chunks(self._search_client, chunks)

        logger.info("Ingestion complete for '%s': %d chunks indexed.", filename, len(chunks))
        if self._status:
            await self._status.set_completed(filename, chunks=len(chunks), user_id=user_id)
        return len(chunks)

    async def _enrich_with_figures(
        self,
        pages: list[DocumentPage],
        figures: list[FigureMetadata],
        file_bytes: bytes,
    ) -> list[DocumentPage]:
        """
        Crops figure images from the document using their bounding polygons,
        sends each to Azure Content Understanding, and appends the description
        to the page content so figures become searchable text.
        """
        from azure.identity.aio import DefaultAzureCredential
        from ingestion.figure_processor import ContentUnderstandingProcessor

        # Extract image bytes for each figure using PyMuPDF if available
        figure_images: list[tuple[int, bytes]] = []
        try:
            import fitz  # PyMuPDF

            doc = fitz.open(stream=file_bytes, filetype="pdf")
            for fig in figures:
                page_idx = fig.page_number - 1
                if page_idx >= len(doc):
                    continue
                page = doc[page_idx]
                if not fig.polygon:
                    continue
                # Convert polygon points (inches) to PDF points (1 inch = 72 points)
                xs = [p[0] * 72 for p in fig.polygon]
                ys = [p[1] * 72 for p in fig.polygon]
                rect = fitz.Rect(min(xs), min(ys), max(xs), max(ys))
                clip = page.get_pixmap(clip=rect, dpi=150)  # type: ignore[attr-defined]
                figure_images.append((fig.page_number, clip.tobytes("png")))
            doc.close()
        except ImportError:
            logger.warning(
                "PyMuPDF (fitz) not installed — figure images cannot be extracted. "
                "Install with: pip install pymupdf"
            )
            return pages

        if not figure_images:
            return pages

        credential = DefaultAzureCredential()
        try:
            processor = ContentUnderstandingProcessor(
                endpoint=self._settings.azure_content_understanding_endpoint,
                credential=credential,
            )
            descriptions = await processor.describe_figures(figure_images)
            logger.info("Got %d figure descriptions from Content Understanding", len(descriptions))
        finally:
            await credential.close()

        # Append each description to the correct page
        page_map = {p.page_number: p for p in pages}
        for desc in descriptions:
            if desc.page_number in page_map:
                existing = page_map[desc.page_number].content
                page_map[desc.page_number] = DocumentPage(
                    page_number=desc.page_number,
                    content=existing + f"\n[Figure: {desc.description}]",
                )

        return list(page_map.values())
