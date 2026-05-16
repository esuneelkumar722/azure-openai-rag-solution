# Azure Services Reference

This page documents every Azure service used in this project: what it does, which SKU is deployed, why that SKU was chosen, what it costs, and the official Microsoft documentation link.

All services are created by Terraform in the `infra/modules/` directory. The module that creates each service is noted.

---

## Core Services (Always Deployed)

### Azure OpenAI

**What it does in this project:**
- Hosts the `gpt-5.1` model that generates grounded answers
- Hosts the `text-embedding-3-large` model that converts text chunks and queries into 3072-dimensional vectors for semantic search
- Used by the RAG pipeline (`rag/approach.py`, `rag/retriever.py`) and the ingestion pipeline (`ingestion/embedder.py`)

**SKU deployed:** `S0` (Standard)

**Why S0:** This is the only tier available for Azure OpenAI. Capacity is controlled by TPM (tokens per minute) on the deployment, not the account tier.

**Deployment capacities:**
- `gpt-5.1`: 10,000 TPM (default). Increase in `infra/variables.tf` via `openai_chat_capacity`.
- `text-embedding-3-large`: 30,000 TPM (default). Higher than chat because ingestion makes many parallel embedding calls.

**Terraform module:** `infra/modules/openai/`

**Cost:**
- `gpt-5.1`: $3.75 per 1M input tokens, $15.00 per 1M output tokens
- `text-embedding-3-large`: $0.13 per 1M tokens
- No idle cost — you pay per token, not per hour

