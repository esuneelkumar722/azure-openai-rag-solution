import logging

from azure.core.exceptions import ResourceNotFoundError
from azure.search.documents.aio import SearchClient
from azure.search.documents.indexes.aio import SearchIndexClient
from azure.search.documents.indexes.models import (
    HnswAlgorithmConfiguration,
    SearchField,
    SearchFieldDataType,
    SearchIndex,
    SearchableField,
    SemanticConfiguration,
    SemanticField,
    SemanticPrioritizedFields,
    SemanticSearch,
    SimpleField,
    VectorSearch,
    VectorSearchProfile,
)

from ingestion.models import DocumentChunk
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
        SearchableField(name=IndexFields.CONTENT, type=SearchFieldDataType.String),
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
            IndexFields.TITLE: chunk.title,
            IndexFields.SOURCE_URL: chunk.source_url,
            IndexFields.PAGE_NUMBER: chunk.page_number,
            IndexFields.USER_ID: chunk.user_id,
            IndexFields.EMBEDDING: chunk.embedding,
        }
        for chunk in chunks
    ]

    for batch_start in range(0, len(documents), _UPLOAD_BATCH_SIZE):
        batch = documents[batch_start : batch_start + _UPLOAD_BATCH_SIZE]
        await search_client.merge_or_upload_documents(batch)
        logger.info(
            "Indexed chunks %d–%d of %d.",
            batch_start + 1,
            batch_start + len(batch),
            len(documents),
        )
