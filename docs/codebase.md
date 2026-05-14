# Codebase Guide

This page walks through the code from the entry point outward, explaining every key file, how they connect, and how a request travels through the system. Read this when you want to understand how the codebase is organised or when you need to find where a particular behaviour is implemented.

---

## Entry Point: `app/backend/main.py`

Every Python application has one file where execution starts. Ours is `main.py`:

```python
# app/backend/main.py
import uvicorn
from app import create_app

app = create_app()

if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
```

When you run `python main.py`, this file:
1. Calls `create_app()` to build the FastAPI application
2. Starts uvicorn (the ASGI web server) on port 8000

In production (Docker), the `CMD` in `Dockerfile` runs this same file:
```dockerfile
CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
```

---

## Application Factory: `app/backend/app.py`

`create_app()` is the **application factory** — the function that assembles all parts of the FastAPI application:

```python
# app/backend/app.py
def create_app() -> FastAPI:
    app = FastAPI(
        title="Azure OpenAI RAG Solution",
        version="0.1.0",
        lifespan=lifespan,           # ← startup/shutdown logic
    )

    # CORS for local frontend development
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], ...)

    # Rate limiter — wired via slowapi middleware + custom 429 handler
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_handler)

    # Register all API route handlers
    app.include_router(health_router)
    app.include_router(config_router)
    app.include_router(auth_router)
    app.include_router(chat_router)
    app.include_router(content_router)
    app.include_router(upload_router)
    app.include_router(documents_router)
    app.include_router(feedback_router)
    app.include_router(speech_router)
    app.include_router(history_router)

    # Serve the React build (production only — the /static folder exists after Docker build)
    if _STATIC_DIR.exists():
        app.mount("/", StaticFiles(directory=str(_STATIC_DIR), html=True))

    return app
```

**Why a factory function instead of a global app object?**
The factory pattern makes testing easier — each test can create a fresh application instance with different settings, without sharing state between tests. The integration tests in `tests/integration/test_chat_api.py` use `create_app()` directly with mocked Azure clients.

---

## Startup and Shutdown: `core/azure_clients.py`

When the application starts, it needs to create connections to Azure services. It would be expensive to create a new connection for every incoming request. Instead, we create all Azure SDK clients **once at startup** and store them on `app.state`.

This is done via FastAPI's **lifespan** pattern:

```python
# core/azure_clients.py
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    # ── STARTUP ──────────────────────────────────────────────────────────────
    _setup_telemetry(app)                          # configure App Insights

    credential = DefaultAzureCredential(
        exclude_managed_identity_credential=not os.getenv("AZURE_CLIENT_ID"),
    )

    app.state.settings = settings                  # Pydantic settings (reads .env)
    app.state.credential = credential              # shared across speech, etc.
    app.state.speech_token_cache = {"token": None, "expires_at": 0.0}
    app.state.aad_token_cache = {"token": None, "expires_at": 0.0}

    # Pre-warm speech tokens so first read-aloud click responds immediately
    if (settings.use_speech_input or settings.use_speech_output) and settings.azure_speech_resource_id:
        # ... acquires AAD + Speech tokens at startup

    app.state.openai_client = AsyncAzureOpenAI(...)
    app.state.search_client = SearchClient(...)
    app.state.index_client = SearchIndexClient(...)
    app.state.blob_client = BlobServiceClient(...)
    app.state.status_store = IngestionStatusStore(...)  # Table Storage
    app.state.feedback_store = FeedbackStore(...)       # Table Storage
    app.state.http_client = httpx.AsyncClient(...)      # persistent for speech

    if settings.use_chat_history_cosmos:
        app.state.conversation_store = CosmosConversationStore(...)
    if settings.use_authentication:
        app.state.auth_helper = AuthHelper(...)
    if settings.use_content_safety:
        app.state.content_safety_client = ContentSafetyClient(...)  # Gate 1 + Gate 2
    if settings.use_semantic_cache:
        cache = SemanticCache(...)
        await cache.ensure_index()           # creates rag-cache index if absent
        app.state.semantic_cache = cache

    yield  # ← application runs here, handling requests

    # ── SHUTDOWN ─────────────────────────────────────────────────────────────
    await app.state.search_client.close()
    await app.state.index_client.close()
    await app.state.blob_client.close()
    await app.state.http_client.aclose()
    await credential.close()
```

