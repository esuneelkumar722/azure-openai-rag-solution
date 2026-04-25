# Azure OpenAI RAG Solution

A production-grade, enterprise-ready Retrieval-Augmented Generation (RAG) application built on Azure. Designed as a portfolio project demonstrating end-to-end AI engineering skills — from document ingestion to streaming chat responses, with enterprise features including authentication, per-user access control, and observability.

> **Live demo:** Deploy in ~15 minutes with `terraform apply` → `python prepdocs.py` → open the URL.

---

## Architecture

```mermaid
graph TB
    subgraph Frontend["Frontend — React 19 + TypeScript + Fluent UI"]
        UI[Chat UI\nstreaming NDJSON]
        LB[Login Button\nMSAL optional]
    end

    subgraph Backend["Backend — Python 3.12 + FastAPI"]
        CHAT[POST /chat/stream]
        UPLOAD[POST /upload]
        CONTENT[GET /content/filename]
        HISTORY[GET /history/session]
        CONFIG[GET /config\nfeature flags]
    end

    subgraph RAG["RAG Pipeline"]
        QR[Query Rewriter\nJinja2 + GPT-4o]
        RET[Retriever\nHybrid BM25 + Vector\nSemantic Ranker]
        GEN[Generator\nGPT-4o streaming]
    end

    subgraph Ingestion["Ingestion Pipeline — prepdocs.py / upload"]
        DI[Azure Document\nIntelligence v4\nPDF Word Excel PPTX]
        CHUNK[Token-aware\nChunker\n512 tokens 50 overlap]
        EMBED[Azure OpenAI\ntext-embedding-3-large\n3072 dims]
        IDX[Azure AI Search\nIndexer]
    end

    subgraph Azure["Azure Services"]
        OAI[Azure OpenAI\ngpt-4o]
        SEARCH[Azure AI Search\nStandard S1\nHybrid + Semantic]
        BLOB[Azure Blob Storage\nDocuments + Images]
        DOCINT[Azure Document\nIntelligence]
        COSMOS[Azure Cosmos DB\nChat History optional]
        ACR[Azure Container\nRegistry]
        CA[Azure Container\nApps]
        MI[Managed Identity\nNo secrets]
        APPI[Application Insights\nOpenTelemetry]
    end

    UI -->|NDJSON stream| CHAT
    CHAT --> QR --> RET --> GEN
    RET -->|Hybrid search| SEARCH
    GEN -->|GPT-4o| OAI
    CHAT -->|Save turn optional| COSMOS
    CONTENT -->|Stream private blob| BLOB

    DI --> CHUNK --> EMBED --> IDX
    IDX --> SEARCH
    EMBED --> OAI
    DI --> DOCINT
    IDX --> BLOB

    Backend -->|Managed Identity| MI
    MI --> OAI & SEARCH & BLOB & DOCINT & COSMOS

    CA --> Backend
    ACR --> CA
    APPI -.->|Traces| Backend
```

---

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Backend | Python 3.12 · FastAPI · Pydantic v2 · Uvicorn |
| Frontend | React 19 · TypeScript · Vite · Fluent UI v9 |
| LLM | Azure OpenAI — GPT-4o (`2024-11-20`) |
| Embeddings | Azure OpenAI — text-embedding-3-large (3072 dims) |
| Search | Azure AI Search — Hybrid BM25 + Vector + Semantic Ranker |
| Document parsing | Azure Document Intelligence v4 — `prebuilt-layout` |
| Image understanding | Azure Content Understanding *(feature-flagged)* |
| Chat history | Azure Cosmos DB — Serverless *(feature-flagged)* |
| Authentication | Microsoft Entra ID + MSAL *(feature-flagged)* |
| Observability | Azure Application Insights + OpenTelemetry |
| Infrastructure | Terraform — modular, one module per Azure service |
| Containers | Docker → Azure Container Registry → Azure Container Apps |

---

## Feature Flags

Every optional feature is off by default and enabled with a single environment variable. No code changes needed.

