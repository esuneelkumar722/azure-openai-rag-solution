# API Reference

The FastAPI backend exposes endpoints in two tiers:

**Unversioned infrastructure endpoints** — stable paths used by Container Apps health probes and monitoring tools. These never change regardless of API version.

**Versioned API endpoints** — all user-facing routes are prefixed with `/v1/`. When a breaking change is introduced, a `/v2/` prefix will be added alongside `/v1/`, giving clients time to migrate at their own pace. The frontend, evaluation scripts, and any external integrations should always use the versioned paths.

All endpoints are served from the Container App URL in production or `http://localhost:8000` locally.

**Authentication:** When `USE_AUTHENTICATION=true`, include `Authorization: Bearer <token>` in all requests. When authentication is off (the default), no token is needed.

**Correlation ID:** Every response includes `X-Request-ID` in the response headers. Include this ID in bug reports -- it links directly to the request trace in Application Insights. Clients may supply their own `X-Request-ID` in the request header (max 128 characters, alphanumeric/hyphens/underscores/dots only). Invalid or oversized IDs are silently replaced with a server-generated one.

**Interactive docs:** Visit `http://localhost:8000/docs` (Swagger UI) when the backend is running. Only available when `ENVIRONMENT=dev` (the default). In production (`ENVIRONMENT=prod`), `/docs` and `/openapi.json` are disabled to prevent information disclosure.

---

## Infrastructure Endpoints (unversioned)

These endpoints are intentionally unversioned. They are called by Container Apps probes and monitoring infrastructure, which expect stable paths independent of the API version.

### GET /health/live

Liveness probe — always 200 when the Python process is running.

```bash
curl http://localhost:8000/health/live
# {"status":"alive","version":"0.1.0"}
```

### GET /health/ready

Readiness probe — 200 when Azure AI Search and Blob Storage are reachable, 503 when either is down.

```bash
curl http://localhost:8000/health/ready
# {"status":"ready","checks":{"search":"ok","storage":"ok"}}
```

### GET /health

Detailed status for monitoring dashboards. Always returns HTTP 200. Body includes per-dependency status, active feature flags, and rate-limit backend.

```bash
curl http://localhost:8000/health
```

---

## Versioned API Endpoints — /v1/

### GET /v1/config

Returns all feature flags to the frontend. Called once on app startup.

**Handler:** `api/config_endpoint.py`

```bash
curl http://localhost:8000/v1/config
```

**Response:**
```json
{
  "use_vectors": true,
  "use_semantic_ranker": true,
  "use_query_rewriting": true,
  "use_multimodal": false,
  "use_speech_input": false,
  "use_speech_output": false,
  "use_chat_history_cosmos": false,
  "use_user_upload": false,
  "use_authentication": false,
  "use_language_picker": false,
  "use_integrated_vectorization": false,
  "azure_client_app_id": "",
  "azure_tenant_id": ""
}
```

When `use_authentication=true`, `azure_client_app_id` and `azure_tenant_id` are populated so the frontend can initialise MSAL.

---

### GET /v1/auth_setup

Returns MSAL configuration. Called by the frontend when `USE_AUTHENTICATION=true`.

**Handler:** `api/auth.py`

```bash
curl http://localhost:8000/v1/auth_setup
```

**Response:**
```json
{
  "use_authentication": true,
  "client_app_id": "abc123-...",
  "tenant_id": "xyz789-...",
  "scope": "api://server-app-id/access_as_user"
}
```

---

## Chat

### POST /v1/chat/stream

The core RAG endpoint. Streams a grounded answer as NDJSON (newline-delimited JSON).

**Handler:** `api/chat.py` → `rag/approach.py`

**Request body:**
```json
{
  "messages": [
    {"role": "user", "content": "What health plans are available?"},
    {"role": "assistant", "content": "Zava offers Northwind Health Plus and Northwind Standard."},
    {"role": "user", "content": "What dental coverage is included?"}
  ],
  "session_id": "550e8400-e29b-41d4-a716-446655440000",
  "overrides": {
    "retrieval_mode": "hybrid",
    "use_semantic_ranker": null,
    "use_query_rewriting": null,
    "top_k": 5,
    "temperature": 0.3
  }
}
```

**Fields:**

