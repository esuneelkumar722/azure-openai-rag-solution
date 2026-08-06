# knowledge-retrieval-platform old Name: Azure OpenAI RAG Solution

**Ask questions in plain English. Get answers grounded in your documents.**

This is a production-grade enterprise Retrieval-Augmented Generation (RAG) platform built entirely on Azure. You bring your documents — PDFs, Word files, spreadsheets, presentations. The system ingests them, understands their content, and lets your team ask questions as naturally as they would to a colleague.

Unlike a simple chatbot that answers from its training data, this system **only answers from your documents**. Every response cites the exact source passages that were used. If the answer is not in your documents, the system says so instead of making something up.

---

## What This System Does

```
                    YOUR DOCUMENTS
              (PDF, Word, Excel, PowerPoint)
                           │
                           ▼
        ┌─────────────────────────────────────┐
        │         INGESTION PIPELINE          │
        │  Azure Document Intelligence v4      │
        │  → token-aware chunking             │
        │  → vector embeddings (3072 dims)    │
        │  → Azure AI Search index            │
        └─────────────────────────────────────┘
                           │
                           ▼
        ┌─────────────────────────────────────┐
        │         QUERY PIPELINE              │
        │  User: "What is our PTO policy?"    │
        │  → query rewriting (multi-turn)     │
        │  → hybrid search (keyword + vector) │
        │  → semantic re-ranking              │
        │  → GPT-5.1 generates grounded answer│
        │  → answer streams token by token    │
        └─────────────────────────────────────┘
                           │
                           ▼
        "Employees receive 15 days of PTO per year,
         accruing at 1.25 days per month [employee_handbook.pdf · 94%]"
```

---

## Architecture

```mermaid
flowchart TB
    subgraph Ingestion["Document Ingestion (4 paths)"]
        direction LR
        Upload["CLI / Upload API / Blob drop / AI Search Indexer"]
        DocIntel["Azure Document Intelligence v4\nprebuilt-layout model"]
        Chunker["Token-Aware Chunker\n512 tokens · 50-token overlap · tiktoken"]
        Embedder["Azure OpenAI Embeddings\ntext-embedding-3-large · 3072 dims"]
        Upload --> DocIntel --> Chunker --> Embedder
    end

    subgraph Index["Azure AI Search"]
        BM25["BM25 Text Search"]
        Vector["HNSW Vector Search\ncosine similarity"]
        Semantic["Semantic Ranker\nMicrosoft cross-encoder"]
        Cache["rag-cache Index\nSemantic Response Cache"]
    end

    subgraph Backend["FastAPI Backend (Azure Container Apps)"]
        RateLimit["Rate Limiter\nJWT oid bucket · 20/min per user"]
        Safety1["Content Safety Gate 1\nInput filtering · Azure AI Content Safety"]
        Embed["Query Embedding\ntext-embedding-3-large"]
        CacheLookup["Semantic Cache Lookup\ncosine similarity ≥ 0.95"]
        Rewrite["Query Rewriter\nJinja2 prompt · GPT-5.1"]
        Retriever["Hybrid Retriever\nOData ACL filter"]
        Budget["Context Budget\ntiktoken · fit sources + history"]
        Generator["GPT-5.1 Streaming\ngrounded system prompt"]
        Safety2["Content Safety Gate 2\nOutput filtering"]
        CacheStore["Cache Store\nrag-cache index write"]
    end

    Embedder --> Index
    User["User Question"] --> RateLimit --> Safety1 --> Embed
    Embed --> CacheLookup
    CacheLookup -->|"cache miss"| Rewrite --> Retriever
    CacheLookup -->|"cache hit"| Browser
    Retriever --> BM25 & Vector --> Semantic --> Budget --> Generator
    Generator --> Safety2 --> CacheStore
    Generator -->|"NDJSON stream\nthoughts → delta → citations → usage"| Browser["Browser"]
    Cache <-.->|"lookup / store"| CacheLookup & CacheStore
```

