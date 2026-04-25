"""
prepdocs.py — CLI tool to ingest documents into Azure AI Search.

Usage:
    python prepdocs.py --file path/to/document.pdf
    python prepdocs.py --dir path/to/documents/
    python prepdocs.py --file report.pdf --user-id user@example.com

Requires a valid .env file (copy from .env.sample and fill in your values).
Azure CLI login must be active: az login
"""

import argparse
import asyncio
import logging
import sys
from pathlib import Path

from azure.ai.documentintelligence.aio import DocumentIntelligenceClient
from azure.identity.aio import DefaultAzureCredential
from azure.search.documents.aio import SearchClient
from azure.search.documents.indexes.aio import SearchIndexClient
from azure.storage.blob.aio import BlobServiceClient
from dotenv import load_dotenv
from openai import AsyncAzureOpenAI

from core.config import settings
from ingestion.pipeline import IngestionPipeline

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("prepdocs")

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".pptx", ".txt"}


async def run(file_paths: list[Path], user_id: str) -> None:
    credential = DefaultAzureCredential()

    async def openai_token_provider() -> str:
        token = await credential.get_token("https://cognitiveservices.azure.com/.default")
        return token.token

    openai_client = AsyncAzureOpenAI(
        azure_endpoint=settings.azure_openai_endpoint,
        azure_ad_token_provider=openai_token_provider,
        api_version=settings.azure_openai_api_version,
    )

    total_chunks = 0
    failed: list[str] = []

    # All Azure SDK clients used as async context managers so connections are
    # cleanly closed on exit — prevents "Unclosed client session" warnings.
    async with (
        DocumentIntelligenceClient(
            endpoint=settings.azure_document_intelligence_endpoint,
            credential=credential,
        ) as doc_intel_client,
        BlobServiceClient(
            account_url=f"https://{settings.azure_storage_account}.blob.core.windows.net",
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

        for path in file_paths:
            try:
                chunks = await pipeline.ingest_file(path, user_id=user_id)
                total_chunks += chunks
            except Exception as exc:
                logger.error("Failed to ingest '%s': %s", path.name, exc)
                failed.append(path.name)

    await openai_client.close()
    await credential.close()

    logger.info("Done. %d chunks indexed across %d files.", total_chunks, len(file_paths) - len(failed))
    if failed:
        logger.warning("Failed files (%d): %s", len(failed), ", ".join(failed))
        sys.exit(1)


def collect_files(args: argparse.Namespace) -> list[Path]:
    paths: list[Path] = []

    if args.file:
        p = Path(args.file)
        if not p.exists():
            logger.error("File not found: %s", p)
            sys.exit(1)
        paths.append(p)

    if args.dir:
        d = Path(args.dir)
        if not d.is_dir():
            logger.error("Directory not found: %s", d)
            sys.exit(1)
        paths.extend(
            f for f in d.iterdir()
            if f.is_file() and f.suffix.lower() in SUPPORTED_EXTENSIONS
        )

    if not paths:
        logger.error("No supported files found. Supported: %s", ", ".join(SUPPORTED_EXTENSIONS))
        sys.exit(1)

    return paths


if __name__ == "__main__":
    load_dotenv()

    parser = argparse.ArgumentParser(description="Ingest documents into Azure AI Search.")
    parser.add_argument("--file", help="Path to a single file to ingest.")
    parser.add_argument("--dir", help="Path to a directory of files to ingest.")
    parser.add_argument(
        "--user-id",
        default="",
        help="User ID to scope documents to a specific user (requires auth feature enabled).",
    )
    args = parser.parse_args()

    if not args.file and not args.dir:
        parser.print_help()
        sys.exit(1)

    file_paths = collect_files(args)
    logger.info("Found %d file(s) to ingest.", len(file_paths))

    asyncio.run(run(file_paths, user_id=args.user_id))
