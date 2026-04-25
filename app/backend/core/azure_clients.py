import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from azure.identity.aio import DefaultAzureCredential
from azure.search.documents.aio import SearchClient
from azure.search.documents.indexes.aio import SearchIndexClient
from azure.storage.blob.aio import BlobServiceClient
from fastapi import FastAPI
from openai import AsyncAzureOpenAI

from core.config import settings

logger = logging.getLogger(__name__)


def _setup_telemetry(app: FastAPI) -> None:
    """Configure OpenTelemetry + Azure Monitor when Application Insights is enabled.
    Instruments FastAPI requests, outbound HTTP calls, and custom spans automatically."""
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
        logger.info("Application Insights telemetry configured.")
    except ImportError:
        logger.warning(
            "azure-monitor-opentelemetry or opentelemetry-instrumentation-fastapi not installed — skipping telemetry."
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

    credential = DefaultAzureCredential()

    # Async token provider for Azure OpenAI — explicit so it's easy to understand
    async def openai_token_provider() -> str:
        token = await credential.get_token("https://cognitiveservices.azure.com/.default")
        return token.token

    app.state.settings = settings

    app.state.openai_client = AsyncAzureOpenAI(
        azure_endpoint=settings.azure_openai_endpoint,
        azure_ad_token_provider=openai_token_provider,
        api_version=settings.azure_openai_api_version,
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

    app.state.blob_client = BlobServiceClient(
        account_url=f"https://{settings.azure_storage_account}.blob.core.windows.net",
        credential=credential,
    )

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

    yield

    # Graceful shutdown — close all async clients
    await app.state.search_client.close()
    await app.state.index_client.close()
    await app.state.blob_client.close()
    await credential.close()
