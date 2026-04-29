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

When you run `terraform destroy`, the state backend storage account is destroyed too. This creates a chicken-and-egg problem: Terraform needs the backend to initialize, but the backend was destroyed. Follow these steps to recover:

1. **Set the correct subscription:**
   ```bash
   az account set --subscription "your-subscription-name"
   ```

2. **Create the resource group (if destroyed):**
   ```bash
   az group create --name rg-aoairag-dev --location eastus2
   ```

3. **Create a new storage account for state:**
   ```bash
   az storage account create --name <new-storage-account> --resource-group rg-aoairag-dev --location eastus2 --sku Standard_LRS --allow-blob-public-access false
   ```

4. **Create the tfstate container:**
   ```bash
   az storage container create --name tfstate --account-name <new-storage-account> --auth-mode login
   ```

5. **Assign yourself Storage Blob Data Contributor on the new account:**
   ```bash
   az role assignment create --assignee $(az ad signed-in-user show --query id -o tsv) --role "Storage Blob Data Contributor" --scope /subscriptions/<sub-id>/resourceGroups/rg-aoairag-dev/providers/Microsoft.Storage/storageAccounts/<new-storage-account>
   ```
   RBAC propagation can take up to 10 minutes.

6. **Update `providers.tf`** — change `storage_account_name` to match the new account name.

7. **Re-initialize and apply:**
   ```bash
   cd infra
   terraform init -reconfigure
   terraform apply
   ```

8. **If Terraform created a different storage account** (because `random_string` generated a new suffix), update `providers.tf` again with the Terraform-created name, then:
   ```bash
   terraform init -reconfigure
   terraform state push errored.tfstate   # if apply saved state locally before failing
   terraform apply
   ```

9. **Import manually-created resources** if Terraform reports conflicts:
   ```bash
   terraform import azurerm_resource_group.main /subscriptions/<sub-id>/resourceGroups/rg-aoairag-dev
   ```

10. **Update `.env` from new outputs:**
    ```bash
    terraform output
    ```
    Copy the new endpoints into `.env`.

11. **Re-index documents:**
    ```bash
    cd ../app/backend
    python prepdocs.py --dir ../../data/
    ```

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
    └── ai_foundry/             AI Foundry Hub + Project (optional — use_ai_project)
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
use_chat_history_cosmos     = true   # server-side conversation history
use_ai_project              = true   # AI Foundry for adversarial evaluation
use_speech_output_azure     = true   # Azure Neural TTS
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
Every push to main:

Job 1: backend    ──┐
Job 2: frontend   ──┤ (parallel) lint, tests, type check, build
                    ↓
Job 3: safety-gate   21 adversarial scenarios against live endpoint
                    ↓
Job 4: terraform     terraform apply (idempotent — ~30s if no changes)
                    ↓
Job 5: build-and-push  Docker build + push to ACR (both images)
                    ↓
Job 6: deploy        az containerapp update + health check

Pull requests: Only Jobs 1 and 2. No deployment.
```

### Setting Up CI/CD (One-Time)

After the first `terraform apply`, get the managed identity client ID:

```bash
terraform -chdir=infra output managed_identity_client_id
# → <managed-identity-client-id>
```

Add these to GitHub (Settings → Variables → Actions):

| Variable | Value |
|----------|-------|
| `AZURE_CLIENT_ID` | managed identity client ID from above |
| `AZURE_TENANT_ID` | your Azure tenant ID |
| `AZURE_SUBSCRIPTION_ID` | your subscription ID |
| `AZURE_USER_OBJECT_ID` | `az ad signed-in-user show --query id -o tsv` |
| `ACR_REGISTRY` | `acraoairagdevimjsi0.azurecr.io` |
| `CONTAINER_APP_NAME` | `ca-aoairag-dev` |
| `CONTAINER_APP_RG` | `rg-aoairag-dev` |
| `CONTAINER_APP_URL` | `https://ca-aoairag-dev....azurecontainerapps.io` |
| `INGESTION_JOB_NAME` | `job-ingestion-dev` |

Add these to GitHub (Settings → Secrets → Actions):

| Secret | Value |
|--------|-------|
| `ACR_USERNAME` | `github-actions-push` (from `az acr token create` output) |
| `ACR_PASSWORD` | the token password |
| `RAG_ENDPOINT` | the Container App URL (for safety gate) |
| `AZURE_OPENAI_ENDPOINT` | for safety gate scoring |
| `AZURE_OPENAI_CHAT_DEPLOYMENT` | `gpt-5.1` |

**Why variables not secrets for the Azure IDs?**
Variables are readable in workflow logs. Secrets are masked. Azure tenant IDs, client IDs, and subscription IDs are not sensitive — they appear in many public resources. Passwords and endpoints are sensitive and go in Secrets.

### How the Terraform Job Works

The terraform job runs on every push to main:

```yaml
# .github/workflows/ci.yml (terraform job excerpt)
- name: Azure login (OIDC — no client secret)
  uses: azure/login@v2
  with:
    client-id: ${{ vars.AZURE_CLIENT_ID }}
    tenant-id: ${{ vars.AZURE_TENANT_ID }}
    subscription-id: ${{ vars.AZURE_SUBSCRIPTION_ID }}

- name: Terraform apply
  working-directory: infra
  run: terraform apply -auto-approve -var-file="terraform.tfvars"
```

- **First push (Day 1, everything destroyed):** Terraform creates all Azure services in ~15 minutes
- **Regular pushes (Day 2+):** "No changes. Your infrastructure matches the configuration." — completes in ~30 seconds
- **Feature flag changed:** Terraform updates only the Container App environment variables — ~1 minute

The job is skipped when `AZURE_CLIENT_ID` variable is not set, so CI (lint/tests/build) still works before the full CI/CD is configured.

### Pre-Release Safety Audit

Before major releases, trigger the full adversarial audit:

**GitHub UI:** Actions → "Safety — Adversarial Audit" → Run workflow

```
Inputs:
  endpoint: https://ca-aoairag-dev....azurecontainerapps.io
  max_scenarios: 50
  threshold: Medium
```

The workflow runs `evals/safety_evaluate.py --mode adversarial` using Azure AI Foundry's AdversarialSimulator to generate 50+ AI-crafted attack prompts. Report saved as artifact for 90 days.

Requires `use_ai_project=true` in `terraform.tfvars` and the AI Foundry project deployed.

---

## Rollback Procedure

Every Docker image is tagged with both `:latest` and `:{git-sha}`. If a deployment causes problems:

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

## Teardown

```bash
cd infra
terraform destroy
```

Destroys everything in `rg-aoairag-dev`. Takes ~5 minutes. All data (indexed documents, conversation history, blobs) is permanently deleted.

**Important:** `terraform destroy` also destroys the state backend storage account. See [Recreating Infrastructure After Destroy](#recreating-infrastructure-after-destroy) for the full recovery workflow.

**Cost-saving tip:** `terraform destroy` between development sessions and `terraform apply` to recreate — you pay only for the time resources exist. Budget ~15 minutes for recreation and ~5 minutes for document re-indexing.
