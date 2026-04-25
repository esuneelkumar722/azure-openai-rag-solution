import pytest
from fastapi.testclient import TestClient


# Minimal required env vars for Settings to instantiate in tests
_REQUIRED_ENV = {
    "AZURE_OPENAI_ENDPOINT": "https://test.openai.azure.com/",
    "AZURE_SEARCH_ENDPOINT": "https://test.search.windows.net",
    "AZURE_STORAGE_ACCOUNT": "teststorage",
    "AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT": "https://test.cognitiveservices.azure.com/",
}


@pytest.fixture(autouse=True)
def set_required_env(monkeypatch):
    """Ensure required env vars are always set so Settings can be imported in tests."""
    for key, value in _REQUIRED_ENV.items():
        monkeypatch.setenv(key, value)
