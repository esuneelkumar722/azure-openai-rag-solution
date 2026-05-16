# Getting Started

This guide takes you from zero to a working chat interface in approximately 10-15 minutes. It assumes you have never run this project before.

**What you will have at the end:** A running application where you can upload documents and ask questions about them, with answers streamed in real time.

---

## What You Need Before Starting

### Required Tools

Install these if you do not have them already:

**Azure CLI**
```bash
# macOS
brew install azure-cli

# Windows (PowerShell as admin)
winget install Microsoft.AzureCLI

# Linux
curl -sL https://aka.ms/InstallAzureCLIDeb | sudo bash
```
Verify: `az --version` (should show 2.60.0 or higher)
→ [Official install guide](https://learn.microsoft.com/cli/azure/install-azure-cli)

**Terraform**
```bash
# macOS
brew tap hashicorp/tap && brew install hashicorp/tap/terraform

# Windows
winget install HashiCorp.Terraform

# Linux
sudo apt-get install terraform
```
Verify: `terraform version` (should show 1.9.0 or higher)
→ [Official install guide](https://developer.hashicorp.com/terraform/install)

**Python 3.12**
```bash
# Check version
python --version  # or python3 --version
```
→ [python.org/downloads](https://www.python.org/downloads/)

**Node.js 22**
```bash
node --version
```
→ [nodejs.org](https://nodejs.org/)

### Required: An Azure Subscription

You need an Azure subscription with:
- Permission to create resources (Contributor or Owner role)
- Azure OpenAI access enabled (request at [aka.ms/oai/access](https://aka.ms/oai/access) if not already approved)

If you are using a company laptop with a corporate Azure subscription, you may have restrictions. See [Troubleshooting](troubleshooting.md) if you encounter permission errors.

---

## Step 1: Get the Code

```bash
git clone https://github.com/esuneelkumar722/azure-openai-rag-solution.git
cd azure-openai-rag-solution
```

Take a moment to look at the repository structure. The main areas you will work with:
- `app/backend/` — the Python FastAPI server
- `infra/` — Terraform files that create Azure resources
- `data/` — sample documents to test with

---

## Alternative: Docker Compose (fastest local start)

If you have Docker Desktop installed and have already run `terraform apply` (or have an existing `.env` from a previous run), you can skip Steps 2–7 and start the full application in a single command. Docker Compose builds and runs the exact same image that gets deployed to Azure Container Apps.

```bash
# From the project root (requires a populated .env file)
docker compose up --build
```

This starts:
- **Backend** on `http://localhost:8000` — the FastAPI server with all Python dependencies installed
- **Frontend** on `http://localhost:5173` — the React/Vite dev server proxying `/v1/*` to the backend

**When to use Docker Compose vs the manual steps below:**

| Situation | Use |
|---|---|
| You have Docker Desktop and a working `.env` | Docker Compose — one command, matches production image |
| First time setting up — no `.env` yet | Manual steps below — you need to run Terraform first to get `.env` values |
| Active Python development (hot-reload) | Manual steps — `uvicorn --reload` gives instant feedback on code changes |
| Testing the exact Docker image before deploying | Docker Compose — identical to what CI/CD pushes to ACR |

**Requirements:**
- Docker Desktop installed and running
- A `.env` file populated with values from `terraform output` (Step 4 below)
- If `AZURE_CLIENT_ID` is not set in `.env`, the container uses `DefaultAzureCredential` — this works when you have run `az login` locally and your account has the necessary role assignments

**How it works:**

The `docker-compose.yml` defines a single `backend` service:

| Setting | Value | Notes |
|---------|-------|-------|
| **Dockerfile** | `app/backend/Dockerfile` | Multi-stage build: Node 22 compiles React frontend, Python 3.12 serves everything |
| **Port** | `8000:8000` | Backend API + static frontend served at the same URL |
| **Environment** | `.env` file + `AZURE_CLIENT_ID` override | All env vars from `.env.sample` are supported |
| **Build context** | Project root (`.`) | Full repo is the build context so both frontend and backend are accessible |

**Networking and authentication to Azure:**

The container authenticates to Azure services (OpenAI, Search, Storage, etc.) using `DefaultAzureCredential`. Inside Docker, this works through:
1. **`AZURE_CLIENT_ID`** — if set, uses managed identity (production path)
2. **Azure CLI cache** — if you ran `az login` on the host, mount the Azure CLI config to share credentials (not done by default)
3. **Environment variables** — set `AZURE_TENANT_ID` + `AZURE_CLIENT_ID` + `AZURE_CLIENT_SECRET` for service principal auth (not recommended for local dev)

For local development, the simplest approach is to ensure your `az login` user has the necessary RBAC role assignments (which `terraform apply` creates via `user_object_id`), then run without `AZURE_CLIENT_ID`:

```bash
# Unset AZURE_CLIENT_ID to fall back to az login credentials
AZURE_CLIENT_ID= docker compose up --build
```

**Stopping and cleaning up:**

```bash
docker compose down           # Stop containers
docker compose down --rmi all # Stop and remove built images
```

**Limitations vs manual development setup:**
- No hot-reload — code changes require `docker compose up --build` to rebuild
- Frontend dev server (Vite) is not available — the compiled React app is served as static files
- Slightly slower iteration cycle than `python main.py` + `npm run dev`

---

## Step 2: Log in to Azure

```bash
az login
```

This opens a browser window. Sign in with your Azure account.

After login, verify you are on the correct subscription:
```bash
az account show --query "{name:name, id:id}" -o table
```

If you have multiple subscriptions and need to switch:
```bash
az account set --subscription "Visual Studio Professional Subscription"
```

---

## Step 3: Deploy Azure Infrastructure

All Azure services are created by Terraform. The Terraform configuration is in `infra/`.

**What Terraform will create:**
- Azure OpenAI (gpt-5.1 + text-embedding-3-large deployments)
- Azure AI Search (Standard tier with semantic ranker enabled)
- Azure Document Intelligence
- Azure Blob Storage (for your documents)
- Azure Container Registry (for Docker images)
- Azure Container Apps (to host the application)
- Azure Log Analytics + Application Insights
- All necessary RBAC role assignments (managed identity)

First, get your Azure AD object ID — Terraform uses this to assign you the same permissions as the application, so `prepdocs.py` works from your local machine:

```bash
az ad signed-in-user show --query id -o tsv
```

Copy that ID. Now create the Terraform variables file:

```bash
cd infra
cat > terraform.tfvars << 'EOF'
user_object_id = "PASTE-YOUR-OBJECT-ID-HERE"
EOF
```

Now deploy:

```bash
terraform init    # downloads provider plugins (~30 seconds)
terraform apply   # creates all Azure resources
```

Terraform will show you a list of resources it will create and ask for confirmation. Type `yes` and press Enter.

**This takes 10-15 minutes on first run.** You will see resources being created one by one. This is normal.

When complete, you will see outputs like:
```
Outputs:

app_url                        = "https://ca-aoairag-dev...."
container_registry_server      = "acraoairag.azurecr.io"
document_intelligence_endpoint = "https://doci-aoairag.cognitiveservices.azure.com/"
managed_identity_client_id     = "<managed-identity-client-id>"
openai_endpoint                = "https://oai-aoairag.openai.azure.com/"
search_endpoint                = "https://srch-aoairag.search.windows.net"
storage_account_name           = "staoairag..."
```

Keep this terminal open — you will need these values in the next step.

---

## Step 4: Configure Your Environment

Go back to the project root and create a `.env` file:

```bash
cd ..   # back to project root
cp .env.sample .env
```

Open `.env` in your editor and fill in the values from the Terraform outputs:

```bash
# Azure OpenAI
AZURE_OPENAI_ENDPOINT=https://oai-aoairag.openai.azure.com/   # from terraform output
AZURE_OPENAI_CHAT_DEPLOYMENT=gpt-5.1
AZURE_OPENAI_CHAT_MODEL=gpt-5.1
AZURE_OPENAI_EMBEDDING_DEPLOYMENT=text-embedding-3-large
AZURE_OPENAI_EMBEDDING_MODEL=text-embedding-3-large
AZURE_OPENAI_API_VERSION=2024-10-21

# Azure AI Search
AZURE_SEARCH_ENDPOINT=https://srch-aoairag.search.windows.net  # from terraform output
AZURE_SEARCH_INDEX_NAME=documents

# Azure Blob Storage
AZURE_STORAGE_ACCOUNT=staoairag...    # from terraform output
AZURE_STORAGE_CONTAINER=documents            # name of the container for ingested documents (default: documents)
AZURE_STORAGE_IMAGES_CONTAINER=document-images  # name of the container for extracted figures (default: document-images)

# Azure Document Intelligence
AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT=https://doci-aoairag.cognitiveservices.azure.com/  # from terraform output

# Application Insights (optional but recommended)
APPLICATIONINSIGHTS_CONNECTION_STRING=InstrumentationKey=...   # from terraform output

# Authentication (only needed when USE_AUTHENTICATION=true — see docs/authentication.md)
AZURE_CLIENT_APP_ID=   # Application (client) ID of the FRONTEND app registration
AZURE_SERVER_APP_ID=   # Application (client) ID of the BACKEND app registration
AZURE_TENANT_ID=       # Your Entra ID tenant ID — az account show --query tenantId
```

**About `AZURE_OPENAI_API_VERSION`:**

This controls which version of the Azure OpenAI REST API the Python SDK uses. The default is `2024-10-21`, the current stable GA release. The project pins a GA version rather than a `-preview` release because:

- Preview APIs can be retired with 90 days' notice — the Azure AI model inference preview retires on 2026-08-26 — and tying a production deployment to a moving target adds avoidable upgrade work.
- GA versions have a long support window and are covered by Azure's normal versioning SLAs.
- Every feature this codebase uses (streaming, `stream_options={"include_usage": True}` for token accounting, structured outputs, function calling) is available in `2024-10-21`.

Move to a preview version only when you specifically need a feature that has not yet shipped to GA, and plan the rollback in advance. If you change this value and the application behaves unexpectedly (missing token counts, streaming errors), revert to `2024-10-21`.

Azure OpenAI API versions follow the format `YYYY-MM-DD` or `YYYY-MM-DD-preview`. Preview versions have new features but may have breaking changes between releases. Stable versions have a longer support window.

→ Current API versions: [Azure OpenAI API versions](https://learn.microsoft.com/azure/ai-services/openai/reference#rest-api-versioning)

The feature flags in `.env.sample` all have sensible defaults. Leave them as-is for now.

**Alternative: auto-fill from Terraform outputs:**
```bash
cd infra
terraform output -json | python3 -c "
import json, sys
data = json.load(sys.stdin)
m = {
    'AZURE_OPENAI_ENDPOINT': 'openai_endpoint',
    'AZURE_SEARCH_ENDPOINT': 'search_endpoint',
    'AZURE_STORAGE_ACCOUNT': 'storage_account_name',
    'AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT': 'document_intelligence_endpoint',
}
for k, v in m.items():
    if v in data:
        print(f'{k}={data[v][\"value\"]}')
" >> ../.env
cd ..
```

---

## Step 5: Install Python Dependencies

```bash
cd app/backend
pip install -e "../../.[dev]"
```

This installs all required packages from `pyproject.toml`. The `-e` flag installs in editable mode so you can modify the code without reinstalling.

**About the two dependency files:**

| File | Purpose |
|------|---------|
| `pyproject.toml` | **Source of truth** — used for local development via `pip install -e ".[dev]"`. Includes optional groups: `[cosmos]`, `[speech]`, `[eval]`, `[dev]` |
| `requirements.txt` | **Docker mirror** — flat list used by the Dockerfile for faster builds. Must be kept in sync with `pyproject.toml` |

For local development, always use `pyproject.toml` (the `pip install -e` command above). The `requirements.txt` is only consumed by the Docker build. See [CONTRIBUTING.md](../CONTRIBUTING.md#dependency-management) for details on updating dependencies.

Verify the install worked:
```bash
python -c "import fastapi, openai, azure.identity; print('All dependencies installed')"
```

---

## Step 6: Index Documents

There are sample documents in `data/` — let's index them so you have something to ask questions about.

> **Note:** The `documents` index schema is created automatically when the app starts up for the first time (`azure_clients.py` calls `ensure_index()` in the lifespan hook — the same pattern used for Table Storage). Running `prepdocs.py` below adds document content to that already-existing empty index.

```bash
# Still in app/backend/
python prepdocs.py --dir ../../data/
```

You will see output like:
```
2026-04-26 10:00:00 [INFO] prepdocs: Found 2 file(s) to ingest.
2026-04-26 10:00:01 [INFO] ingestion.pipeline: Starting ingestion for 'Benefit_Options.pdf'
2026-04-26 10:00:03 [INFO] ingestion.blob_manager: Uploaded 'Benefit_Options.pdf' → https://...
2026-04-26 10:00:04 [INFO] ingestion.pipeline: Parsing 'Benefit_Options.pdf' with Document Intelligence
2026-04-26 10:00:18 [INFO] ingestion.pipeline: Extracted 4 pages from 'Benefit_Options.pdf'
2026-04-26 10:00:18 [INFO] ingestion.pipeline: Created 5 chunks from 'Benefit_Options.pdf'
2026-04-26 10:00:19 [INFO] ingestion.pipeline: Generating embeddings for 5 chunks
2026-04-26 10:00:22 [INFO] ingestion.indexer: Created index 'documents'.
2026-04-26 10:00:25 [INFO] ingestion.pipeline: Ingestion complete for 'Benefit_Options.pdf': 5 chunks indexed.
...
2026-04-26 10:00:45 [INFO] prepdocs: Done. 16 chunks indexed across 2 files.
```

**What just happened:**
1. Each PDF was sent to Azure Document Intelligence — it extracted the text and table content
2. The text was split into 512-token chunks with 50-token overlap
3. Each chunk was sent to `text-embedding-3-large` to generate a 3072-dimensional vector
4. The chunks + vectors were upserted into Azure AI Search

Your documents are now searchable.

**Indexing your own documents:**
```bash
# Single file
python prepdocs.py --file /path/to/your/document.pdf

# Entire folder
python prepdocs.py --dir /path/to/your/documents/

# Supported formats: .pdf, .docx, .xlsx, .pptx, .txt
```

---

## Step 7: Start the Application

Open two terminal windows.

**Terminal 1 — Backend:**
```bash
cd app/backend
python main.py
```

You should see:
```
INFO:     Started server process [12345]
INFO:     Waiting for application startup.
INFO:     Application startup complete.
INFO:     Uvicorn running on http://0.0.0.0:8000
```

> **Slow startup?** If startup takes longer than 45 seconds, ensure `AZURE_CLIENT_ID` is **not** set in your `.env` file. When that variable is set on a non-Azure machine, the SDK probes the Azure Instance Metadata Service (IMDS) endpoint, which times out on local machines. See [Troubleshooting](troubleshooting.md#slow-startup) for details.

Verify it works: `curl http://localhost:8000/health`
Expected: `{"status":"ok","version":"0.1.0"}`

**Terminal 2 — Frontend:**
```bash
cd app/frontend
npm install --legacy-peer-deps
npm run dev
```

You should see:
```
  VITE v6.x.x  ready in 1234 ms

  ➜  Local:   http://localhost:5173/
  ➜  Network: use --host to expose
```

---

## Step 8: Ask Your First Question

Open `http://localhost:5173` in your browser.

You should see the Azure OpenAI RAG Solution interface. Try asking:

- `"What health insurance plans are available?"`
- `"Does the dental plan cover crowns?"`
- `"What is the PTO policy?"`

You will see:
1. **Thoughts panel** — shows the search query and how many sources were found
2. **Streaming response** — the answer appears word by word, not all at once
3. **Citations** — clickable source documents with relevance percentages
4. **Usage bar** — token count and estimated cost for this request

---

## Step 8 (Optional): Set Up CI/CD

If you want to automate deployments through GitHub Actions, you need a one-time bootstrap — roughly 5 minutes, no tools to install. Everything runs in your browser at [shell.azure.com](https://shell.azure.com).

> **If you cloned or forked this repo:** The original author's GitHub Variables are private to their repository — you cannot see or use them. You must run the bootstrap below with **your own Azure subscription** to get your own 3 values and add them to **your fork's** GitHub settings. This is a one-time step and takes about 5 minutes.

**What you get after bootstrap:**
- The pipeline triggers only when you manually choose to run it (never on push)
- You pick `environment` (dev/prod) and `action` (apply/destroy) each time
- No credentials, passwords, or resource names stored in GitHub — only 3 non-sensitive identifiers
- Run `action=destroy` to tear down all Azure services to save cost — the 3 GitHub Variables remain valid, managed identity survives
- Run `action=apply` again at any time to recreate everything — no GitHub updates needed
- If you later move to a different Azure subscription: run bootstrap again on the new subscription, update the 3 values

**What you need to set in GitHub (once, never changes):**

| GitHub Variable | Where to find it |
|---|---|
| `AZURE_CLIENT_ID` | Output of the bootstrap step below |
| `AZURE_TENANT_ID` | `az account show --query tenantId -o tsv` |
| `AZURE_SUBSCRIPTION_ID` | `az account show --query id -o tsv` |

Add these at: **GitHub repo → Settings → Variables → Actions**

**Bootstrap steps** — choose your Cloud Shell shell type:

> **Bash** (default — select Bash when opening Cloud Shell):

```bash
RESOURCE_GROUP="rg-aoairag-bootstrap"       # Dedicated meta-infra RG — Terraform never touches this
IDENTITY_NAME="id-aoairag-dev"
STATE_STORAGE="staoairagdev5vqomw"           # Terraform backend storage account name (from infra/providers.tf)
GITHUB_REPO="YOUR_GITHUB_USERNAME/azure-openai-rag-solution"   # ← update this

# 1 — Resource group + managed identity
az group create --name $RESOURCE_GROUP --location eastus2
az identity create --name $IDENTITY_NAME --resource-group $RESOURCE_GROUP --location eastus2

# 2 — Federated credentials
# One for the terraform/build jobs (ref:refs/heads/main)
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
# Must be subscription-scoped — scoping to the RG breaks on destroy because
# terraform destroy deletes the RG and all role assignments inside it.
az role assignment create \
  --role "User Access Administrator" \
  --assignee $PRINCIPAL_ID \
  --scope /subscriptions/$SUB_ID

# 5 — Terraform backend storage account (meta-infrastructure, created once here, NOT by Terraform)
az storage account create \
  --name $STATE_STORAGE \
  --resource-group $RESOURCE_GROUP \
  --sku Standard_LRS \
  --allow-blob-public-access false \
  --min-tls-version TLS1_2
az storage container create --name tfstate --account-name $STATE_STORAGE --auth-mode login

# 6 — Storage Blob Data Contributor role (needed for use_azuread_auth in providers.tf)
SA_ID=$(az storage account show --name $STATE_STORAGE --resource-group $RESOURCE_GROUP --query id -o tsv)
az role assignment create --role "Storage Blob Data Contributor" --assignee $PRINCIPAL_ID --scope $SA_ID

# Print the 3 values to add to GitHub
echo "AZURE_CLIENT_ID:       $(az identity show --name $IDENTITY_NAME --resource-group $RESOURCE_GROUP --query clientId -o tsv)"
echo "AZURE_TENANT_ID:       $(az account show --query tenantId -o tsv)"
echo "AZURE_SUBSCRIPTION_ID: $(az account show --query id -o tsv)"
```

> **PowerShell** (if your Cloud Shell defaults to PowerShell):

```powershell
$RESOURCE_GROUP  = "rg-aoairag-bootstrap"       # Dedicated meta-infra RG — Terraform never touches this
$IDENTITY_NAME   = "id-aoairag-dev"
$STATE_STORAGE   = "staoairagdev5vqomw"           # Terraform backend storage account name (from infra/providers.tf)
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
az role assignment create --role "User Access Administrator" --assignee $PRINCIPAL_ID --scope /subscriptions/$SUB_ID

# 5 — Terraform backend storage account
az storage account create --name $STATE_STORAGE --resource-group $RESOURCE_GROUP --sku Standard_LRS --allow-blob-public-access false --min-tls-version TLS1_2
az storage container create --name tfstate --account-name $STATE_STORAGE --auth-mode login

# 6 — Storage Blob Data Contributor role
$SA_ID = az storage account show --name $STATE_STORAGE --resource-group $RESOURCE_GROUP --query id -o tsv
az role assignment create --role "Storage Blob Data Contributor" --assignee $PRINCIPAL_ID --scope $SA_ID

# Print the 3 values to add to GitHub
$CLIENT_ID = az identity show --name $IDENTITY_NAME --resource-group $RESOURCE_GROUP --query clientId -o tsv
$TENANT_ID = az account show --query tenantId -o tsv
Write-Host "AZURE_CLIENT_ID:       $CLIENT_ID"
Write-Host "AZURE_TENANT_ID:       $TENANT_ID"
Write-Host "AZURE_SUBSCRIPTION_ID: $SUB_ID"
```

Once those 3 variables are in GitHub, go to **Actions → "CI / CD" → Run workflow** and choose your environment and action. The pipeline handles everything else — infrastructure, Docker builds, deployment, and post-deploy safety validation — with no further setup.

→ Full CI/CD reference: [docs/deployment.md](deployment.md#cicd-pipeline)

---

## What to Try Next

**Index your own documents:**
```bash
python prepdocs.py --dir /path/to/your/docs/
```

**Enable Cosmos DB chat history** (conversation persists across page refresh):
```bash
# terraform.tfvars
use_chat_history_cosmos = true

# Then re-apply:
cd infra && terraform apply
```

**Enable user upload** (upload documents from the browser):
```bash
# .env
USE_USER_UPLOAD=true
```

**Run the quality evaluation** (check how well the system answers your ground truth questions):
```bash
# With backend running:
pip install "azure-ai-evaluation>=1.9.0"
python evals/evaluate.py --endpoint http://localhost:8000
```

---

## Makefile Shortcuts

The `Makefile` in the project root provides shortcuts for common tasks. All commands run from the project root:

```bash
# Local development
make dev-backend       # Start FastAPI on http://localhost:8000
make dev-frontend      # Start Vite dev server on http://localhost:5173

# Code quality
make test              # Run all tests (backend + frontend)
make test-unit         # Run unit tests only (no Azure needed)
make test-integration  # Run integration tests only (mocked Azure)
make test-frontend     # Run frontend unit tests only (vitest)
make lint              # ruff check (Python) + tsc --noEmit (TypeScript)

# Document ingestion
make ingest            # Run prepdocs.py against the data/ folder

# Evaluation
make eval              # Run quality evaluation against http://localhost:8000

# Deployment
make build             # Build both Docker images via ACR (az acr build)
make deploy            # Update Container Apps with latest images
make tf-apply          # Run terraform apply
make destroy           # Run terraform destroy (deletes all Azure resources)
```

**Note:** `make build` and `make deploy` have the registry and Container App names hardcoded as Makefile variables at the top. Update `REGISTRY`, `APP_NAME`, and `RG` if your resource names differ from the defaults.

---

## Testing the Full Docker Build Locally

`docker-compose.yml` runs the exact same Docker image that will be deployed to Azure. Use it to verify the full production build works before pushing to ACR:

```bash
# Build and start the application (frontend + backend in one container)
docker compose up --build

# Application is available at http://localhost:8000
# The React frontend is served by FastAPI at /
curl http://localhost:8000/health
```

This runs the multi-stage Dockerfile build: Node compiles the React app, then Python serves both the API and the compiled frontend as static files. If `docker compose up` succeeds and `/health` returns 200, the Docker build is working correctly.

**Requires:** Docker Desktop installed and running. If Docker is not available, use `az acr build` instead — it builds in Azure without needing local Docker.

---

## Setting Up CI/CD (Optional — One Time)

If you want to use the GitHub Actions pipeline to deploy to Azure, you need to do a one-time bootstrap. This takes about 5 minutes and requires no tools to install — use [Azure Cloud Shell](https://shell.azure.com) in your browser.

**What the pipeline does:**
- You trigger it manually from GitHub Actions UI, choosing environment (`dev`/`prod`) and action (`apply`/`destroy`)
- `apply` → runs terraform, builds Docker images, deploys to Container Apps, runs safety gate
- `destroy` → tears down all Azure resources (managed identity is preserved so you can deploy again)

**What you need in GitHub — only 3 Variables (Settings → Variables → Actions):**

| Variable | Description |
|---|---|
| `AZURE_CLIENT_ID` | Managed identity client ID (from bootstrap below) |
| `AZURE_TENANT_ID` | Your Azure tenant ID |
| `AZURE_SUBSCRIPTION_ID` | Your subscription ID |

No secrets. No ACR credentials. No resource names. Everything else is read automatically from Terraform at runtime.

**Bootstrap steps (run once in [Azure Cloud Shell](https://shell.azure.com)):**

```bash
RESOURCE_GROUP="rg-aoairag-bootstrap"       # Dedicated meta-infra RG — Terraform never touches this
IDENTITY_NAME="id-aoairag-dev"
STATE_STORAGE="staoairagdev5vqomw"
GITHUB_REPO="YOUR_GITHUB_USERNAME/azure-openai-rag-solution"  # ← update this

az group create --name $RESOURCE_GROUP --location eastus2
az identity create --name $IDENTITY_NAME --resource-group $RESOURCE_GROUP --location eastus2

az identity federated-credential create \
  --name github-actions \
  --identity-name $IDENTITY_NAME \
  --resource-group $RESOURCE_GROUP \
  --issuer https://token.actions.githubusercontent.com \
  --subject repo:${GITHUB_REPO}:ref:refs/heads/main \
  --audiences api://AzureADTokenExchange

PRINCIPAL_ID=$(az identity show --name $IDENTITY_NAME --resource-group $RESOURCE_GROUP --query principalId -o tsv)
SUB_ID=$(az account show --query id -o tsv)
az role assignment create --role Contributor --assignee $PRINCIPAL_ID --scope /subscriptions/$SUB_ID

az storage account create --name $STATE_STORAGE --resource-group $RESOURCE_GROUP --sku Standard_LRS --allow-blob-public-access false --min-tls-version TLS1_2
az storage container create --name tfstate --account-name $STATE_STORAGE --auth-mode login
SA_ID=$(az storage account show --name $STATE_STORAGE --resource-group $RESOURCE_GROUP --query id -o tsv)
az role assignment create --role "Storage Blob Data Contributor" --assignee $PRINCIPAL_ID --scope $SA_ID

# Print the 3 values to add to GitHub
echo "AZURE_CLIENT_ID:       $(az identity show --name $IDENTITY_NAME --resource-group $RESOURCE_GROUP --query clientId -o tsv)"
echo "AZURE_TENANT_ID:       $(az account show --query tenantId -o tsv)"
echo "AZURE_SUBSCRIPTION_ID: $(az account show --query id -o tsv)"
```

Add those 3 values to GitHub and you are done. See [Deployment Guide](deployment.md) for full details.

---

## Troubleshooting Quick Reference

| Symptom | Likely cause | Fix |
|---------|-------------|-----|
| `az login` fails | No internet, proxy | Check network, try `az login --use-device-code` |
| Terraform fails with "insufficient quota" | Azure OpenAI quota not approved | Request access at aka.ms/oai/access |
| AI Search "InsufficientResourcesAvailable" | eastus2 capacity issue | Add `search_location = "eastus"` to terraform.tfvars |
| `ModuleNotFoundError: azure.data` | Missing package | `pip install azure-data-tables azure-storage-queue` |
| Red squiggly imports in VS Code | Editor config | `Ctrl+Shift+P` → Reload Window |
| "Please provide a custom subdomain" | OpenAI endpoint wrong | Use `https://your-resource-name.openai.azure.com/` not the regional endpoint |

→ Full troubleshooting guide: [troubleshooting.md](troubleshooting.md)
