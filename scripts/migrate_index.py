"""
Blue-green index migration — zero-downtime schema change procedure.

WHY THIS EXISTS:
  Azure AI Search does not support adding fields to an existing index.
  When the application schema changes (e.g. a new field like parent_content),
  existing deployments need to recreate the index and re-ingest all documents.
  Without a migration strategy, users see 0 results or errors during the window
  between deleting the old index and completing re-ingestion.

  Blue-green solves this by:
    1. Creating a NEW versioned index alongside the existing one
    2. Re-ingesting all documents into the new index (old index still serves traffic)
    3. Switching an alias to point to the new index (atomic — no downtime)
    4. Deleting the old index after verification

HOW ALIASES WORK:
  An Azure AI Search alias is a stable name that resolves to a physical index.
  The application always uses AZURE_SEARCH_INDEX_NAME=documents (the alias).
  When you run this script and switch the alias, the app automatically starts
  reading from the new physical index — no redeploy, no config change needed.

  First-time setup (physical index "documents" already exists):
    → Script creates "documents-20260514" (new physical index)
    → Re-ingests all blobs into "documents-20260514"
    → Creates alias "documents-live" pointing to "documents-20260514"
    → You update AZURE_SEARCH_INDEX_NAME=documents-live in terraform.tfvars
    → From this point forward, future migrations only swap the alias

  Subsequent migrations (alias "documents-live" already exists):
    → Script creates "documents-20260601" (new physical index)
    → Re-ingests all blobs into "documents-20260601"
    → Swaps alias "documents-live" → "documents-20260601"
    → Deletes "documents-20260514"
    → No config change, no redeploy

USAGE:
  # Dry run — show what would happen, create nothing
  python scripts/migrate_index.py --plan

  # Create new versioned index and start re-ingestion
  python scripts/migrate_index.py --execute

  # After re-ingestion completes: swap alias (or print instructions)
  python scripts/migrate_index.py --swap --new-index documents-20260514

  # After verification: delete old index
  python scripts/migrate_index.py --cleanup --old-index documents-20260513

REQUIRED ENV VARS:
  Same as the main application — copy from .env or set in environment.
  AZURE_OPENAI_ENDPOINT, AZURE_SEARCH_ENDPOINT, AZURE_SEARCH_INDEX_NAME,
  AZURE_STORAGE_ACCOUNT, AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT
"""

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

# Add the backend to sys.path so we can import application modules
_BACKEND = Path(__file__).parent.parent / "app" / "backend"
sys.path.insert(0, str(_BACKEND))

from dotenv import load_dotenv

load_dotenv()

from azure.identity.aio import DefaultAzureCredential
from azure.search.documents.aio import SearchClient
from azure.search.documents.indexes.aio import SearchIndexClient
from azure.storage.blob.aio import BlobServiceClient
from azure.storage.queue.aio import QueueClient
from azure.ai.documentintelligence.aio import DocumentIntelligenceClient
from openai import AsyncAzureOpenAI

from core.config import settings
from ingestion.indexer import (
    create_versioned_index,
    ensure_alias,
    get_alias_target,
    ensure_index,
)
from ingestion.pipeline import IngestionPipeline

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("migrate_index")


