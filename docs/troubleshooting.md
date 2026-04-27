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

## Getting Help

If you encounter an error not listed here:

1. Check the Container App logs: `az containerapp logs show --name ca-aoairag-dev --resource-group rg-aoairag-dev`
2. Check Application Insights for request traces and exceptions
3. Run the tests to isolate whether the issue is in code or configuration: `pytest tests/ --tb=long`
4. Check that all environment variables are correctly set: `python -c "from core.config import settings; print(settings.azure_openai_endpoint)"`
