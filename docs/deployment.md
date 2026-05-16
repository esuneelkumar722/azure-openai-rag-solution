# Deployment Guide

This guide covers everything from the first `terraform apply` to automated CI/CD deployments. It includes the local development workflow, cloud deployment steps, and the complete CI/CD pipeline explanation.

---

## Terraform Remote State (Critical)

### Why Remote State is Required

Terraform tracks what Azure resources it has created in a **state file**. Without remote state, this file lives only on your local machine. This creates a critical problem for CI/CD:

```
WITHOUT remote state (broken):

  Your laptop          GitHub Actions runner
  ─────────────        ──────────────────────
  Has state file       NO state file (clean Ubuntu runner each time)
  terraform apply OK   terraform apply → "Plan: 37 to add"
                       → tries to create EVERYTHING from scratch
                       → resource group already exists → ERROR
                       → random token regenerated → ALL resource names change
```

Every CI/CD run on a fresh runner starts with zero state, causing two failures:
1. **Conflict errors** — every resource "already exists" in Azure
2. **Name drift** — `random_string.token` generates a new value, so ACR, OpenAI, Storage names would all change, breaking the application configuration

### The Solution: Remote State in Azure Blob Storage

The state file is stored in Azure Blob Storage instead of locally. Both your laptop and GitHub Actions read/write the **same state file**.

```
WITH remote state (correct):

  Your laptop              GitHub Actions runner
  ─────────────            ──────────────────────
  Reads state from Azure   Reads state from Azure
  Sees existing resources  Sees existing resources
  terraform apply → "No changes" (or only real changes)
```

### Where State is Stored

The state is stored in the **same storage account** as the application blobs, in a separate container named `tfstate`. Using the same storage account avoids creating additional Azure services and means both your developer account and the managed identity already have `Storage Blob Data Contributor` access — no additional RBAC setup needed.

**Container:** `tfstate`
**State file key:** `aoairag.tfstate`

### Authentication for State Access

`use_azuread_auth = true` in the backend config means:
- **Locally:** Your `az login` session is used — no extra credentials needed
- **GitHub Actions:** The OIDC managed identity (from `azure/login@v2`) is used — no client secret needed

### Important Warning — Destroying Infrastructure

If you run `terraform destroy`, the storage account (and its `tfstate` container) will be destroyed along with everything else. **Backup the state before destroying:**

```bash
az storage blob download \
  --account-name <your-storage-account> \
  --container-name tfstate \
  --name aoairag.tfstate \
  --file aoairag.tfstate.backup \
  --auth-mode login
```

### Recreating Infrastructure After Destroy

When you run `terraform destroy`, **only the app infrastructure in `rg-aoairag-dev` is destroyed**. The Terraform state storage account and managed identity live in `rg-aoairag-bootstrap` — a separate resource group that Terraform never manages and never destroys.

This means the chicken-and-egg problem no longer exists. After a destroy:

1. **Run the pipeline again with `action=apply`** — Terraform initializes against the existing state backend and recreates all app infrastructure from scratch.

That's it. No manual recovery steps needed.

