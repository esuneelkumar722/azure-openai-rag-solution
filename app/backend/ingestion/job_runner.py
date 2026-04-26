"""
job_runner.py — Entry point for the Container Apps Job.

HOW IT WORKS:
  1. Azure Event Grid watches the blob storage "documents" container.
  2. When a new file is uploaded, Event Grid sends a BlobCreated event
     to a Storage Queue.
  3. KEDA detects messages in the queue and starts a fresh container
     running THIS script.
  4. This script reads one message, extracts the blob name, downloads the
     file, and runs the full ingestion pipeline (Document Intelligence →
     chunking → embeddings → Azure AI Search).
  5. On success: deletes the queue message (KEDA sees queue shrink).
     On failure: leaves the message — it becomes visible again after the
     visibility timeout and KEDA retries.

Environment variables (all set via Terraform → Container Apps Job):
  AZURE_STORAGE_ACCOUNT, AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT,
  AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_EMBEDDING_DEPLOYMENT,
  AZURE_OPENAI_API_VERSION, AZURE_SEARCH_ENDPOINT, AZURE_SEARCH_INDEX_NAME,
  INGESTION_QUEUE_NAME (default: ingestion-events),
  AZURE_CLIENT_ID (managed identity for DefaultAzureCredential)
"""

import asyncio
import base64
import json
import logging
import os
import sys
import tempfile
from pathlib import Path

from azure.ai.documentintelligence.aio import DocumentIntelligenceClient
from azure.identity.aio import DefaultAzureCredential
from azure.search.documents.aio import SearchClient
from azure.search.documents.indexes.aio import SearchIndexClient
from azure.storage.blob.aio import BlobServiceClient
from azure.storage.queue.aio import QueueClient
from dotenv import load_dotenv
from openai import AsyncAzureOpenAI

load_dotenv()

from core.config import settings  # noqa: E402  (must load .env before importing settings)
from ingestion.pipeline import IngestionPipeline  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("job_runner")

_QUEUE_NAME = os.environ.get("INGESTION_QUEUE_NAME", "ingestion-events")
# Message stays invisible for 10 minutes while the job processes it.
# If the job crashes, the message reappears after this timeout for retry.
_VISIBILITY_TIMEOUT_SECONDS = 600


async def run() -> None:
    credential = DefaultAzureCredential()

    queue_url = (
        f"https://{settings.azure_storage_account}.queue.core.windows.net/{_QUEUE_NAME}"
    )
    queue_client = QueueClient(queue_url, credential=credential)

    # Receive exactly one message — KEDA already ensures one job per message
    message = None
    async for msg in queue_client.receive_messages(
        messages_per_page=1, visibility_timeout=_VISIBILITY_TIMEOUT_SECONDS
    ):
        message = msg
        break

    if message is None:
        logger.info("Queue is empty — nothing to process.")
        await credential.close()
        return

    # --- Parse Event Grid envelope ---
    blob_name: str | None = None
    try:
        # Storage Queue receives base64-encoded JSON from Event Grid
        raw = base64.b64decode(message.content).decode("utf-8")
        events = json.loads(raw)
        event = events[0] if isinstance(events, list) else events

        if event.get("eventType") != "Microsoft.Storage.BlobCreated":
            logger.info("Skipping unhandled event type: %s", event.get("eventType"))
            await queue_client.delete_message(message)
            await credential.close()
            return

        # Subject format: /blobServices/default/containers/documents/blobs/filename.pdf
        subject: str = event.get("subject", "")
        if "/blobs/" in subject:
            blob_name = subject.split("/blobs/", 1)[1]
    except Exception as exc:
        logger.error("Failed to parse queue message: %s", exc)
        # Leave message in queue — it will retry after visibility timeout
        await credential.close()
        sys.exit(1)

    if not blob_name:
        logger.error("Could not extract blob name from event subject: %s", subject)
        await queue_client.delete_message(message)
        await credential.close()
        return

    logger.info("Starting ingestion for blob: '%s'", blob_name)

    # --- Download blob to a temp file ---
    suffix = Path(blob_name).suffix or ".pdf"
    tmp_path: Path | None = None

    try:
        blob_svc = BlobServiceClient(
            account_url=f"https://{settings.azure_storage_account}.blob.core.windows.net",
            credential=credential,
        )
        blob = blob_svc.get_blob_client(
            container=settings.azure_storage_container, blob=blob_name
        )
        download = await blob.download_blob()
        content = await download.readall()
        await blob_svc.close()

        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(content)
            # Rename so pipeline logs the real filename
            tmp_path = Path(tmp.name).rename(
                Path(tmp.name).parent / Path(blob_name).name
            )
    except Exception as exc:
        logger.error("Failed to download blob '%s': %s", blob_name, exc)
        await credential.close()
        sys.exit(1)

    # --- Run ingestion pipeline ---
    try:
        async def openai_token_provider() -> str:
            token = await credential.get_token(
                "https://cognitiveservices.azure.com/.default"
            )
            return token.token

        openai_client = AsyncAzureOpenAI(
            azure_endpoint=settings.azure_openai_endpoint,
            azure_ad_token_provider=openai_token_provider,
            api_version=settings.azure_openai_api_version,
        )

        async with (
            DocumentIntelligenceClient(
                endpoint=settings.azure_document_intelligence_endpoint,
                credential=credential,
            ) as doc_intel_client,
            BlobServiceClient(
                account_url=(
                    f"https://{settings.azure_storage_account}.blob.core.windows.net"
                ),
                credential=credential,
            ) as blob_client,
            SearchClient(
                endpoint=settings.azure_search_endpoint,
                index_name=settings.azure_search_index_name,
                credential=credential,
            ) as search_client,
            SearchIndexClient(
                endpoint=settings.azure_search_endpoint,
                credential=credential,
            ) as index_client,
        ):
            pipeline = IngestionPipeline(
                blob_client=blob_client,
                doc_intel_client=doc_intel_client,
                openai_client=openai_client,
                search_client=search_client,
                index_client=index_client,
                settings=settings,
            )
            chunks = await pipeline.ingest_file(tmp_path)

        await openai_client.close()
        logger.info("Ingestion complete for '%s': %d chunks indexed.", blob_name, chunks)

        # Acknowledge — delete message so KEDA sees queue length decrease
        await queue_client.delete_message(message)

    except Exception as exc:
        logger.error("Ingestion failed for '%s': %s", blob_name, exc)
        # Do NOT delete message — leave it to retry after visibility timeout
        await credential.close()
        sys.exit(1)

    finally:
        if tmp_path:
            tmp_path.unlink(missing_ok=True)

    await credential.close()


if __name__ == "__main__":
    asyncio.run(run())