| Flag | Default | What it enables |
|------|---------|----------------|
| `USE_VECTORS` | `true` | Vector embeddings in search |
| `USE_SEMANTIC_RANKER` | `true` | Semantic re-ranking of results |
| `USE_QUERY_REWRITING` | `true` | Rewrites follow-up questions before search |
| `USE_AUTHENTICATION` | `false` | Entra ID login via MSAL |
| `ENFORCE_ACCESS_CONTROL` | `false` | Per-user document privacy (requires auth) |
| `USE_USER_UPLOAD` | `false` | Upload documents through the UI |
| `USE_CHAT_HISTORY_COSMOS` | `false` | Persist conversations to Cosmos DB |
| `USE_MULTIMODAL` | `false` | Image/figure extraction via Content Understanding |
| `USE_SPEECH_INPUT` | `false` | Browser microphone input |
| `USE_SPEECH_OUTPUT` | `false` | Azure Speech text-to-speech |
| `USE_APPLICATION_INSIGHTS` | `true` | OpenTelemetry tracing to App Insights |
| `USE_LANGUAGE_PICKER` | `false` | Multi-language UI |

---

## Prerequisites

- [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli) — `az login`
- [Terraform](https://developer.hashicorp.com/terraform/install) ≥ 1.9
- Python 3.12
- Node.js 22

---

## Quick Start

### 1. Deploy Azure Infrastructure

```bash
cd infra

# Create terraform.tfvars with your Azure AD object ID
# (grants your az login the same RBAC roles as the Container App)
cat > terraform.tfvars <<EOF
user_object_id = "$(az ad signed-in-user show --query id -o tsv)"
EOF

terraform init
terraform apply
```

### 2. Configure Environment

```bash
# Copy the sample and fill in values from Terraform outputs
cp .env.sample .env

# Auto-fill from Terraform outputs
terraform output -json | python3 -c "
import json, sys
data = json.load(sys.stdin)
mapping = {
    'AZURE_OPENAI_ENDPOINT': 'openai_endpoint',
    'AZURE_SEARCH_ENDPOINT': 'search_endpoint',
    'AZURE_STORAGE_ACCOUNT': 'storage_account_name',
    'AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT': 'document_intelligence_endpoint',
    'APPLICATIONINSIGHTS_CONNECTION_STRING': 'app_insights_connection_string',
}
for env_key, tf_key in mapping.items():
    if tf_key in data:
        print(f'{env_key}={data[tf_key][\"value\"]}')
" >> .env
```

### 3. Ingest Documents

```bash
cd app/backend
pip install -e "../../.[cosmos]"

# Ingest all PDFs in the data/ folder
python prepdocs.py --dir ../../data/

# Or a single file
python prepdocs.py --file path/to/document.pdf
```

### 4. Run Locally

```bash
# Terminal 1 — Backend (http://localhost:8000)
cd app/backend
python main.py

# Terminal 2 — Frontend (http://localhost:5173)
cd app/frontend
npm install && npm run dev
```

### 5. Deploy to Azure Container Apps

```bash
# Build image directly in ACR (no local Docker required)
az acr build \
  --registry $(terraform -chdir=infra output -raw container_registry_server | cut -d. -f1) \
  --image backend:latest \
  --file app/backend/Dockerfile \
  .

# Update the Container App to use the new image
REGISTRY=$(terraform -chdir=infra output -raw container_registry_server)
az containerapp update \
  --name ca-aoairag-dev \
  --resource-group rg-aoairag-dev \
  --image "$REGISTRY/backend:latest"
```

---

## Project Structure

```
azure-openai-rag-solution/
├── app/
│   ├── backend/
│   │   ├── api/            # FastAPI route handlers
│   │   │   ├── auth.py     # GET /auth_setup — MSAL config
│   │   │   ├── chat.py     # POST /chat/stream — RAG streaming
│   │   │   ├── content.py  # GET /content/{file} — serve documents
│   │   │   ├── history.py  # GET/DELETE /history/{session}
│   │   │   └── upload.py   # POST /upload — ingest user files
│   │   ├── chat_history/
│   │   │   └── cosmos.py   # Cosmos DB conversation store
│   │   ├── core/
│   │   │   ├── authentication.py  # Entra ID JWT validation
│   │   │   ├── azure_clients.py   # Lifespan — client initialisation
│   │   │   └── config.py          # Pydantic Settings + feature flags
│   │   ├── ingestion/
│   │   │   ├── blob_manager.py      # Blob Storage upload/download
│   │   │   ├── chunker.py           # Token-aware text splitting
│   │   │   ├── document_parser.py   # Document Intelligence wrapper
│   │   │   ├── embedder.py          # Batched embeddings with retry
│   │   │   ├── figure_processor.py  # Content Understanding for images
│   │   │   ├── indexer.py           # AI Search index + upsert
│   │   │   └── pipeline.py          # Ingestion orchestrator
│   │   ├── models/
│   │   │   ├── chat.py    # Request/response + stream chunk types
│   │   │   └── search.py  # SearchResult + IndexFields constants
│   │   ├── rag/
│   │   │   ├── approach.py       # RAG pipeline orchestrator
│   │   │   ├── prompts/          # Jinja2 templates
│   │   │   ├── query_rewriter.py # Multi-turn query rewriting
│   │   │   └── retriever.py      # Hybrid search + ACL filter
│   │   ├── Dockerfile    # Multi-stage: Node (frontend) + Python
│   │   ├── app.py        # FastAPI factory
│   │   ├── main.py       # Uvicorn entry point
│   │   └── prepdocs.py   # Document ingestion CLI
│   └── frontend/
│       └── src/
│           ├── api/        # HTTP client + TypeScript models
│           ├── auth/       # MSAL configuration
│           ├── components/ # LoginButton, CitationCard
│           └── pages/      # Chat streaming UI
├── evals/
│   ├── evaluate.py         # Azure AI Evaluation SDK runner
│   └── ground_truth.jsonl  # Ground truth Q&A pairs
├── infra/
│   ├── modules/            # One Terraform module per Azure service
│   │   ├── container_apps/
│   │   ├── container_registry/
│   │   ├── cosmos/
│   │   ├── document_intelligence/
│   │   ├── monitoring/
│   │   ├── openai/
│   │   ├── search/
│   │   └── storage/
│   ├── main.tf                    # Resources + RBAC assignments
│   ├── variables-feature-flags.tf # One variable per feature flag
│   └── locals-app-env.tf          # Maps Terraform outputs → app env vars
├── tests/
│   ├── unit/        # Chunker, parser, config tests (no Azure needed)
│   └── integration/ # /chat/stream contract tests with mocked Azure
├── data/            # Sample documents for ingestion
├── .env.sample      # All environment variables documented
└── docker-compose.yml
```

---

## Running Tests

```bash
# Unit tests (no Azure subscription required)
pytest tests/unit -v

# Integration tests (mocked Azure clients)
pytest tests/integration -v

# All tests with coverage
pytest --cov=app/backend --cov-report=term-missing
```

---

## Running the Evaluation

```bash
pip install "azure-ai-evaluation>=1.0.0"

# Start the backend first, then:
python evals/evaluate.py \
  --endpoint http://localhost:8000 \
  --azure-openai-endpoint $AZURE_OPENAI_ENDPOINT
```

Scores each answer against the ground truth using:
- **Groundedness** — does the answer stick to the retrieved sources?
- **Relevance** — does the answer address the question?

---

## Enabling Authentication (Entra ID)

Authentication is off by default. To enable it on your own Azure subscription:

1. Create two app registrations in Azure Entra ID:
   - **Frontend app** — SPA, redirect URI: `https://<your-app-url>`
   - **Backend app** — expose API with scope `access_as_user`

2. Update `terraform.tfvars`:
   ```hcl
   use_authentication    = true
   enforce_access_control = true   # optional: per-user document privacy
   azure_client_app_id  = "<frontend-app-client-id>"
   azure_server_app_id  = "<backend-app-client-id>"
   azure_tenant_id      = "<your-tenant-id>"
   ```

3. `terraform apply` — the Container App is automatically updated with the new env vars.

---

## Teardown

```bash
cd infra
terraform destroy
```

All resources are in a single resource group (`rg-aoairag-dev`). Destroy takes ~5 minutes.

---

## Key Design Decisions

| Decision | Why |
|----------|-----|
| Azure Document Intelligence only — no local parsers | One code path, cloud-native, handles PDF/Word/Excel/PPTX identically |
| `DefaultAzureCredential` everywhere — no API keys | Managed Identity in prod, `az login` in dev. Zero secrets in code |
| Hybrid search (BM25 + vector + semantic ranker) | Better precision than any single method alone |
| 512-token chunks, 50-token overlap (tiktoken cl100k_base) | Matches text-embedding-3-large tokenizer exactly |
| Stable chunk IDs (MD5 of filename + index) | Re-ingesting a document upserts existing chunks — no duplicates |
| Azure Content Understanding (not Azure AI Vision) | AI Vision retires September 2026 |
| Azure AI Evaluation SDK (not Prompt Flow) | Prompt Flow retired April 2026 |
| GPT-4o model name as env var | One-line swap when GPT-4o retires September 2026 |
| Feature flags via Pydantic Settings | No code changes to enable/disable features — toggle in `.env` or `terraform.tfvars` |