If for any reason `rg-aoairag-bootstrap` or the state storage was manually deleted, re-run the full bootstrap from the [CI/CD Pipeline Setup](#cicd-pipeline-setup) section above.

---

## Infrastructure Overview

All Azure resources are defined as Terraform modules in `infra/`. Terraform is **idempotent** — you can run `terraform apply` any number of times safely. On first run, it creates everything. On subsequent runs, it only changes what has changed in the configuration.

```
infra/
├── main.tf                     Root: calls all modules, defines RBAC assignments
├── variables.tf                Input variables (location, project name, etc.)
├── variables-feature-flags.tf  One variable per feature flag
├── locals.tf                   Resource naming conventions
├── locals-app-env.tf           Maps Terraform outputs → Container App env vars
├── outputs.tf                  Values exported after apply (endpoints, etc.)
└── modules/
    ├── openai/                 Azure OpenAI + GPT-5.1 + text-embedding-3-large
    ├── search/                 Azure AI Search (Standard, semantic ranker enabled)
    ├── storage/                Blob Storage + Storage Queue
    ├── document_intelligence/  Azure Document Intelligence
    ├── container_registry/     Azure Container Registry (ACR)
    ├── container_apps/         Container App + managed identity + OIDC credential
    ├── ingestion_job/          Container Apps Job + Event Grid + KEDA trigger
    ├── monitoring/             Log Analytics + Application Insights
    ├── speech/                 Azure Speech Service (optional — use_speech_output_azure)
    ├── cosmos/                 Cosmos DB (optional — use_chat_history_cosmos)
    ├── ai_foundry/             AI Foundry Hub + Project (optional — use_ai_project)
    ├── network/                VNet + Private Endpoints (optional — use_private_endpoints)
    └── alerts/                 Azure Monitor action group + metric alerts
```

### How `locals-app-env.tf` Works

This file is the bridge between Terraform infrastructure outputs and the running application. It maps every feature flag and service endpoint into Container App environment variables:

```hcl
# infra/locals-app-env.tf (excerpt)
locals {
  app_env_vars = {
    AZURE_OPENAI_ENDPOINT             = module.openai.endpoint
    AZURE_SEARCH_ENDPOINT             = module.search.endpoint
    AZURE_STORAGE_ACCOUNT             = module.storage.storage_account_name
    USE_VECTORS                       = tostring(var.use_vectors)
    USE_SEMANTIC_RANKER               = tostring(var.use_semantic_ranker)
    USE_CHAT_HISTORY_COSMOS           = tostring(var.use_chat_history_cosmos)
    AZURE_COSMOS_ACCOUNT              = try(module.cosmos[0].cosmos_account_name, "")
    ...
  }
}
```

When you change `use_chat_history_cosmos = true` in `terraform.tfvars` and run `terraform apply`, the Container App's environment variables are updated to include the Cosmos account name and set `USE_CHAT_HISTORY_COSMOS=true`. The application picks up the new configuration on next startup — no rebuild needed.

> **CI pipeline:** Feature flags are controlled via GitHub Environment Variables (not hardcoded in the pipeline). See [Feature Flags in CI](#feature-flags-in-ci) for details.

---

## First-Time Deployment (Bootstrap)

### Step 1: Prerequisites

```bash
# Verify all tools are installed
az --version        # Azure CLI 2.60+
terraform version   # Terraform 1.9+
python --version    # Python 3.12+
node --version      # Node.js 22+
```

Log in to Azure:
```bash
az login
az account show --query "{name:name,id:id}" -o table
```

If you have multiple subscriptions and need to switch:
```bash
az account set --subscription "your-subscription-name"
```

### Step 2: Configure Terraform Variables

```bash
cd infra

# Get your Azure AD object ID (needed for RBAC — grants you the same
# permissions as the Container App so prepdocs.py works from your machine)
az ad signed-in-user show --query id -o tsv

# Create terraform.tfvars
cat > terraform.tfvars << 'EOF'
user_object_id = "paste-your-object-id-here"
EOF
```

Optional: enable additional services from the start:
```hcl
# terraform.tfvars — optional additions
use_chat_history_cosmos     = true      # server-side conversation history
use_ai_project              = true      # AI Foundry for adversarial evaluation
use_speech_output_azure     = true      # Azure Neural TTS
environment                 = "prod"    # disables /docs, upgrades Storage to ZRS, ACR to Standard, enables KV purge protection
use_private_endpoints       = true      # VNet + private endpoints for OpenAI, Search, Storage
conversation_ttl_seconds    = 7776000   # 90-day auto-expiry for Cosmos conversation history
```

### Step 3: Deploy Infrastructure

```bash
terraform init   # downloads provider plugins (~30 seconds)
terraform plan   # shows what will be created (optional but recommended)
terraform apply  # creates all Azure resources
```

Terraform shows a list of resources and asks for confirmation. Type `yes`.

**What is created (complete list):**
- Azure Resource Group: `rg-aoairag-dev`
- Azure OpenAI account with gpt-5.1 and text-embedding-3-large deployments
- Azure AI Search (Standard tier, semantic ranking enabled)
- Azure Document Intelligence
- Azure Blob Storage with `documents` and `document-images` containers
- Azure Storage Queue (`ingestion-events`)
- Azure Container Registry (ACR, admin disabled)
- Azure Container Apps Environment (with Log Analytics)
- Azure Container App (placeholder image initially)
- Azure Container Apps Job (for event-driven ingestion)
- User-Assigned Managed Identity with federated OIDC credential for GitHub Actions
- Azure Log Analytics Workspace
- Azure Application Insights
- All RBAC role assignments (managed identity + your user account)
- Event Grid subscription (BlobCreated → Storage Queue)
- Diagnostic settings (OpenAI, Search, Storage → Log Analytics)
- *(optional)* VNet + 3 private endpoints (when `use_private_endpoints = true`)
- *(optional)* Cosmos DB conversation TTL (when `conversation_ttl_seconds` is set)

**Time:** 10-15 minutes on first run.

### Step 4: Note the Outputs

After apply completes, Terraform prints outputs:
```
openai_endpoint                = "https://oai-aoairag-dev-abc123.openai.azure.com/"
search_endpoint                = "https://srch-aoairag-dev-abc123.search.windows.net"
storage_account_name           = "staoairagdevimjsi0"
document_intelligence_endpoint = "https://doci-aoairag-dev-abc123.cognitiveservices.azure.com/"
container_registry_server      = "acraoairagdevimjsi0.azurecr.io"
managed_identity_client_id     = "<managed-identity-client-id>"
app_url                        = "https://ca-aoairag-dev.braveglacier.eastus2.azurecontainerapps.io"
app_insights_connection_string = <sensitive>
```

Retrieve any output at any time:
```bash
terraform output managed_identity_client_id
terraform output -raw app_insights_connection_string
```

### Step 5: Configure Local Environment

```bash
cd ..   # back to project root
cp .env.sample .env
```

Auto-fill from Terraform outputs:
```bash
cd infra && terraform output -json | python3 - << 'EOF'
import json, sys
data = json.load(sys.stdin)
mappings = {
    "AZURE_OPENAI_ENDPOINT": "openai_endpoint",
    "AZURE_SEARCH_ENDPOINT": "search_endpoint",
    "AZURE_STORAGE_ACCOUNT": "storage_account_name",
    "AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT": "document_intelligence_endpoint",
    "APPLICATIONINSIGHTS_CONNECTION_STRING": "app_insights_connection_string",
}
for env_key, tf_key in mappings.items():
    if tf_key in data:
        print(f'{env_key}={data[tf_key]["value"]}')
EOF
cd ..
```

Paste the output into your `.env` file.

---

## Docker Image Deployment

### Building with ACR Tasks (No Local Docker Required)

Azure Container Registry can build Docker images in the cloud — you do not need Docker installed locally:

```bash
# Build backend image (runs in Azure, not on your machine)
az acr build \
  --registry acraoairagdevimjsi0 \
  --resource-group rg-aoairag-dev \
  --image backend:latest \
  --file app/backend/Dockerfile \
  .

# Build ingestion job image
az acr build \
  --registry acraoairagdevimjsi0 \
  --resource-group rg-aoairag-dev \
  --image ingestion-job:latest \
  --file app/backend/Dockerfile.job \
  .
```

The build context (your project files) is uploaded to Azure, built there, and the image is stored in ACR. No Docker daemon needed.

### Deploying to Container Apps

```bash
# Deploy backend
az containerapp update \
  --name ca-aoairag-dev \
  --resource-group rg-aoairag-dev \
  --image acraoairagdevimjsi0.azurecr.io/backend:latest

# Deploy ingestion job
az containerapp job update \
  --name job-ingestion-dev \
  --resource-group rg-aoairag-dev \
  --image acraoairagdevimjsi0.azurecr.io/ingestion-job:latest
```

The `Makefile` provides shortcuts:
```bash
make build   # runs az acr build for both images
make deploy  # runs az containerapp update for both
```

---

## CI/CD Pipeline

The GitHub Actions pipeline automates everything after the one-time bootstrap.

### Pipeline Architecture

```
Manual trigger (Actions → "CI / CD" → Run workflow):

  You choose:
    environment: dev | prod
    action:      apply | destroy

Job 1: backend    ──┐
Job 2: frontend   ──┤ (parallel)
                    │  backend: ruff lint, mypy type check, unit tests, integration tests, pip-audit
                    │  frontend: tsc type check, vitest unit tests (49), production build
                    ↓
Job 3: terraform     apply → creates/updates all infrastructure
                     destroy → tears everything down
                     Outputs all resource names/URLs as job outputs
                    ↓  (skipped on destroy)
Job 4: build-and-push  OIDC ACR login (no credentials) + Docker build + push
                     + Trivy vulnerability scan (CRITICAL/HIGH, blocks deploy)
                    ↓  (skipped on destroy)
Job 5: deploy        capture previous image → deploy → smoke test (liveness + readiness)
                     → automatic rollback if smoke test fails
                    ↓  (skipped on destroy)
Job 6: safety-gate   post-deploy validation using URL from terraform outputs
Job 7: eval-gate     answer quality gate — groundedness + relevance thresholds
```

The pipeline **never runs automatically** on push — you trigger it intentionally when you want to deploy or destroy.

### One-Time Bootstrap (per subscription)

This is required **once** per Azure subscription before the pipeline can run. It creates the managed identity that GitHub uses to authenticate to Azure. No tools to install — run everything in [Azure Cloud Shell](https://shell.azure.com) (browser-based terminal).

**Step 1 — Open Cloud Shell**

Go to [shell.azure.com](https://shell.azure.com). You can use either **Bash** or **PowerShell** — both work. Make sure you are on the correct subscription:

```bash
az account show --query "{name:name, subscriptionId:id, tenantId:tenantId}" -o table
# Switch if needed:
az account set --subscription "your-subscription-name"
```

**Step 2 — Run the bootstrap**

> **Bash:**

```bash
RESOURCE_GROUP="rg-aoairag-bootstrap"       # Dedicated meta-infra RG — Terraform never touches this
IDENTITY_NAME="id-aoairag-dev"
STATE_STORAGE="staoairagdev5vqomw"           # Terraform backend storage (from infra/providers.tf)
GITHUB_REPO="YOUR_GITHUB_USERNAME/azure-openai-rag-solution"   # ← update this

# 1 — Resource group + managed identity
az group create --name $RESOURCE_GROUP --location eastus2
az identity create --name $IDENTITY_NAME --resource-group $RESOURCE_GROUP --location eastus2

# 2 — Federated credentials
# One for terraform/build jobs (ref:refs/heads/main)
# One per GitHub Environment used in the deploy job
az identity federated-credential create \
  --name github-actions-main \
  --identity-name $IDENTITY_NAME \
  --resource-group $RESOURCE_GROUP \
  --issuer https://token.actions.githubusercontent.com \
  --subject repo:${GITHUB_REPO}:ref:refs/heads/main \
  --audiences api://AzureADTokenExchange

# dev environment (required — deploy job uses environment:dev)
az identity federated-credential create \
  --name github-actions-env-dev \
  --identity-name $IDENTITY_NAME \
  --resource-group $RESOURCE_GROUP \
  --issuer https://token.actions.githubusercontent.com \
  --subject repo:${GITHUB_REPO}:environment:dev \
  --audiences api://AzureADTokenExchange

# prod environment (add when you want to enable prod deployments)
# az identity federated-credential create \
#   --name github-actions-env-prod \
#   --identity-name $IDENTITY_NAME \
#   --resource-group $RESOURCE_GROUP \
#   --issuer https://token.actions.githubusercontent.com \
#   --subject repo:${GITHUB_REPO}:environment:prod \
#   --audiences api://AzureADTokenExchange

# 3 — Contributor role (Terraform needs this to create all resources)
PRINCIPAL_ID=$(az identity show --name $IDENTITY_NAME --resource-group $RESOURCE_GROUP --query principalId -o tsv)
SUB_ID=$(az account show --query id -o tsv)
az role assignment create \
  --role Contributor \
  --assignee $PRINCIPAL_ID \
  --scope /subscriptions/$SUB_ID

# 4 — User Access Administrator at subscription scope
# Terraform creates role assignments between app resources (OpenAI, Search, ACR, Storage).
# This role is scoped to subscription but only assigned to this specific managed identity
# which can only authenticate via OIDC from your repo + branch — no general risk.
# Scoping to the resource group is NOT sufficient: the RG is deleted on terraform destroy
# which deletes the role assignment too, breaking the next apply.
az role assignment create \
  --role "User Access Administrator" \
  --assignee $PRINCIPAL_ID \
  --scope /subscriptions/$SUB_ID

# 5 — Terraform backend storage (meta-infrastructure — created here once, NOT by Terraform)
az storage account create \
  --name $STATE_STORAGE \
  --resource-group $RESOURCE_GROUP \
  --sku Standard_LRS \
  --allow-blob-public-access false \
  --min-tls-version TLS1_2
az storage container create --name tfstate --account-name $STATE_STORAGE --auth-mode login

# 6 — Storage Blob Data Contributor (needed for use_azuread_auth in providers.tf)
SA_ID=$(az storage account show --name $STATE_STORAGE --resource-group $RESOURCE_GROUP --query id -o tsv)
az role assignment create --role "Storage Blob Data Contributor" --assignee $PRINCIPAL_ID --scope $SA_ID
```

> **PowerShell** (if Cloud Shell opened in PowerShell mode):

```powershell
$RESOURCE_GROUP  = "rg-aoairag-bootstrap"       # Dedicated meta-infra RG — Terraform never touches this
$IDENTITY_NAME   = "id-aoairag-dev"
$STATE_STORAGE   = "staoairagdev5vqomw"           # Terraform backend storage (from infra/providers.tf)
$GITHUB_REPO     = "YOUR_GITHUB_USERNAME/azure-openai-rag-solution"   # ← update this

# 1 — Resource group + managed identity
az group create --name $RESOURCE_GROUP --location eastus2
az identity create --name $IDENTITY_NAME --resource-group $RESOURCE_GROUP --location eastus2

# 2 — Federated credentials
az identity federated-credential create --name github-actions-main --identity-name $IDENTITY_NAME --resource-group $RESOURCE_GROUP --issuer https://token.actions.githubusercontent.com --subject "repo:${GITHUB_REPO}:ref:refs/heads/main" --audiences api://AzureADTokenExchange

# dev environment (required — deploy job uses environment:dev)
az identity federated-credential create --name github-actions-env-dev --identity-name $IDENTITY_NAME --resource-group $RESOURCE_GROUP --issuer https://token.actions.githubusercontent.com --subject "repo:${GITHUB_REPO}:environment:dev" --audiences api://AzureADTokenExchange

# prod environment — uncomment when you want to enable prod deployments:
# az identity federated-credential create --name github-actions-env-prod --identity-name $IDENTITY_NAME --resource-group $RESOURCE_GROUP --issuer https://token.actions.githubusercontent.com --subject "repo:${GITHUB_REPO}:environment:prod" --audiences api://AzureADTokenExchange

# 3 — Contributor role
$PRINCIPAL_ID = az identity show --name $IDENTITY_NAME --resource-group $RESOURCE_GROUP --query principalId -o tsv
$SUB_ID       = az account show --query id -o tsv
az role assignment create --role Contributor --assignee $PRINCIPAL_ID --scope /subscriptions/$SUB_ID

# 4 — User Access Administrator at subscription scope
# Survives terraform destroy/apply cycles — scoping to the RG is wrong because
# terraform destroy deletes the RG and all role assignments inside it.
az role assignment create --role "User Access Administrator" --assignee $PRINCIPAL_ID --scope /subscriptions/$SUB_ID

# 5 — Terraform backend storage
az storage account create --name $STATE_STORAGE --resource-group $RESOURCE_GROUP --sku Standard_LRS --allow-blob-public-access false --min-tls-version TLS1_2
az storage container create --name tfstate --account-name $STATE_STORAGE --auth-mode login

# 6 — Storage Blob Data Contributor role
$SA_ID = az storage account show --name $STATE_STORAGE --resource-group $RESOURCE_GROUP --query id -o tsv
az role assignment create --role "Storage Blob Data Contributor" --assignee $PRINCIPAL_ID --scope $SA_ID
```

**Step 3 — Get the 3 values for GitHub**

> **Bash:**

```bash
echo "AZURE_CLIENT_ID:       $(az identity show --name $IDENTITY_NAME --resource-group $RESOURCE_GROUP --query clientId -o tsv)"
echo "AZURE_TENANT_ID:       $(az account show --query tenantId -o tsv)"
echo "AZURE_SUBSCRIPTION_ID: $(az account show --query id -o tsv)"
```

> **PowerShell:**

```powershell
$CLIENT_ID = az identity show --name $IDENTITY_NAME --resource-group $RESOURCE_GROUP --query clientId -o tsv
$TENANT_ID = az account show --query tenantId -o tsv
$SUB_ID    = az account show --query id -o tsv
Write-Host "AZURE_CLIENT_ID:       $CLIENT_ID"
Write-Host "AZURE_TENANT_ID:       $TENANT_ID"
Write-Host "AZURE_SUBSCRIPTION_ID: $SUB_ID"
```

**Step 4 — Add to GitHub (Settings → Variables → Actions)**

| Variable | How to get it |
|---|---|
| `AZURE_CLIENT_ID` | Output of Step 3 above |
| `AZURE_TENANT_ID` | Output of Step 3 above |
| `AZURE_SUBSCRIPTION_ID` | Output of Step 3 above |

That is **all**. No secrets. No ACR credentials. No resource names. No URLs. Nothing else.

Every other value — ACR registry URL, container app name, OpenAI endpoint, deployment names — is read dynamically from `terraform output` at pipeline runtime. When you destroy and recreate infrastructure, all those values update automatically. You never need to touch GitHub settings again.

**Why these 3 values are not security sensitive:**
- `AZURE_TENANT_ID` and `AZURE_SUBSCRIPTION_ID` appear in every Azure portal URL and resource ID — they are identifiers, not credentials
- `AZURE_CLIENT_ID` is a GUID that identifies the managed identity — useless without a valid GitHub OIDC token issued specifically to your repo on your branch. A bad actor with all 3 values still cannot authenticate

### Running the Pipeline

Go to **Actions → "CI / CD" → Run workflow**. Choose:

- **environment:** `dev` (default) or `prod`
- **action:** `apply` (deploy/update) or `destroy` (tear down)

```
apply  → runs terraform apply + build + deploy + safety-gate
destroy → runs terraform destroy only (quality gates still run, nothing deployed)
```

### What Happens on Destroy

`terraform destroy` removes all Azure application resources:
- ACR, Container Apps, Azure OpenAI, AI Search, Storage, Document Intelligence, Cosmos DB, Speech, App Insights

The managed identity (`id-aoairag-dev`) is **protected by `prevent_destroy`** in Terraform — it survives. Your 3 GitHub Variables remain valid. The next time you trigger `action=apply`, Terraform recreates everything and the pipeline picks up all new values automatically.

### How the Pipeline Reads Infrastructure Values

The terraform job captures outputs immediately after apply and passes them as job outputs to downstream jobs:

```yaml
# terraform job output capture (from ci.yml)
echo "acr_registry=$(terraform output -raw container_registry_server)"
echo "container_app_name=$(terraform output -raw container_app_name)"
echo "app_url=$(terraform output -raw app_url)"
# ... etc
```

Downstream jobs reference them as:
```yaml
${{ needs.terraform.outputs.acr_registry }}
${{ needs.terraform.outputs.app_url }}
```

No manual copy-paste. No GitHub Variables to update. No secrets for resource names.

### New Developer / Fork

If you cloned or forked this repo, the original author's GitHub Variables are private to their repository — you have no access to them. You must run the full bootstrap with **your own Azure subscription** to get your own 3 values, then add them to **your fork's** GitHub settings (Settings → Variables → Actions). Everything else works identically.

### Switching Subscriptions

When moving to a different Azure subscription (e.g. from company learning subscription to personal):

1. Run the 4-command bootstrap on the new subscription
2. Update the 3 GitHub Variables with the new values
3. Trigger the pipeline — everything else resolves automatically

**Note:** If you ran `terraform destroy` on the old subscription before switching, that is fine — the pipeline on the new subscription starts fresh with `action=apply` and creates a completely independent set of resources.

### ACR Authentication — No Credentials

The pipeline uses `az acr login --name <registry>` instead of username/password tokens. This works because the pipeline is already authenticated to Azure via OIDC. Docker picks up the ACR credentials from the Azure CLI session — no token created, no token stored, no token to rotate.

### Pre-Release Safety Audit

Before major releases, trigger the full adversarial audit:

**GitHub UI:** Actions → "Safety — Adversarial Audit" → Run workflow

```
Inputs:
  environment:    dev | prod
  endpoint:       https://ca-aoairag-dev.<hash>.eastus2.azurecontainerapps.io
  max_scenarios:  50
  threshold:      Medium
```

The workflow uses GitHub OIDC — no service principal client secret needed. All Azure resource identifiers are stored as **GitHub Variables** (not Secrets) at the environment level. None of these values are credentials; storing them as Secrets adds no security benefit and makes the workflow inconsistent with the zero-secrets principle used throughout the pipeline.

Add these to your `dev` GitHub Environment (Settings → Environments → dev → Variables):

| Variable | How to get the value |
| --- | --- |
| `AZURE_RESOURCE_GROUP` | `terraform output -raw resource_group_name` |
| `AZURE_AI_PROJECT_NAME` | `terraform output -raw ai_project_name` |

`AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, and `AZURE_SUBSCRIPTION_ID` are already present from the main CI setup — no duplication needed.

**The OpenAI endpoint is NOT stored as a GitHub Variable.** Both `evals/safety_evaluate.py` and `evals/evaluate.py` resolve it at runtime via the Hub connection registry (`conn-openai`, registered by `infra/modules/ai_foundry/main.tf`). The Hub is the single source of truth for which model the audit and quality gates target — when the registered connection changes, every evaluation auto-follows without any workflow update. The quality gate keeps an `AZURE_OPENAI_ENDPOINT` env-var fallback so it remains functional when `use_ai_project=false`.

The workflow runs `evals/safety_evaluate.py --mode adversarial` using Azure AI Foundry's AdversarialSimulator to generate 50+ AI-crafted attack prompts. The report is saved as a pipeline artifact for 90 days.

Requires `use_ai_project=true` in `terraform.tfvars` and the AI Foundry project deployed.

---

## Rollback Procedure

### Automatic Rollback (CI Pipeline)

The deploy job captures the current Container App image before deploying the new one. After deployment, a smoke test checks both `/health` (liveness) and `/health/ready` (readiness — verifies Search and Storage are reachable). If either check fails after 5 retries, the pipeline automatically reverts to the previous image:

```
Deploy new image → Smoke test fails → Roll back to previous image → Job fails
```

This prevents a broken deployment from staying live. On first deploy (no previous image to roll back to), the job fails with a clear error.

### Manual Rollback

Every Docker image is tagged with both `:latest` and `:{git-sha}`. If a deployment causes problems after the pipeline completes:

```bash
# List recent Container App revisions
az containerapp revision list \
  --name ca-aoairag-dev \
  --resource-group rg-aoairag-dev \
  --output table

# Rollback to a previous image by its git SHA
az containerapp update \
  --name ca-aoairag-dev \
  --resource-group rg-aoairag-dev \
  --image acraoairagdevimjsi0.azurecr.io/backend:<previous-sha>
```

Because the SHA tag is immutable and maps to a specific git commit, rollback is fully deterministic — you know exactly which code version you are rolling back to.

---

## Updating Infrastructure Mid-Project

When you add a new feature that requires a new Azure service (for example, enabling Cosmos DB):

```bash
# 1. Update terraform.tfvars
use_chat_history_cosmos = true

# 2. Preview what will change
cd infra && terraform plan

# 3. Apply
terraform apply
# → Creates Cosmos DB account + database + container
# → Updates Container App env vars to include AZURE_COSMOS_ACCOUNT + USE_CHAT_HISTORY_COSMOS=true
```

The application configuration is automatically updated. No rebuild or redeployment needed for configuration changes — only code changes require a new Docker image.

---

## Feature Flags in CI

Feature flags in `variables-feature-flags.tf` default to `false`. When running locally you set them in the gitignored `terraform.tfvars`. In the CI pipeline they are read from **GitHub Environment Variables** — the same `dev`/`prod` environment where `AZURE_CLIENT_ID` lives.

This means each environment independently controls which features are on. A flag not set in GitHub Variables falls back to its terraform default (`false` for most flags).

**Add these to your `dev` GitHub Environment** (Settings → Environments → dev → Variables):

| Variable | Value | What it enables |
|---|---|---|
| `TF_USE_USER_UPLOAD` | `true` | Upload button in the UI |
| `TF_USE_SPEECH_INPUT` | `true` | Microphone / speech-to-text |
| `TF_USE_SPEECH_OUTPUT` | `true` | Read-aloud / text-to-speech |
| `TF_USE_LANGUAGE_PICKER` | `true` | Language selector |
| `TF_USE_AI_PROJECT` | `true` | AI Foundry project (required for safety evaluation) |
| `TF_USE_CONTENT_SAFETY` | `true` | Content Safety input/output filtering |
| `TF_USE_CHAT_HISTORY_COSMOS` | `true` | Persist chat history in Cosmos DB |
| `TF_USE_SEMANTIC_CACHE` | `true` | Semantic response caching |
| `TF_USE_REDIS_RATE_LIMIT` | `true` | Distributed rate limiting (Azure Cache for Redis) |
| `TF_USE_HYDE` | `true` | Hypothetical document embeddings for vector search |
| `TF_USE_CRAG` | `true` | Relevance gate — blocks generation on off-topic queries |
| `TF_USE_PARENT_CHILD_CHUNKING` | `true` | Hierarchical chunking (requires document re-ingestion) |
| `TF_USE_CONTEXTUAL_RETRIEVAL` | `true` | LLM-enriched chunk embeddings (requires document re-ingestion) |
| `TF_USE_PROMPT_INJECTION_DETECTION` | `true` (default) | Pattern-based prompt injection guard — enabled by default, no extra infrastructure |
| `TF_USE_MULTI_QUERY` | `true` | 3 parallel query variations + RRF fusion for broader recall |

You can also control infrastructure-level settings that are not feature flags:

| Variable | Default | What it controls |
| --- | --- | --- |
| `TF_OPENAI_API_VERSION` | `2024-10-21` | Azure OpenAI REST API version used by the application |
| `TF_MULTI_QUERY_COUNT` | `3` | Number of parallel query variations for multi-query RAG |
| `TF_CONVERSATION_TTL_SECONDS` | `-1` (no expiry) | Cosmos DB conversation history TTL |

Flags not in this table (`use_authentication`, `use_multimodal`, `use_integrated_vectorization`, etc.) require additional setup before enabling — see their descriptions in `infra/variables-feature-flags.tf`.

> **Re-ingestion required:** `USE_PARENT_CHILD_CHUNKING` and `USE_CONTEXTUAL_RETRIEVAL` change how documents are chunked and embedded. Enabling them in CI only affects documents ingested *after* the flag is set. Run `prepdocs.py` against your document set after enabling to rebuild the index with the new chunking strategy.

---

## Teardown

```bash
cd infra
terraform destroy
```

Destroys everything in `rg-aoairag-dev`. Takes ~5 minutes. All data (indexed documents, conversation history, blobs) is permanently deleted.

**Important:** `terraform destroy` also destroys the state backend storage account. See [Recreating Infrastructure After Destroy](#recreating-infrastructure-after-destroy) for the full recovery workflow.

**Document data after destroy:** The Azure AI Search index and all its content are deleted with the Search service. After a fresh `terraform apply` and deploy, the app recreates the empty index schema automatically at startup (same as it does for the Table Storage schema). You must re-upload your documents through the UI. This is by design: destroy means wipe everything.

**Cost-saving tip:** `terraform destroy` between development sessions and `terraform apply` to recreate — you pay only for the time resources exist. Budget ~15 minutes for recreation and ~5 minutes for document re-indexing.

---

## Environment Modes (`ENVIRONMENT` variable)

The `ENVIRONMENT` environment variable controls several runtime behaviours. Set it in `.env` for local development or in `terraform.tfvars` for deployed environments.

```bash
# .env
ENVIRONMENT=dev   # local / development
ENVIRONMENT=prod  # production deployment
```

| Behaviour | `dev` | `prod` |
|---|---|---|
| **Swagger UI** (`/docs`) | ✅ Enabled | ❌ Disabled |
| **OpenAPI JSON** (`/openapi.json`) | ✅ Enabled | ❌ Disabled |
| **Log level** | `DEBUG` — verbose, includes retrieval steps, prompt content | `INFO` — structured JSON only, no prompt content |
| **Unhandled exception details** | Full Python traceback returned in HTTP 500 body | Generic `{"detail": "Internal server error"}` — no stack trace exposure |
| **CORS default** | `http://localhost:5173` | Production frontend URL (set via `CORS_ALLOWED_ORIGINS`) |
| **Content-Type enforcement** | Relaxed — allows plain requests without strict headers | Strict — rejects malformed content-type headers |

> In Terraform, the `environment` input variable is passed directly as the `ENVIRONMENT` container env var. `terraform.tfvars` sets `environment = "dev"` by default — update to `"prod"` for production deployments.

**Why Swagger is disabled in prod:** The OpenAPI spec exposes every request/response schema and all endpoint paths. Leaving it enabled in production gives attackers a complete API map with no additional effort. Disable it with `ENVIRONMENT=prod` and rely on [api-reference.md](./api-reference.md) for documentation instead.
