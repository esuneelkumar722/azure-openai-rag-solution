import logging
import os
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import httpx
from azure.identity.aio import DefaultAzureCredential
from azure.search.documents.aio import SearchClient
from azure.search.documents.indexes.aio import SearchIndexClient
from azure.storage.blob.aio import BlobServiceClient
from core.config import settings
from fastapi import FastAPI
from openai import AsyncAzureOpenAI

logger = logging.getLogger(__name__)


def _setup_telemetry(app: FastAPI) -> None:
    """
    Configure OpenTelemetry + Azure Monitor.

    Instruments:
      - FastAPI request/response spans (all endpoints)
      - httpx outbound calls (Azure OpenAI SDK uses httpx)
      - aiohttp outbound calls (Azure SDK uses aiohttp)
      - OpenAI token usage as custom metrics
    """
    if not settings.use_application_insights:
        return
    if not settings.applicationinsights_connection_string:
        logger.warning(
            "USE_APPLICATION_INSIGHTS=true but APPLICATIONINSIGHTS_CONNECTION_STRING is empty — skipping telemetry."
        )
        return

    try:
        from azure.monitor.opentelemetry import configure_azure_monitor
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        configure_azure_monitor(
            connection_string=settings.applicationinsights_connection_string
        )
        FastAPIInstrumentor.instrument_app(app)

        # Instrument outbound HTTP — Azure OpenAI uses httpx, Azure SDKs use aiohttp
        try:
            from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
            HTTPXClientInstrumentor().instrument()
        except ImportError:
            pass

        try:
            from opentelemetry.instrumentation.aiohttp_client import AioHttpClientInstrumentor
            AioHttpClientInstrumentor().instrument()
        except ImportError:
            pass

        logger.info("Application Insights telemetry configured (FastAPI + httpx + aiohttp).")
    except ImportError:
        logger.warning(
            "azure-monitor-opentelemetry not installed — skipping telemetry."
        )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    # Telemetry must be configured before any requests are handled
    _setup_telemetry(app)

    # Auth helper — only initialised when authentication is enabled to avoid
    # making a network call to Entra ID when the feature is off.
    if settings.use_authentication:
        from core.authentication import AuthHelper
        app.state.auth_helper = AuthHelper(
            tenant_id=settings.azure_tenant_id,
            server_app_id=settings.azure_server_app_id,
        )

    credential = DefaultAzureCredential(
        # Skip IMDS probe locally (no AZURE_CLIENT_ID) — avoids ~45s startup delay.
        exclude_managed_identity_credential=not os.getenv("AZURE_CLIENT_ID"),
    )

    # Async token provider for Azure OpenAI — explicit so it's easy to understand
    async def openai_token_provider() -> str:
        token = await credential.get_token("https://cognitiveservices.azure.com/.default")
        return token.token

    app.state.settings = settings
    app.state.credential = credential
    app.state.speech_token_cache = {"token": None, "expires_at": 0.0}
    app.state.aad_token_cache = {"token": None, "expires_at": 0.0}

    # Pre-warm speech tokens so first read-aloud click responds immediately
    if (settings.use_speech_input or settings.use_speech_output) and settings.azure_speech_resource_id:
        aad_token = await credential.get_token("https://cognitiveservices.azure.com/.default")
        speech_account_name = settings.azure_speech_resource_id.split("/")[-1]
        issue_token_url = f"https://{speech_account_name}.cognitiveservices.azure.com/sts/v1.0/issueToken"
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(issue_token_url, headers={"Authorization": f"Bearer {aad_token.token}"})
            if resp.status_code == 200:
                app.state.speech_token_cache = {"token": resp.text, "expires_at": time.monotonic() + 540}
                logger.info("Speech token pre-warmed at startup.")

    # Global timeout prevents indefinite hangs when Azure OpenAI has latency spikes.
    # All chat.completions.create() calls inherit this default — no per-call timeout needed.
    app.state.openai_client = AsyncAzureOpenAI(
        azure_endpoint=settings.azure_openai_endpoint,
        azure_ad_token_provider=openai_token_provider,
        api_version=settings.azure_openai_api_version,
        timeout=30.0,
    )

    app.state.search_client = SearchClient(
        endpoint=settings.azure_search_endpoint,
        index_name=settings.azure_search_index_name,
        credential=credential,
    )

    app.state.index_client = SearchIndexClient(
        endpoint=settings.azure_search_endpoint,
        credential=credential,
    )

    # Ensure the search index schema exists before serving any traffic.
    # Idempotent — no-op if the index already exists (code-only redeploys).
    # On a fresh deploy or after terraform destroy + apply, this creates the
    # empty schema so the app returns 'no results' instead of a 500 error.
    from ingestion.indexer import ensure_index
    await ensure_index(app.state.index_client, settings.azure_search_index_name)

    app.state.blob_client = BlobServiceClient(
        account_url=f"https://{settings.azure_storage_account}.blob.core.windows.net",
        credential=credential,
    )

    # Ingestion status store (Azure Table Storage — no extra service needed)
    from ingestion.status_store import IngestionStatusStore
    status_store = IngestionStatusStore(
        storage_account=settings.azure_storage_account,
        credential=credential,
    )
    await status_store.ensure_table()
    app.state.status_store = status_store

    # User feedback store (Azure Table Storage — same account as status store)
    from ingestion.feedback_store import FeedbackStore
    feedback_store = FeedbackStore(
        storage_account=settings.azure_storage_account,
        credential=credential,
    )
    await feedback_store.ensure_table()
    app.state.feedback_store = feedback_store

    # Cosmos DB conversation store — only created when feature flag is on
    if settings.use_chat_history_cosmos and settings.azure_cosmos_account:
        from chat_history.cosmos import CosmosConversationStore
        app.state.conversation_store = CosmosConversationStore(
            account_name=settings.azure_cosmos_account,
            database=settings.azure_cosmos_database,
            container=settings.azure_cosmos_container,
            credential=credential,
        )
    else:
        app.state.conversation_store = None

    # Persistent HTTP client — reuses TCP/TLS connections to Azure Speech (saves 2-3s per request)
    app.state.http_client = httpx.AsyncClient(
        timeout=httpx.Timeout(connect=10.0, read=30.0, write=10.0, pool=5.0)
    )

    if settings.use_semantic_cache:
        from rag.semantic_cache import SemanticCache
        semantic_cache = SemanticCache(
            index_client=app.state.index_client,
            search_endpoint=settings.azure_search_endpoint,
            credential=credential,
            similarity_threshold=settings.cache_similarity_threshold,
            ttl_seconds=settings.cache_ttl_seconds,
        )
        await semantic_cache.ensure_index()
        app.state.semantic_cache = semantic_cache
        logger.info("Semantic cache initialised (index: rag-cache).")
    else:
        app.state.semantic_cache = None

    if settings.use_content_safety and settings.azure_content_safety_endpoint:
        from azure.ai.contentsafety.aio import ContentSafetyClient
        app.state.content_safety_client = ContentSafetyClient(
            endpoint=settings.azure_content_safety_endpoint,
            credential=credential,
        )
        logger.info("Azure Content Safety client initialised.")
    else:
        app.state.content_safety_client = None

    yield

    # Graceful shutdown — close all async clients
    await app.state.search_client.close()
    await app.state.index_client.close()
    await app.state.blob_client.close()
    await app.state.http_client.aclose()
    if app.state.content_safety_client:
        await app.state.content_safety_client.close()
    await credential.close()
