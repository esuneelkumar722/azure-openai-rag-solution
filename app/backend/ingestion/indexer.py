import logging

from azure.core.exceptions import ResourceNotFoundError
from azure.search.documents.aio import SearchClient
from azure.search.documents.indexes.aio import SearchIndexClient
from azure.search.documents.indexes.models import (
    HnswAlgorithmConfiguration,
    SearchableField,
    SearchField,
    SearchFieldDataType,
    SearchIndex,
    SemanticConfiguration,
    SemanticField,
    SemanticPrioritizedFields,
    SemanticSearch,
    SimpleField,
    VectorSearch,
    VectorSearchProfile,
)
from ingestion.models import DocumentChunk
from ingestion.retry import with_retry
from models.search import IndexFields

logger = logging.getLogger(__name__)

# Must match the embedding model output dimensions.
# text-embedding-3-large → 3072 dimensions.
_EMBEDDING_DIMENSIONS = 3072

# Upsert in batches of 100 — Azure AI Search recommends <= 1000 documents per batch.
_UPLOAD_BATCH_SIZE = 100


async def ensure_index(index_client: SearchIndexClient, index_name: str) -> None:
    """
    Creates the Azure AI Search index if it does not already exist.
    Safe to call on every pipeline run — idempotent.
    The schema includes vector search (HNSW) and a semantic configuration
    so both hybrid search and semantic ranking work out of the box.
    """
    try:
        await index_client.get_index(index_name)
        logger.info("Index '%s' already exists, skipping creation.", index_name)
        return
    except ResourceNotFoundError:
        pass

    fields = [
        SimpleField(name=IndexFields.ID, type=SearchFieldDataType.String, key=True),
        # content = child text (128 tokens) when parent-child is on; full chunk otherwise.
        # This is the text that gets embedded — kept small for retrieval precision.
        SearchableField(name=IndexFields.CONTENT, type=SearchFieldDataType.String),
        # parent_content = full 512-token parent passage used for LLM generation.
        # Empty string for documents ingested without use_parent_child_chunking.
        # Stored but not embedded — the child's content embedding handles retrieval.
        SearchableField(name=IndexFields.PARENT_CONTENT, type=SearchFieldDataType.String),
        SearchableField(
            name=IndexFields.TITLE,
            type=SearchFieldDataType.String,
            filterable=True,
        ),
        SimpleField(name=IndexFields.SOURCE_URL, type=SearchFieldDataType.String),
        SimpleField(
            name=IndexFields.PAGE_NUMBER,
            type=SearchFieldDataType.Int32,
            filterable=True,
        ),
        SimpleField(
            name=IndexFields.USER_ID,
            type=SearchFieldDataType.String,
            filterable=True,
        ),
        # Group-based ACL: list of Azure AD group IDs allowed to access this chunk.
        # Empty = accessible to all authenticated users (shared document).
        # Filter: groups/any(g: g eq '{group-id}')
        SearchField(
            name=IndexFields.GROUPS,
            type=SearchFieldDataType.Collection(SearchFieldDataType.String),
            filterable=True,
        ),
        SearchField(
            name=IndexFields.EMBEDDING,
            type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
            vector_search_dimensions=_EMBEDDING_DIMENSIONS,
            vector_search_profile_name="hnsw-profile",
        ),
    ]

    vector_search = VectorSearch(
        algorithms=[HnswAlgorithmConfiguration(name="hnsw-config")],
        profiles=[
            VectorSearchProfile(
                name="hnsw-profile",
                algorithm_configuration_name="hnsw-config",
            )
        ],
    )

    # "default" must match the semantic_configuration_name used in retriever.py
    semantic_search = SemanticSearch(
        configurations=[
            SemanticConfiguration(
                name="default",
                prioritized_fields=SemanticPrioritizedFields(
                    title_field=SemanticField(field_name=IndexFields.TITLE),
                    content_fields=[SemanticField(field_name=IndexFields.CONTENT)],
                ),
            )
        ]
    )

    index = SearchIndex(
        name=index_name,
        fields=fields,
        vector_search=vector_search,
        semantic_search=semantic_search,
    )

    await index_client.create_index(index)
    logger.info("Created index '%s'.", index_name)


