from core.config import settings
from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter()


class FrontendConfig(BaseModel):
    """Feature flags and config sent to the React frontend on startup."""
    use_vectors: bool
    use_semantic_ranker: bool
    use_query_rewriting: bool
    use_multimodal: bool
    use_speech_input: bool
    use_speech_output: bool
    use_chat_history_cosmos: bool
    use_user_upload: bool
    use_authentication: bool
    use_language_picker: bool
    use_integrated_vectorization: bool
    # Auth config (only populated when use_authentication=true)
    azure_client_app_id: str
    azure_tenant_id: str


@router.get("/config", response_model=FrontendConfig)
async def get_config() -> FrontendConfig:
    return FrontendConfig(
        use_vectors=settings.use_vectors,
        use_semantic_ranker=settings.use_semantic_ranker,
        use_query_rewriting=settings.use_query_rewriting,
        use_multimodal=settings.use_multimodal,
        use_speech_input=settings.use_speech_input,
        use_speech_output=settings.use_speech_output,
        use_chat_history_cosmos=settings.use_chat_history_cosmos,
        use_user_upload=settings.use_user_upload,
        use_authentication=settings.use_authentication,
        use_language_picker=settings.use_language_picker,
        use_integrated_vectorization=settings.use_integrated_vectorization,
        azure_client_app_id=settings.azure_client_app_id if settings.use_authentication else "",
        azure_tenant_id=settings.azure_tenant_id if settings.use_authentication else "",
    )