---

## Quick Start

```bash
# Clone the repository
git clone https://github.com/esuneelkumar722/azure-openai-rag-solution.git
cd azure-openai-rag-solution

# 1. Deploy all Azure infrastructure
cd infra && terraform init && terraform apply

# 2. Configure your environment
cp .env.sample .env   # fill in values from terraform output

# 3. Install Python dependencies
pip install -e ".[dev]"

# 4. Index your documents
cd app/backend && python prepdocs.py --dir ../../data/

# 5. Start the application
python main.py                              # API server on :8000
cd ../frontend && npm install && npm run dev  # UI on :5173
```

Open `http://localhost:5173` — the chat interface is ready.

→ Full walkthrough: [Getting Started](docs/getting-started.md)

---

## Features

**Core RAG:**
- Hybrid search combining BM25 keyword matching + vector semantic search (RRF fusion)
- Semantic ranker re-ranks results using Azure AI Search's cross-encoder model
- Multi-turn query rewriting preserves context across follow-up questions
- NDJSON streaming — GPT response appears token-by-token, not all at once
- Conversational shortcut: greetings (`"Hi"`, `"hello"`, `"help"`) skip the retrieval pipeline for instant responses at any point in the conversation
- Numbered citations `[1]`, `[2]` in responses — only sources actually referenced in the answer are shown

**Document Ingestion:**
- 4 ingestion paths: CLI bulk load, user upload via API, automatic event-driven (Event Grid → Container Apps Job), Azure AI Search integrated vectorization
- Azure Document Intelligence v4 handles PDF, Word, Excel, PowerPoint — tables converted to searchable text
- Ingestion status tracked in Azure Table Storage (pending → processing → completed/failed)

**Enterprise Features (all optional via feature flags):**
- Entra ID authentication with MSAL
- Document-level ACL: per-user and Azure AD group-based access control
- Cosmos DB server-side conversation history
- User feedback (thumbs up/down) stored and queryable for evaluation
- Speech TTS via Azure Neural TTS REST API
- Multimodal: figure descriptions via Azure Content Understanding

**Chat UI (production-grade):**

- True token-by-token streaming with `X-Accel-Buffering: no` (bypasses nginx / Azure Container Apps buffering)
- Spinning ring + shimmer text thinking indicator while retrieval runs
- Stop button (■) cancels in-flight stream via `AbortController`; **Retry** button shown on interrupted messages
- Full markdown rendering (bold, bullets, headings, inline code) via `react-markdown`
- Inline superscript citation links `[1]` that link directly to source documents
- Welcome screen with capability pills and starter question cards
- Scrollbar-free layout with natural trackpad/mouse-wheel scrolling

**Observability:**
- Application Insights + OpenTelemetry auto-instrumentation
- Custom metrics: `rag.prompt_tokens`, `rag.completion_tokens`, `rag.chunks_retrieved`, `rag.estimated_cost_usd`
- Per-response token count and USD cost estimate shown in UI

**Production Hardening:**
- Per-user rate limiting (20 req/min) using JWT `oid` claim as bucket key — users behind shared corporate NATs each get individual limits
- Context window budget manager: measures prompt tokens before every GPT call and trims lowest-scored sources + oldest history turns to prevent 400 errors
- Azure AI Content Safety dual-gate: Gate 1 blocks harmful input before retrieval runs; Gate 2 checks assembled GPT output after streaming completes
- Semantic response cache backed by Azure AI Search: repeated or semantically similar questions served from the `rag-cache` index with no GPT call — HNSW cosine similarity matching with configurable TTL

**Safety:**
- CI safety gate: 21 adversarial scenarios on every push (ContentSafety + ProtectedMaterial + CodeVulnerability)
- Pre-release adversarial audit: Azure AI Foundry AdversarialSimulator generates 50-100 AI-crafted attack prompts

