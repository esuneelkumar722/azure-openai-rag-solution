from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


def _find_env_file() -> str | None:
    """Walk up from this file's location to find the project-root .env file.
    Works whether the server is started from app/backend/, the project root,
    or inside Docker (where no .env exists — env vars come from the runtime)."""
    current = Path(__file__).resolve().parent
    for _ in range(6):
        candidate = current / ".env"
        if candidate.exists():
            return str(candidate)
        current = current.parent
    return None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_find_env_file(),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ----- Azure OpenAI -----
    # gpt-5.1 is the current recommended model (GPT-4o retired March 31 2026).
    # Override via AZURE_OPENAI_CHAT_DEPLOYMENT env var to use a different model.
    azure_openai_endpoint: str
    azure_openai_chat_deployment: str = "gpt-5.1"
    azure_openai_chat_model: str = "gpt-5.1"
    azure_openai_embedding_deployment: str = "text-embedding-3-large"
    azure_openai_embedding_model: str = "text-embedding-3-large"
    azure_openai_api_version: str = "2024-12-01-preview"

    # ----- Azure AI Search -----
    azure_search_endpoint: str
    azure_search_index_name: str = "documents"

    # ----- Azure Blob Storage -----
    azure_storage_account: str
    azure_storage_container: str = "documents"
    azure_storage_images_container: str = "document-images"

    # ----- Azure Document Intelligence -----
    azure_document_intelligence_endpoint: str

    # ----- Azure Content Understanding (feature: use_multimodal) -----
    azure_content_understanding_endpoint: str = ""

    # ----- Azure Cosmos DB (feature: use_chat_history_cosmos) -----
    azure_cosmos_account: str = ""
    azure_cosmos_database: str = "chathistory"
    azure_cosmos_container: str = "conversations"

    # ----- Azure Application Insights -----
    applicationinsights_connection_string: str = ""

    # ----- Azure Speech (feature: use_speech_input / use_speech_output) -----
    azure_speech_region: str = "eastus2"
    # Full ARM resource ID of the Speech account, used to mint short-lived
    # Speech tokens via /sts/v1.0/issueToken when authenticating with Entra ID.
    # Populated from `terraform output speech_resource_id` (env: AZURE_SPEECH_RESOURCE_ID).
    azure_speech_resource_id: str = ""

    # ----- Authentication (feature: use_authentication) -----
    azure_client_app_id: str = ""
    azure_server_app_id: str = ""
    azure_tenant_id: str = ""

    # ----- Feature Flags -----
    use_vectors: bool = True
    use_semantic_ranker: bool = True
    use_query_rewriting: bool = True
    use_multimodal: bool = False
    use_speech_input: bool = False
    use_speech_output: bool = False
    use_chat_history_cosmos: bool = False
    use_user_upload: bool = False
    use_authentication: bool = False
    enforce_access_control: bool = False
    enable_unauthenticated_access: bool = False
    use_application_insights: bool = True
    use_language_picker: bool = False
    use_integrated_vectorization: bool = False


settings = Settings()