**Key insight:** Everything in `app.state` is shared across all requests. This is safe because the Azure SDK clients are stateless for reads (they don't hold conversation-level state). Connections are pooled internally by the SDK.

The `credential` is shared with `api/speech.py` to avoid creating a new `DefaultAzureCredential` per request. On Windows, `AzureCliCredential.get_token()` spawns an `az.cmd` subprocess (~3-4s), so AAD tokens are cached at the app level with ~55 min TTL. Speech tokens are also cached (~9 min TTL) and pre-warmed at startup. A persistent `httpx.AsyncClient` reuses TCP/TLS connections to Azure Speech endpoints.

Each API endpoint accesses these clients via `request.app.state`:
```python
search_client = request.app.state.search_client
```

---

## Configuration: `core/config.py`

All application settings come from environment variables, read by **Pydantic Settings**:

```python
# core/config.py
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=_find_env_file(), ...)

    # Azure service endpoints (required — app won't start without these)
    azure_openai_endpoint: str
    azure_search_endpoint: str
    azure_storage_account: str
    azure_document_intelligence_endpoint: str

    # Feature flags (all optional with sensible defaults)
    use_vectors: bool = True
    use_semantic_ranker: bool = True
    use_authentication: bool = False
    use_chat_history_cosmos: bool = False
    ...

    # Runtime behaviour
    environment: str = "dev"  # "dev" exposes /docs; "prod" disables it

settings = Settings()  # reads .env on import
```

`_find_env_file()` walks up the directory tree to find `.env`, so the application works whether started from `app/backend/` or the project root.

**How to add a new setting:** Add a field to `Settings`, add it to `.env.sample`, and add it to `infra/variables-feature-flags.tf` + `infra/locals-app-env.tf` so Terraform can inject it.

---

## Route Handlers: `api/*.py`

Each file in `api/` handles a group of related endpoints. They all follow the same pattern:

```python
# Pattern used in every api/*.py file
router = APIRouter()

@router.post("/some-endpoint")
async def handler(
    request: Request,
    body: SomeRequestModel,
    user: Annotated[UserContext, Depends(get_current_user)],  # auth dependency
) -> ResponseModel:
    # Access shared resources from app.state
    some_client = request.app.state.some_client
    settings = request.app.state.settings

    # Business logic here
    result = await some_client.do_something(...)
    return ResponseModel(...)
```

**The `get_current_user` dependency** is FastAPI's dependency injection system at work. Every endpoint that needs authentication declares `user: Annotated[UserContext, Depends(get_current_user)]`. FastAPI automatically calls `get_current_user(request)` before the handler runs, validates the JWT, and injects the `UserContext` (containing `user_id` and `groups`). When `USE_AUTHENTICATION=false`, it returns an empty `UserContext` without any validation.

---

## Authentication: `core/authentication.py`

Two key components:

**`AuthHelper`** — validates JWT tokens from Entra ID:
```python
class AuthHelper:
    def get_user_context(self, token: str) -> UserContext:
        signing_key = self._jwks_client.get_signing_key_from_jwt(token)
        payload = jwt.decode(token, signing_key.key, algorithms=["RS256"], ...)
        return UserContext(
            user_id=payload["oid"],          # stable Azure AD object ID
            groups=payload.get("groups", []) # Azure AD group memberships
        )
```

**`UserContext`** — what every request carries:
```python
@dataclass
class UserContext:
    user_id: str = ""         # empty = anonymous
    groups: list[str] = []    # Azure AD group IDs
```

The `UserContext` flows from the route handler into the RAG pipeline, where it is used to filter search results by document ownership. It also drives:

- **Content endpoint ACL** (`api/content.py`) — verifies the user can access a document before serving the blob
- **History ownership** (`api/history.py`) — verifies the user owns a conversation session before reading, exporting, or deleting it
- **Feedback filtering** (`api/feedback.py`) — scopes feedback queries to the current user's records

---

## The RAG Pipeline: A Request Walks Through

Here is a complete walkthrough of what happens when a user sends: `"What health insurance plans are available?"`

### Step 1: HTTP arrives at `api/chat.py` (with pre-pipeline guards)

Before `RAGApproach` is created, three guards run:

1. **Rate limiter** — `@limiter.limit(CHAT_RATE_LIMIT)` checks the per-user JWT `oid` bucket. Returns HTTP 429 if exceeded.
2. **JWT validation** — `Depends(get_current_user)` validates the Bearer token and extracts `UserContext`.
3. **Content Safety Gate 1** — when `USE_CONTENT_SAFETY=true`, the user's message is checked before any expensive operations run. Returns HTTP 400 if flagged.

```python
# api/chat.py
@router.post("/chat/stream")
@limiter.limit(CHAT_RATE_LIMIT)                               # Guard 1: rate limit
async def chat_stream(request: Request, body: ChatRequest,
                      user: Annotated[UserContext, Depends(get_current_user)]):  # Guard 2: JWT
    settings = request.app.state.settings

    # Guard 3: Content Safety Gate 1 (input)
    if settings.use_content_safety and content_safety_client:
        result = await check_text(client=content_safety_client,
                                   text=body.messages[-1].content,
                                   block_threshold=settings.content_safety_block_threshold,
                                   fail_open=settings.content_safety_fail_open)
        if not result.is_safe:
            raise HTTPException(status_code=400, detail=f"Message blocked ({result.flagged_category}).")

    approach = RAGApproach(
        search_client=request.app.state.search_client,
        openai_client=request.app.state.openai_client,
        settings=settings,
        user_id=user.user_id,
        user_groups=user.groups,
        session_id=body.session_id if settings.use_chat_history_cosmos else None,
        conversation_store=getattr(request.app.state, "conversation_store", None),
        content_safety_client=getattr(request.app.state, "content_safety_client", None),
        semantic_cache=getattr(request.app.state, "semantic_cache", None),
    )
    return StreamingResponse(approach.run(body.messages, body.overrides),
                             media_type="application/x-ndjson")
```

The handler creates a `RAGApproach` with all optional clients passed via `getattr` with `None` fallback — endpoints do not need to know whether Content Safety or caching are enabled.

### Step 1b: Conversational shortcut (greetings)

Before retrieval runs, `approach.py` checks whether the latest user message is a greeting or meta-question:

```python
# rag/approach.py
if _is_conversational(user_message):
    welcome_prompt = jinja_env.get_template("welcome.jinja2").render()
    stream = await openai.chat.completions.create(
        model=..., messages=[system, user_message], temperature=0.7, stream=True
    )
    # streams response, skips retrieval, citations, and usage entirely
    return
```

`_is_conversational()` matches against `_GREETING_WORDS` — a set of explicit phrases (`"hi"`, `"hello"`, `"hey"`, `"what can you do"`, etc.). This fires at any point in the conversation, not just the first message. The `≤ 4 words` blanket rule was intentionally removed because short follow-up queries like `"compare them"` should still go through RAG.

**`rag/prompts/welcome.jinja2`** is the system prompt for these conversational responses — it instructs the model to greet warmly and briefly describe its capabilities without referencing any documents.

**`rag/prompts/system.jinja2`** is the grounding prompt used for all document-based responses. It instructs the model to cite sources by sequential number (`[1]`, `[2]`) rather than raw document IDs, and to use markdown formatting:

```jinja2
- Cite sources by their number like [1] or [2] immediately after each fact you use.
SOURCES:
{% for source in sources %}
[{{ loop.index }}]: {{ source.llm_content }}
{% endfor %}
```

The frontend's `MarkdownWithCitations` component then maps `[1]` → `[2]` back to the actual citation objects from the `CitationsStreamChunk`.

---

### Step 2: `RAGApproach.run()` in `rag/approach.py`

The approach orchestrates 11 steps, yielding NDJSON lines as it goes:

```python
# rag/approach.py (simplified)
async def run(self, messages, overrides) -> AsyncGenerator[str, None]:

    # 1. Load conversation history (history_messages kept separate for budget trimming)
    history_messages, current_messages = [], list(messages)
    if self._session_id and self._conversation_store:
        history_messages = await self._conversation_store.get_history(self._session_id)

    user_message = current_messages[-1].content
    query_embedding: list[float] | None = None

    # 2. Semantic cache lookup (skipped if session_id or ACL user)
    if self._should_cache and self._semantic_cache:
        query_embedding = await self._retriever.embed_query(user_message)
        cache_entry = await self._semantic_cache.lookup(query_embedding)
        if cache_entry:
            # Stream cached response — 0 tokens, no GPT call
            for token in cache_entry.response_text:
                yield DeltaStreamChunk(content=token).model_dump_json() + "\n"
            # ... emit cached citations and usage(0 tokens)
            return

    # 3. Rewrite query (if multi-turn and USE_QUERY_REWRITING=true)
    all_messages = history_messages + current_messages
    query = await self._query_rewriter.rewrite(all_messages) if len(all_messages) > 1 else user_message

    yield ThoughtsStreamChunk(thoughts=[...]).model_dump_json() + "\n"

    # 4. Retrieve from Azure AI Search (reuses query_embedding from step 2 if available)
    search_results = await self._retriever.search(
        query, overrides, user_id=self._user_id, user_groups=self._user_groups,
        query_embedding=query_embedding,   # avoids re-embedding on cache miss
    )

    # 5. Context budget: trim sources (lowest-scored) and history (oldest) if needed
    budget = fit_to_budget(
        system_base=jinja_env.get_template("system.jinja2").render(sources=[]),
        history=history_messages,
        current_messages=current_messages,
        sources=search_results,
        context_limit=settings.chat_context_limit,
        completion_reserve=settings.chat_completion_reserve,
    )

    # 6. Build grounded system prompt (with budget-trimmed sources)
    system_prompt = jinja_env.get_template("system.jinja2").render(sources=budget.sources)

    # 7. Stream GPT response
    stream = await self._openai.chat.completions.create(
        model=settings.azure_openai_chat_deployment,
        messages=[{"role":"system","content":system_prompt},
                  *[{"role":m.role,"content":m.content} for m in budget.history],
                  *[{"role":m.role,"content":m.content} for m in current_messages]],
        stream=True,
        stream_options={"include_usage": True},
    )
    full_response = ""
    async for chunk in stream:
        if chunk.choices and chunk.choices[0].delta.content:
            full_response += chunk.choices[0].delta.content
            yield DeltaStreamChunk(content=chunk.choices[0].delta.content).model_dump_json() + "\n"
        if chunk.usage:
            prompt_tokens, completion_tokens = chunk.usage.prompt_tokens, chunk.usage.completion_tokens

    # 7b. Content Safety Gate 2 (output check — after streaming)
    if self._content_safety_client and settings.use_content_safety:
        result = await check_text(self._content_safety_client, full_response,
                                   settings.content_safety_block_threshold,
                                   fail_open=settings.content_safety_fail_open)
        if not result.is_safe:
            yield ErrorStreamChunk(error=f"Response blocked ({result.flagged_category}).").model_dump_json() + "\n"
            return  # skip citations and cache store

    # 8. Emit citations with relevance scores
    citations = [Citation(id=r.id, title=r.title, url=r.source_url,
                          relevance_pct=round((r.reranker_score/4.0)*100)) for r in budget.sources]
    yield CitationsStreamChunk(citations=citations).model_dump_json() + "\n"

    # 8b. Store in semantic cache (reuses query_embedding — not recomputed)
    if self._should_cache and self._semantic_cache and query_embedding:
        await self._semantic_cache.store(user_message, query_embedding,
                                          full_response, json.dumps([c.model_dump() for c in citations]))

    # 9. Emit usage and cost
    cost = (prompt_tokens/1_000_000)*3.75 + (completion_tokens/1_000_000)*15.00
    yield UsageStreamChunk(prompt_tokens=prompt_tokens, ..., estimated_cost_usd=cost).model_dump_json() + "\n"

    # 10. Emit custom OTel metrics (visible in App Insights)
    _metric_prompt_tokens.add(prompt_tokens)
    _metric_chunks_retrieved.record(len(budget.sources))
    _metric_estimated_cost_usd.record(cost)

    # 11. Save turn to Cosmos DB
    if self._session_id and self._conversation_store:
        await self._conversation_store.save_turn(self._session_id, user_message, full_response)
```

### Step 3: Query Rewriting in `rag/query_rewriter.py`

```python
# rag/query_rewriter.py
class QueryRewriter:
    async def rewrite(self, messages: list[Message]) -> str:
        question = messages[-1].content
        # Cap history to prevent prompt overflow on long conversations
        max_history = self._settings.query_rewrite_max_history  # default: 10
        history = messages[:-1]
        if len(history) > max_history:
            history = history[-max_history:]

        template = self._env.get_template("query_rewrite.jinja2")
        prompt = template.render(history=history, question=question)
        response = await self._openai.chat.completions.create(
            model=settings.azure_openai_chat_deployment,
            messages=[{"role": "user", "content": prompt}],
            temperature=0,      # deterministic rewriting
            max_completion_tokens=150,
        )
        return response.choices[0].message.content.strip()
```

The Jinja2 template (`rag/prompts/query_rewrite.jinja2`) formats the conversation history and asks GPT to produce a standalone search query.

### Step 4: Hybrid Retrieval in `rag/retriever.py`

```python
# rag/retriever.py
class Retriever:
    async def search(self, query: str, overrides: RAGOverrides,
                     user_id: str = "", user_groups: list[str] = []) -> list[SearchResult]:

        # Generate query embedding for vector search
        embedding = await self._embed(query)
        vector_queries = [VectorizedQuery(vector=embedding, k_nearest_neighbors=overrides.top_k*2,
                                          fields=IndexFields.EMBEDDING)]

        params = {
            "search_text": query,           # BM25 text search
            "vector_queries": vector_queries,  # vector search
            "top": overrides.top_k,
            "query_type": QueryType.SEMANTIC,  # enables semantic ranker
            "semantic_configuration_name": "default",
        }

        # ACL filter: user sees their own docs + shared docs + group docs
        if settings.enforce_access_control and user_id:
            conditions = [f"user_id eq '{user_id}'", "user_id eq ''"]
            for g in user_groups:
                conditions.append(f"groups/any(g: g eq '{g}')")
            params["filter"] = " or ".join(conditions)

        results = []
        async for doc in await self._search.search(**params):
            results.append(SearchResult(
                id=doc["id"], content=doc["content"],
                title=doc.get("title", ""), source_url=doc.get("source_url", ""),
                score=doc.get("@search.score", 0.0),
                reranker_score=doc.get("@search.reranker_score"),
            ))
        return results
```

---

## The Ingestion Pipeline: `ingestion/pipeline.py`

When a document enters the system (via any of the 4 ingestion paths), `IngestionPipeline.ingest_file()` orchestrates 6 steps:

```python
# ingestion/pipeline.py
class IngestionPipeline:
    async def ingest_file(self, file_path: Path, user_id: str = "") -> int:
        filename = file_path.name

        # Status: pending → processing → completed/failed
        if self._status:
            await self._status.set_processing(filename, user_id=user_id)

        try:
            return await self._ingest(file_path, filename, user_id)
        except Exception as exc:
            if self._status:
                await self._status.set_failed(filename, str(exc), user_id=user_id)
            raise

    async def _ingest(self, file_path, filename, user_id) -> int:
        # Step 1: Upload original file to Blob Storage (for source links in UI)
        file_bytes = file_path.read_bytes()
        source_url = await self._blob_manager.upload(filename, file_bytes)

        # Step 2: Parse with Azure Document Intelligence
        pages, figures = await self._parser.parse(file_bytes)

        # Step 3: Multimodal enrichment (if USE_MULTIMODAL=true)
        if settings.use_multimodal and figures:
            pages = await self._enrich_with_figures(pages, figures, file_bytes)

        # Step 4: Split into chunks
        chunks = chunk_pages(pages=pages, title=filename, source_url=source_url, ...)
        for chunk in chunks:
            chunk.user_id = user_id

        # Step 5: Generate embeddings (batched, with retry)
        chunks = await embed_chunks(client=self._openai, chunks=chunks, ...)

        # Step 6: Upsert to Azure AI Search
        if self._index_client:
            await ensure_index(self._index_client, settings.azure_search_index_name)
        await upsert_chunks(self._search_client, chunks)

        if self._status:
            await self._status.set_completed(filename, chunks=len(chunks), user_id=user_id)
        return len(chunks)
```

Each step is a separate module:
- `ingestion/document_parser.py` → Step 2
- `ingestion/chunker.py` → Step 4
- `ingestion/embedder.py` → Step 5
- `ingestion/indexer.py` → Step 6
- `ingestion/blob_manager.py` → Step 1

---

## Data Models: `models/`

**`models/chat.py`** defines all streaming chunk types:

```python
class DeltaStreamChunk(BaseModel):    # GPT response token
    type: Literal["delta"] = "delta"
    content: str

class CitationsStreamChunk(BaseModel):  # source references
    type: Literal["citations"] = "citations"
    citations: list[Citation]

class UsageStreamChunk(BaseModel):    # token usage + cost
    type: Literal["usage"] = "usage"
    prompt_tokens: int
    completion_tokens: int
    estimated_cost_usd: float
    chunks_retrieved: int

class ThoughtsStreamChunk(BaseModel): # query rewriting + retrieval info
    type: Literal["thoughts"] = "thoughts"
    thoughts: list[ThoughtStep]
```

**`models/search.py`** defines the search index field names as constants:

```python
class IndexFields:
    ID = "id"
    CONTENT = "content"
    TITLE = "title"
    SOURCE_URL = "source_url"
    PAGE_NUMBER = "page_number"
    EMBEDDING = "embedding"
    USER_ID = "user_id"
    GROUPS = "groups"
```

Using constants instead of string literals prevents typos from silently failing. If you mistype `IndexFields.CONTNET`, Python raises `AttributeError` immediately. If you mistype `"contnet"` in a string, you only discover the bug at runtime.

---

## Frontend: `app/frontend/src/`

The React frontend is a single-page application built with Vite + TypeScript + Fluent UI v9.

### Key files

**`pages/Chat.tsx`** — the entire chat experience lives here. Key components:

- **`Chat`** (root) — holds all state: `messages`, `phase` (`idle | thinking | streaming`), `AbortController` ref
- **`BotAvatar`** — shared dark-slate circle icon used in message rows, welcome screen, and thinking indicator
- **`WelcomeScreen`** — shown when `messages.length === 0`; renders the logo, capability pills, and starter question cards
- **`MessageRow`** — renders one user or assistant turn; handles citations, feedback, thoughts panel, interrupted/retry state
- **`MarkdownWithCitations`** — wraps `react-markdown`; replaces `[1]` patterns with superscript `<a>` links before rendering
- **`CitationChip`** — individual source badge showing filename and relevance score

**Streaming state machine** in `send()`:

```
phase = "thinking"   → bot not yet in messages array
                       only the spinning ring indicator is visible

first onDelta fires  → bot added to messages with initial content
phase = "streaming"  → text streams into the bubble token by token

onCitations fires    → citations attached; isStreaming = false
phase = "idle"       → action bar (feedback, analysis, export) appears
```

**Stop / Retry pattern:**

- Stop during `thinking`: inserts a bot message with `interrupted: true` and empty content — shows "Interrupted · Retry" with no bubble
- Stop during `streaming`: marks the partial bot message `interrupted: true` — shows partial content + "Interrupted · Retry"
- Retry: removes both the interrupted bot and its preceding user message, re-sends with explicit history to avoid React stale-closure issues

**`api/api.ts`** — `chatStream()` reads the NDJSON stream line by line, parses each JSON chunk, and dispatches to the correct callback (`onThoughts`, `onDelta`, `onCitations`, `onUsage`, `onError`). Takes an optional `AbortSignal` for cancellation.

**`api/models.ts`** — TypeScript mirror of the backend Pydantic models. `ChatMessage` is the UI-layer type (richer than the API `Message`): adds `citations`, `thoughts`, `isStreaming`, `interrupted`, `usage`, `error`.

**`utils/sessionHistory.ts`** — localStorage-based session persistence when `USE_CHAT_HISTORY_COSMOS=false`.

---

## How to Find Anything

| Question | Look in |
|----------|---------|
| How does the app start? | `main.py` → `app.py` → `core/azure_clients.py` (lifespan) |
| Where is a specific endpoint? | `api/*.py` (each file = one endpoint group) |
| How is configuration read? | `core/config.py` (Pydantic Settings from `.env`) |
| How does authentication work? | `core/authentication.py` (AuthHelper + UserContext) |
| How does the RAG pipeline work? | `rag/approach.py` (orchestrator, 11 steps) |
| How does search work? | `rag/retriever.py` (hybrid search + ACL filter) |
| How does query rewriting work? | `rag/query_rewriter.py` + `rag/prompts/query_rewrite.jinja2` |
| How does rate limiting work? | `core/rate_limiter.py` (slowapi, JWT oid as bucket key; Redis backend when `USE_REDIS_RATE_LIMIT=true`) |
| How do health probes work? | `api/health.py` — `/health/live` (liveness), `/health/ready` (readiness with dep check), `/health` (full status) |
| How does correlation ID tracking work? | `core/correlation.py` (`CorrelationIDMiddleware` + `RequestIDFilter`) -- generates/reads `X-Request-ID` (validated: max 128 chars, `[a-zA-Z0-9._-]`), attaches to OTel spans and logs |
| How does prompt injection detection work? | `core/prompt_injection.py` (`check_prompt_injection()`) — regex patterns, called in `api/chat.py` before Content Safety |
| How are API endpoints versioned? | `app.py` — all user-facing routers use `prefix="/v1"`, health endpoints are unversioned |
| How does content safety filtering work? | `core/content_safety.py` (`check_text()`) + `api/chat.py` Gate 1 + `rag/approach.py` Gate 2 |
| How does context budget trimming work? | `rag/context_budget.py` (`fit_to_budget()`) |
| How does semantic caching work? | `rag/semantic_cache.py` (`SemanticCache` — lookup + store) |
| How does HyDE work? | `rag/hyde.py` (`HyDEGenerator.generate()`) + `rag/prompts/hyde.jinja2` |
| How does the relevance gate work? | `rag/crag.py` (`evaluate_relevance()` — score normalisation + threshold check) |
| How does multi-query RAG work? | `rag/multi_query.py` (`MultiQueryGenerator`) + `rag/retriever.py:search_multi_query()` + `_rrf_merge()` |
| How do I migrate the search index schema? | `scripts/migrate_index.py` — blue-green migration; see [docs/migration.md](migration.md) |
| How does prompt caching work? | `rag/approach.py` — two system messages: static instructions (cacheable prefix) + dynamic sources |
| How are documents parsed? | `ingestion/document_parser.py` (Doc Intelligence wrapper) |
| How are chunks created? | `ingestion/chunker.py` — `_chunk_flat()` (standard) or `_chunk_hierarchical()` (parent-child) |
| How does contextual retrieval enrichment work? | `ingestion/contextualizer.py` (`ChunkContextualizer.enrich()` — parallel LLM calls with semaphore) |
| How are embeddings generated? | `ingestion/embedder.py` (batched, with retry) |
| How does the search index get updated? | `ingestion/indexer.py` (schema + upsert, includes `parent_content` field) |
| How does event-driven ingestion work? | `ingestion/job_runner.py` (Container Apps Job entry point, includes dead-letter queue guard) |
| How is status tracked? | `ingestion/status_store.py` (Azure Table Storage) |
| How is user feedback stored? | `ingestion/feedback_store.py` (Azure Table Storage) |
| How does conversation history work? | `chat_history/cosmos.py` (Cosmos DB) |
| What are the streaming chunk types? | `models/chat.py` |
| What are the search index field names? | `models/search.py` |
| How does greeting detection work? | `rag/approach.py` — `_is_conversational()` + `_GREETING_WORDS` set |
| Where is the welcome/greeting system prompt? | `rag/prompts/welcome.jinja2` |
| How does the frontend stream responses? | `frontend/src/api/api.ts` — `chatStream()` with NDJSON line parsing |
| How are citations rendered in the UI? | `frontend/src/pages/Chat.tsx` — `MarkdownWithCitations` component |
| How does stop/retry work in the UI? | `frontend/src/pages/Chat.tsx` — `AbortController` ref + `interrupted` message field |
| How do tests work? | `tests/unit/` (no Azure), `tests/integration/` (mocked Azure) |

---

## Adding a New Feature

The typical pattern for adding a new feature to this codebase:

**1. Add a feature flag** in `core/config.py`:
```python
use_my_feature: bool = False
```

**2. Add Terraform variable** in `infra/variables-feature-flags.tf`:
```hcl
variable "use_my_feature" {
  type    = bool
  default = false
}
```

**3. Map it to an env var** in `infra/locals-app-env.tf`:
```hcl
USE_MY_FEATURE = tostring(var.use_my_feature)
```

**4. Add to `.env.sample`**:
```
USE_MY_FEATURE=false
```

**5. Create the endpoint** in a new `api/my_feature.py` file, register in `app.py`.

**6. Add tests** in `tests/unit/` or `tests/integration/`.

**7. Add documentation** in `docs/features.md`.

Following this pattern ensures every feature is:
- Toggleable without code changes
- Documented
- Testable
- Deployable via Terraform

---

## The Test Suite

### Running Tests

```bash
# Run everything
pytest tests/ -v

# Unit tests only (fast, no Azure needed)
pytest tests/unit -v

# Integration tests only (mocked Azure clients)
pytest tests/integration -v

# Frontend unit tests (vitest + jsdom)
cd app/frontend && npx vitest run

# Using the Makefile
make test-unit
make test-integration
make test-frontend
make test
```

### Test Files

**`tests/unit/test_chunker.py` — 7 tests**

Tests the token-aware chunking logic in `ingestion/chunker.py`:
- Short text produces exactly 1 chunk
- Long text splits into multiple chunks
- Each chunk stays within `MAX_CHUNK_TOKENS` (512)
- Consecutive chunks share `OVERLAP_TOKENS` (50) tokens
- Chunk IDs are unique within a document
- Chunk metadata (title, source_url, page_number) is correctly set
- Re-chunking the same document produces identical IDs (stable for upsert)

These tests run without any Azure services — they only use `tiktoken` and local Python.

**`tests/unit/test_config.py` — 3 tests**

Tests `core/config.py` (Pydantic Settings):
- All feature flags have the documented defaults
- Feature flags can be overridden via environment variables
- Model deployment names default to current recommended models (`gpt-5.1`, `text-embedding-3-large`)

**`tests/unit/test_document_parser.py` — 4 tests**

Tests `DocumentParser._table_to_text()` in `ingestion/document_parser.py`:
- Basic 2-column table converts to pipe-delimited rows
- Empty cells produce the correct empty string
- Single-cell table works
- Empty table returns empty string

These tests use mock objects that replicate the Document Intelligence SDK's table structure — no API calls needed.

**`tests/integration/test_chat_api.py` — 5 tests**

Tests the `/chat/stream` endpoint via `httpx.AsyncClient` with all Azure services mocked:
- `GET /health` returns 200 with correct body
- `GET /config` returns all expected feature flags
- `POST /chat/stream` returns `Content-Type: application/x-ndjson`
- The stream emits `thoughts` → `delta` → `citations` in the correct order
- Empty `messages` array returns 422 (Pydantic validation)
- Citations in the response contain `url` and `title` fields

**How the mocking works:** The `client` fixture in `conftest.py` creates a real FastAPI app via `create_app()` but injects fake `SearchClient`, `AsyncAzureOpenAI`, and `BlobServiceClient` into `app.state` before tests run. The mocked OpenAI client returns a fixed streaming response; the mocked search client returns a fixed document. No real Azure subscription is needed.

```python
# Simplified example of how integration test mocking works
app = create_app()
app.state.search_client = AsyncMock()    # fake Azure AI Search
app.state.openai_client = AsyncMock()    # fake Azure OpenAI
app.state.openai_client.chat.completions.create = AsyncMock(
    return_value=mock_stream_that_yields("This is a test answer.")
)

async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
    response = await client.post("/chat/stream", json={...})
    # assert on the NDJSON response
```

### How to Add a New Test

**For a unit test** (testing a pure function with no Azure dependency):

Create a file in `tests/unit/test_my_module.py`:
```python
# tests/unit/test_my_module.py
from ingestion.my_module import my_function

def test_basic_case():
    result = my_function("input")
    assert result == "expected"
```

**For an integration test** (testing an endpoint with mocked Azure):

Add a new test function to `tests/integration/test_chat_api.py` or create a new file:
```python
@pytest.mark.asyncio
async def test_my_endpoint(client):
    response = await client.get("/my-new-endpoint")
    assert response.status_code == 200
    assert response.json()["key"] == "expected_value"
```

The `client` fixture from `conftest.py` is automatically injected — it provides a fully functional FastAPI test client with mocked Azure services.

### Frontend Tests

The frontend uses vitest with jsdom for unit testing. Tests live alongside source files (`*.test.ts`).

```bash
cd app/frontend && npx vitest run
# or: npm test
```

**`src/api/api.test.ts` -- 25 tests**

Tests the API layer in `api/api.ts` using mocked `fetch`:
- `getConfig` parses response and throws on failure
- `chatStream` NDJSON parsing: dispatches thoughts, delta, citations, usage, and error chunks to the correct callbacks
- Malformed JSON lines and blank lines are silently skipped without crashing the stream
- Multi-chunk streaming (data split across reads) reassembles correctly
- Auth token injection via `setTokenProvider`
- `uploadDocument`, `submitFeedback`, `exportConversation`, `listDocuments`, `deleteDocument`, `synthesizeSpeech` all send correct payloads and handle errors

**`src/utils/sessionHistory.test.ts` -- 15 tests**

Tests browser-local session persistence in `utils/sessionHistory.ts`:
- `loadSessions` returns empty on missing/corrupt localStorage
- `saveSession` generates title from first user message (truncated to 60 chars), caps messages at 100, caps sessions at 20
- `deleteSession` removes by ID, no-op for nonexistent
- `newSessionId` returns valid unique UUIDs

**`src/auth/msalConfig.test.ts` -- 3 tests**

Tests MSAL configuration builders in `auth/msalConfig.ts`:
- `buildMsalConfig` returns correct authority URL, client ID, and cache settings
- `buildLoginRequest` wraps the scope string in a single-element scopes array

**`src/i18n/translations.test.ts` -- 6 tests**

Translation completeness checks for `i18n/translations.ts`:
- Every language in `LANGUAGES` has a matching entry in `TRANSLATIONS`
- Every language has all translation keys (no missing or extra keys)
- No translation value is empty
- Speech locales match BCP-47 format

### What Is NOT Tested

The unit and integration tests intentionally avoid:
- Real Azure API calls (slow, requires credentials, costs money)
- Document Intelligence parsing of real PDFs
- Actual embedding generation
- Live Cosmos DB or Table Storage operations

These are tested manually during development and verified by the integration test suite that checks the contract between components (correct NDJSON format, correct Pydantic validation, etc.) without testing the Azure services themselves.