async def plan(credential: DefaultAzureCredential) -> None:
    """Show what the migration would do without creating anything."""
    index_client = SearchIndexClient(
        endpoint=settings.azure_search_endpoint,
        credential=credential,
    )

    current_name = settings.azure_search_index_name
    alias_target = await get_alias_target(index_client, current_name)

    print("\n=== Migration Plan ===")
    print(f"  Current AZURE_SEARCH_INDEX_NAME: {current_name}")

    if alias_target:
        print(f"  Type: ALIAS pointing to physical index '{alias_target}'")
        print(f"  Physical index to replace: {alias_target}")
        from datetime import date
        new_name = f"{current_name.split('-')[0]}-{date.today().strftime('%Y%m%d')}"
        print(f"  New physical index to create: {new_name}")
        print(f"  After migration: alias '{current_name}' → '{new_name}'")
        print(f"  Config change needed: NONE (alias name stays the same)")
    else:
        print(f"  Type: PHYSICAL INDEX")
        from datetime import date
        new_name = f"{current_name}-{date.today().strftime('%Y%m%d')}"
        print(f"  New physical index to create: {new_name}")
        print(f"  Alias to create: {current_name}-live → {new_name}")
        print(f"  Config change needed: AZURE_SEARCH_INDEX_NAME={current_name}-live")
        print(f"  (update terraform.tfvars and run terraform apply)")

    # Count blobs
    blob_client = BlobServiceClient(
        account_url=f"https://{settings.azure_storage_account}.blob.core.windows.net",
        credential=credential,
    )
    container = blob_client.get_container_client(settings.azure_storage_container)
    blob_count = sum(1 async for _ in container.list_blobs())
    await blob_client.close()

    print(f"\n  Documents to re-ingest: {blob_count}")
    print(f"  Estimated time: {blob_count * 15 // 60}–{blob_count * 30 // 60} minutes")
    print(f"  (rough estimate based on 15–30 seconds per document)")
    print("\nRun with --execute to proceed.")

    await index_client.close()


async def execute(credential: DefaultAzureCredential) -> None:
    """Create new versioned index and re-ingest all documents."""
    index_client = SearchIndexClient(
        endpoint=settings.azure_search_endpoint,
        credential=credential,
    )

    current_name = settings.azure_search_index_name
    alias_target = await get_alias_target(index_client, current_name)

    # Determine what to create
    base = alias_target.rsplit("-", 1)[0] if alias_target else current_name
    new_index_name = await create_versioned_index(index_client, base)
    logger.info("Created new index: %s", new_index_name)

    # Re-ingest all blobs from storage into the new index
    logger.info("Starting re-ingestion into '%s'...", new_index_name)

    async def openai_token_provider() -> str:
        token = await credential.get_token("https://cognitiveservices.azure.com/.default")
        return token.token

    openai_client = AsyncAzureOpenAI(
        azure_endpoint=settings.azure_openai_endpoint,
        azure_ad_token_provider=openai_token_provider,
        api_version=settings.azure_openai_api_version,
    )

    async with (
        BlobServiceClient(
            account_url=f"https://{settings.azure_storage_account}.blob.core.windows.net",
            credential=credential,
        ) as blob_client,
        DocumentIntelligenceClient(
            endpoint=settings.azure_document_intelligence_endpoint,
            credential=credential,
        ) as doc_intel_client,
        # SearchClient targets the NEW index explicitly
        SearchClient(
            endpoint=settings.azure_search_endpoint,
            index_name=new_index_name,
            credential=credential,
        ) as new_search_client,
    ):
        pipeline = IngestionPipeline(
            blob_client=blob_client,
            doc_intel_client=doc_intel_client,
            openai_client=openai_client,
            search_client=new_search_client,
            index_client=index_client,
            settings=settings,
        )

        container = blob_client.get_container_client(settings.azure_storage_container)
        blobs = [b.name async for b in container.list_blobs()]
        logger.info("Found %d blobs to re-ingest.", len(blobs))

        import tempfile
        failed = []
        for i, blob_name in enumerate(blobs, 1):
            logger.info("[%d/%d] Ingesting '%s'...", i, len(blobs), blob_name)
            try:
                blob = blob_client.get_blob_client(
                    container=settings.azure_storage_container, blob=blob_name
                )
                content = await (await blob.download_blob()).readall()
                suffix = Path(blob_name).suffix or ".pdf"
                with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                    tmp.write(content)
                    tmp_path = Path(tmp.name).rename(
                        Path(tmp.name).parent / Path(blob_name).name
                    )
                chunks = await pipeline.ingest_file(tmp_path)
                tmp_path.unlink(missing_ok=True)
                logger.info("  → %d chunks indexed.", chunks)
            except Exception as exc:
                logger.error("  → FAILED: %s", exc)
                failed.append(blob_name)

    await openai_client.close()
    await index_client.close()

    print(f"\n=== Re-ingestion complete ===")
    print(f"  New index:      {new_index_name}")
    print(f"  Blobs processed: {len(blobs) - len(failed)}/{len(blobs)}")
    if failed:
        print(f"  Failed:          {len(failed)}")
        for f in failed:
            print(f"    - {f}")

    if alias_target:
        # Current name IS an alias — swap it
        print(f"\nNext step: swap alias '{current_name}' to '{new_index_name}'")
        print(f"  Run: python scripts/migrate_index.py --swap --new-index {new_index_name}")
    else:
        # Current name is a physical index — create a new alias
        alias_name = f"{current_name}-live"
        print(f"\nNext step: create alias '{alias_name}' → '{new_index_name}'")
        print(f"  Run: python scripts/migrate_index.py --swap --new-index {new_index_name}")
        print(f"  Then update: AZURE_SEARCH_INDEX_NAME={alias_name} in terraform.tfvars")
        print(f"  Then run: terraform apply")


