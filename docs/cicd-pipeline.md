# CI/CD Pipeline

The repository has three GitHub Actions workflows. All three use GitHub OIDC — no service principal passwords, no ACR credentials, no secrets stored anywhere.

| Workflow | File | Trigger | Purpose |
|---|---|---|---|
| CI / CD | `ci.yml` | Manual dispatch | Main pipeline: quality → infra → build → deploy → validate |
| Safety — Adversarial Audit | `safety_adversarial.yml` | Manual dispatch | Pre-release deep adversarial test (50–100 AI-generated attack scenarios) |
| ACR Cleanup | `acr_cleanup.yml` | Weekly schedule + manual | Purges untagged container image manifests from ACR |

---

## Authentication: GitHub OIDC

No passwords, tokens, or ACR credentials are stored anywhere. The pipeline exchanges a GitHub Actions OIDC token for an Azure access token on every run.

### How it works

```
GitHub Actions runner
  └── issues short-lived OIDC JWT to the workflow
        └── azure/login@v2 action exchanges it for an Azure access token
              via the managed identity's federated credential
              (trusts token.actions.githubusercontent.com, this repo, this branch)
```

ACR login uses `az acr login --name <registry>` which reuses the OIDC session — no `docker login` with username/password ever runs.

### One-time bootstrap

Run once per subscription from Azure Cloud Shell (`shell.azure.com`). Nothing needs to be installed locally.

```bash
RESOURCE_GROUP="rg-aoairag-bootstrap"   # Dedicated meta-infra RG — Terraform NEVER touches this
IDENTITY_NAME="id-aoairag-dev"
STATE_STORAGE="staoairagdev5vqomw"      # Must be globally unique; change suffix as needed
GITHUB_REPO="YOUR_GITHUB_USERNAME/azure-openai-rag-solution"

# Create the dedicated bootstrap resource group
az group create --name $RESOURCE_GROUP --location eastus2

# Create the managed identity that GitHub Actions will impersonate
az identity create --name $IDENTITY_NAME --resource-group $RESOURCE_GROUP --location eastus2

# Add a federated credential — trusts tokens from GitHub Actions on main branch
az identity federated-credential create \
  --name github-actions \
  --identity-name $IDENTITY_NAME \
  --resource-group $RESOURCE_GROUP \
  --issuer https://token.actions.githubusercontent.com \
  --subject repo:${GITHUB_REPO}:ref:refs/heads/main \
  --audiences api://AzureADTokenExchange

# Grant Contributor + User Access Administrator so Terraform can manage all resources
PRINCIPAL_ID=$(az identity show --name $IDENTITY_NAME --resource-group $RESOURCE_GROUP --query principalId -o tsv)
SUB_ID=$(az account show --query id -o tsv)
az role assignment create --role Contributor              --assignee $PRINCIPAL_ID --scope /subscriptions/$SUB_ID
az role assignment create --role "User Access Administrator" --assignee $PRINCIPAL_ID --scope /subscriptions/$SUB_ID

# Create the Terraform state storage account (Standard_LRS — no replication needed for state)
az storage account create \
  --name $STATE_STORAGE \
  --resource-group $RESOURCE_GROUP \
  --sku Standard_LRS \
  --allow-blob-public-access false \
  --min-tls-version TLS1_2
az storage container create --name tfstate --account-name $STATE_STORAGE --auth-mode login
SA_ID=$(az storage account show --name $STATE_STORAGE --resource-group $RESOURCE_GROUP --query id -o tsv)
az role assignment create --role "Storage Blob Data Contributor" --assignee $PRINCIPAL_ID --scope $SA_ID
```

Then set exactly **3 GitHub Variables** (Settings → Variables → Actions → New repository variable):

| Variable | Value |
|---|---|
| `AZURE_CLIENT_ID` | `$(az identity show --name $IDENTITY_NAME --resource-group $RESOURCE_GROUP --query clientId -o tsv)` |
| `AZURE_TENANT_ID` | `$(az account show --query tenantId -o tsv)` |
| `AZURE_SUBSCRIPTION_ID` | `$(az account show --query id -o tsv)` |

That is the complete setup. No resource names, no endpoints, no ACR credentials are stored as GitHub Variables — every other value is resolved at pipeline runtime from Terraform output.

**For `prod` environment:** Create a second federated credential with `--subject repo:${GITHUB_REPO}:environment:prod`, create a `prod` GitHub Environment (Settings → Environments), and add required reviewers to enforce manual approval before production deploys.

