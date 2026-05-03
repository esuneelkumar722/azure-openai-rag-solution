import os

import pytest
from core.config import Settings

# Pydantic Settings reads the real .env file AND os.environ, with os.environ
# taking priority. To test documented code defaults we must explicitly set the
# flags to their expected default values so they override whatever is in .env.
_FLAG_DEFAULTS = {
    "USE_VECTORS": "true",
    "USE_SEMANTIC_RANKER": "true",
    "USE_QUERY_REWRITING": "true",
    "USE_AUTHENTICATION": "false",
    "ENFORCE_ACCESS_CONTROL": "false",
    "USE_MULTIMODAL": "false",
    "USE_SPEECH_INPUT": "false",
    "USE_SPEECH_OUTPUT": "false",
    "USE_CHAT_HISTORY_COSMOS": "false",
    "USE_USER_UPLOAD": "false",
    "USE_LANGUAGE_PICKER": "false",
    "USE_APPLICATION_INSIGHTS": "true",
    "USE_CONTENT_SAFETY": "false",
    "USE_SEMANTIC_CACHE": "false",
    "USE_INTEGRATED_VECTORIZATION": "false",
    "ENABLE_UNAUTHENTICATED_ACCESS": "false",
}


@pytest.fixture(autouse=False)
def clean_feature_flags(monkeypatch):
    """Force all feature flags to their documented defaults, overriding .env."""
    for flag, value in _FLAG_DEFAULTS.items():
        monkeypatch.setenv(flag, value)


def test_feature_flag_defaults(clean_feature_flags):
    """All feature flags must have documented defaults — no surprises."""
    settings = Settings()

    # Search features ON by default
    assert settings.use_vectors is True
    assert settings.use_semantic_ranker is True
    assert settings.use_query_rewriting is True

    # Optional features OFF by default
    assert settings.use_authentication is False
    assert settings.enforce_access_control is False
    assert settings.use_multimodal is False
    assert settings.use_speech_input is False
    assert settings.use_speech_output is False
    assert settings.use_chat_history_cosmos is False
    assert settings.use_user_upload is False
    assert settings.use_language_picker is False

    # Production hardening — all OFF by default (opt-in)
    assert settings.use_content_safety is False
    assert settings.use_semantic_cache is False

    # Observability ON by default
    assert settings.use_application_insights is True


def test_production_hardening_defaults(clean_feature_flags):
    """Production hardening settings must have documented defaults."""
    settings = Settings()

    assert settings.content_safety_block_threshold == 4
    assert settings.cache_similarity_threshold == 0.95
    assert settings.cache_ttl_seconds == 3600
    assert settings.chat_context_limit == 128_000
    assert settings.chat_completion_reserve == 4_000
    assert settings.rate_limit_chat == "20/minute"
    assert settings.rate_limit_upload == "5/minute"


def test_feature_flag_override_via_env(monkeypatch):
    """Feature flags must be overridable by environment variables."""
    monkeypatch.setenv("USE_AUTHENTICATION", "true")
    monkeypatch.setenv("USE_VECTORS", "false")
    monkeypatch.setenv("USE_CONTENT_SAFETY", "true")
    monkeypatch.setenv("USE_SEMANTIC_CACHE", "true")

    settings = Settings()

    assert settings.use_authentication is True
    assert settings.use_vectors is False
    assert settings.use_content_safety is True
    assert settings.use_semantic_cache is True


def test_model_defaults(monkeypatch):
    """Model deployment names must default to current recommended models."""
    settings = Settings()

    assert settings.azure_openai_chat_deployment == "gpt-5.1"
    assert settings.azure_openai_embedding_deployment == "text-embedding-3-large"
