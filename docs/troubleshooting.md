# Troubleshooting

This page documents every real error encountered while building and deploying this project, with exact steps to fix each one.

---

## Installation & Setup Issues

### `ModuleNotFoundError: No module named 'azure.data'`

**When it occurs:** Running `python main.py` or the tests after a fresh install.

**Cause:** `azure-data-tables` is not installed. This package is used by `ingestion/status_store.py` and `ingestion/feedback_store.py` for Azure Table Storage operations.

**Fix:**
```bash
pip install "azure-data-tables>=12.5.0" "azure-storage-queue>=12.10.0"
```

Or reinstall all dependencies:
```bash
pip install -e ".[dev]"
```

---

### `ModuleNotFoundError: No module named 'dotenv'`

**When it occurs:** Running `prepdocs.py` from the command line.

**Cause:** `python-dotenv` is not installed. This package loads `.env` files when running CLI scripts outside the main FastAPI application.

**Fix:**
```bash
pip install "python-dotenv>=1.0.0"
```

---

### Red squiggly underlines on imports in VS Code

**Symptom:** VS Code shows errors on lines like `from api.config_endpoint import router` — "Import could not be resolved".

**Cause:** VS Code's Pylance/Pyright extension resolves imports from the workspace root. The project structure puts Python source in `app/backend/`, so imports like `from api.foo import bar` aren't found at the workspace root level.

**Fix:** Press `Ctrl+Shift+P` → type "Reload Window" → press Enter.

The project includes `pyrightconfig.json` and `.vscode/settings.json` that configure Pylance to look in `app/backend/` for Python imports. Reloading VS Code applies this configuration.

If the errors persist after reload:
```
Ctrl+Shift+P → "Python: Restart Language Server"
```

**Note:** The code is correct and runs without errors. This is purely an editor configuration issue.

---

## Azure CLI Issues

### `az login` opens a browser but authentication hangs

**Fix:**
```bash
az login --use-device-code
```

This prints a code and URL. Open the URL in a browser, enter the code. Works when browser-based redirect is blocked.

---

### `az account show` shows the wrong subscription

**Fix:**
```bash
# List all subscriptions
az account list --output table

# Switch to the correct one
az account set --subscription "your-subscription-name"
```

---

## Terraform Issues

### `terraform init` fails with "no such host" for storage account

**Error:**
```
Error: Failed to get existing workspaces: storage: service returned without a response body
dial tcp: lookup staoairagdevXXXXXX.blob.core.windows.net: no such host
```

**Cause:** The Terraform backend storage account was destroyed (by `terraform destroy` or manual deletion). The `providers.tf` backend block still references the old account name.