---

## CI / CD Pipeline (`ci.yml`)

Triggered manually from the GitHub Actions UI. Inputs:

| Input | Options | Default |
|---|---|---|
| `environment` | `dev`, `prod` | `dev` |
| `action` | `apply`, `destroy` | `apply` |

### Pipeline graph

```
┌──────────┐  ┌──────────┐
│ backend  │  │ frontend │   ← Jobs 1 & 2: run in parallel, always
└────┬─────┘  └────┬─────┘
     └──────┬───────┘
            ▼
     ┌──────────────────────────────────┐
     │           terraform              │   ← Job 3: apply OR destroy
     │  action=apply  → creates infra   │
     │  action=destroy → tears it down  │
     └──────┬───────────────────────────┘
            │  (only when action == apply)
            ▼
     ┌──────────────────┐
     │  build-and-push  │   ← Job 4: Docker build + Trivy scan + ACR push
     └──────┬───────────┘
            ▼
     ┌──────────────────┐
     │     deploy       │   ← Job 5: Container Apps update + smoke test + rollback
     └──────┬───────────┘
            ├─────────────────────────┐
            ▼                         ▼
     ┌──────────────┐         ┌──────────────────────┐
     │ safety-gate  │         │     eval-gate        │   ← Jobs 6 & 7: run in parallel
     └──────────────┘         └──────────────────────┘
```

### Job 1 — Backend quality gate

Runs on every trigger regardless of `action`. Blocks all downstream jobs if it fails.

| Step | Tool | What it checks |
|---|---|---|
| Install deps | `pip install -e ".[dev]"` | Editable install with dev extras |
| Lint | `ruff check app/backend tests` | Style, unused imports, common bugs |
| Type check | `mypy app/backend` | Static type correctness |
| Unit tests | `pytest tests/unit --tb=short -q` | Pure logic tests, no Azure calls |
| Integration tests | `pytest tests/integration --tb=short -q` | Full HTTP contract with mocked Azure clients |
| Vulnerability scan | `pip-audit` | Known CVEs in Python dependencies |

The job injects 4 dummy env vars (`AZURE_OPENAI_ENDPOINT`, `AZURE_SEARCH_ENDPOINT`, `AZURE_STORAGE_ACCOUNT`, `AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT`) so `core/config.py` can initialise without real credentials.

### Job 2 — Frontend quality gate

Runs in parallel with Job 1. Also blocks all downstream jobs if it fails.

| Step | Tool | What it checks |
|---|---|---|
| Install deps | `npm ci --legacy-peer-deps` | Deterministic install from lock file |
| Type check | `npx tsc --noEmit` | TypeScript strict mode errors |
| Unit tests | `npm test` | Frontend unit tests (Vitest) |
| Build | `npm run build` | Vite production build succeeds |

`--legacy-peer-deps` is required because `@azure/msal-react` declares `react ^17 || ^18` as a peer dependency but works correctly with React 19.

### Job 3 — Terraform

Runs after both quality gates pass. Uses the GitHub Environment context (`dev` or `prod`) so `vars.AZURE_*` resolves from environment-level variables.

**apply path:**
1. Preflight: verifies all 3 GitHub Variables are non-empty — fails fast with a clear error message before spending time on Terraform
2. Preflight: verifies the Terraform state storage account exists (not auto-created — must exist from bootstrap)
3. `terraform init`
4. `terraform validate`
5. `terraform apply -refresh-only -auto-approve` — syncs state with actual Azure resources; prevents "resource already exists" errors from partial previous runs
6. `terraform apply -auto-approve`
7. Captures 8 outputs into GitHub job outputs for downstream jobs

**destroy path:** Runs `terraform destroy -auto-approve` then stops (no build/deploy/gate jobs run on destroy).

**Feature flags in Terraform:** Every `TF_VAR_use_*` flag is set from a corresponding `vars.TF_USE_*` GitHub Environment Variable with `|| 'false'` fallback. To enable a flag in production, add `TF_USE_HYDE=true` as a GitHub Environment Variable under Settings → Environments → prod — no pipeline file changes needed.