- `messages` — full conversation history. Last message must be `role: "user"`. Each message's `content` must be 1–32,000 characters (enforced by Pydantic — returns HTTP 422 if violated).
- `session_id` — optional UUID. When `USE_CHAT_HISTORY_COSMOS=true`, prior turns are loaded from Cosmos and the new turn is saved after the response.
- `overrides.retrieval_mode` — `"hybrid"` (default, BM25+vector), `"text"` (BM25 only), `"vectors"` (vector only)
- `overrides.use_semantic_ranker` — `null` uses the app default; `true`/`false` overrides for this request
- `overrides.use_query_rewriting` — same pattern
- `overrides.top_k` — chunks to retrieve (1–50, default 5)
- `overrides.temperature` — GPT temperature (0.0–2.0, default 0.3)
- `overrides.minimum_search_score` — minimum search score threshold (0.0–1.0, default 0.0). Chunks with a score below this value are discarded before context assembly. Useful for raising the bar when retrieval quality is low.

### RAGOverrides Reference

The `overrides` field lets callers tune the RAG pipeline for each request without changing server configuration. All fields are optional — omitting them uses the server defaults.

| Field | Type | Default | Range | Description |
|---|---|---|---|---|
| `retrieval_mode` | string | `"hybrid"` | `"hybrid"`, `"text"`, `"vectors"` | Controls which search path is used. `hybrid` combines BM25 keyword scoring with vector similarity — best for most queries. `text` is faster when semantic content is less critical. `vectors` excels for paraphrase-matching but misses keyword-heavy queries. |
| `use_semantic_ranker` | bool\|null | null (server default) | `true`, `false`, `null` | Enables the Azure AI Search semantic reranker. Reranking improves answer quality (especially for vague queries) at the cost of ~100–300 ms extra latency per request. Set `null` to use the `USE_SEMANTIC_RANKER` flag from server config. |
| `use_query_rewriting` | bool\|null | null (server default) | `true`, `false`, `null` | Enables GPT-based query rewriting before retrieval. Helps multi-turn conversations by rewriting ambiguous follow-up questions into standalone queries. Adds one GPT call (cheap, ~50 tokens). |
| `top_k` | integer | `5` | 1–50 | Number of document chunks to retrieve and send to GPT. **Why 5:** more chunks give better recall but each chunk consumes context tokens, leaving less room for conversation history. 5 is the empirically balanced default — enough coverage for most enterprise policy documents without flooding the context window. Raise to 10–15 for analytical queries needing broad coverage; lower to 2–3 when context budget is tight. |
| `temperature` | float | `0.3` | 0.0–2.0 | GPT sampling temperature. **Why 0.3:** this is intentionally much lower than the OpenAI default (1.0) because the system is grounded — the model should stick closely to the retrieved source text rather than rephrase creatively. A higher temperature increases output variability without improving factual accuracy. Raise to 0.7–1.0 only if your use case requires more expressive or narrative answers. Never use > 1.0 for a grounded RAG system. |
| `minimum_search_score` | float | `0.0` | 0.0–1.0 | Minimum AI Search score a chunk must have to be included. `0.0` means accept everything retrieved. Raise (e.g. to `0.5`) when retrieval is returning weakly relevant chunks that confuse the model, causing it to answer from tangentially related documents instead of saying "I don't know." |

**Example: high-recall analytical query**

```json
{
  "messages": [{"role": "user", "content": "Compare all health plan options side by side"}],
  "overrides": {
    "retrieval_mode": "hybrid",
    "use_semantic_ranker": true,
    "top_k": 12,
    "temperature": 0.2,
    "minimum_search_score": 0.2
  }
}
```

**Example: fast lookup (latency-sensitive)**

```json
{
  "messages": [{"role": "user", "content": "What is the PTO accrual rate?"}],
  "overrides": {
    "retrieval_mode": "text",
    "use_semantic_ranker": false,
    "top_k": 3,
    "temperature": 0.1
  }
}
```

**Response:** `Content-Type: application/x-ndjson`

Each line is a JSON object. The frontend reads line-by-line:

```text
Line 1: {"type":"thoughts","thoughts":[{"title":"Rewritten search query","description":"What dental coverage is included in the Northwind Health Plus plan?"},{"title":"Retrieved sources","description":"5 chunks retrieved from Azure AI Search"}]}
Line 2: {"type":"delta","content":"Northwind"}
Line 3: {"type":"delta","content":" Health Plus"}
Line 4: {"type":"delta","content":" covers dental exams,"}
...
Line N: {"type":"citations","citations":[{"id":"ecba37c7-2","title":"Benefit_Options.pdf","url":"https://storage.../Benefit_Options.pdf","snippet":"Northwind Health Plus includes dental exams...","relevance_pct":94}]}
Line N+1: {"type":"usage","prompt_tokens":1247,"completion_tokens":312,"total_tokens":1559,"estimated_cost_usd":0.009356,"chunks_retrieved":5}
```

**Stream chunk types:**