**Fix:** See the [Recreating Infrastructure After Destroy](deployment.md#recreating-infrastructure-after-destroy) workflow in the deployment guide. In short: create a new storage account + tfstate container, assign `Storage Blob Data Contributor` to yourself, update `providers.tf` with the new account name, and run `terraform init -reconfigure`.

---

### `terraform apply` fails with 409 RoleAssignmentExists

**Error:**
```
Status=409 Code="RoleAssignmentExists" Message="The role assignment already exists."
```

**Cause:** A role assignment was created manually (e.g., via `az role assignment create`) before Terraform tried to create it.

**Fix:** Import the existing assignment into Terraform state:
```bash
# Find the full role assignment ID
az role assignment list --assignee <your-object-id> --scope <resource-scope> --query "[].id" -o tsv

# Import it
terraform import 'azurerm_role_assignment.dev_storage_blob' "<full-role-assignment-id>"
```

---

### `InsufficientResourcesAvailable` for Azure AI Search

**Error:**
```
Error creating Search Service: performing CreateOrUpdate: unexpected status 400
with error: InsufficientResourcesAvailable: The region 'eastus2' is currently
out of the resources required to provision new services.
```

**Cause:** Azure AI Search Standard tier sometimes hits regional capacity limits.

**Fix:** Add a separate location variable for AI Search:
```hcl
# terraform.tfvars
search_location = "eastus"  # try eastus instead of eastus2
```

`infra/variables.tf` has a `search_location` variable that defaults to the same location as everything else. Setting it separately places AI Search in a different region while everything else stays in `eastus2`.

---

### `for_each` set includes unknown values

**Error:**
```
The "for_each" set includes values derived from resource attributes that
cannot be determined until apply, and so Terraform cannot determine the
full set of keys that will identify the instances of this resource.
```

**Cause:** Using `for_each` on a set that includes values only known after apply (like a managed identity's `principal_id`).

**Fix:** Use `count` with conditional instead of `for_each` for resources that depend on apply-time values. This was fixed in `infra/main.tf` by separating managed identity role assignments from developer role assignments.

---

### Terraform `apply` fails on `azurerm_cognitive_deployment`

**Error:**
```
Error: The argument "scale" is not expected here.
```

**Cause:** The `scale` block was renamed to `sku` in azurerm 4.x.

**Fix:** Ensure `infra/modules/openai/main.tf` uses the `sku` block:
```hcl
sku {
  name     = "Standard"
  capacity = var.chat_capacity
}
```

---

## Azure OpenAI Issues

### OpenAI request times out (30-second timeout)

**When it occurs:** During `/chat/stream` requests when Azure OpenAI is slow to respond.

**Cause:** The `AsyncAzureOpenAI` client is configured with a 30-second global timeout. If Azure OpenAI does not begin streaming within that window, the request is aborted.

**Fix:**
- Check Azure OpenAI resource health and TPM quota usage in the Azure Portal
- If you are hitting TPM limits, reduce `top_k` (fewer source tokens sent to GPT) or enable semantic caching to reduce duplicate calls
- Transient cold-start delays on low-traffic deployments can also cause timeouts — retry the request

### "Please provide a custom subdomain for token authentication"

**Error:**
```
error: subprocess-exited-with-error
Error code: 400 - {'error': {'code': 'BadRequest', 'message': 'Please provide
a custom subdomain for token authentication, otherwise API key is required.'}}
```

**Cause:** The Azure OpenAI endpoint is set to the regional endpoint (`https://eastus2.api.cognitive.microsoft.com/`) instead of the custom subdomain endpoint (`https://your-resource-name.openai.azure.com/`). Token authentication (managed identity) requires the custom subdomain.

**Fix:** Check your actual endpoint:
```bash
az cognitiveservices account show \
  --name <your-openai-resource-name> \
  --resource-group rg-aoairag-dev \
  --query properties.endpoint -o tsv
```

Update `.env`:
```bash
AZURE_OPENAI_ENDPOINT=https://oai-aoairag-dev-abc123.openai.azure.com/
```

If Terraform is outputting the wrong endpoint, check `infra/modules/openai/outputs.tf` — it should construct the endpoint from the resource name rather than using the Terraform `endpoint` attribute (which returns the regional endpoint for some resource versions):
```hcl
output "endpoint" {
  value = "https://${azurerm_cognitive_account.main.name}.openai.azure.com/"
}
```

---

## Azure AI Search Issues

### `TimeoutError: Azure AI Search did not respond within 15 seconds`

**When it occurs:** During `/chat/stream` requests when Azure AI Search is experiencing latency spikes or network partitions.

**Cause:** The retriever wraps search calls in a 15-second `asyncio.wait_for` timeout to prevent indefinite hangs that would consume uvicorn workers.

**Fix:**
- Check Azure AI Search service health in the Azure Portal → Resource health
- If the service is healthy, the issue is likely a transient network partition — retry the request
- If it happens frequently, check if the search index is under heavy indexing load (concurrent ingestion reduces query throughput)

### `Semantic search is not enabled for this service`

**Error:**
```
{"type":"error","message":"(FeatureNotSupportedInService) Semantic search is
not enabled for this service.\r\nParameter name: queryType"}
```

**Cause:** The Azure AI Search service was created without semantic ranking enabled.

**Fix:** In `infra/modules/search/main.tf`, ensure this line is present:
```hcl
semantic_search_sku = "free"   # enables semantic ranker (1,000 free queries/month)
```

Then apply:
```bash
cd infra && terraform apply
```

---

### `Search Service Authentication Failed`

**Cause:** The managed identity does not have the correct roles on the AI Search service, or `local_authentication_enabled = false` is set without RBAC roles assigned.

**Fix:** Check that the Terraform RBAC assignments for AI Search are present in `infra/main.tf`:
```hcl
resource "azurerm_role_assignment" "mi_search_index" {
  scope                = module.search.search_service_id
  role_definition_name = "Search Index Data Contributor"
  principal_id         = local.mi_principal_id
}
resource "azurerm_role_assignment" "mi_search_service" {
  scope                = module.search.search_service_id
  role_definition_name = "Search Service Contributor"
  principal_id         = local.mi_principal_id
}
```

And that you have the equivalent for your personal user account (`dev_search_index`, `dev_search_service`).

---

## Document Intelligence Issues

### `begin_analyze_document() missing 1 required positional argument: 'body'`

**Cause:** The `azure-ai-documentintelligence` SDK 1.x changed the method signature. The `analyze_request` keyword argument was replaced with a positional `body` argument.

**Fix:** In `ingestion/document_parser.py`, the call must be:
```python
poller = await self._client.begin_analyze_document(
    "prebuilt-layout",
    AnalyzeDocumentRequest(bytes_source=file_bytes),  # positional, not keyword
)
```

**Not:**
```python
# WRONG — old SDK style
poller = await self._client.begin_analyze_document(
    "prebuilt-layout",
    analyze_request=file_bytes,  # this fails in SDK 1.x
    content_type="application/octet-stream",
)
```

---

## Docker / ACR Issues

### `Error: dial tcp: no such host` during `docker/login-action`

**Error in GitHub Actions:**
```
Error: Error response from daemon: Get "https://acraoairag.azurecr.io/v2/":
dial tcp: no such host
```

**Cause:** The Azure Container Registry does not exist — it was destroyed and not yet recreated.

**Fix:** The `build-and-push` job depends on the `terraform` job. Terraform must complete and create the ACR before the Docker build runs. Ensure the `terraform` job is in the `needs` list:
```yaml
build-and-push:
  needs: [backend, frontend, safety-gate, terraform]
```

If OIDC variables are not set and Terraform is skipped, `build-and-push` still runs but will fail trying to reach a non-existent ACR. In this case, run `terraform apply` locally first.

---

### `npm ci` fails with `ERESOLVE could not resolve`

**Error:**
```
npm error ERESOLVE could not resolve
npm error peer react@"^16.8.0 || ^17 || ^18" from @azure/msal-react@2.2.0
```

**Cause:** `@azure/msal-react` declares a peer dependency on React 16-18, but the project uses React 19.

**Fix:** Use `--legacy-peer-deps`:
```bash
npm ci --legacy-peer-deps
```

In `Dockerfile`, this is already set:
```dockerfile
RUN npm ci --legacy-peer-deps
```

In `.github/workflows/ci.yml`, the frontend install step already includes this flag.

---

### `tsc: Permission denied` in Docker build

**Error:**
```
sh: tsc: Permission denied
The command '/bin/sh -c npm run build' returned a non-zero code: 126
```

**Cause:** On Alpine Linux inside Docker, TypeScript's `tsc` binary symlink does not have the execute bit set.

**Fix:** The `build` script in `app/frontend/package.json` uses `vite build` (not `tsc && vite build`). Vite transpiles TypeScript internally via esbuild — no separate `tsc` compilation needed. TypeScript type checking runs as a separate step (`npx tsc --noEmit`) in CI.

---

### `pip install -e .` fails with `BackendUnavailable: Cannot import 'setuptools.backends.legacy'`

**Error:**
```
pip._vendor.pyproject_hooks._impl.BackendUnavailable:
Cannot import 'setuptools.backends.legacy'
```

**Cause:** `pyproject.toml` had `build-backend = "setuptools.backends.legacy:build"` which does not exist in newer setuptools.

**Fix:** `pyproject.toml` now uses the correct backend:
```toml
[build-system]
requires = ["setuptools>=68", "wheel"]
build-backend = "setuptools.build_meta"
```

---

## Runtime Issues

### Sign-in succeeds at AAD but the app still shows "Sign in"

**Symptom:** Clicking "Sign in" redirects to Entra ID, the user completes login (and MFA if required), and the browser returns to the app — but the header still shows the unauthenticated "Sign in" button and authenticated API calls behave as if no token is available. The URL bar may briefly contain a hash fragment like `#code=...&state=...` before the SPA's React render strips it.

**Cause:** MSAL.js never finished the authorization-code exchange because `pca.handleRedirectPromise()` was not called during bootstrap. Without it, the access and refresh tokens are never persisted to sessionStorage and no account is attached to the `PublicClientApplication`, so `getAllAccounts()` returns empty and the token provider returns `null`.

**Fix:** `App.tsx` calls `await pca.handleRedirectPromise()` immediately after `pca.initialize()` and promotes the returned account (or the first cached account) to the active one. If you customise the bootstrap, keep this call — it is mandatory for the redirect flow.

### Authenticated API calls intermittently return 401 after long idle periods

**Symptom:** A user signed in earlier in the day comes back to the tab and the next chat request fails with HTTP 401. Refreshing recovers but is jarring.

**Cause:** The MSAL refresh token expired or Conditional Access started requiring a new interactive challenge (e.g. MFA step-up). `acquireTokenSilent` throws `InteractionRequiredAuthError`, and an earlier version of the token provider silently swallowed the error and returned `null`.

**Fix:** The token provider now catches `InteractionRequiredAuthError` specifically and calls `pca.acquireTokenRedirect(...)`, taking the user through a fresh interactive sign-in so the session self-heals.

### Backend startup takes 30-45 seconds locally

**Symptom:** After running `python main.py`, `Application startup complete` does not appear for 30-45 seconds.

**Cause:** `DefaultAzureCredential` probes the IMDS (Instance Metadata Service) endpoint at `169.254.169.254`. This endpoint only exists on Azure VMs and Container Apps. On a local machine, the probe times out after ~45 seconds before falling back to `AzureCliCredential`.

**Fix:** In `core/azure_clients.py`, the credential is configured to skip the IMDS probe when `AZURE_CLIENT_ID` is not set (local development):
```python
credential = DefaultAzureCredential(
    exclude_managed_identity_credential=not os.getenv("AZURE_CLIENT_ID"),
)
```

If you see slow startup, verify this line is present. In production (Container Apps), `AZURE_CLIENT_ID` is set by Terraform, so managed identity is used normally.

---

### Speech TTS returns 502 Bad Gateway

**Error:**
```
Speech issueToken failed 401: ...
Azure Speech Service returned status 502
```

**Cause:** The `issueToken` URL used the regional endpoint (`https://{region}.api.cognitive.microsoft.com/sts/v1.0/issueToken`) instead of the custom domain endpoint. AAD (Bearer token) authentication requires the custom domain URL.

**Fix:** In `api/speech.py`, the `issueToken` URL must use the Speech resource's custom domain:
```python
speech_account_name = settings.azure_speech_resource_id.split("/")[-1]
issue_token_url = f"https://{speech_account_name}.cognitiveservices.azure.com/sts/v1.0/issueToken"
```

The `AZURE_SPEECH_RESOURCE_ID` setting must contain the full ARM resource ID (e.g., `/subscriptions/.../providers/Microsoft.CognitiveServices/accounts/spch-aoairag-dev-5vqomw`).

---

### Speech read-aloud is slow (10-15 seconds)

**Symptom:** Clicking the speaker icon takes 10-15 seconds to produce audio, even for short text.

**Cause:** Multiple compounding delays:
1. Creating a new `DefaultAzureCredential` per request (~1-2s)
2. `AzureCliCredential.get_token()` spawns `az.cmd` subprocess on Windows (~3-4s per call)
3. Creating a new `httpx.AsyncClient` per request (TCP+TLS handshake ~1-2s)
4. Acquiring a Speech token via `issueToken` (~1-2s)

**Fix:** The application uses a multi-layer caching strategy:
- **Shared credential:** `app.state.credential` is created once at startup and reused
- **AAD token cache:** `app.state.aad_token_cache` caches the Cognitive Services AAD token (~55 min TTL)
- **Speech token cache:** `app.state.speech_token_cache` caches the Speech `issueToken` result (~9 min TTL)
- **Persistent HTTP client:** `app.state.http_client` reuses TCP/TLS connections
- **Pre-warming:** Both tokens are acquired at startup so the first request is fast

After these optimizations, subsequent speech requests complete in 2-4 seconds (TTS synthesis time only).

---

### Wrong subscription/tenant causes 403 or resource-not-found errors

**Symptom:** Chat returns errors like "resource not found" or 403 Forbidden, even though resources exist.

**Cause:** You are logged into the wrong Azure subscription or tenant. Common when multiple subscriptions exist across different tenants.

**Fix:**
```bash
# Check which subscription is active
az account show --query "{name:name, tenantId:tenantId}" -o table

# List all subscriptions
az account list --output table

# Switch to the correct one
az account set --subscription "your-subscription-name"
```

If you have subscriptions across multiple tenants, ensure you are in the correct tenant. The tenant ID is shown in the `az account show` output.

---

### 403 on content, history, or feedback endpoints

**Symptom:** Requests to `/v1/content/{filename}`, `/v1/history/{session_id}`, or `/v1/feedback/{session_id}` return 403 Forbidden.

**Cause:** Ownership/ACL enforcement is active. Three possible scenarios:

1. **Content endpoint:** `ENFORCE_ACCESS_CONTROL=true` and the requesting user does not own the document, is not in an allowed group, and the document is not shared. The endpoint queries the search index for matching chunks before serving the blob.
2. **History endpoints:** `USE_AUTHENTICATION=true` and the session was created by a different user. The first turn's `user_id` establishes ownership.
3. **Feedback endpoint:** `USE_AUTHENTICATION=true` — the endpoint filters results to only the current user's feedback records (no 403, but other users' records are omitted).

**Diagnosis:**
```bash
# Check who owns a search document (content ACL)
az search query --service-name $SEARCH_SERVICE --index-name $INDEX \
  --query-string "*" --filter "title eq 'my_file.pdf'" --select "id,user_id,groups" --top 1

# Check who owns a Cosmos conversation (history ownership)
az cosmosdb sql query --account-name $COSMOS --database-name $DB --container-name $CONTAINER \
  -q "SELECT TOP 1 c.user_id FROM c WHERE c.session_id = 'my-session-id' ORDER BY c.timestamp ASC"
```

**Fix:** Ensure the document/session belongs to the requesting user, or that the document is shared (`user_id=""`, `groups=[]`).

---

### "No changes" after uploading a document

**Symptom:** You upload a document via `prepdocs.py` or `POST /upload`, but questions about its content return no results.

**Diagnosis steps:**

```bash
# Check if the document is in Blob Storage
az storage blob list \
  --account-name <your-storage-account> \
  --container-name documents \
  --query "[].name" -o tsv

# Check the index has data
curl "https://<search-endpoint>/indexes/documents/docs?api-version=2024-07-01&\$count=true" \
  -H "Authorization: Bearer $(az account get-access-token --resource https://search.azure.com --query accessToken -o tsv)"
```

**Common causes:**
1. The index name in `.env` (`AZURE_SEARCH_INDEX_NAME`) does not match the index that was created
2. The ingestion failed — check the status: `GET /documents/{filename}/status`
3. The embedding model was rate-limited — re-run `prepdocs.py`

---

### Application starts but `/health` returns 500

**Cause:** A required environment variable is missing or invalid. The `Settings` Pydantic model validates all required fields at startup — if any are missing, the lifespan fails.

**Diagnosis:** Check the Container App logs:
```bash
az containerapp logs show \
  --name ca-aoairag-dev \
  --resource-group rg-aoairag-dev \
  --type system
```

Look for validation errors like:
```
ValidationError: 1 validation error for Settings
  azure_openai_endpoint
    Field required [type=missing, input_url=...]
```

**Fix:** Ensure all required env vars are set in `.env`. Required fields (no default) are:
- `AZURE_OPENAI_ENDPOINT`
- `AZURE_SEARCH_ENDPOINT`
- `AZURE_STORAGE_ACCOUNT`
- `AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT`

---

### OIDC authentication fails in GitHub Actions

**Error:**
```
Error: AADSTS70021: No matching federated identity record found for presented assertion.
```

**Cause:** The federated identity credential on the managed identity does not match the GitHub repo/branch.

**Fix:** Ensure the Terraform variable is set:
```hcl
# infra/modules/container_apps/variables.tf
variable "github_repo" {
  default = "esuneelkumar722/azure-openai-rag-solution"
}
```

And that the credential was created by running `terraform apply`. Check it exists:
```bash
az identity federated-credential list \
  --identity-name id-aoairag-dev \
  --resource-group rg-aoairag-dev \
  --query "[].{name:name,subject:subject}" -o table
```

---

## Azure OpenAI gpt-5.1 Issues

### `400 Bad Request` on every chat message — `max_tokens` not supported

**Error:**
```
openai.BadRequestError: Error code: 400 — 'max_tokens' is not supported
with this model. Use 'max_completion_tokens' instead.
```

**Cause:** `gpt-5.1` (and the o-series reasoning models) deprecated the `max_tokens` parameter. The query rewriter in `rag/query_rewriter.py` was still using the old parameter name.

**Fix:** In `app/backend/rag/query_rewriter.py`, change:

```python
# WRONG
max_tokens=150,

# CORRECT
max_completion_tokens=150,
```

---

### Greetings (`"Hi"`, `"Hello"`) run the full RAG pipeline and show sources

**Symptom:** Saying "Hi" mid-conversation shows retrieved document sources and takes several seconds, even though no document retrieval is needed.

**Cause:** The conversational shortcut in `rag/approach.py` had a guard `and len(messages) == 1` which only skipped RAG for the very first message in a session. Any greeting sent after prior conversation ran through the full pipeline.

**Fix:** Remove the `len(messages) == 1` guard:

```python
# WRONG — only fires for first-ever message
if _is_conversational(user_message) and len(messages) == 1:

# CORRECT — fires for greetings at any point in the conversation
if _is_conversational(user_message):
```

Also removed the `≤ 4 words = conversational` blanket rule from `_is_conversational()` — short follow-up queries like "show me more" or "compare them" are valid RAG queries and should not be intercepted.

---

## Document Ingestion Issues

### `AttributeError: 'float' object has no attribute 'x'` in document parser

**When it occurs:** Running the ingestion pipeline on a PDF with the Azure Document Intelligence SDK v1.x.

**Cause:** SDK v1.x changed the polygon format. Previously polygons were returned as objects with `.x` and `.y` attributes. SDK v1.x returns a flat `list[float]` in `[x0, y0, x1, y1, ...]` order.

**Fix:** In `app/backend/ingestion/document_parser.py`, extract polygon coordinates using index pairs:

```python
# WRONG — SDK v0.x style
polygon = [(p.x, p.y) for p in region.polygon]

# CORRECT — SDK v1.x style
raw = region.polygon or []
polygon = [(raw[i], raw[i + 1]) for i in range(0, len(raw) - 1, 2)]
```

---

## Streaming Issues

### Responses appear all at once (not word-by-word) on Azure Container Apps

**Symptom:** Locally, streaming works token-by-token. After deploying to Azure Container Apps (or behind nginx), the full response arrives in one chunk after a long delay.

**Cause:** Azure Container Apps and nginx buffer the response body by default, accumulating all chunks before forwarding to the client.

**Fix:** Add anti-buffering headers to the `StreamingResponse` in `app/backend/api/chat.py`:

```python
return StreamingResponse(
    approach.run(body.messages, body.overrides),
    media_type="application/x-ndjson",
    headers={
        "X-Accel-Buffering": "no",   # disables nginx buffering
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
    },
)
```

---

---

## Health Check and Readiness Issues

### Readiness probe returning 503 — Container App removed from load balancing

**Symptom:** The `GET /health/ready` endpoint returns `503 {"status":"not_ready","checks":{"search":"error: ...","storage":"ok"}}`. The Container App shows as "degraded" in the Azure portal.

**What this means:** The readiness probe correctly detected that Azure AI Search or Blob Storage is unreachable. This is the probe working as intended — the instance is removed from load balancing until the dependency recovers.

**Steps:**
1. Check Azure AI Search status in the Azure portal for any service health events
2. Verify the search endpoint in your env vars matches the deployed service: `echo $AZURE_SEARCH_ENDPOINT`
3. Check managed identity role assignments: the app identity needs `Search Index Data Contributor` and `Search Service Contributor` on the search service
4. For transient outages, the instance rejoins load balancing automatically once `/health/ready` returns 200 again

### App shows "starting" for a long time after deployment

**Symptom:** The startup probe keeps firing and the app does not become available for 60–90 seconds after deploying.

**Cause:** The lifespan function in `core/azure_clients.py` initialises Azure clients and creates the search index schema — this involves several network calls to Azure services. The startup probe allows up to 90 seconds (18 × 5-second intervals) before declaring failure.

**Normal behaviour:** 15–30 seconds startup time is expected on cold start. 60–90 seconds may indicate a slow managed-identity token exchange (IMDS probe delay) or slow Azure service response.

**Fix:** If startup consistently exceeds 90 seconds, increase the `failure_count_threshold` on the `startup_probe` block in `infra/modules/container_apps/main.tf`.

---

## Ingestion Dead-Letter Queue Issues

### A document is stuck in "processing" status and never completes

**Symptom:** A user uploaded a file. The status store shows `status=processing` but the file never reaches `completed`. Checking the ingestion queue shows no active messages.

**Cause:** The ingestion job failed more than `INGESTION_MAX_RETRIES` times (default 3). The message was forwarded to the `ingestion-failed` queue and the status was updated to `failed`. The status store may not have been updated if the DLQ write itself also failed.

**Steps:**
1. Check the status store directly: look up the filename in Azure Table Storage, table `ingstatus`
2. Check the `ingestion-failed` queue in Azure Storage — the original Event Grid message will be there
3. Check the Container Apps Job logs in Application Insights for the root cause error:
   ```
   az containerapp job logs show --name job-ingestion-dev --resource-group rg-aoairag-dev
   ```
4. Common root causes: corrupt PDF, Document Intelligence quota exceeded, embedding API rate limit

### How to re-queue a document from the dead-letter queue

After fixing the root cause (e.g. increasing Document Intelligence quota, fixing a corrupt file), re-queue the message manually:

```bash
# Get the message content from the dead-letter queue
az storage message get \
  --queue-name ingestion-failed \
  --account-name <your-storage-account> \
  --auth-mode login

# Send it back to the main ingestion queue
az storage message put \
  --queue-name ingestion-events \
  --account-name <your-storage-account> \
  --content "<original-message-content>" \
  --auth-mode login
```

---

## Advanced RAG Feature Issues

### HyDE enabled but answers seem worse than before

**Symptom:** After enabling `USE_HYDE=true`, retrieval quality dropped for some questions.

**Likely cause:** HyDE works best for questions where the answer structure differs significantly from the question structure. For very specific keyword queries (product names, document titles, exact phrases), the hypothetical answer may introduce noise. BM25 always uses the original query, but the vector component is replaced.

**Fix:** HyDE and standard query rewriting are independent. Try enabling `USE_QUERY_REWRITING=true` alongside HyDE for multi-turn, or disable HyDE for a keyword-heavy document set and re-evaluate.

### CRAG blocking all queries — no answers returned

**Symptom:** After enabling `USE_CRAG=true`, almost every question returns "I wasn't able to find relevant information."

**Cause:** `CRAG_MIN_SCORE=0.25` may be too strict for your document set, especially if semantic ranking is not enabled (`USE_SEMANTIC_RANKER=false`). Without semantic ranking, `reranker_score` is `null` and the raw BM25/vector score is used — these often fall below 0.25 for dense technical documents.

**Fix options:**
- Lower the threshold: `CRAG_MIN_SCORE=0.10`
- Enable semantic ranking: `USE_SEMANTIC_RANKER=true` (provides more reliable 0–4 scores)
- Check the "thinking" panel in the UI — it shows the exact score and threshold for each query

### Contextual retrieval is very slow during ingestion

**Symptom:** After enabling `USE_CONTEXTUAL_RETRIEVAL=true`, document ingestion takes significantly longer.

**Expected behaviour:** Each chunk requires one LLM call. For a 100-page document with ~400 chunks, this is 400 calls batched at 20 concurrent. With Azure OpenAI at typical latency, expect 30–90 seconds of additional time per 100 pages.

**If it is too slow:**
- Reduce `_MAX_CONCURRENT` in `ingestion/contextualizer.py` if you are hitting rate limits
- Increase it (up to your TPM quota) if your Azure OpenAI deployment has high throughput capacity
- For large batch ingestion via `prepdocs.py`, run it overnight or increase Container Apps Job CPU/memory

---

## Getting Help

If you encounter an error not listed here:

1. Check the Container App logs: `az containerapp logs show --name ca-aoairag-dev --resource-group rg-aoairag-dev`
2. Check Application Insights for request traces and exceptions
3. Run the tests to isolate whether the issue is in code or configuration: `pytest tests/ --tb=long`
4. Check that all environment variables are correctly set: `python -c "from core.config import settings; print(settings.azure_openai_endpoint)"`
