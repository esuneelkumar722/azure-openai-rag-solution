from core.config import Settings


def test_feature_flag_defaults(monkeypatch):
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

    # Observability ON by default
    assert settings.use_application_insights is True


def test_feature_flag_override_via_env(monkeypatch):
    """Feature flags must be overridable by environment variables."""
    monkeypatch.setenv("USE_AUTHENTICATION", "true")
    monkeypatch.setenv("USE_VECTORS", "false")

    settings = Settings()

    assert settings.use_authentication is True
    assert settings.use_vectors is False


def test_model_defaults(monkeypatch):
    """Model deployment names must default to current recommended models."""
    settings = Settings()

    assert settings.azure_openai_chat_deployment == "gpt-5.1"
    assert settings.azure_openai_embedding_deployment == "text-embedding-3-large"