async def swap(
    credential: DefaultAzureCredential,
    new_index: str,
) -> None:
    """Swap the alias to the new index (or create alias for the first migration)."""
    index_client = SearchIndexClient(
        endpoint=settings.azure_search_endpoint,
        credential=credential,
    )

    current_name = settings.azure_search_index_name
    alias_target = await get_alias_target(index_client, current_name)

    if alias_target:
        # Update existing alias
        await ensure_alias(index_client, current_name, new_index)
        print(f"Alias '{current_name}' now points to '{new_index}'.")
        print(f"Old physical index to clean up: {alias_target}")
        print(f"  Run: python scripts/migrate_index.py --cleanup --old-index {alias_target}")
    else:
        # Create new alias for first migration
        alias_name = f"{current_name}-live"
        await ensure_alias(index_client, alias_name, new_index)
        print(f"Created alias '{alias_name}' → '{new_index}'.")
        print(f"\nIMPORTANT: Update your configuration:")
        print(f"  In terraform.tfvars: azure_search_index_name = \"{alias_name}\"")
        print(f"  Then run: terraform apply")
        print(f"  OR set: AZURE_SEARCH_INDEX_NAME={alias_name} in your .env")
        print(f"\nOld physical index to clean up after config change:")
        print(f"  Run: python scripts/migrate_index.py --cleanup --old-index {current_name}")

    await index_client.close()


async def cleanup(
    credential: DefaultAzureCredential,
    old_index: str,
) -> None:
    """Delete the old physical index after verifying the migration is successful."""
    index_client = SearchIndexClient(
        endpoint=settings.azure_search_endpoint,
        credential=credential,
    )

    print(f"About to delete physical index '{old_index}'.")
    print("This is irreversible. Ensure the new index is serving traffic correctly first.")
    confirm = input("Type the index name to confirm deletion: ").strip()

    if confirm != old_index:
        print("Index name did not match — deletion cancelled.")
        await index_client.close()
        return

    await index_client.delete_index(old_index)
    print(f"Index '{old_index}' deleted.")
    await index_client.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Blue-green Azure AI Search index migration.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--plan",
        action="store_true",
        help="Show migration plan without creating anything.",
    )
    group.add_argument(
        "--execute",
        action="store_true",
        help="Create new index and re-ingest all documents.",
    )
    group.add_argument(
        "--swap",
        action="store_true",
        help="Swap alias to the new index (use after --execute completes).",
    )
    group.add_argument(
        "--cleanup",
        action="store_true",
        help="Delete the old physical index (use after verifying the new index).",
    )
    parser.add_argument(
        "--new-index",
        help="New index name for --swap.",
    )
    parser.add_argument(
        "--old-index",
        help="Old index name to delete for --cleanup.",
    )
    args = parser.parse_args()

    if args.swap and not args.new_index:
        parser.error("--swap requires --new-index")
    if args.cleanup and not args.old_index:
        parser.error("--cleanup requires --old-index")

    async def run() -> None:
        credential = DefaultAzureCredential()
        try:
            if args.plan:
                await plan(credential)
            elif args.execute:
                await execute(credential)
            elif args.swap:
                await swap(credential, args.new_index)
            elif args.cleanup:
                await cleanup(credential, args.old_index)
        finally:
            await credential.close()

    asyncio.run(run())


if __name__ == "__main__":
    main()