> **Keep pricing constants in sync:** `rag/approach.py` contains two hardcoded constants used to emit the `rag.estimated_cost_usd` App Insights metric: `_PROMPT_TOKEN_COST_PER_M` and `_COMPLETION_TOKEN_COST_PER_M`. These must be manually updated when Azure changes model pricing. Check the [Azure OpenAI pricing page](https://azure.microsoft.com/pricing/details/cognitive-services/openai-service/) and update both constants whenever a pricing change is announced. If left stale, the `rag.estimated_cost_usd` metric will silently report wrong costs.

**Official docs:**
- [Azure OpenAI Service](https://learn.microsoft.com/azure/ai-services/openai/)
- [Model catalog and pricing](https://learn.microsoft.com/azure/ai-services/openai/concepts/models)
- [gpt-5.1 model](https://learn.microsoft.com/azure/ai-services/openai/concepts/models#gpt-5)
- [text-embedding-3-large](https://learn.microsoft.com/azure/ai-services/openai/concepts/models#embeddings)

---

### Azure AI Search

**What it does in this project:**
- Stores all document chunks as a searchable index
- Supports BM25 full-text search, HNSW vector search, and semantic re-ranking in one service
- Applies OData ACL filters to restrict results by `user_id` and `groups`
- The index schema is created by `ingestion/indexer.py`; queries are executed by `rag/retriever.py`

**SKU deployed:** `standard` (Standard S1)

**Why Standard and not Basic or Free:**
- **Free tier:** Maximum 3 indexes, 50 MB storage. Not viable for any real document set.
- **Basic tier:** Does NOT support semantic ranker. The semantic ranker is a key feature.
- **Standard S1:** Supports semantic ranker, vector search, up to 50 indexes, 160 GB storage. This is the minimum production-viable tier.

**Semantic ranker:** Enabled with `semantic_search_sku = "free"` in the Terraform module. This provides 1,000 free semantic queries per month — sufficient for development and moderate production use. Higher volume requires `semantic_search_sku = "standard"`.

**Note on regional capacity:** Azure AI Search Standard tier sometimes hits regional capacity limits. The `search_location` variable in `terraform.tfvars` allows deploying AI Search to a different region from the other services (e.g., `search_location = "eastus"` when `location = "eastus2"`).

**Terraform module:** `infra/modules/search/`

**Cost:**
- Standard S1: ~$245/month
- Semantic ranker: $0 (free tier, 1,000 queries/month); $3 per 1,000 queries over the free limit

**Official docs:**
- [Azure AI Search overview](https://learn.microsoft.com/azure/search/search-what-is-azure-search)
- [Service tiers](https://learn.microsoft.com/azure/search/search-sku-tier)
- [Vector search](https://learn.microsoft.com/azure/search/vector-search-overview)
- [Semantic ranker](https://learn.microsoft.com/azure/search/semantic-search-overview)
- [HNSW algorithm](https://learn.microsoft.com/azure/search/vector-search-ranking#algorithms-used-in-vector-search)

---

### Azure Document Intelligence

**What it does in this project:**
- Parses uploaded documents (PDF, Word, Excel, PowerPoint) into structured text
- Extracts tables as structured data (not as raw text with unpredictable separators)
- Performs OCR on scanned/photographed PDFs
- Detects figure bounding boxes for multimodal enrichment
- Used by `ingestion/document_parser.py` with the `prebuilt-layout` model

**SKU deployed:** `S0` (Standard)

**Why prebuilt-layout model:** This model provides the best balance of accuracy and features for general-purpose document parsing. It handles complex layouts, mixed content (text + tables + figures), and is trained on millions of real business documents. The `prebuilt-read` model is faster but does not extract tables.

**Supported document formats:** PDF, DOCX, XLSX, PPTX, HTML, and image formats (JPG, PNG, BMP, TIFF, HEIF)

**Terraform module:** `infra/modules/document_intelligence/`

**Cost:**
- Pages 0–500 per month: Free
- Pages 501–1,000,000: $1.50 per 1,000 pages
- Custom models (not used here): Additional pricing

**Official docs:**
- [Document Intelligence overview](https://learn.microsoft.com/azure/ai-services/document-intelligence/)
- [prebuilt-layout model](https://learn.microsoft.com/azure/ai-services/document-intelligence/concept-layout)
- [Supported document types](https://learn.microsoft.com/azure/ai-services/document-intelligence/concept-model-overview)

---

### Azure Blob Storage

**What it does in this project:**
- Stores the original uploaded documents (PDF, Word, etc.) in the `documents` container
- Stores extracted figure images in the `document-images` container (used when `USE_MULTIMODAL=true`)
- The `source_url` field in the search index points to these blobs — the `/content/{filename}` API endpoint proxies access since the container is private
- Used by `ingestion/blob_manager.py`

**SKU deployed:** Standard LRS (Locally Redundant Storage)

**Why Standard LRS:** LRS replicates data 3 times within a single data centre. For a document store that can be re-ingested from source if needed, LRS is the right cost/durability tradeoff. ZRS or GRS would be used for critical data that cannot be reconstructed.

**Container access:** Both containers are set to `private` — no public access. All blob access goes through the FastAPI backend via managed identity.

**Terraform module:** `infra/modules/storage/`

**Cost:**
- ~$0.018 per GB/month for first 50 TB (LRS)
- Write operations: $0.05 per 10,000 operations
- Read operations: $0.004 per 10,000 operations

**Official docs:**
- [Azure Blob Storage overview](https://learn.microsoft.com/azure/storage/blobs/storage-blobs-introduction)
- [Redundancy options](https://learn.microsoft.com/azure/storage/common/storage-redundancy)
- [Access tiers](https://learn.microsoft.com/azure/storage/blobs/access-tiers-overview)

---

### Azure Container Registry (ACR)

**What it does in this project:**
- Stores the Docker images built by the CI/CD pipeline
- Two repositories: `backend` (web app) and `ingestion-job` (event-driven worker)
- Container Apps pull images from ACR using the managed identity (not admin credentials)
- Images are tagged with both `:latest` and `:{git-sha}` for rollback capability

**SKU deployed:** Basic

**Why Basic:** The Basic tier supports managed identity authentication, which is the only feature needed here. Standard and Premium add geo-replication, content trust, and higher throughput — not needed for this use case.

**Admin credentials disabled:** `admin_enabled = false` in the Terraform module. All image pulls use the managed identity via `AcrPull` role assignment.

**Terraform module:** `infra/modules/container_registry/`

**Cost:**
- Basic: ~$5/month flat fee + $0.003 per GB storage

**Official docs:**
- [Azure Container Registry overview](https://learn.microsoft.com/azure/container-registry/)
- [Service tiers](https://learn.microsoft.com/azure/container-registry/container-registry-skus)
- [Authenticate with managed identity](https://learn.microsoft.com/azure/container-registry/container-registry-authentication-managed-identity)

---

### Azure Container Apps

**What it does in this project:**
- Hosts the FastAPI backend + React frontend as a single containerised application
- The `Dockerfile` multi-stage build produces one image containing both the compiled React frontend (static files) and the Python backend
- The backend serves the React build from the `/static` folder at runtime

**SKU / Plan:** Consumption plan (serverless)

**Why Container Apps over App Service:**
- Scales to zero when idle — no cost when not receiving requests
- Better fit for event-driven architecture (the ingestion job uses Container Apps Jobs from the same environment)
- Native KEDA support for event-driven scaling
- One Container Apps Environment is shared between the web app and the ingestion job

**Ingress:** External (public HTTPS), target port 8000

**Terraform module:** `infra/modules/container_apps/`

**Cost:** Pay per vCPU-second and GB-second of memory consumed. Scales to zero outside active hours. For development, cost is typically pennies per day.

**Official docs:**
- [Azure Container Apps overview](https://learn.microsoft.com/azure/container-apps/overview)
- [Billing model](https://learn.microsoft.com/azure/container-apps/billing)
- [Compare with App Service](https://learn.microsoft.com/azure/container-apps/compare-options)

---

### Azure Monitor: Log Analytics + Application Insights

**What it does in this project:**
- **Log Analytics Workspace:** Central log store. All Container App logs and Application Insights data are stored here.
- **Application Insights:** Application performance monitoring. When `USE_APPLICATION_INSIGHTS=true`, custom RAG metrics are emitted via OpenTelemetry: `rag.prompt_tokens`, `rag.completion_tokens`, `rag.chunks_retrieved`, `rag.reranker_score_avg`, `rag.estimated_cost_usd`.

**Why workspace-based Application Insights:** The workspace-based model (connecting App Insights to a Log Analytics Workspace) is the current recommended approach. Classic Application Insights (without a workspace) is being retired.

**Terraform module:** `infra/modules/monitoring/`

**Cost:**
- Log Analytics: $2.30 per GB ingested (after 5 GB free/month)
- Application Insights: Same billing — data is stored in Log Analytics
- For development, costs are typically under $1/month

**Official docs:**
- [Application Insights overview](https://learn.microsoft.com/azure/azure-monitor/app/app-insights-overview)
- [Log Analytics overview](https://learn.microsoft.com/azure/azure-monitor/logs/log-analytics-overview)
- [OpenTelemetry for Python](https://learn.microsoft.com/azure/azure-monitor/app/opentelemetry-enable?tabs=python)

---

## Event-Driven Ingestion Services

### Azure Event Grid

**What it does in this project:**
- Detects when a new file is uploaded to the `documents` Blob Storage container
- Fires a `Microsoft.Storage.BlobCreated` event immediately after the upload completes
- Delivers the event (as JSON) to the Storage Queue `ingestion-events`

**Topic type:** Azure Blob Storage (system topic — no separate Event Grid resource needed)

**Subject filter:** `/blobServices/default/containers/documents/` — only fires for blobs in the `documents` container, not `document-images`

**Terraform resource:** `azurerm_eventgrid_event_subscription` in `infra/modules/ingestion_job/main.tf`

**Cost:** First 100,000 operations/month: Free. $0.60 per 1M operations after that.

**Official docs:**
- [Event Grid overview](https://learn.microsoft.com/azure/event-grid/overview)
- [Blob Storage events](https://learn.microsoft.com/azure/event-grid/event-schema-blob-storage)
- [Event subscriptions](https://learn.microsoft.com/azure/event-grid/subscribe-through-portal)

---

### Azure Storage Queue

**What it does in this project:**
- Acts as the delivery destination for Event Grid events
- The `ingestion-events` queue holds one message per blob upload
- KEDA (inside Container Apps) polls this queue every 30 seconds
- When messages appear, KEDA starts Container Apps Job instances (one per message)

**Queue name:** `ingestion-events`

**Why Storage Queue over Service Bus:** Storage Queue is simpler, cheaper, and fully integrated with both Event Grid (as a delivery endpoint) and KEDA (as a scaler trigger). Service Bus adds features like dead-lettering and sessions that are not needed here.

**Terraform resource:** `azurerm_storage_queue` in `infra/modules/ingestion_job/main.tf`

**Note:** The Storage Queue is part of the existing Storage Account — no additional service is created.

**Cost:** First 2 billion operations/month: $0.004 per 10,000 operations. Essentially free at document ingestion volumes.

**Official docs:**
- [Storage Queue overview](https://learn.microsoft.com/azure/storage/queues/storage-queues-introduction)
- [KEDA azure-queue scaler](https://keda.sh/docs/2.14/scalers/azure-storage-queue/)

---

### Azure Container Apps Jobs (Ingestion Worker)

**What it does in this project:**
- Runs `ingestion/job_runner.py` as a one-shot container each time a document arrives
- The job reads one message from the Storage Queue, processes the document, and exits
- KEDA triggers a new job instance per queue message — up to 10 in parallel
- Uses the same Docker image (`ingestion-job`) as a separate, simpler build (Python only, no React)

**Trigger type:** Event-driven via KEDA `azure-queue` scaler

**Scale:** Min 0, Max 10 concurrent instances. Scales to zero when the queue is empty — zero cost when idle.

**Timeout:** 1800 seconds (30 minutes) per job instance — sufficient for large documents that take several minutes to process through Document Intelligence and embedding generation.

**Terraform resource:** `azurerm_container_app_job` in `infra/modules/ingestion_job/main.tf`

**Cost:** Same consumption billing as Container Apps — pay per vCPU-second and memory-second while the job runs.

**Official docs:**
- [Container Apps Jobs overview](https://learn.microsoft.com/azure/container-apps/jobs)
- [Event-driven jobs](https://learn.microsoft.com/azure/container-apps/tutorial-event-driven-jobs)

---

## Optional Services

### Azure Cosmos DB (USE_CHAT_HISTORY_COSMOS)

**What it does in this project:**
- Stores conversation history per `session_id`
- Each item in the container represents one conversation turn (user message + assistant response)
- Partitioned by `session_id` for fast per-session queries
- Used by `chat_history/cosmos.py`

**Configuration:**
- Account type: GlobalDocumentDB (SQL API)
- Capability: `EnableServerless` — no provisioned capacity, pay per request
- Consistency level: Session (reads always reflect writes from the same session)

**Why Serverless:** Serverless billing is ideal for variable, unpredictable workloads. For a development or low-volume production deployment, you pay only for the requests made — no minimum monthly cost. Provisioned throughput (RUs) is better for high-volume, predictable workloads.

**Data-plane RBAC:** The managed identity needs the `Cosmos DB Built-in Data Contributor` role. This is a Cosmos-specific RBAC role (not Azure RBAC) assigned via `azurerm_cosmosdb_sql_role_assignment` in `infra/main.tf`.

**Terraform module:** `infra/modules/cosmos/`

**Cost:** ~$0.25 per million read request units, $1.25 per million write request units (serverless). Very low for development use.

**Official docs:**
- [Cosmos DB overview](https://learn.microsoft.com/azure/cosmos-db/introduction)
- [Serverless capacity mode](https://learn.microsoft.com/azure/cosmos-db/serverless)
- [RBAC for data plane](https://learn.microsoft.com/azure/cosmos-db/how-to-setup-rbac)

---

### Azure Table Storage (Status Tracking + Feedback)

**What it does in this project:**
- `ingstatus` table: tracks ingestion status per document (pending → processing → completed/failed)
- `ragfeedback` table: stores user thumbs-up/down ratings on assistant responses
- Used by `ingestion/status_store.py` and `ingestion/feedback_store.py`

**Why Table Storage instead of Cosmos DB:**
- Table Storage is part of the existing Azure Storage Account — no additional service
- Key-value queries by PartitionKey + RowKey are fast and cheap
- No complex queries needed for status or feedback tracking

**Note:** Tables are created automatically by `ensure_table()` in each store class on first application startup. No Terraform configuration needed for the tables themselves.

**Cost:** $0.065 per GB/month storage + $0.00036 per 10,000 transactions. Effectively free at these volumes.

**Official docs:**
- [Azure Table Storage overview](https://learn.microsoft.com/azure/storage/tables/table-storage-overview)
- [Table Storage vs Cosmos DB Table API](https://learn.microsoft.com/azure/cosmos-db/table/introduction)

---

### Azure Content Understanding (USE_MULTIMODAL)

**What it does in this project:**
- Receives figure images cropped from documents
- Generates natural-language descriptions: "A bar chart showing quarterly revenue growth..."
- Descriptions are appended to page content as `[Figure: ...]` so figures become searchable
- Used by `ingestion/figure_processor.py` with the `prebuilt-documentFigureDescription` analyzer

**API version:** `2024-12-01-preview`

**Why Content Understanding instead of Azure AI Vision:**
Azure AI Vision (Computer Vision v3.x) is retiring in September 2026. Azure Content Understanding is the current-generation replacement — it uses generative AI for descriptions and supports text, images, audio, and video in a unified API.

**Terraform module:** `infra/modules/ai_foundry/` contains Content Understanding as part of the AI Foundry stack. For standalone use, create an AI Services resource.

**Cost:** Depends on the analyzer and content type. Check the [Content Understanding pricing](https://azure.microsoft.com/pricing/details/ai-services/content-understanding/).

**Official docs:**
- [Azure Content Understanding overview](https://learn.microsoft.com/azure/ai-services/content-understanding/)
- [Document figure description](https://learn.microsoft.com/azure/ai-services/content-understanding/document)
- [Content Understanding API reference](https://learn.microsoft.com/azure/ai-services/content-understanding/reference)

---

### Azure AI Content Safety (USE_CONTENT_SAFETY)

**What it does in this project:**
- Screens every user message (Gate 1) and every assembled GPT response (Gate 2) across four harm categories: Hate, Self-Harm, Sexual, and Violence
- Returns a severity score (0–6) per category; requests are blocked if any category meets or exceeds `CONTENT_SAFETY_BLOCK_THRESHOLD` (default: 4)
- Used by `core/content_safety.py` via the async `ContentSafetyClient` from the `azure-ai-contentsafety` SDK
- Client is initialised in `core/azure_clients.py` lifespan and stored as `app.state.content_safety_client`

**SKU deployed:** `S0` (Standard)

**Why the async client:** The async `azure.ai.contentsafety.aio.ContentSafetyClient` is used so the safety check does not block the event loop. Blocking the event loop during a network call would stall all other in-flight requests on the same uvicorn worker.

**Fail-open behaviour (default):** If the Content Safety API is unreachable (outage, network error), the request is allowed through with a warning logged. This prevents a Content Safety outage from taking down the chat service. Set `CONTENT_SAFETY_FAIL_OPEN=false` for fail-closed behaviour where service errors block the request.

**Terraform module:** `infra/modules/content_safety/`

**Managed identity access:** The Container App's managed identity is granted the `Cognitive Services User` role on the Content Safety resource via `azurerm_role_assignment` in `infra/main.tf`. No API key is used.

**Cost:**
- S0: $1 per 1,000 text records analysed
- Each Gate 1 + Gate 2 check counts as 2 records per chat request
- At 1,000 chat requests/month: ~$2/month

**Official docs:**
- [Azure AI Content Safety overview](https://learn.microsoft.com/azure/ai-services/content-safety/overview)
- [Text moderation](https://learn.microsoft.com/azure/ai-services/content-safety/quickstart-text)
- [Harm categories](https://learn.microsoft.com/azure/ai-services/content-safety/concepts/harm-categories)
- [Severity levels](https://learn.microsoft.com/azure/ai-services/content-safety/concepts/harm-categories#severity-levels)

---

### Azure Speech Service (USE_SPEECH_OUTPUT)

**What it does in this project:**
- Converts text to MP3 audio (Text-to-Speech)
- Called by `api/speech.py` via the TTS REST API
- Uses Azure Neural TTS voices (e.g., `en-US-JennyNeural`)
- Authenticated with Bearer token (managed identity) — no API key needed

**Terraform module:** `infra/modules/speech/`

**Authentication flow:** The speech endpoint uses a two-step token exchange:
1. AAD token acquired via `DefaultAzureCredential` (cached ~55 min at app level)
2. Speech token acquired via `issueToken` endpoint using the custom domain URL (cached ~9 min)
3. TTS REST API called with the Speech token

**Performance:** Tokens are pre-warmed at startup and cached at the app level. A persistent `httpx.AsyncClient` reuses TCP/TLS connections. After initial warm-up, speech requests complete in 2-4 seconds.

**Required settings:**
```bash
USE_SPEECH_OUTPUT=true
AZURE_SPEECH_REGION=eastus2
AZURE_SPEECH_RESOURCE_ID=/subscriptions/.../providers/Microsoft.CognitiveServices/accounts/<speech-resource-name>
```

**Cost:** Free tier: 500,000 characters/month Neural TTS. Standard: $16 per 1M characters Neural TTS.

**Official docs:**
- [Speech Service overview](https://learn.microsoft.com/azure/ai-services/speech-service/)
- [Text-to-speech overview](https://learn.microsoft.com/azure/ai-services/speech-service/text-to-speech)
- [TTS REST API](https://learn.microsoft.com/azure/ai-services/speech-service/rest-text-to-speech)
- [Neural TTS voice gallery](https://learn.microsoft.com/azure/ai-services/speech-service/language-support?tabs=tts)

---

### Azure Cache for Redis (USE_REDIS_RATE_LIMIT)

**What it does in this project:**
- Provides a shared counter store for per-user rate limiting across all Container App replicas
- Without Redis, each replica tracks its own in-process counters independently — a user can exceed the configured limit by having requests land on different replicas
- With Redis, all replicas read from and write to the same counter per user — the limit is exact regardless of replica count

**When to enable:** Any deployment where Container Apps auto-scaling is active or where the replica count is set above 1. At a single replica, in-process counters are equivalent.

**Terraform module:** `infra/modules/redis/`

**Tier:** Basic C0 (250 MB, no SLA, no replication). Rate-limit counter data is small (a few KB) and ephemeral — the cheapest tier is appropriate. If the Redis instance goes down, the app falls back to per-process counters automatically (the error is logged but does not block requests).

**Authentication:** Access key stored as a Container App secret (`redis-url`). The connection URL uses the `rediss://` scheme (TLS, port 6380).

**Enable with:**
```hcl
# terraform.tfvars
use_redis_rate_limit = true
```

**Cost:** ~$16/month (Basic C0, Azure Cache for Redis)

**Official docs:**
- [Azure Cache for Redis overview](https://learn.microsoft.com/azure/azure-cache-for-redis/cache-overview)
- [slowapi Redis storage backend](https://slowapi.readthedocs.io/en/latest/)

---

### Azure AI Foundry (USE_AI_PROJECT)

**What it does in this project:**
- Provides the `AdversarialSimulator` for automated safety evaluation
- The simulator generates AI-crafted attack prompts and sends them to the live endpoint
- Results are scored by `ContentSafetyEvaluator`, `ProtectedMaterialEvaluator`, `CodeVulnerabilityEvaluator`
- Used by `evals/safety_evaluate.py --mode adversarial`

**Resources created:**
1. **Key Vault** (Standard tier): Required by AI Foundry Hub for secret management
2. **AI Foundry Hub** (`azurerm_ai_foundry`): Parent workspace, linked to the existing Storage Account and App Insights
3. **AI Foundry Project** (`azurerm_ai_foundry_project`): Child project where evaluations run, inherits all Hub connections
4. **OpenAI connection** (`azapi_resource` — `conn-openai`): Registers the Azure OpenAI deployment as a named connection on the Hub using AAD (managed identity) auth. This makes the deployment visible in the AI Foundry portal under Hub connections and allows SDK workflows to auto-discover the endpoint without relying on env vars. `azurerm` 4.x has no native resource for Hub connections, so the `azapi` provider is used to call the Azure ML Workspace connections REST API directly.

**Why Key Vault is required:** Azure AI Foundry Hub requires Key Vault for storing service credentials internally. This is a mandatory dependency even when using managed identity for everything else.

**Why `azapi` for the connection:** `azurerm` wraps the most common Azure resource types but lags behind new API surfaces. `azapi` fills that gap — it sends raw JSON to any Azure REST endpoint and is maintained by the same HashiCorp/Azure team. The connection resource is the only place `azapi` is used in this project.

**How the connection is consumed:** Both `evals/safety_evaluate.py` and `evals/evaluate.py` call `AIProjectClient.connections.get("conn-openai")` at startup to resolve the OpenAI endpoint. This is the production-recommended pattern for evaluation tooling — the Hub is the single source of truth, so when the registered connection changes, every downstream eval picks it up automatically without env-var or workflow updates. `evaluate.py` keeps an `AZURE_OPENAI_ENDPOINT` env-var fallback so the script remains usable in minimal setups where `use_ai_project=false`. The main RAG application continues to use env-var injection (see `core/azure_clients.py`) because customer-facing services should not introduce a startup dependency on AI Foundry availability.

**Terraform module:** `infra/modules/ai_foundry/`

**Enable with:**
```hcl
# terraform.tfvars
use_ai_project = true
```

**Cost:**
- AI Foundry itself: No additional charge
- Key Vault Standard: ~$0.04 per 10,000 operations
- Evaluation costs: Token costs for the evaluator judge model (GPT-5.1)

**Official docs:**
- [Azure AI Foundry overview](https://learn.microsoft.com/azure/ai-studio/what-is-ai-studio)
- [AI Foundry projects](https://learn.microsoft.com/azure/ai-studio/how-to/create-projects)
- [AdversarialSimulator](https://learn.microsoft.com/azure/ai-studio/how-to/develop/simulator-interaction-data)

---

## Service Dependencies Map

```
Azure OpenAI ─────────────────────────────────────────────────────┐
  (gpt-5.1 + text-embedding-3-large)                              │
                                                                   ▼
Azure Document Intelligence                         Azure AI Search
  (prebuilt-layout)          ──→  ingestion  ──→   (documents index)
                                  pipeline          (rag-cache index*)
Azure Blob Storage ─────────────────────────────────────┤
  (documents + document-images)                          │
                                                         ▼
Azure Storage Queue  ←──  Event Grid  ←── BlobCreated    │
    │                                                     │
    ▼                                                     │
Container Apps Job                                        │
  (job_runner.py)                                         │
                                                          ▼
                               FastAPI ←───────── /chat/stream
                               (Container Apps)       RAG pipeline
                                    │
                          ┌─────────┼────────────┐
                          ▼         ▼             ▼
                   Rate Limiter  Content      Semantic Cache
                   (slowapi)     Safety*      (rag-cache*)
                                 (Gate 1 +
                                  Gate 2)

Optional services (marked *):
  Azure AI Content Safety  → dual-gate input/output filtering
  rag-cache index          → semantic response cache (same AI Search, no extra cost)
  Azure Cache for Redis    → shared rate-limit counters across replicas
  Cosmos DB                → conversation history
  Table Storage            → ingestion status + feedback (part of Storage Account)
  ingestion-failed queue   → dead-letter queue for failed ingestion jobs
  Content Understanding    → figure descriptions
  Speech Service           → text-to-speech
  AI Foundry               → adversarial safety evaluation
  VNet + Private Endpoints → network isolation for OpenAI, Search, Storage
  Diagnostic Settings      → platform logs from OpenAI, Search, Storage → Log Analytics
  Azure Monitor Alerts     → action group + 6 metric alerts on failure conditions
```

---

### Azure Monitor (alerts)

**What it does in this project:**

- Watches metrics from Cosmos, AI Search, OpenAI, Container App, and Storage for failure conditions
- Routes alerts through one shared Action Group to email recipients and/or an optional webhook (Slack, Teams, PagerDuty)
- Sits on top of the same diagnostic settings that already ship logs to Log Analytics — alerts evaluate Azure-native metrics, not Log Analytics queries, so there is no per-evaluation cost

**Resources created:**

1. **Action Group** (`azurerm_monitor_action_group`): the destination — fan-outs to all configured email recipients and the webhook URL when an alert fires
2. **Six Metric Alerts** (`azurerm_monitor_metric_alert`):
   - Cosmos 429 throttling
   - AI Search query throttling percentage
   - Azure OpenAI 5xx errors
   - Container App replica restart spikes
   - Container App HTTP 5xx response rate
   - Storage queue depth (catches ingestion DLQ accumulation)

Each alert is conditional on its target resource ID being non-empty, so disabled feature-flagged services (Cosmos when `use_chat_history_cosmos=false`) simply skip alert creation.

**Terraform module:** `infra/modules/alerts/`

**Cost:** Metric alerts cost ~$0.10 per alert per month (for the standard 1-minute evaluation rate). With 6 alerts, this is ~$0.60/month. Email notifications are free; webhook notifications are free.

---

## Monthly Cost Estimate

### Minimum (core services only, low usage)

| Service | Cost |
|---------|------|
| Azure AI Search Standard | ~$245 |
| Azure OpenAI (per token) | Variable — ~$5 for moderate dev use |
| Document Intelligence | ~$0 (< 500 pages/month free) |
| Blob Storage | ~$0.05 |
| Container Registry Basic | ~$5 |
| Container Apps (usage-based) | ~$1-5 |
| Log Analytics | ~$0 (< 5 GB/month free) |
| **Total** | **~$256/month** |

### Production Additions (opt-in)

| Service | Cost |
|---------|------|
| Private Endpoints (3×) | ~$21/month |
| Storage ZRS (vs LRS) | ~$0 additional (same tier) |
| Container Registry Standard (vs Basic) | ~$15 additional |
| Diagnostic Settings | Log Analytics ingestion costs (volume-dependent) |

### With optional features

| Additional Service | Additional Cost |
|-------------------|----------------|
| Cosmos DB (serverless) | ~$1-5 |
| Azure AI Content Safety (S0) | ~$2 per 1,000 chat requests |
| AI Foundry (evaluations) | ~$2-5 per full audit |
| Speech Service | ~$0 (500K chars free) |
| Semantic cache (rag-cache index) | $0 — uses existing AI Search service |
| Azure Cache for Redis (Basic C0) | ~$16/month — distributed rate limiting across replicas |

**Cost-saving tip:** Destroy resources between sessions (`terraform destroy` takes 5 minutes, `terraform apply` takes 15 minutes). The Azure AI Search Standard tier ($245/month = ~$0.34/hour) is the dominant cost. Running it for 8 hours of active development = ~$2.72.

**Content Safety cost note:** Content Safety charges per text record analysed. Each chat request triggers up to 2 checks (Gate 1 input + Gate 2 output). At low volume (< 500 requests/month) the cost is under $1. The free tier for Content Safety provides 5,000 text records per month on F0 — sufficient for development and testing. Switch to S0 for production.