| `type` | When | Key fields |
|--------|------|-----------|
| `thoughts` | Before retrieval and after | `thoughts[]` — title + description pairs |
| `delta` | As GPT generates tokens | `content` — one or more tokens |
| `citations` | After GPT finishes | `citations[]` — title, url, snippet, `relevance_pct` (0–100) |
| `usage` | Final chunk | `prompt_tokens`, `completion_tokens`, `estimated_cost_usd`, `chunks_retrieved` |
| `error` | If anything fails | `message` — error description |

**`relevance_pct`** is the semantic reranker score normalised to 0–100%. `0` if semantic ranker was disabled.

**Minimal example:**
```bash
curl -X POST http://localhost:8000/v1/chat/stream \
  -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"What health plans are available?"}]}'
```

**With authentication and session:**
```bash
curl -X POST http://localhost:8000/v1/chat/stream \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKEN" \
  -d '{
    "messages": [{"role":"user","content":"What is the PTO policy?"}],
    "session_id": "my-session-1",
    "overrides": {"top_k": 10}
  }'
```

---

## Document Management

### POST /v1/upload

Upload a document. Runs the full ingestion pipeline synchronously.

**Handler:** `api/upload.py`

**Requires:** `USE_USER_UPLOAD=true`

```bash
curl -X POST http://localhost:8000/v1/upload \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@quarterly_report.pdf"
```

**Response:**
```json
{
  "filename": "quarterly_report.pdf",
  "chunks_indexed": 23,
  "user_scoped": true
}
```

`user_scoped: true` means the document is private to the uploader (`ENFORCE_ACCESS_CONTROL=true`).

**Errors:** `403` (feature disabled), `400` (unsupported type), `413` (exceeds 50 MB)

**Supported formats:** `.pdf`, `.docx`, `.xlsx`, `.pptx`, `.txt`

---

### GET /v1/documents

List all documents for the current user with ingestion status.

**Handler:** `api/documents.py`

```bash
curl http://localhost:8000/v1/documents -H "Authorization: Bearer $TOKEN"
```

**Response:**
```json
[
  {"filename": "quarterly_report.pdf", "status": "completed", "chunks": 23, "error": "", "started_at": 1745673600, "updated_at": 1745673720},
  {"filename": "large_manual.pdf", "status": "processing", "chunks": 0, "error": "", "started_at": 1745673800, "updated_at": 1745673800}
]
```

`status` values: `pending` → `processing` → `completed` or `failed`

---

### GET /v1/documents/{filename}/status

Get ingestion status for a specific document. Poll this after `POST /v1/upload`.

**Handler:** `api/documents.py`

```bash
curl http://localhost:8000/v1/documents/quarterly_report.pdf/status
```

Returns `404` if no status record exists.

---

### DELETE /v1/documents/{filename}

Remove a document from Blob Storage, Azure AI Search, and the status table.

**Handler:** `api/documents.py`

```bash
curl -X DELETE http://localhost:8000/v1/documents/quarterly_report.pdf \
  -H "Authorization: Bearer $TOKEN"
```

**Response:**
```json
{"filename": "quarterly_report.pdf", "chunks_deleted": 23}
```

Returns `403` if the requesting user is not the document owner (when `ENFORCE_ACCESS_CONTROL=true`).

---

## Document Serving

### GET /v1/content/{filename}

Streams a document from private Blob Storage. Used by citation source links.

**Handler:** `api/content.py`

```bash
curl http://localhost:8000/v1/content/quarterly_report.pdf \
  -H "Authorization: Bearer $TOKEN" \
  --output quarterly_report.pdf
```

Returns the file bytes with the correct `Content-Type` header. `Content-Disposition: inline` causes browsers to display the file rather than downloading it.

Returns `404` if the file does not exist in Blob Storage.

Returns `403` if `ENFORCE_ACCESS_CONTROL=true` and the requesting user does not own or have group access to the document. The check queries the search index for at least one chunk belonging to the requested file where the user is the owner, the document is shared, or the user is in an allowed group.

---

## Conversation History

### GET /v1/history/{session_id}

Retrieve all messages for a session. Requires `USE_CHAT_HISTORY_COSMOS=true`.

**Handler:** `api/history.py`

```bash
curl http://localhost:8000/v1/history/550e8400-... -H "Authorization: Bearer $TOKEN"
```

**Response:**
```json
{
  "session_id": "550e8400-...",
  "messages": [
    {"role": "user", "content": "What health plans are available?"},
    {"role": "assistant", "content": "Zava offers Northwind Health Plus and Northwind Standard..."}
  ]
}
```

