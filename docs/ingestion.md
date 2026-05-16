# Document Ingestion Pipeline

The ingestion pipeline is the process that transforms your raw documents into searchable, embeddable knowledge. This page explains every step in detail, all four ways documents can enter the system, and when to use each approach.

---

## Overview

At the end of ingestion, each document is broken into overlapping text chunks. Every chunk has:
- Its original text content (for BM25 keyword search)
- A 3072-dimensional vector embedding (for semantic similarity search)
- Metadata: filename, blob URL, page number, user/group ACL fields

These chunks are stored in **Azure AI Search**. Azure AI Search supports both keyword and vector search natively — one service handles everything. There is no separate vector database.

---

## The Four Ingestion Paths

All four paths run the **exact same 6-step pipeline** internally (`ingestion/pipeline.py`). The only difference is how a document enters the system.

```
Path A: prepdocs.py CLI  ──────────────────┐
Path B: POST /upload API ──────────────────┤──→  ingestion/pipeline.py  ──→  Azure AI Search
Path C: Event Grid auto  ──────────────────┘         (6 steps)

Path D: Integrated vectorization  ──→  Azure AI Search Indexer + Skillset  ──→  Azure AI Search
                                        (no Python pipeline — Azure manages it)
```

---

## Path A: CLI Bulk Ingestion (`prepdocs.py`)

**Best for:** Initial document load, re-ingestion after changes, batch loading from a local folder.

```bash
# Index everything in a directory
python app/backend/prepdocs.py --dir ./data/

# Index a single file
python app/backend/prepdocs.py --file annual_report.pdf

# Tag documents as private to a specific user
python app/backend/prepdocs.py --dir ./hr-docs/ --user-id hr-team@company.com
```

`prepdocs.py` is a standalone script. It creates its own Azure SDK clients from your `.env` file and authenticates using your `az login` session. The FastAPI server does NOT need to be running.

**What happens internally:**
```python
# prepdocs.py — simplified
async def run(file_paths, user_id):
    credential = DefaultAzureCredential()    # uses az login session
    pipeline = IngestionPipeline(
        blob_client=BlobServiceClient(...),
        doc_intel_client=DocumentIntelligenceClient(...),
        openai_client=AsyncAzureOpenAI(...),
        search_client=SearchClient(...),
        index_client=SearchIndexClient(...),
        settings=settings,
    )
    for path in file_paths:
        chunks = await pipeline.ingest_file(path, user_id=user_id)
        print(f"Indexed {chunks} chunks from {path.name}")
```

All Azure SDK clients are opened as async context managers so connections close cleanly after the run, eliminating "Unclosed client session" warnings.

---

## Path B: User Upload API (`api/upload.py`)

**Best for:** Letting end users add their own documents through a web interface.

```bash
curl -X POST http://localhost:8000/upload \
  -H "Authorization: Bearer <token>" \
  -F "file=@quarterly_report.pdf"
```

Response:
```json
{
  "filename": "quarterly_report.pdf",
  "chunks_indexed": 23,
  "user_scoped": true
}
```

The upload endpoint (`api/upload.py`) validates the file type (`.pdf`, `.docx`, `.xlsx`, `.pptx`, `.txt`) and size (max 50 MB), sets the document status to `pending` in Azure Table Storage, then runs `IngestionPipeline.ingest_file()` synchronously.

**User scoping:** When both `USE_AUTHENTICATION=true` AND `ENFORCE_ACCESS_CONTROL=true`, uploaded documents are tagged with the uploader's Azure AD object ID (`oid`). Only that user's search queries return this document. Other users see only shared documents.

**Status tracking:** The ingestion status is stored in Azure Table Storage (`ingstatus` table via `ingestion/status_store.py`) and queryable while ingestion runs:

```bash
GET /documents/quarterly_report.pdf/status
# During processing:   {"status": "processing", "chunks": 0}
# When complete:       {"status": "completed", "chunks": 23}
# If failed:          {"status": "failed", "error": "Document Intelligence returned 429"}
```

---

## Path C: Automatic Event-Driven Ingestion (`ingestion/job_runner.py`)

**Best for:** Production deployments where documents arrive automatically in Blob Storage.