async def upsert_chunks(
    search_client: SearchClient,
    chunks: list[DocumentChunk],
) -> None:
    """
    Uploads document chunks to Azure AI Search in batches.
    Uses merge-or-upload so re-ingesting a document updates existing chunks
    rather than creating duplicates.
    """
    documents = [
        {
            IndexFields.ID: chunk.id,
            IndexFields.CONTENT: chunk.content,
            # parent_content is empty string when parent-child chunking is off — stored as-is
            IndexFields.PARENT_CONTENT: chunk.parent_content,
            IndexFields.TITLE: chunk.title,
            IndexFields.SOURCE_URL: chunk.source_url,
            IndexFields.PAGE_NUMBER: chunk.page_number,
            IndexFields.USER_ID: chunk.user_id,
            IndexFields.GROUPS: chunk.groups,
            IndexFields.EMBEDDING: chunk.embedding,
        }
        for chunk in chunks
    ]

    for batch_start in range(0, len(documents), _UPLOAD_BATCH_SIZE):
        batch = documents[batch_start : batch_start + _UPLOAD_BATCH_SIZE]

        async def _upload(b: list = batch) -> None:
            await search_client.merge_or_upload_documents(b)

        await with_retry(
            _upload,
            operation=f"AI Search upsert chunks {batch_start + 1}–{batch_start + len(batch)}",
        )
        logger.info(
            "Indexed chunks %d–%d of %d.",
            batch_start + 1,
            batch_start + len(batch),
            len(documents),
        )


async def create_versioned_index(
    index_client: SearchIndexClient,
    base_name: str,
    suffix: str | None = None,
) -> str:
    """
    Creates a new physical index named '{base_name}-{suffix}' with the current schema.
    suffix defaults to today's date (YYYYMMDD) so names are self-documenting.
    Returns the new index name.

    Used by the blue-green migration script to create a shadow index before
    traffic is switched over via an alias update.
    """
    from datetime import date
    versioned_name = f"{base_name}-{suffix or date.today().strftime('%Y%m%d')}"
    await ensure_index(index_client, versioned_name)
    logger.info("Created versioned index '%s'.", versioned_name)
    return versioned_name


async def ensure_alias(
    index_client: SearchIndexClient,
    alias_name: str,
    target_index: str,
) -> None:
    """
    Creates or updates an Azure AI Search alias pointing to target_index.

    After creating the alias, the app can use alias_name as the index name
    and schema migrations become a single atomic alias swap — no config change needed.

    Azure AI Search treats alias names identically to physical index names in
    SDK calls, so no code changes are required in the application after setup.
    """
    from azure.search.documents.indexes.models import SearchAlias
    alias = SearchAlias(name=alias_name, indexes=[target_index])
    await index_client.create_or_update_alias(alias)
    logger.info("Alias '%s' → '%s'.", alias_name, target_index)


async def get_alias_target(
    index_client: SearchIndexClient,
    alias_name: str,
) -> str | None:
    """
    Returns the physical index name that alias_name points to.
    Returns None if the name is a physical index (not an alias) or does not exist.
    """
    try:
        alias = await index_client.get_alias(alias_name)
        return alias.indexes[0] if alias.indexes else None
    except Exception:
        return None


async def delete_chunks_by_title(search_client: SearchClient, title: str) -> int:
    """
    Removes all indexed chunks whose title field matches the given filename.
    Called when a user deletes an uploaded document.
    Returns the number of chunks deleted.
    """
    # title comes from the DELETE endpoint path parameter, so it is attacker-
    # controlled. Without odata_quote, a value like  x' or title ne ''  would
    # match every chunk in the index and wipe the entire search backend.
    from models.search import odata_quote
    results = search_client.search(
        search_text="*",
        filter=f"title eq '{odata_quote(title)}'",
        select=[IndexFields.ID],
        top=1000,
    )
    ids = []
    async for doc in results:
        ids.append({IndexFields.ID: doc[IndexFields.ID]})

    if not ids:
        return 0

    for batch_start in range(0, len(ids), _UPLOAD_BATCH_SIZE):
        batch = ids[batch_start : batch_start + _UPLOAD_BATCH_SIZE]
        await search_client.delete_documents(batch)

    logger.info("Deleted %d chunks for document '%s'.", len(ids), title)
    return len(ids)
