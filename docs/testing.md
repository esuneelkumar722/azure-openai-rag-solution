# Testing Guide

The test suite has two layers: **unit tests** that run entirely offline (no Azure credentials or services needed) and **integration tests** that test the full HTTP request lifecycle with all Azure clients mocked. Both layers run in CI on every push.

---

## Running Tests

### Prerequisites

Install development dependencies (includes `pytest`, `pytest-asyncio`, `httpx`, `ruff`, `pyright`):

```bash
pip install -e ".[dev]"
```

This installs the project in editable mode along with all test and lint tools declared in `pyproject.toml`. No `.env` file is required — test fixtures inject the four required env vars directly.

### Running the full suite

```bash
# Run everything (unit + integration)
pytest

# Verbose output — see each test name as it runs
pytest -v

# Stop on first failure (faster feedback when debugging)
pytest -x
```

### Running a specific layer

```bash
# Unit tests only (fastest — pure Python, no HTTP)
pytest tests/unit/

# Integration tests only (slower — starts a real FastAPI app)
pytest tests/integration/
```

### Running a specific test file or test

```bash
# One file
pytest tests/unit/test_chunker.py

# One specific test by name
pytest tests/unit/test_prompt_injection.py::test_jailbreak_keyword_blocked

# All tests matching a keyword
pytest -k "injection"
```

### Coverage

```bash
# Terminal coverage summary
pytest --cov=app/backend --cov-report=term-missing

# HTML report (open htmlcov/index.html)
pytest --cov=app/backend --cov-report=html
```

---

## Unit Tests (`tests/unit/`)

Unit tests verify individual modules in isolation. No Azure services are called. No HTTP requests are made. No `.env` file is needed.

The `conftest.py` at the `tests/` root has a single `autouse` fixture that sets the four required env vars (`AZURE_OPENAI_ENDPOINT`, `AZURE_SEARCH_ENDPOINT`, etc.) so `core/config.py` can be imported without a real `.env` file.

### What each test file covers

| File | Module under test | What is verified |
|---|---|---|
| `test_chunker.py` | `ingestion/chunker.py` | Token counts fit within limits, overlap is correct, IDs are unique, multi-page documents produce correct chunk boundaries, parent-child mode creates children with `parent_content` populated |
| `test_config.py` | `core/config.py` | Env var → setting type coercion, default values, `.env` auto-discovery, boolean parsing (`"true"` → `True`) |
| `test_content_safety.py` | `core/content_safety.py` | Threshold comparison at severities 2/4/6, text truncation at 10,000 character limit, fail-open on service error, fail-closed raises |
| `test_context_budget.py` | `rag/context_budget.py` | Sources trimmed (lowest-scored first) when over token budget, history trimmed (oldest first), combined prompt stays within limit |
| `test_document_parser.py` | `ingestion/document_parser.py` | Document Intelligence response parsing — tables converted to text, figure bounding boxes extracted, multi-page documents yield one `DocumentPage` per page |
| `test_prompt_injection.py` | `core/prompt_injection.py` | All 16 injection pattern categories are blocked; false positive check verifies legitimate questions about "instructions", "systems", and "prompts" pass through |
| `test_rate_limiter.py` | `core/rate_limiter.py` | JWT `oid` used as bucket key, fallback to client IP when no JWT, malformed JWT falls back gracefully, anonymous requests use IP |
| `test_retriever.py` | `rag/retriever.py` | BM25 + vector query construction, OData ACL filter format, `top_k` override respected, semantic ranker toggle |

### Example: understanding a test

```python
# tests/unit/test_chunker.py

def test_each_chunk_fits_within_token_limit():
    long_text = " ".join(["word"] * (MAX_CHUNK_TOKENS * 4))
    pages = _make_pages([long_text])
    chunks = chunk_pages(pages, title="big.pdf", source_url="...", doc_id="big")

    for chunk in chunks:
        token_count = len(_ENCODING.encode(chunk.content))
        assert token_count <= MAX_CHUNK_TOKENS
```

This test does not call Azure — it only calls the pure Python `chunk_pages()` function and counts tokens with `tiktoken`. It verifies the chunker never produces a chunk larger than `MAX_CHUNK_TOKENS` (512 by default), regardless of input length.

---

## Integration Tests (`tests/integration/`)

Integration tests send real HTTP requests to a real FastAPI application, but with all Azure SDK clients replaced by `AsyncMock` objects. This tests:

- The full request routing and middleware stack
- Pydantic request validation and error responses
- The NDJSON streaming contract (chunk types, ordering, format)
- HTTP status codes for error conditions
- FastAPI dependency injection (auth, rate limiting)

No Azure subscription is needed. No network calls leave the test process.

### How the mock strategy works

The `client` fixture in `tests/integration/test_chat_api.py` creates the real FastAPI app via `create_app()`, then patches `app.state` to replace the Azure SDK clients with mocks before any request runs:

```python
@pytest.fixture
async def client(mock_settings):
    # Build real mock objects matching Azure SDK response shapes
    async def _mock_search(*args, **kwargs):
        async def _iter():
            yield {
                "id": "chunk-001",
                "content": "Northwind Health Plus covers medical, dental, and vision.",
                "parent_content": "",
                "title": "benefits.pdf",
                "source_url": "https://teststorage.blob.core.windows.net/...",
                "page_number": 1,
                "@search.score": 0.95,
                "@search.reranker_score": 1.8,
            }
        return _iter()

    async def _mock_stream(*args, **kwargs):
        mock_delta = MagicMock()
        mock_delta.content = "This is a test answer."
        ...
        yield mock_chunk

    app = create_app()

    # Patch Azure clients on app.state before requests run
    app.state.search_client = MagicMock(search=AsyncMock(side_effect=_mock_search))
    app.state.openai_client = MagicMock(chat=...)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
```

Everything above `app.state` runs exactly as it does in production — routing, middleware, dependency injection, request parsing, NDJSON serialisation. Only the Azure API calls are replaced.

### What the integration tests verify

**NDJSON streaming contract:**
- `Content-Type: application/x-ndjson` is returned
- First chunk type is `thoughts`
- Delta chunks follow with `type: "delta"`
- Citations chunk arrives with `type: "citations"` after all deltas
- Final chunk is `type: "usage"` with token counts

**Error conditions:**
- Missing required fields in request body → HTTP 422 (Pydantic validation)
- Rate limit exceeded → HTTP 429 with `Retry-After` header
- Harmful message (mocked Content Safety) → HTTP 400
- Prompt injection attempt → HTTP 400
- Missing Bearer token when `USE_AUTHENTICATION=true` → HTTP 401

---

## Linting and Type Checking

The CI pipeline runs these checks before tests. Run them locally before pushing:

```bash
# Lint with ruff (fast, catches unused imports, formatting, common bugs)
ruff check app/backend/

# Auto-fix fixable issues
ruff check --fix app/backend/

# Type check with pyright (strict mode configured in pyrightconfig.json)
pyright app/backend/
```

`pyrightconfig.json` at the repository root sets `pythonPath` to `app/backend/` so pyright resolves imports correctly from the project root.

---

## Test Design Principles

**1. No real Azure calls.** Tests run on a fresh CI runner with no Azure credentials. All Azure operations are mocked at the SDK level. This keeps the test suite fast (~10 seconds total) and removes the need for Azure service access in development.

**2. Unit tests cover logic; integration tests cover the HTTP contract.** Token counting, pattern matching, and score normalisation belong in unit tests — they are pure functions with deterministic outputs. The NDJSON streaming protocol, HTTP status codes, and request validation belong in integration tests.

**3. Mocks reflect real response shapes.** The mock search result in `conftest.py` mirrors the real Azure AI Search response schema. When the Azure SDK response format changes, update the mock accordingly — the test should catch integration regressions, not hide them.

**4. The `autouse` env fixture runs before every test.** The `set_required_env` fixture in `tests/conftest.py` is `autouse=True`, meaning it runs automatically before every test without needing to be declared. This prevents accidental test pollution from a developer's local `.env` file.

---

## Adding New Tests

### Adding a unit test

Create or extend a file in `tests/unit/`. Follow the naming convention `test_<module_name>.py`.

```python
# tests/unit/test_my_module.py
from my_module import my_function

def test_happy_path():
    result = my_function("input")
    assert result == "expected"

def test_edge_case():
    result = my_function("")
    assert result is None
```

No imports from `conftest.py` are needed — the `autouse` env fixture applies automatically.

### Adding an integration test

Add test functions to `tests/integration/test_chat_api.py` using the `client` fixture:

```python
async def test_my_new_endpoint(client):
    response = await client.get("/v1/my-endpoint")
    assert response.status_code == 200
    data = response.json()
    assert "expected_field" in data
```

For tests that need different app state (e.g. auth enabled), create a new fixture that calls `create_app()` with different mock state:

```python
@pytest.fixture
async def auth_client(mock_settings, monkeypatch):
    monkeypatch.setenv("USE_AUTHENTICATION", "true")
    app = create_app()
    app.state.auth_helper = MockAuthHelper(...)
    async with AsyncClient(...) as ac:
        yield ac
```

---

## CI Integration

The `backend` job in `.github/workflows/ci.yml` runs lint + tests on every push:

```yaml
- name: Lint with ruff
  run: ruff check app/backend/

- name: Type check with pyright
  run: pyright app/backend/

- name: Run unit + integration tests
  run: pytest tests/ --tb=short
```

The job sets the four required env vars as GitHub Actions environment variables directly on the job — no Azure credentials and no `.env` file are needed on the runner:

```yaml
env:
  AZURE_OPENAI_ENDPOINT: https://test.openai.azure.com/
  AZURE_SEARCH_ENDPOINT: https://test.search.windows.net
  AZURE_STORAGE_ACCOUNT: teststorage
  AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT: https://test.cognitiveservices.azure.com/
```

A failing lint check, type error, or test failure blocks the Terraform + deploy jobs from running. Fix lint and type errors locally before pushing to avoid waiting for the CI queue.