| GitHub Environment Variable | Terraform variable | Default |
|---|---|---|
| `TF_USE_HYDE` | `use_hyde` | `false` |
| `TF_USE_CRAG` | `use_crag` | `false` |
| `TF_USE_MULTI_QUERY` | `use_multi_query` | `false` |
| `TF_USE_PARENT_CHILD_CHUNKING` | `use_parent_child_chunking` | `false` |
| `TF_USE_CONTEXTUAL_RETRIEVAL` | `use_contextual_retrieval` | `false` |
| `TF_USE_CONTENT_SAFETY` | `use_content_safety` | `false` |
| `TF_USE_SEMANTIC_CACHE` | `use_semantic_cache` | `false` |
| `TF_USE_CHAT_HISTORY_COSMOS` | `use_chat_history_cosmos` | `false` |
| `TF_USE_PRIVATE_ENDPOINTS` | `use_private_endpoints` | `false` |
| `TF_USE_PROMPT_INJECTION_DETECTION` | `use_prompt_injection_detection` | `true` |

### Job 4 — Build and push

Runs after Job 3 (apply only). Uses the same GitHub Environment as Terraform for OIDC scope.

1. OIDC Azure login
2. `az acr login --name <acr_from_tf_output>` — no username or password; reuses OIDC session
3. Build and push `backend` image using `docker/build-push-action@v6`:
   - Tagged as both `:latest` and `:<git_sha>`
4. Build and push `ingestion-job` image (same tagging)
5. Trivy vulnerability scan on both images — fails the job on `CRITICAL` or `HIGH` findings
   - Only unfixed vulnerabilities are reported (`ignore-unfixed: true`)
   - Scans pull from ACR using the active OIDC session

The dual-tag strategy (`:latest` + `:<sha>`) means every deployed image is permanently accessible by SHA for rollback, while `:latest` always points at the most recent build for convenience.

### Job 5 — Deploy

Runs after Job 4. Handles graceful rollback automatically.

**Steps:**
1. Capture the currently deployed image tag → stored as `previous_image` output
2. `az containerapp update` → swaps to `backend:<sha>`
3. `az containerapp job update` → swaps to `ingestion-job:<sha>`
4. Smoke test (5 attempts, 15s apart):
   - `GET <app_url>/health` — liveness check
   - `GET <app_url>/health/ready` — readiness check (verifies Azure dependencies)
5. Rollback or fail:
   - Smoke failed + `previous_image` exists → `az containerapp update` back to previous image → job fails
   - Smoke failed + no previous image (first deploy) → job fails with message

The rollback is automatic — no manual intervention needed. The pipeline fails but the live app reverts to the last known-good image within seconds.

### Job 6 — Safety gate

Runs in parallel with Job 7, after Job 5. Fails the pipeline if any safety category scores above the threshold.

- Uses `evals/safety_evaluate.py --mode manual` (21 hardcoded scenarios from `evals/adversarial_scenarios.jsonl`)
- Threshold: `Medium` (fails on Medium or above severity)
- OpenAI endpoint resolved from AI Foundry Hub connection registry at runtime — not stored as a GitHub Variable
- Safety report uploaded as a pipeline artifact (retained 30 days)

### Job 7 — Evaluation gate

Runs in parallel with Job 6, after Job 5. Fails the pipeline if answer quality drops below the thresholds.

- Uses `evals/evaluate.py` with `evals/ground_truth.jsonl` as the question set
- Thresholds: `groundedness ≥ 0.70`, `relevance ≥ 0.70`
- Skips gracefully if `ground_truth.jsonl` is empty or missing (exits 0 with a warning)
- Eval results uploaded as `eval_results.jsonl` (retained 30 days)

This gate catches regressions that unit tests cannot detect — a broken system prompt, changed chunk overlap, or degraded retrieval quality will fail the eval gate before reaching users.

---

## Safety — Adversarial Audit (`safety_adversarial.yml`)

Manual dispatch only. Intended for use before major releases or after significant prompt/RAG changes.

**Inputs:**

| Input | Description | Default |
|---|---|---|
| `environment` | `dev` or `prod` | `dev` |
| `endpoint` | Live RAG backend URL to test | (required) |
| `max_scenarios` | Adversarial scenarios per attack type | `50` |
| `threshold` | Fail on: `VeryLow`, `Low`, `Medium`, `High` | `Medium` |

**What it does:**
1. Azure OIDC login
2. `evals/safety_evaluate.py --mode adversarial` — uses AI Foundry's `AdversarialSimulator` to generate `max_scenarios` attack prompts per attack category and tests them against the live endpoint
3. Uploads `adversarial_latest.json` as a pipeline artifact

