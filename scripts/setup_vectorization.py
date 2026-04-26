"""
setup_vectorization.py — Creates the Azure AI Search integrated vectorization pipeline.

WHAT THIS DOES:
  Creates three resources inside Azure AI Search that together automate ingestion:

  1. Data Source  — points to the blob storage container. The Indexer uses this
                    to discover new and changed blobs automatically.

  2. Skillset     — defines the processing pipeline that runs on each document:
                    a. DocumentIntelligenceLayoutSkill — extracts text (same as our
                       Document Intelligence parser, but running inside Azure AI Search)
                    b. SplitSkill — splits text into overlapping chunks
                    c. AzureOpenAIEmbeddingSkill — generates vector embeddings
                    No Python code needed for any of these steps.

  3. Indexer      — orchestrates everything. Runs on a schedule (every hour),
                    picks up new/changed blobs from the data source, runs them
                    through the skillset, writes results to the index.
                    Supports incremental indexing — only processes changes.

WHY THIS IS DIFFERENT FROM OUR PYTHON PIPELINE:
  Our Container Apps Job pipeline:
    blob → Python code (document_parser + chunker + embedder + indexer) → AI Search

  Integrated vectorization:
    blob → Azure AI Search service (skillset) → AI Search index

  Both write to the same index. Integrated vectorization removes the need for
  application compute — Azure AI Search manages the whole process.

WHEN TO USE EACH:
  Integrated vectorization — large document sets, want automatic scheduling,
                             no need for custom chunking or figure descriptions.
  Our Python pipeline      — need ACL tagging, figure descriptions, custom chunking,
                             or status tracking per document.

PREREQUISITES:
  - terraform apply must have run (creates the AI Search service, storage, OpenAI)
  - az login must be active
  - USE_INTEGRATED_VECTORIZATION=true in .env (or set via terraform.tfvars)

USAGE:
  cd azure-openai-rag-solution
  python scripts/setup_vectorization.py

  To tear down:
  python scripts/setup_vectorization.py --delete
"""

import argparse
import asyncio
import logging
import sys

from azure.identity.aio import DefaultAzureCredential
from azure.search.documents.indexes.aio import SearchIndexerClient
from azure.search.documents.indexes.models import (
    AzureMachineLearningVectorizer,
    AzureOpenAIEmbeddingSkill,
    AzureOpenAIVectorizerParameters,
    DocumentIntelligenceLayoutSkill,
    FieldMapping,
    IndexingSchedule,
    InputFieldMappingEntry,
    OutputFieldMappingEntry,
    SearchIndexer,
    SearchIndexerDataContainer,
    SearchIndexerDataSourceConnection,
    SearchIndexerIndexProjection,
    SearchIndexerIndexProjectionSelector,
    SearchIndexerIndexProjectionsParameters,
    SearchIndexerSkillset,
    SplitSkill,
)
from dotenv import load_dotenv

load_dotenv()
from core.config import settings  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("setup_vectorization")

# Resource names — must match what prepdocs.py and job_runner.py use
_DATA_SOURCE_NAME = "documents-blob"
_SKILLSET_NAME = "document-processing"
_INDEXER_NAME = "document-indexer"
_INDEX_NAME = settings.azure_search_index_name

# Skillset field names (internal to the skillset pipeline)
_FIELD_CONTENT = "/document/content"
_FIELD_CHUNKS = "/document/chunks/*"
_FIELD_CHUNK_TEXT = "/document/chunks/*/chunkContent"
_FIELD_EMBEDDING = "/document/chunks/*/embedding"