**CI/CD:**
- 7-job GitHub Actions pipeline (manual trigger): quality gates → terraform → build → deploy → safety gate + eval gate
- Choose environment (dev/prod) and action (apply/destroy) at trigger time
- GitHub OIDC authentication — zero client secrets, no app registration required
- Only 3 GitHub Variables needed (`AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`) — set once, never change
- All resource names and URLs resolved dynamically from `terraform output` — nothing hardcoded in GitHub
- ACR login via OIDC session — no ACR username or password ever stored
- Rollback by SHA tag: every image tagged with git commit hash

---

## Documentation

| | |
|---|---|
| **New to RAG?** | Start with [Concepts](docs/concepts.md) — RAG, embeddings, hybrid search, streaming — no assumed knowledge |
| **Want to run it now?** | [Getting Started](docs/getting-started.md) — working in 10 minutes |
| **Reading the code?** | [Codebase Guide](docs/codebase.md) — entry point, request flow, every key file explained |
| **What Azure services?** | [Azure Services Reference](docs/azure-services.md) — every service: SKU, cost, official docs |
| **Ingestion deep dive** | [Ingestion Pipeline](docs/ingestion.md) — all 4 ingestion paths, 6 pipeline steps |
| **Query deep dive** | [Retrieval Pipeline](docs/retrieval.md) — question to grounded answer, every step with code |
| **Enabling features** | [Feature Flags](docs/features.md) — all 18 flags: theory, code, enable, verify |
| **Architectural decisions** | [Decisions (ADRs)](docs/decisions.md) — why Container Apps, why text-embedding-3-large, why slowapi, etc. |
| **Cost estimates** | [Cost Reference](docs/cost.md) — monthly cost for dev / prod / hardened deployments |
| **Search index migration** | [Index Migration Guide](docs/migration.md) — blue-green schema changes with zero downtime via aliases |
| **Advanced RAG techniques** | [Advanced RAG](docs/advanced-rag.md) — HyDE, CRAG, Multi-Query, Contextual Retrieval, Parent-Child: when and why |
| **Production hardening** | [Production Hardening](docs/production-hardening.md) — rate limiting, context budget, content safety, semantic cache |
| **Auth, groups & ACL** | [Authentication](docs/authentication.md) — JWT, app registrations (step-by-step), OIDC, ACL, **local testing without Azure services** |
| **Deploying to Azure** | [Deployment Guide](docs/deployment.md) — Terraform, CI/CD, OIDC bootstrap, rollback |
| **CI/CD pipeline** | [CI/CD Pipeline](docs/cicd-pipeline.md) — 7-job workflow, OIDC bootstrap, feature flags, rollback |
| **Frontend internals** | [Frontend Guide](docs/frontend.md) — React bootstrap, NDJSON streaming, i18n, component reference |
| **Running tests** | [Testing Guide](docs/testing.md) — unit + integration tests, coverage, mock strategy, adding tests |
| **Evaluating quality** | [Evaluation](docs/evaluation.md) — groundedness, relevance, adversarial safety |
| **API endpoints** | [API Reference](docs/api-reference.md) — all 12 endpoints with curl examples |
| **Something broken?** | [Troubleshooting](docs/troubleshooting.md) — every real error encountered with exact fixes |

---

## Recommended Reading Order

Pick the path that matches why you are here.

**I am new to RAG and want to understand what this system does**
1. [Concepts](docs/concepts.md) — vocabulary and mental models
2. [Getting Started](docs/getting-started.md) — run it locally
3. [Codebase Guide](docs/codebase.md) — understand the code structure
4. [Retrieval Pipeline](docs/retrieval.md) — how a question becomes a grounded answer

**I want to enable advanced retrieval features (HyDE, CRAG, Multi-Query…)**
1. [Feature Flags](docs/features.md) — every flag with configuration details
2. [Advanced RAG](docs/advanced-rag.md) — why each technique exists and when to combine them
3. [Ingestion Pipeline](docs/ingestion.md) — if enabling Contextual Retrieval or Parent-Child Chunking

