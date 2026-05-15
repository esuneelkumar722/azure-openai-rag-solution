# Architectural Decisions

This page records the major architectural decisions that shaped this codebase — what was chosen, what was rejected, and why. Each decision is short by design. For deeper rationale, follow the linked docs.

The format is loosely inspired by [Architecture Decision Records (ADRs)](https://github.com/joelparkerhenderson/architecture-decision-record). Each entry is dated; revisions are appended below the original rather than overwriting.

---

## ADR-001: Host on Azure Container Apps (not AKS, not App Service)

**Date:** 2026-02 · **Status:** Accepted

**Context:** A FastAPI backend + ingestion worker need a stateless container runtime on Azure.

**Decision:** Azure Container Apps for both the web app and the event-driven ingestion job.

**Why not AKS:** Operational burden. AKS requires managing node pools, upgrade orchestration, ingress controllers, and cluster autoscaler tuning. The application has no state and no need for sidecar containers, custom CRDs, or a service mesh. AKS is the right answer when you have ≥5 services or need cluster-level customisation — for one service plus one job, it is over-investment.

**Why not App Service:** No native event-driven scaling for the ingestion job. App Service supports scheduled WebJobs but not KEDA-style scale-on-queue, which is the ingestion job's primary trigger.

**Why Container Apps:** KEDA-backed scaling (queue depth → replica count) for the ingestion job, scale-to-zero for cost control, managed identity built in, OIDC federation with GitHub for CI/CD, and a single Bicep/Terraform module covers both runtimes.

→ See [docs/azure-services.md](azure-services.md) for the full hosting comparison.

---

## ADR-002: `text-embedding-3-large` at 3,072 dimensions

**Date:** 2026-02 · **Status:** Accepted

**Context:** Choose an embedding model and dimension count for vector search.

**Decision:** `text-embedding-3-large` at the full 3,072 dimensions.

**Why not `text-embedding-3-small`:** Smaller model (1,536 dims). Cheaper, but consistently scores ~3–7 points lower on MTEB retrieval benchmarks. Token cost saving is dwarfed by the GPT generation cost on the same query.

**Why not dimension-reduced `text-embedding-3-large` (e.g. 1,024 or 256):** The Matryoshka property of the v3 models lets you truncate dimensions and still get usable results. But: (a) index size is not the bottleneck here, (b) Azure AI Search HNSW handles 3,072 dims efficiently, and (c) keeping the full vector keeps the door open for future reranking experiments.

**Why not `ada-002`:** Older generation. Strictly inferior on retrieval quality and not recommended by Microsoft for new projects.

**Implication:** Index field `embedding` is `Collection(Edm.Single)` with `dimensions: 3072`. Changing this requires the [migration playbook](migration.md).

---

## ADR-003: Hybrid search (BM25 + vector) + semantic ranker

**Date:** 2026-02 · **Status:** Accepted

**Context:** Choose the retrieval strategy.

**Decision:** Hybrid search using Reciprocal Rank Fusion (RRF), followed by Azure AI Search's semantic ranker.

**Why not vector-only:** Vector search struggles with rare terms — product names, error codes, acronyms. BM25 handles these naturally because they are high-IDF tokens.

**Why not BM25-only:** Misses paraphrases. "Maternity leave" vs "parental leave" — same answer, different keywords.

**Why hybrid + semantic ranker:** Hybrid covers the lexical and semantic gaps; the semantic ranker (a cross-encoder) re-scores by reading query and candidate together, capturing direct answer relationships that neither BM25 nor cosine similarity see. This is the configuration Microsoft Research published as winning on real-world benchmarks.

→ See [docs/retrieval.md](retrieval.md) and [docs/advanced-rag.md](advanced-rag.md) for the full pipeline.

---

## ADR-004: `slowapi` for rate limiting (not native FastAPI middleware, not Azure API Management)

**Date:** 2026-03 · **Status:** Accepted

**Context:** Need per-user rate limiting on a streaming endpoint.

**Decision:** `slowapi` (a SlowApi wrapper around `limits` library) with a JWT `oid` claim as the bucket key. Optional Redis backend for multi-replica deployments.

**Why not native middleware:** FastAPI has no built-in rate limiter. Rolling our own means re-inventing token-bucket logic, header parsing, and 429-with-Retry-After response shaping.

**Why not Azure API Management:** APIM is an excellent fit for a public API gateway, but: (a) it adds ~$50–250/month, (b) it adds an external hop that complicates streaming (NDJSON), and (c) the bucket-key logic needed (JWT `oid` claim) requires APIM policy XML that is harder to test than Python code.

**Why slowapi:** Battle-tested, supports per-route limits via decorator, integrates with FastAPI's exception handler system, and accepts an arbitrary key function — so the `oid` claim from a validated JWT becomes the bucket key with one function. Falls back to client IP for anonymous requests.

→ See [docs/production-hardening.md](production-hardening.md#1-rate-limiting) for the implementation.

---

## ADR-005: Pydantic Settings + `.env` for configuration

**Date:** 2026-02 · **Status:** Accepted

**Context:** Need a single, typed source of truth for ~50 configuration values across local development, Docker, and Container Apps.

**Decision:** `pydantic-settings` with `.env` file auto-discovery in development and environment-variable injection in production.

**Why not `os.environ` directly:** No type coercion, no validation, no defaults, no IDE autocomplete.

**Why not Azure App Configuration:** Adds an Azure dependency for what is essentially a flat key-value store. Container Apps already provides typed environment variables wired from Terraform, and a `.env` file works locally — no two-source-of-truth problem.

**Implication:** Every new feature flag is one line in `core/config.py` (`use_x: bool = False`), one mapping in `infra/locals-app-env.tf` (`USE_X = tostring(var.use_x)`), and one variable in `infra/variables-feature-flags.tf`. No bespoke loaders, no JSON parsing.

---

## ADR-006: Azure AI Search aliases for blue-green index migration

**Date:** 2026-04 · **Status:** Accepted

**Context:** Azure AI Search does not allow adding or removing fields on an existing index. Schema changes require recreating the index, which causes downtime.

**Decision:** Application reads from a stable **alias name** (`documents-live`). The alias points to a versioned physical index (`documents-20260514`). Schema changes follow plan → execute → swap → cleanup.

**Why not "delete and recreate":** Causes a window where queries return empty results. Not acceptable in production.

**Why not "blue-green at the Container Apps level":** Wasteful — would require running a second copy of the entire app + Search service just to migrate an index.

→ See [docs/migration.md](migration.md) for the full procedure.

---

## ADR-007: GitHub OIDC federated credential (no service principal secrets)

**Date:** 2026-03 · **Status:** Accepted

**Context:** CI/CD needs to authenticate to Azure to run Terraform and push images.

**Decision:** GitHub OIDC tokens exchanged for Azure access tokens via a managed identity's federated credential. Only 3 non-secret GitHub Variables stored (`AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`).

**Why not service principal client secrets:** Secrets rotate, expire, leak. Anything that can be stolen will eventually be stolen.

**Why not workload identity federation through an app registration:** Same federation mechanism but with extra resource. Managed identity is simpler — no app registration to manage, federated credential lives on the identity directly.

**Implication:** ACR login uses `az acr login` (reuses OIDC session); no `docker login` with a password is ever performed. Tearing down the application's resource group does not affect the bootstrap resource group, so the identity survives `terraform destroy`.

→ See [docs/cicd-pipeline.md](cicd-pipeline.md) for the bootstrap commands.

---

## ADR-008: Pattern-based prompt injection detection (not LLM-based)

**Date:** 2026-04 · **Status:** Accepted

**Context:** Need to defend against prompt-injection attacks ("ignore previous instructions...") before any Azure service is called.

**Decision:** Regex pattern matching in `core/prompt_injection.py`, run before Content Safety, before the embedding call, before the search call.

**Why not Azure AI Content Safety alone:** Content Safety detects harmful content categories (hate, violence, etc.) — it does not detect instruction injection.

**Why not an LLM-based injection classifier:** Adds latency (~200–500ms) and per-request cost. The threat model is best handled in depth: regex catches known syntax cheaply, the grounding system prompt covers the rest, and GPT-5.1's own safety training is the last line.

**Trade-off:** False negatives are acceptable (the grounding prompt and the LLM are the primary defence). False positives are not — patterns are tuned to be narrow so legitimate questions like *"What are the instructions for submitting an expense report?"* pass through.

→ See [docs/production-hardening.md](production-hardening.md#8-prompt-injection-detection) for the pattern catalog.

---

## ADR-009: NDJSON streaming (not Server-Sent Events, not WebSockets)

**Date:** 2026-03 · **Status:** Accepted

**Context:** Need to stream `thoughts → delta tokens → citations → usage` from the backend to the browser.

**Decision:** Newline-delimited JSON (NDJSON) over a regular HTTP response with `Transfer-Encoding: chunked` and `X-Accel-Buffering: no`.

**Why not Server-Sent Events (SSE):** SSE works in browsers but is awkward to consume server-to-server (e.g. eval scripts), requires a specific MIME type, and has known proxy buffering issues with nginx default configs.

**Why not WebSockets:** Bidirectional channel where we only need server → client. Adds connection state management, complicates authentication (Bearer token in a WebSocket handshake is non-standard), and rules out HTTP/2 multiplexing benefits.

**Why NDJSON:** Every line is a self-contained JSON object — trivially parseable by both browser (`AbortController` + `Response.body.getReader()`) and Python (`for line in response.iter_lines()`). The `X-Accel-Buffering: no` header bypasses nginx / Azure Container Apps proxy buffering so tokens reach the client immediately.

→ See [docs/retrieval.md](retrieval.md) and [docs/frontend.md](frontend.md) for the protocol contract.

---

## How to Add a New ADR

1. Pick the next sequential number.
2. Add an entry at the bottom of this file using the same format: **Date · Status · Context · Decision · Why not X · Why this · Implication/Trade-off**.
3. If revising an existing decision, do not edit the original — add a **Revision** sub-heading below it with a new date.
4. Cross-link to the relevant deep-dive doc (`docs/...`) rather than restating its content.
