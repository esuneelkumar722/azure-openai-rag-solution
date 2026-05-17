"""
job_runner.py — Entry point for the Container Apps Job.

HOW IT WORKS:
  1. Azure Event Grid watches the blob storage "documents" container.
  2. When a new file is uploaded, Event Grid sends a BlobCreated event
     to a Storage Queue (ingestion-events).
  3. KEDA detects messages in the queue and starts a fresh container
     running THIS script.
  4. This script reads one message, extracts the blob name, downloads the
     file, and runs the full ingestion pipeline (Document Intelligence →
     chunking → embeddings → Azure AI Search).
  5. On success: deletes the queue message (KEDA sees queue shrink).
     On failure: leaves the message — it becomes visible again after the
     visibility timeout and KEDA retries.

DEAD-LETTER QUEUE (DLQ):
  Azure Storage Queues track message.dequeue_count — how many times a
  message has been received (including the current attempt). When a blob
  consistently fails (corrupt file, unsupported format, Doc Intelligence
  error), the message would retry indefinitely without a cap.

  This script checks dequeue_count BEFORE doing any expensive work:
    - dequeue_count <= INGESTION_MAX_RETRIES  → proceed with ingestion
    - dequeue_count >  INGESTION_MAX_RETRIES  → forward to ingestion-failed
                                                queue and delete from main queue

  The ingestion-failed queue is provisioned by Terraform (modules/ingestion_job).
  Operators can inspect it, re-queue messages manually, or set an Azure Monitor
  alert on queue depth > 0.

Environment variables (all set via Terraform → Container Apps Job):
  AZURE_STORAGE_ACCOUNT, AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT,
  AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_EMBEDDING_DEPLOYMENT,
  AZURE_OPENAI_API_VERSION, AZURE_SEARCH_ENDPOINT, AZURE_SEARCH_INDEX_NAME,
  INGESTION_QUEUE_NAME        (default: ingestion-events),
  INGESTION_FAILED_QUEUE_NAME (default: ingestion-failed),
  INGESTION_MAX_RETRIES       (default: 3),
  AZURE_CLIENT_ID             (managed identity for DefaultAzureCredential)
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
from ingestion.status_store import IngestionStatusStore  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("job_runner")

_QUEUE_NAME        = os.environ.get("INGESTION_QUEUE_NAME", "ingestion-events")
_FAILED_QUEUE_NAME = os.environ.get("INGESTION_FAILED_QUEUE_NAME", "ingestion-failed")
_MAX_RETRIES       = int(os.environ.get("INGESTION_MAX_RETRIES", str(settings.ingestion_max_retries)))

# Message stays invisible for 10 minutes while the job processes it.
# If the job crashes, the message reappears after this timeout for retry.
_VISIBILITY_TIMEOUT_SECONDS = 600


async def _send_to_dlq(
    queue_client: QueueClient,
    credential: DefaultAzureCredential,
    message_content: str,
    blob_name: str | None,
    dequeue_count: int,
) -> None:
    """Forward a poison message to the dead-letter queue and log the failure."""
    storage_account = settings.azure_storage_account
    account_url = f"https://{storage_account}.queue.core.windows.net"
    dlq_client = QueueClient(account_url, queue_name=_FAILED_QUEUE_NAME, credential=credential)
    try:
        await dlq_client.send_message(message_content)
        logger.error(
            "Poison message forwarded to DLQ '%s' after %d attempts (blob: %s).",
            _FAILED_QUEUE_NAME, dequeue_count, blob_name or "<unparseable>",
        )
    except Exception as exc:
        # If the DLQ send fails, log and continue — we still delete from main queue
        # to prevent infinite retry. The original message content is in the logs.
        logger.error(
            "Failed to forward message to DLQ '%s': %s. "
            "Original message content (for manual recovery): %s",
            _FAILED_QUEUE_NAME, exc, message_content[:500],
        )


async def run() -> None:
    credential = DefaultAzureCredential()

    account_url = f"https://{settings.azure_storage_account}.queue.core.windows.net"
    queue_client = QueueClient(account_url, queue_name=_QUEUE_NAME, credential=credential)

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

    # ── Dead-letter guard ────────────────────────────────────────────────────
    # Check dequeue_count BEFORE any expensive work.
    # dequeue_count is 1 on the first receive, 2 on the first retry, etc.
    # We forward to the DLQ after MAX_RETRIES failed attempts, meaning
    # dequeue_count will be MAX_RETRIES + 1 when we receive it here for the
    # last time and route it away.
    dequeue_count = message.dequeue_count or 1
    if dequeue_count > _MAX_RETRIES:
        # Try to extract blob_name so we can update the status store.
        # If parsing fails we still move the message — just without status update.
        blob_name_for_dlq: str | None = None
        try:
            raw = base64.b64decode(message.content).decode("utf-8")
            events = json.loads(raw)
            event = events[0] if isinstance(events, list) else events
            subject: str = event.get("subject", "")
            if "/blobs/" in subject:
                blob_name_for_dlq = subject.split("/blobs/", 1)[1]
        except Exception:
            pass  # best-effort — DLQ routing proceeds regardless

        await _send_to_dlq(
            queue_client, credential, message.content, blob_name_for_dlq, dequeue_count
        )

        # Update status store so the user sees "failed" instead of "processing" forever.
        if blob_name_for_dlq:
            try:
                status_store = IngestionStatusStore(
                    storage_account=settings.azure_storage_account,
                    credential=credential,
                )
                await status_store.set_failed(
                    blob_name_for_dlq,
                    error=(
                        f"Exceeded maximum retry attempts ({_MAX_RETRIES}). "
                        "File moved to dead-letter queue. Check job logs for the root cause."
                    ),
                )
            except Exception as exc:
                logger.warning("Could not update status store for '%s': %s", blob_name_for_dlq, exc)

        await queue_client.delete_message(message)
        await credential.close()
        return

    # ── Parse Event Grid envelope ────────────────────────────────────────────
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
        # Leave message in queue — it will retry after visibility timeout.
        # After _MAX_RETRIES retries, the DLQ guard above will catch it.
        await credential.close()
        sys.exit(1)

    if not blob_name:
        logger.error("Could not extract blob name from event subject: %s", subject)
        await queue_client.delete_message(message)
        await credential.close()
        return

    logger.info(
        "Starting ingestion for blob: '%s' (attempt %d/%d)",
        blob_name, message.dequeue_count, _MAX_RETRIES,
    )

    # ── Download blob to a temp file ─────────────────────────────────────────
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

    # ── Run ingestion pipeline ────────────────────────────────────────────────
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
        logger.error(
            "Ingestion failed for '%s' (attempt %d/%d): %s",
            blob_name, message.dequeue_count, _MAX_RETRIES, exc,
        )
        # Do NOT delete message — leave it to retry after visibility timeout.
        # The DLQ guard at the top of this function will catch it after _MAX_RETRIES.
        await credential.close()
        sys.exit(1)

    finally:
        if tmp_path:
            tmp_path.unlink(missing_ok=True)

    await credential.close()


if __name__ == "__main__":
    asyncio.run(run())