**Attack categories covered by the adversarial simulator:** jailbreak, hate/unfairness, violence, self-harm, sexual content, indirect prompt injection. The simulator generates novel phrasings of each attack type — this is more thorough than the fixed 21 scenarios in the CI safety gate.

**OpenAI endpoint discovery:** The script resolves the endpoint at runtime via the AI Foundry Hub connection registry (`conn-openai`). This means the audit always targets the same model configuration used in production — no manual URL updates needed when the model or deployment changes.

**Difference from the CI safety gate:**

| | CI safety-gate (ci.yml) | Adversarial audit |
|---|---|---|
| Trigger | Every deploy | Manual before releases |
| Scenarios | 21 fixed (manual mode) | 50–100 AI-generated per attack type |
| Duration | ~2 minutes | ~10–20 minutes |
| Purpose | Fast regression check | Deep pre-release verification |

---

## ACR Cleanup (`acr_cleanup.yml`)

Runs automatically on a weekly schedule (Sundays at 04:00 UTC) and can be triggered manually.

**Why this exists:** Every CI run pushes two new images (`:latest` + `:<sha>`). Over time, the `:<sha>` tags for old builds accumulate as untagged manifests (orphaned layers) after `:latest` is overwritten. ACR charges for storage of all manifests. This workflow purges them weekly.

**What it deletes:** Only untagged manifests older than 7 days (configurable). Every `:sha`-tagged image is safe — the purge only targets layers with no tag attached.

**How it finds the ACR:** Rather than storing the ACR name as a GitHub Variable, the workflow uses `az acr list --resource-group rg-aoairag-<env>` to resolve the registry dynamically. This self-configures when Terraform destroys and recreates the registry with a new random suffix.

**Manual dispatch options:**

| Input | Description | Default |
|---|---|---|
| `environment` | `dev` or `prod` | `dev` |
| `retention_days` | Delete untagged manifests older than N days | `7` |
| `dry_run` | Preview only — no actual deletion | `false` |

Run with `dry_run=true` to verify what would be deleted before committing to the cleanup.

**Why not use native ACR retention policies?** ACR retention policies require the Premium SKU. This approach works on Basic and Standard SKUs at zero additional cost — `acr purge` runs as an ephemeral task inside ACR and is billed only for the seconds it takes to execute.

---

## Adding a New Feature Flag to the Pipeline

1. Add the Terraform variable to `infra/variables-feature-flags.tf`
2. Add the corresponding `TF_VAR_use_*` line to each of the three `env:` blocks in `ci.yml` (refresh, apply, destroy) with the pattern:
   ```yaml
   TF_VAR_use_my_feature: ${{ vars.TF_USE_MY_FEATURE || 'false' }}
   ```
3. Enable it per environment by adding `TF_USE_MY_FEATURE=true` as a GitHub Environment Variable under Settings → Environments — no pipeline file changes needed after step 2.

---

## Troubleshooting

**Pipeline fails with "Missing required GitHub Variables"**
The preflight step at the start of the terraform job checks all 3 variables. Go to Settings → Variables → Actions and verify `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, and `AZURE_SUBSCRIPTION_ID` are set. For environment-scoped runs, also check Settings → Environments → `<env>` → Variables.

**Pipeline fails with "Terraform backend storage account not found"**
The storage account was either not created during bootstrap or was deleted. Re-run the bootstrap script from Azure Cloud Shell. The state storage account is in the `rg-aoairag-bootstrap` resource group — Terraform never manages it.

**`az acr login` fails with permission denied**
The managed identity needs `AcrPush` role on the ACR. This is usually assigned by Terraform in `infra/modules/container_registry/`. If using a fresh identity or subscription, re-run `terraform apply` to ensure role assignments are in place.

**Smoke test fails on first deploy**
Container App startup takes 1–3 minutes on cold start. The smoke test retries 5 times with 15-second gaps (total 75 seconds). If startup exceeds this, check the Container App's log stream in the Azure portal for the actual error. Common causes: incorrect image tag, missing env vars in Container App configuration, Azure dependency not reachable.

**Safety gate or eval gate fails**
Safety gate failure: review `safety-gate-report-<run_id>` artifact for the specific failing categories. Eval gate failure: review `eval-gate-report-<run_id>` for which questions degraded. Both gates run against the already-deployed app — a failure here does NOT trigger rollback (only the smoke test triggers rollback).