Returns `404` when `USE_CHAT_HISTORY_COSMOS=false`.

Returns `403` when `USE_AUTHENTICATION=true` and the session belongs to a different user. Sessions without a `user_id` (created before ownership tracking was added) remain accessible for backwards compatibility.

---

### GET /v1/history/{session_id}/export

Download the conversation as a Markdown file.

**Handler:** `api/history.py`

```bash
curl http://localhost:8000/v1/history/550e8400-.../export \
  -H "Authorization: Bearer $TOKEN" \
  --output conversation.md
```

**Response:** `Content-Type: text/markdown`, `Content-Disposition: attachment; filename="conversation-550e8400.md"`

Returns `403` when the session belongs to a different user (same ownership rules as `GET /v1/history/{session_id}`).

**Markdown format:**
```markdown
# Conversation Export

**Session:** `550e8400-...`
**Exported:** 2026-04-26 10:00 UTC

---

**You:** What health plans are available?

**Assistant:** Zava offers two health insurance plans...

---
```

---

### DELETE /v1/history/{session_id}

Delete all turns for a session.

**Handler:** `api/history.py`

```bash
curl -X DELETE http://localhost:8000/v1/history/550e8400-... \
  -H "Authorization: Bearer $TOKEN"
```

**Response:**
```json
{"session_id": "550e8400-...", "turns_deleted": 4}
```

Returns `403` when the session belongs to a different user (same ownership rules as `GET /v1/history/{session_id}`).

### POST /v1/feedback

Submit a thumbs-up or thumbs-down rating on an assistant response.

**Handler:** `api/feedback.py`

```bash
curl -X POST http://localhost:8000/v1/feedback \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKEN" \
  -d '{
    "session_id": "550e8400-...",
    "message_id": "msg-abc123",
    "rating": "up",
    "comment": "Accurate and helpful."
  }'
```

**Request fields:**
- `rating` — `"up"` or `"down"` (required)
- `comment` — optional freetext, max 500 chars
- `message_id` — frontend-generated ID of the rated message

**Response:** `{"saved": true}`

---

### GET /v1/feedback/{session_id}

Retrieve all feedback for a session. Used by evaluation pipelines to compare model scores against user ratings. When `USE_AUTHENTICATION=true`, results are filtered to only include the current user's feedback — prevents users from reading each other's ratings by guessing session IDs.

**Handler:** `api/feedback.py`

```bash
curl http://localhost:8000/v1/feedback/550e8400-... -H "Authorization: Bearer $TOKEN"
```

**Response:**
```json
[
  {"session_id": "550e8400-...", "message_id": "msg-abc123", "rating": "up", "comment": "Helpful", "user_id": "<your-azure-ad-object-id>-...", "created_at": 1745673600}
]
```

---

## Speech

### POST /v1/speech

Convert text to MP3 audio using Azure Neural TTS.

**Handler:** `api/speech.py`

**Requires:** `USE_SPEECH_OUTPUT=true`

```bash
curl -X POST http://localhost:8000/v1/speech \
  -H "Content-Type: application/json" \
  -d '{"text":"Hello, this is a test.","voice":"en-US-JennyNeural"}' \
  --output speech.mp3
```

**Request fields:**
- `text` — text to synthesise (required)
- `voice` — Azure Neural TTS voice name, default `"en-US-JennyNeural"`. Full list: [Azure Neural TTS voices](https://learn.microsoft.com/azure/ai-services/speech-service/language-support?tabs=tts)
- `rate` — speaking rate: `"-10%"` slower, `"+20%"` faster, default `"0%"`
- `pitch` — pitch: `"-5%"` lower, `"+10%"` higher, default `"0%"`

**Response:** `Content-Type: audio/mpeg` — MP3 bytes

Returns `404` when `USE_SPEECH_OUTPUT=false`.

---

## Error Reference

All error responses:
```json
{"detail": "Description of what went wrong"}
```

| Code | Meaning |
|------|---------|
| 400 | Invalid request (bad file type, empty text, malformed body) |
| 401 | Missing or invalid Bearer token |
| 403 | Authenticated but not authorized, or feature disabled |
| 404 | Resource not found, or feature not enabled |
| 413 | File exceeds 50 MB |
| 422 | Pydantic validation failed — check `detail` for field-level errors |
| 503 | Azure service unavailable or not configured |

**422 example — missing required field:**
```bash
curl -X POST http://localhost:8000/v1/chat/stream \
  -H "Content-Type: application/json" \
  -d '{}'
# {"detail":[{"loc":["body","messages"],"msg":"Field required","type":"missing"}]}
```