When a file is uploaded to the `documents` container in Blob Storage, the system detects it and starts ingestion automatically — no manual triggering needed.

**The chain of events:**

```
1. File lands in Blob Storage "documents" container
         ↓  (Azure detects this within milliseconds)

2. Azure Event Grid fires a BlobCreated event:
   {
     "eventType": "Microsoft.Storage.BlobCreated",
     "subject": ".../blobs/quarterly_report.pdf",
     "data": {"url": "https://staoairag.blob.core.windows.net/documents/quarterly_report.pdf"}
   }
         ↓

3. Event Grid delivers the JSON event to Storage Queue "ingestion-events"
         ↓  (KEDA polls the queue every 30 seconds)

4. KEDA detects a message in the queue → starts a Container Apps Job instance
         ↓

5. job_runner.py starts inside a fresh container:
   a. Checks message.dequeue_count — if > INGESTION_MAX_RETRIES (default 3),
      forward to dead-letter queue "ingestion-failed" and stop (see below)
   b. Reads and parses the Event Grid JSON to extract the blob name
   c. Downloads the file from Blob Storage
   d. Runs IngestionPipeline.ingest_file()
   e. Deletes the queue message (acknowledges success)
         ↓

6. Container exits. Cost: ~30 seconds of 1 vCPU.
   On failure: message reappears after 10 minutes → automatic retry
   After 3 failed attempts: message moved to "ingestion-failed" (dead-letter queue)
```

The entry point for the Container Apps Job is `ingestion/job_runner.py`. It is a completely separate Docker image (`Dockerfile.job`) — Python only, no frontend build.

**Failure handling and dead-letter queue:**

Azure Storage Queues track `dequeue_count` — how many times a message has been received. If a document consistently fails (corrupt file, Document Intelligence error, quota exceeded), `job_runner.py` detects the count has exceeded `INGESTION_MAX_RETRIES` and routes the message to a dedicated `ingestion-failed` queue rather than retrying indefinitely. The document's status in Table Storage is updated to `failed` with the reason.

