import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from azure.identity.aio import DefaultAzureCredential
from azure.search.documents.aio import SearchClient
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

    app.state.blob_client = BlobServiceClient(
        account_url=f"https://{settings.azure_storage_account}.blob.core.windows.net",
        credential=credential,
    )

    yield

    # Graceful shutdown — close all async clients
    await app.state.search_client.close()
    await app.state.blob_client.close()
    await credential.close()