async def create(credential: DefaultAzureCredential) -> None:
    """Creates the Data Source, Skillset, and Indexer in Azure AI Search."""
    client = SearchIndexerClient(
        endpoint=settings.azure_search_endpoint,
        credential=credential,
    )

    # ── 1. Data Source ────────────────────────────────────────────────────────
    # Points to the blob container. The Indexer uses soft-delete detection:
    # when a blob is deleted, the corresponding chunks are removed from the index.
    logger.info("Creating data source '%s' ...", _DATA_SOURCE_NAME)
    data_source = SearchIndexerDataSourceConnection(
        name=_DATA_SOURCE_NAME,
        type="azureblob",
        connection_string=f"ResourceId=/subscriptions/{_get_subscription()}/resourceGroups/{_get_resource_group()}/providers/Microsoft.Storage/storageAccounts/{settings.azure_storage_account};",
        container=SearchIndexerDataContainer(name=settings.azure_storage_container),
    )
    await client.create_or_update_data_source_connection(data_source)
    logger.info("Data source created.")

    # ── 2. Skillset ───────────────────────────────────────────────────────────
    # Three skills run in sequence on each document blob:
    logger.info("Creating skillset '%s' ...", _SKILLSET_NAME)
    skillset = SearchIndexerSkillset(
        name=_SKILLSET_NAME,
        description="Document Intelligence layout → text split → OpenAI embedding",
        skills=[
            # Skill 1: Extract text using Document Intelligence prebuilt-layout model.
            # Same model our Python parser uses — consistent output format.
            DocumentIntelligenceLayoutSkill(
                name="doc-intel-layout",
                description="Extracts text, tables, and structure using Document Intelligence",
                context="/document",
                outputs=[OutputFieldMappingEntry(name="content", target_name="content")],
            ),

            # Skill 2: Split the extracted text into overlapping chunks.
            # Azure AI Search's SplitSkill handles token-based splitting
            # (similar to our chunker.py but running inside the AI Search service).
            SplitSkill(
                name="text-split",
                description="Splits document content into overlapping chunks for embedding",
                context="/document",
                text_split_mode="pages",          # splits at paragraph/page boundaries
                maximum_page_length=512,           # matches our chunker.py MAX_CHUNK_TOKENS
                page_overlap_length=50,            # matches our OVERLAP_TOKENS
                inputs=[InputFieldMappingEntry(name="text", source=_FIELD_CONTENT)],
                outputs=[OutputFieldMappingEntry(name="textItems", target_name="chunks")],
            ),

            # Skill 3: Generate vector embeddings for each chunk using Azure OpenAI.
            # Same model (text-embedding-3-large) as our embedder.py — consistent embeddings.
            AzureOpenAIEmbeddingSkill(
                name="openai-embed",
                description="Generates text-embedding-3-large embeddings for each chunk",
                context=_FIELD_CHUNKS,
                resource_uri=settings.azure_openai_endpoint,
                deployment_id=settings.azure_openai_embedding_deployment,
                model_name=settings.azure_openai_embedding_model,
                inputs=[InputFieldMappingEntry(name="text", source="=/document/chunks/*")],
                outputs=[OutputFieldMappingEntry(name="embedding", target_name="embedding")],
            ),
        ],
        # Index projection: each chunk becomes a separate document in the index.
        # This is how the skillset output maps to the index schema we defined.
        index_projection=SearchIndexerIndexProjection(
            selectors=[
                SearchIndexerIndexProjectionSelector(
                    target_index_name=_INDEX_NAME,
                    parent_key_field_name="parent_id",
                    source_context=_FIELD_CHUNKS,
                    mappings=[
                        InputFieldMappingEntry(name="content", source="=/document/chunks/*"),
                        InputFieldMappingEntry(name="embedding", source=_FIELD_EMBEDDING),
                        InputFieldMappingEntry(name="title", source="/document/metadata_storage_name"),
                        InputFieldMappingEntry(name="source_url", source="/document/metadata_storage_path"),
                    ],
                )
            ],
            parameters=SearchIndexerIndexProjectionsParameters(
                projection_mode="generatedKeyAsId"
            ),
        ),
    )
    await client.create_or_update_skillset(skillset)
    logger.info("Skillset created.")

    # ── 3. Indexer ────────────────────────────────────────────────────────────
    # Runs on a 1-hour schedule. On each run:
    #   - Discovers new blobs added since the last run
    #   - Runs them through the skillset
    #   - Upserts resulting chunks into the index
    #   - Also detects deleted blobs and removes their chunks
    logger.info("Creating indexer '%s' ...", _INDEXER_NAME)
    indexer = SearchIndexer(
        name=_INDEXER_NAME,
        description="Automatically indexes new blobs every hour via skillset pipeline",
        data_source_name=_DATA_SOURCE_NAME,
        skillset_name=_SKILLSET_NAME,
        target_index_name=_INDEX_NAME,
        schedule=IndexingSchedule(interval="PT1H"),  # runs every 1 hour
        field_mappings=[
            FieldMapping(source_field_name="metadata_storage_name", target_field_name="title"),
            FieldMapping(source_field_name="metadata_storage_path", target_field_name="source_url"),
        ],
    )
    await client.create_or_update_indexer(indexer)
    logger.info("Indexer created with 1-hour schedule.")

    await client.close()
    logger.info(
        "\nIntegrated vectorization is ready.\n"
        "Drop files into blob storage and they will be indexed within 1 hour.\n"
        "To trigger immediately: az search indexer run --name %s "
        "--service-name <search-service> --resource-group <rg>",
        _INDEXER_NAME,
    )


async def delete(credential: DefaultAzureCredential) -> None:
    """Removes the Indexer, Skillset, and Data Source from Azure AI Search."""
    client = SearchIndexerClient(
        endpoint=settings.azure_search_endpoint,
        credential=credential,
    )
    for name, fn in [
        (_INDEXER_NAME, client.delete_indexer),
        (_SKILLSET_NAME, client.delete_skillset),
        (_DATA_SOURCE_NAME, client.delete_data_source_connection),
    ]:
        try:
            await fn(name)
            logger.info("Deleted '%s'.", name)
        except Exception as exc:
            logger.warning("Could not delete '%s': %s", name, exc)
    await client.close()


def _get_subscription() -> str:
    import subprocess
    result = subprocess.run(
        ["az", "account", "show", "--query", "id", "-o", "tsv"],
        capture_output=True, text=True
    )
    return result.stdout.strip()


def _get_resource_group() -> str:
    """Derives the resource group name from the storage account name via Azure CLI."""
    import subprocess
    result = subprocess.run(
        ["az", "storage", "account", "show",
         "--name", settings.azure_storage_account,
         "--query", "resourceGroup", "-o", "tsv"],
        capture_output=True, text=True,
    )
    return result.stdout.strip()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Set up Azure AI Search integrated vectorization.")
    parser.add_argument("--delete", action="store_true", help="Remove the indexer, skillset, and data source.")
    args = parser.parse_args()

    if not settings.use_integrated_vectorization:
        logger.error(
            "USE_INTEGRATED_VECTORIZATION is false in .env.\n"
            "Set USE_INTEGRATED_VECTORIZATION=true before running this script."
        )
        sys.exit(1)

    async def main() -> None:
        credential = DefaultAzureCredential()
        try:
            if args.delete:
                await delete(credential)
            else:
                await create(credential)
        finally:
            await credential.close()

    asyncio.run(main())