To alert on failed ingestions, create an Azure Monitor metric alert on queue depth > 0 for the `ingestion-failed` queue. See [Troubleshooting](troubleshooting.md#ingestion-dead-letter-queue-issues) for recovery steps.

**Scaling:** Up to 10 Container Apps Job instances run in parallel. 10 documents uploaded simultaneously = 10 containers processing concurrently.

**Terraform resources** (`infra/modules/ingestion_job/main.tf`):
- `azurerm_storage_queue` (ingestion-events) — receives Event Grid events
- `azurerm_storage_queue` (ingestion-failed) — dead-letter queue for failed jobs
- `azurerm_eventgrid_event_subscription` — watches the `documents` container
- `azurerm_container_app_job` — runs `job_runner.py` via KEDA azure-queue scaler

→ Official docs: [Container Apps Jobs](https://learn.microsoft.com/azure/container-apps/jobs), [KEDA azure-queue scaler](https://keda.sh/docs/2.14/scalers/azure-storage-queue/)

---

## Path D: Integrated Vectorization (Azure AI Search Native)

**Best for:** Large document libraries where you want Azure AI Search to handle ingestion on its own schedule without any application code running.

This path is fundamentally different. Instead of your Python code processing documents, you configure Azure AI Search with three resources that let it do everything internally:

```
Blob Storage "documents" container
         ↓
   [Data Source]  ← tells AI Search: "watch this blob container"
         ↓
   [Indexer]      ← runs hourly, processes new/changed files through the skillset
         ↓
   [Skillset]     ← three processing steps applied to each document:
     Step 1: DocumentIntelligenceLayoutSkill → extract text (same as our parser)
     Step 2: SplitSkill → chunk the text (512 chars, 50 char overlap)
     Step 3: AzureOpenAIEmbeddingSkill → generate embeddings (text-embedding-3-large)
         ↓
   [Index]        ← stores the processed chunks
```

**One-time setup** (run after `terraform apply`):
```bash
# Creates the Data Source, Skillset, and Indexer inside Azure AI Search
python scripts/setup_vectorization.py

# Trigger immediately instead of waiting for the hourly schedule
az search indexer run \
  --name document-indexer \
  --service-name <your-search-service-name> \
  --resource-group rg-aoairag-dev

# Remove integrated vectorization (switch back to Python pipeline)
python scripts/setup_vectorization.py --delete
```

Enable in `terraform.tfvars`:
```hcl
use_integrated_vectorization = true
```

**When to choose each approach:**

| Need | Python Pipeline | Integrated Vectorization |
|------|----------------|--------------------------|
| User/group ACL tagging on each chunk | Yes | No |
| Figure descriptions (multimodal) | Yes | No |
| Ingestion status tracking | Yes | No |
| Immediate indexing (seconds) | Yes | No — up to 1 hour |
| Thousands of documents, auto-scaling | Limited by Container Apps | Yes — Azure manages |
| No application code for ingestion | No | Yes |
| Debug failed documents | Full Python logs | Azure portal only |
| Token-based chunking (cl100k_base) | Yes — 512 tokens | No — character-based SplitSkill |
| Parent-Child Chunking | Yes (`USE_PARENT_CHILD_CHUNKING`) | No |
| Contextual Retrieval | Yes (`USE_CONTEXTUAL_RETRIEVAL`) | No |

> **Important:** Enabling `USE_INTEGRATED_VECTORIZATION=true` switches to the Azure-managed path and **disables** all Python-pipeline features in the table above. You cannot mix paths — a chunk indexed via the Python pipeline and a chunk indexed via integrated vectorization coexist in the same index but the advanced RAG features (contextual retrieval, parent-child, ACL) only apply to chunks ingested through the Python pipeline.

---

## The 6-Step Pipeline (Paths A, B, C)

All three paths invoke `ingestion/pipeline.py`. Here are the 6 steps in detail.

### Step 1: Upload to Blob Storage (`ingestion/blob_manager.py`)

```python
# ingestion/blob_manager.py
async def upload(self, filename: str, data: bytes) -> str:
    blob_client = container_client.get_blob_client(filename)
    await blob_client.upload_blob(data, overwrite=True)
    return blob_client.url
    # → "https://staoairag.blob.core.windows.net/documents/report.pdf"
```

The original file is stored in Blob Storage. The URL becomes the `source_url` field in the search index — used by the frontend "view source" links. Re-ingestion is safe: `overwrite=True` replaces the existing blob.

**Retry:** All blob operations use `ingestion/retry.py` which retries on HTTP 429/5xx with exponential backoff plus random jitter (2s + jitter, 4s + jitter, 8s + jitter, up to 3 attempts). The jitter (0–1s) prevents thundering-herd effects when multiple ingestion tasks retry simultaneously against a throttled service.

---

### Step 2: Parse with Azure Document Intelligence (`ingestion/document_parser.py`)

```python
# ingestion/document_parser.py
async def parse(self, file_bytes: bytes) -> tuple[list[DocumentPage], list[FigureMetadata]]:
    poller = await self._client.begin_analyze_document(
        "prebuilt-layout",
        AnalyzeDocumentRequest(bytes_source=file_bytes),
    )
    result = await poller.result()

    pages: dict[int, list[str]] = {}
    for page in result.pages or []:
        lines = [line.content for line in (page.lines or [])]
        pages[page.page_number] = lines

    # Tables become pipe-delimited text appended to their page
    for table in result.tables or []:
        page_num = table.bounding_regions[0].page_number
        pages[page_num].append(self._table_to_text(table))

    return [DocumentPage(page_number=n, content="\n".join(lines))
            for n, lines in sorted(pages.items())], figures
```

`prebuilt-layout` model capabilities:
- Text extraction from regular and scanned PDFs (OCR)
- Table detection and extraction as structured data
- Figure bounding box detection
- Multi-language support
- Complex layouts (multi-column, footnotes, headers)

**Supported formats:** PDF, DOCX, XLSX, PPTX, HTML, JPG, PNG, BMP, TIFF

→ Official docs: [Document Intelligence prebuilt-layout](https://learn.microsoft.com/azure/ai-services/document-intelligence/concept-layout)

---

### Step 3: Figure Enrichment (Optional — `ingestion/figure_processor.py`)

When `USE_MULTIMODAL=true` and the document contains figures:

1. PyMuPDF crops each figure using its bounding polygon (coordinates in inches → PDF points)
2. Each figure image is sent to Azure Content Understanding (`prebuilt-documentFigureDescription`)
3. The natural language description is appended to the page content: `[Figure: A bar chart showing Q4 2025 revenue grew 23% vs Q3]`

This makes visual content searchable. A user asking "show me the revenue growth chart" can now find the document.

**Why Azure Content Understanding (not Azure AI Vision):**
Azure AI Vision (Computer Vision API v3.x) retires September 2026. Azure Content Understanding is the current-generation replacement — it uses generative AI for descriptions and supports text, images, audio, and video.

→ Official docs: [Azure Content Understanding](https://learn.microsoft.com/azure/ai-services/content-understanding/)

---

### Step 4: Token-Aware Chunking (`ingestion/chunker.py`)

The chunker splits each page into token windows. It supports two modes, controlled by `USE_PARENT_CHILD_CHUNKING`.

**Standard mode (default — `USE_PARENT_CHILD_CHUNKING=false`):**

512-token chunks with 50-token overlap. The same chunk is both embedded for retrieval and sent to the LLM as context.

```
Page content (1200 tokens)
  chunk_0: tokens[0:512]
  chunk_1: tokens[462:974]    (overlap: last 50 tokens of chunk_0 repeated)
  chunk_2: tokens[924:1200]
```

**Parent-child mode (`USE_PARENT_CHILD_CHUNKING=true`):**

Two levels of chunks per page. The 128-token children are embedded — small, focused embeddings for retrieval precision. Each child stores its 512-token parent text in `parent_content` — the LLM receives this richer passage after retrieval, not the narrow child snippet.

```
Page content (1200 tokens)
  parent_0: tokens[0:512] → stored as parent_content on children 0–3
    child_0: tokens[0:128]    → embedded for retrieval
    child_1: tokens[128:256]  → embedded for retrieval
    child_2: tokens[256:384]  → embedded for retrieval
    child_3: tokens[384:512]  → embedded for retrieval

  parent_1: tokens[462:974]  → stored as parent_content on children 4–7
    child_4: tokens[462:590]
    ...
```

**Why token-based splitting:** `cl100k_base` is the exact tokenizer used by `text-embedding-3-large`. Chunking in tokens rather than characters ensures no chunk ever exceeds the embedding model's input limit.

**Why deterministic IDs:** Re-ingesting the same document produces the same chunk IDs, so `merge_or_upload_documents` updates existing chunks in place (no duplicates).

---

### Step 4b: Contextual Enrichment (Optional — `ingestion/contextualizer.py`)

When `USE_CONTEXTUAL_RETRIEVAL=true`, each chunk receives a one-sentence description of its position in the document before being embedded. This step runs between chunking and embedding.

**The problem it solves:** Many chunks are ambiguous in isolation — "The limit is $500 per quarter" appears verbatim in three different policy sections. All three produce nearly identical embeddings. Retrieval picks one semi-randomly. By prepending a context sentence, each chunk's embedding becomes unique and precisely locatable.

```
WITHOUT contextual retrieval:
  chunk content: "The limit is $500 per quarter."
  embedding: points vaguely toward "spending limits, quarterly"

WITH contextual retrieval:
  enriched content: "This chunk is from the Travel Expenses section of the Employee
                     Expense Policy, describing the quarterly reimbursement cap."
                    "The limit is $500 per quarter."
  embedding: points specifically toward "travel expense reimbursement limits"
```

The LLM is asked to write the context sentence in parallel for all chunks (up to 20 concurrent calls, bounded by a semaphore to respect rate limits). If any single call fails, the original chunk text is used and ingestion continues — no document fails because of a single context generation error.

**Cost:** One LLM call per chunk at ingestion time (~$0.005 per 100 chunks with the configured chat model). This is a one-time cost paid on ingestion, not on every query.

**With parent-child chunking:** When both features are enabled, the context sentence is prepended to the 128-token child text before embedding. The `parent_content` field is unaffected — the LLM still receives the full 512-token parent passage.

---

### Step 5: Embedding Generation (`ingestion/embedder.py`)

```python
# ingestion/embedder.py
async def embed_chunks(client, chunks, deployment) -> list[DocumentChunk]:
    for batch_start in range(0, len(chunks), 16):  # 16 chunks per API call
        batch = chunks[batch_start : batch_start + 16]
        for attempt in range(3):
            try:
                response = await client.embeddings.create(
                    input=[c.content for c in batch],
                    model=deployment,  # "text-embedding-3-large"
                )
                for i, data in enumerate(response.data):
                    batch[i].embedding = data.embedding  # list of 3072 floats
                break
            except RateLimitError:
                await asyncio.sleep(2 ** (attempt + 1))  # 2s, 4s, 8s
    return chunks
```

Each chunk is converted from text to a 3072-dimensional vector that represents its semantic meaning. Similar meanings → similar vectors → good search results when the user's query is embedded and compared against these stored vectors.

→ Official docs: [text-embedding-3-large](https://learn.microsoft.com/azure/ai-services/openai/concepts/models#embeddings)

---

### Step 6: Index into Azure AI Search (`ingestion/indexer.py`)

```python
# ingestion/indexer.py
async def upsert_chunks(search_client, chunks) -> None:
    documents = [{
        IndexFields.ID: chunk.id,
        IndexFields.CONTENT: chunk.content,
        IndexFields.TITLE: chunk.title,
        IndexFields.SOURCE_URL: chunk.source_url,
        IndexFields.PAGE_NUMBER: chunk.page_number,
        IndexFields.EMBEDDING: chunk.embedding,   # 3072-dim vector
        IndexFields.USER_ID: chunk.user_id,       # "" = shared, oid = private
        IndexFields.GROUPS: chunk.groups,         # Azure AD group IDs
    } for chunk in chunks]

    for i in range(0, len(documents), 100):
        batch = documents[i:i+100]
        await search_client.merge_or_upload_documents(batch)
```

`merge_or_upload_documents` is an upsert — existing chunks are updated, new ones created. Batch size 100 stays within Azure AI Search's recommended limits.

**Index creation:** The first time `ensure_index()` is called, it creates the index schema with HNSW vector search, semantic configuration, and filterable ACL fields. Subsequent calls check if the index exists and skip creation. The schema includes fields for both BM25 text search and HNSW vector search on the same document — no separate indexes needed.

→ Official docs: [Azure AI Search vector search](https://learn.microsoft.com/azure/search/vector-search-overview)

---

## Azure AI Search Index Schema

The production index is defined in `ingestion/models.py` (`IndexFields`) and created by `ingestion/indexer.py` (`ensure_index()`). Understanding the schema helps when writing custom queries, debugging retrieval, or adding new filterable fields.

| Field | Type | Searchable | Filterable | Purpose |
|---|---|---|---|---|
| `id` | `Edm.String` (key) | — | — | Unique chunk identifier. Format: `{source_hash}-{chunk_index}`. Used for upsert — re-ingesting a document updates existing chunks in-place. |
| `content` | `Edm.String` | ✅ BM25 | — | The child chunk text (~100–512 tokens). Indexed for keyword search. Shown as the citation snippet in the UI. |
| `parent_content` | `Edm.String` | — | — | The larger parent passage (~2,048 tokens) surrounding the child chunk. Not indexed for search; only sent to GPT for context. Only populated when `USE_PARENT_CHILD_CHUNKING=true`. |
| `title` | `Edm.String` | ✅ BM25 | — | Document filename or user-supplied title. Shown in citation links. |
| `source_url` | `Edm.String` | — | — | SAS or static URL to the original file in Blob Storage. Used to generate citation download links. |
| `page_number` | `Edm.Int32` | — | — | 1-based page number. Displayed in citations so users know which page to open. `0` for file formats without page breaks (e.g., `.txt`). |
| `embedding` | `Collection(Edm.Single)` | ✅ HNSW vector | — | 3072-dimensional vector from `text-embedding-3-large`. Used for vector and hybrid search. |
| `user_id` | `Edm.String` | — | ✅ | Entra ID object ID of the uploading user. Empty string (`""`) = document is shared and visible to all users. Set when `ENFORCE_ACCESS_CONTROL=true` and the upload request includes a user token. |
| `groups` | `Collection(Edm.String)` | — | ✅ | List of Entra ID group IDs that can access this document. Empty list = no group restriction (visible to all). Used for `$filter` injection in retrieval when `ENFORCE_ACCESS_CONTROL=true`. |

### HNSW Vector Search Configuration

The `embedding` field uses the Hierarchical Navigable Small World (HNSW) approximate nearest-neighbour algorithm:

```
Algorithm:    HNSW
Dimensions:   3072   (matches text-embedding-3-large output)
Similarity:   cosine
m:            4      (number of bi-directional links per node — memory vs. recall tradeoff)
efConstruction: 400  (graph build quality — higher = better recall at indexing time)
efSearch:     500    (query search depth — higher = better recall at query time)
```

For most document corpora these defaults are appropriate. If you add millions of chunks and see degraded recall, increase `m` and `efConstruction` — but be aware this substantially increases index memory usage.

### Adding Custom Fields

To add a new filterable metadata field (e.g., `department`, `document_date`, `classification`):

1. Add the field to `IndexFields` in `ingestion/models.py`
2. Add the field definition in `ensure_index()` in `ingestion/indexer.py` with `filterable=True`
3. Populate the field during ingestion in `ingestion/indexer.py` `_build_document()`
4. Add a `$filter` clause in `rag/retriever.py` to apply the filter when the relevant override is set

---

## Monitoring Ingestion Failures

### What Goes Wrong

Ingestion failures fall into three categories:

| Cause | Example | Recoverable? |
|---|---|---|
| **Corrupt or unsupported file** | `.pages` file, password-protected PDF | No — fix file and re-upload |
| **Azure Document Intelligence error** | 400 unsupported content type, 429 quota | Maybe — check DI quota, re-queue |
| **Transient Azure error** | 503 from AI Search, 500 from OpenAI embedding | Yes — automatic retry handles these |

### The `ingestion-failed` Queue

The dead-letter queue name is `ingestion-failed`. Messages are JSON-encoded Event Grid events — the same format as `ingestion-events`. Each message includes the blob URL and enough context to re-queue or investigate.

**Inspecting failed messages:**

```bash
# Via Azure CLI — peek without consuming the message
az storage message peek \
  --queue-name ingestion-failed \
  --account-name <your-storage-account> \
  --num-messages 10 \
  --output table
```

```bash
# Via Azure Portal
Storage Account → Queues → ingestion-failed → Browse
```

The blob name in the message body tells you which file failed. Cross-reference it with Application Insights logs filtered by `blob_name`:

```kql
// App Insights — find all logs for a specific failed blob
traces
| where customDimensions.blob_name == "quarterly_report.pdf"
| order by timestamp desc
```

### Azure Monitor Alert for Ingestion Failures

Set up an alert to be notified when any message lands in the dead-letter queue:

1. Open your Storage Account → **Alerts** → **Create alert rule**
2. **Signal:** `QueueMessageCount` (Platform metric)
3. **Filter:** Dimension `Queue name` = `ingestion-failed`
4. **Condition:** Count > 0, evaluated every 5 minutes
5. **Action group:** Email / Teams webhook

With this alert you will know within minutes when a document fails to ingest, instead of discovering it when a user complains that a document is missing.

### Re-queuing a Failed Message

To retry a failed ingestion manually, move the message back to the main queue:

```bash
# 1. Dequeue from ingestion-failed (gets message + pop receipt for deletion)
az storage message get \
  --queue-name ingestion-failed \
  --account-name <your-storage-account>

# 2. Copy the message content and post it to ingestion-events
az storage message put \
  --queue-name ingestion-events \
  --account-name <your-storage-account> \
  --content "<message-content-from-step-1>"

# 3. Delete from DLQ using the pop receipt from step 1
az storage message delete \
  --queue-name ingestion-failed \
  --account-name <your-storage-account> \
  --id <message-id> \
  --pop-receipt <pop-receipt>
```

This triggers a new KEDA job for the message with `dequeue_count` reset to 1. If the root cause has been fixed (quota restored, file replaced), the retry will succeed.