**I am deploying this to production**
1. [Deployment Guide](docs/deployment.md) — Terraform, environment setup
2. [CI/CD Pipeline](docs/cicd-pipeline.md) — OIDC bootstrap, the 7-job pipeline, feature flags in CI
3. [Authentication](docs/authentication.md) — Entra ID, ACL, app registrations
4. [Production Hardening](docs/production-hardening.md) — rate limiting, content safety, semantic cache

**I want to evaluate or improve answer quality**
1. [Evaluation](docs/evaluation.md) — groundedness, relevance, adversarial safety
2. [Advanced RAG](docs/advanced-rag.md) — retrieval techniques that improve quality
3. [Feature Flags](docs/features.md) — how to enable each improvement

**I am contributing to the codebase**
1. [Contributing Guide](CONTRIBUTING.md) — branching, PR process, code quality, conventions
2. [Codebase Guide](docs/codebase.md) — entry point, lifespan, every module explained
3. [Testing Guide](docs/testing.md) — running tests, mock strategy, adding new tests
4. [Frontend Guide](docs/frontend.md) — React architecture, streaming protocol, component reference

---

## Repository Layout

```
azure-openai-rag-solution/
├── app/
│   ├── backend/
│   │   ├── api/              One .py file per endpoint group
│   │   │   ├── chat.py       POST /chat/stream
│   │   │   ├── upload.py     POST /upload
│   │   │   ├── documents.py  GET/DELETE /documents
│   │   │   ├── history.py    GET/DELETE /history + export
│   │   │   ├── feedback.py   POST /feedback
│   │   │   ├── speech.py     POST /speech
│   │   │   ├── content.py    GET /content/{file}
│   │   │   ├── auth.py       GET /auth_setup
│   │   │   ├── health.py     GET /health
│   │   │   └── config_endpoint.py  GET /config
│   │   ├── core/
│   │   │   ├── config.py          All settings + feature flags (Pydantic Settings)
│   │   │   ├── azure_clients.py   Lifespan: creates Azure clients on startup
│   │   │   ├── authentication.py  JWT validation + UserContext
│   │   │   ├── rate_limiter.py    Per-user rate limiting (slowapi + JWT oid)
│   │   │   ├── content_safety.py  Azure AI Content Safety check_text()
│   │   │   ├── prompt_injection.py  Pattern-based injection detection (zero-cost)
│   │   │   └── correlation.py     X-Request-ID middleware (trace linkage to App Insights)
│   │   ├── ingestion/
│   │   │   ├── pipeline.py   Orchestrator — runs all 6 steps
│   │   │   ├── document_parser.py  Azure Doc Intelligence wrapper
│   │   │   ├── chunker.py    Token-aware text splitting
│   │   │   ├── contextualizer.py  Contextual Retrieval (per-chunk context generation)
│   │   │   ├── embedder.py   Batch embedding with retry
│   │   │   ├── indexer.py    Azure AI Search schema + upsert
│   │   │   ├── blob_manager.py  Blob Storage operations
│   │   │   ├── figure_processor.py  Content Understanding for images
│   │   │   ├── status_store.py  Table Storage status tracking
│   │   │   ├── feedback_store.py  Table Storage feedback
│   │   │   ├── job_runner.py  Entry point for Container Apps Job
│   │   │   ├── models.py     DocumentPage, DocumentChunk dataclasses
│   │   │   └── retry.py      Exponential backoff utility
│   │   ├── rag/
│   │   │   ├── approach.py       RAG orchestrator (11 steps)
│   │   │   ├── retriever.py      Hybrid search + ACL filter
│   │   │   ├── query_rewriter.py Multi-turn query rewriting
│   │   │   ├── context_budget.py Token budget manager (tiktoken)
│   │   │   ├── semantic_cache.py Semantic response cache (AI Search)
│   │   │   ├── hyde.py           HyDE — Hypothetical Document Embedding
│   │   │   ├── multi_query.py    Multi-Query expansion with RRF fusion
│   │   │   ├── crag.py           Corrective RAG relevance gate
│   │   │   └── prompts/          Jinja2 templates
│   │   │       ├── system.jinja2        Grounding prompt
│   │   │       └── query_rewrite.jinja2 Rewriting prompt
│   │   ├── chat_history/
│   │   │   └── cosmos.py     Cosmos DB conversation store
│   │   ├── models/
│   │   │   ├── chat.py       ChatRequest, StreamChunk types, UsageStreamChunk
│   │   │   └── search.py     SearchResult, IndexFields constants
│   │   ├── main.py           Entry point — starts uvicorn server
│   │   ├── app.py            FastAPI factory — registers all routers
│   │   ├── Dockerfile        Multi-stage: Node (frontend) + Python (backend)
│   │   └── prepdocs.py       CLI for bulk document ingestion
│   └── frontend/
│       └── src/
│           ├── api/           HTTP client (api.ts) + TypeScript models
│           ├── auth/          MSAL configuration
│           ├── components/    LoginButton, etc.
│           ├── pages/Chat.tsx Streaming chat UI
│           └── utils/         Session history (localStorage)
├── infra/
│   ├── modules/              One Terraform module per Azure service
│   │   ├── openai/           Azure OpenAI + model deployments
│   │   ├── search/           Azure AI Search service
│   │   ├── storage/          Blob Storage + containers
│   │   ├── document_intelligence/
│   │   ├── container_registry/
│   │   ├── container_apps/   Web app + federated OIDC credential
│   │   ├── ingestion_job/    Container Apps Job + Event Grid + Queue
│   │   ├── monitoring/       Log Analytics + App Insights
│   │   ├── alerts/           Action groups + metric alerts (Azure Monitor)
│   │   ├── network/          VNet + subnets + private endpoints (optional)
│   │   ├── redis/            Azure Cache for Redis — rate limiter backend (optional)
│   │   ├── speech/           Azure Speech service for TTS (optional)
│   │   ├── cosmos/           Cosmos DB (optional)
│   │   ├── content_safety/   Azure AI Content Safety (optional)
│   │   └── ai_foundry/       AI Foundry Hub + Project (optional)
│   ├── main.tf               Root module — calls all modules + RBAC
│   ├── variables.tf          Input variables
│   ├── variables-feature-flags.tf  Feature flag variables
│   └── locals-app-env.tf     Maps Terraform outputs → Container App env vars
├── evals/
│   ├── evaluate.py           Quality evaluation (groundedness + relevance)
│   ├── safety_evaluate.py    Safety evaluation (manual + adversarial)
│   ├── ground_truth.jsonl    Q&A pairs for quality evaluation
│   └── adversarial_scenarios.jsonl  21 curated attack scenarios
├── scripts/
│   └── setup_vectorization.py  Creates AI Search Indexer + Skillset
├── tests/
│   ├── unit/                 Unit tests across 8 modules (no Azure needed)
│   └── integration/          Integration tests (mocked Azure clients)
├── data/                     Sample documents for testing
├── .github/workflows/
│   ├── ci.yml                7-job CI/CD pipeline
│   ├── safety_adversarial.yml  Manual pre-release safety audit
│   └── acr_cleanup.yml       Weekly ACR untagged-manifest purge
├── .env.sample               All environment variables documented
├── pyrightconfig.json        Python type checker config (import resolution)
├── Makefile                  Common commands (make build, make deploy, etc.)
├── CONTRIBUTING.md           Contribution guidelines and conventions
├── CHANGELOG.md              Version history and release notes
├── LICENSE                   MIT License
└── SECURITY.md               Security policy and vulnerability reporting
```

---

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for branching conventions, PR process, and code quality requirements.

## License

This project is licensed under the [MIT License](LICENSE).

## Security

To report a vulnerability, see [SECURITY.md](SECURITY.md).
