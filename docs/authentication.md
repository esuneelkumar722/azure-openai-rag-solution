# Authentication & Access Control

This page explains authentication from first principles, walks through the implementation in detail, and shows how access control works at the document level.

---

## Is Authentication Required?

No. With `USE_AUTHENTICATION=false` (the default), the application runs without any login. All documents are shared and all users are anonymous. This is the recommended starting point.

Enable authentication only when you need to control which users can access which documents, or when you need to track which user uploaded which document.

---

## How JWT Authentication Works

### The Concepts

**JWT (JSON Web Token)** is an open standard (RFC 7519) for securely transmitting information as a signed JSON object. A JWT has three parts separated by dots:

```
eyJhbGciOiJSUzI1NiJ9.eyJvaWQiOiI8eW91ci11c2VyLW9pZD4ifQ.SIGNATURE
       Header                        Payload                     Signature

# How to decode and inspect a real JWT token you have:
# echo "eyJvaWQiOiI8eW91ci11c2VyLW9pZD4ifQ" | base64 -d
# → {"oid":"<your-user-oid>"}
```

The header declares the algorithm (`RS256`). The payload contains the user's identity claims. The signature is created by Entra ID using its private key — only Entra ID can produce valid signatures.

**Why RS256 (asymmetric)?** Entra ID signs with its private key (kept secret). Anyone can verify with Entra ID's public key (published openly). The backend never needs Entra ID's private key — this is fundamentally more secure than symmetric approaches that require sharing a secret.

**The JWKS endpoint:** Entra ID publishes its current public signing keys at:

```
https://login.microsoftonline.com/{tenant_id}/discovery/v2.0/keys
```

`core/authentication.py` uses `PyJWT`'s `PyJWKClient` to fetch, cache, and auto-refresh these keys. When Entra ID rotates its keys (typically every 24 hours), the client automatically fetches the new ones.

### The Complete Flow

```
1. User clicks "Sign in"
   Frontend (MSAL in App.tsx) redirects to Entra ID login page
         ↓
2. User authenticates with Entra ID (password, MFA, SSO...)
         ↓
3. Entra ID redirects back to the SPA with an authorization code in the URL
         ↓
4. On reload, App.tsx calls pca.handleRedirectPromise() to:
   - Exchange the code for an access token (~1 hour) and refresh token
   - Persist them in sessionStorage (cacheLocation: "sessionStorage")
   - Attach the account so getAllAccounts() / getActiveAccount() return it
         ↓
5. Every API request includes the Bearer token:
   Authorization: Bearer eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9...
         ↓
6. Backend validates (core/authentication.py):
   a. Fetches Entra ID's public keys from JWKS
   b. Verifies the RS256 signature
   c. Checks expiry (verify_exp=True)
   d. Checks audience matches backend app registration
   e. Extracts oid (user identity) and groups claims
         ↓
7. Request proceeds with UserContext(user_id="<your-azure-ad-object-id>-...", groups=["hr-group-id"])
```

**Why `handleRedirectPromise()` is mandatory.** Without that call the SPA never finishes the authorization-code exchange, so MSAL stays in a half-initialised state: the URL hash still carries the AAD response but no account is attached to the instance. `getAllAccounts()` returns empty, the token provider returns `null`, and the UI looks as though sign-in silently failed. Calling it during the `useEffect` bootstrap is the documented MSAL.js v3 pattern and is what makes the redirect flow self-healing across page reloads.

**Why `InteractionRequiredAuthError` triggers `acquireTokenRedirect`.** Silent acquisition fails when the refresh token expires, consent is revoked, or Conditional Access starts requiring a new challenge (e.g. MFA step-up). Falling through to an interactive redirect lets the user recover without manually signing out and back in. Returning `null` from the token provider instead would leave authenticated calls indefinitely unauthorised.

**Why logout clears local session history.** `cacheLocation: "sessionStorage"` already evicts MSAL state on tab close, but the chat history in `localStorage["rag_sessions"]` survives a logout. On a shared browser the next signed-in user would otherwise inherit the previous user's conversations. `LoginButton.handleLogout` calls `clearAllSessions()` before redirecting to the AAD logout endpoint, and supplies `postLogoutRedirectUri: window.location.origin` so the user lands back on the app, not on a generic Microsoft sign-out page.

### The `oid` Claim

The `oid` (Object ID) is a stable, immutable UUID assigned to each user by Azure AD. It never changes even if the user's email, name, or account is modified. This makes it the correct identifier for ACL purposes.

**Do not use `sub` or `email` for ACL** — both can change over a user's lifetime.

### The `groups` Claim

When the backend app registration has `"groupMembershipClaims": "SecurityGroup"` in its manifest, the JWT includes a `groups` array of Azure AD group Object IDs:

```json
{
  "oid": "<your-azure-ad-object-id>",
  "groups": ["c8f35d9a-4a71-4b3d-8e98-1a2b3c4d5e6f", "a1b2c3d4-..."]
}
```

**Important — group overage:** If a user belongs to more than 200 groups, Entra ID omits the `groups` claim entirely and instead includes `"_claim_names": {"groups": "src1"}`. The current implementation handles the common case. For overage scenarios, add a Microsoft Graph API call in `core/authentication.py` to fetch the full group list.

### Detecting and Handling Group Overage

When a user is a member of more than 200 Entra ID groups, the JWT payload looks like this instead of including the `groups` array:

```json
{
  "oid": "user-object-id",
  "_claim_names": {
    "groups": "src1"
  },
  "_claim_sources": {
    "src1": {
      "endpoint": "https://graph.microsoft.com/v1.0/users/user-object-id/transitiveMemberOf"
    }
  }
}
```

**How to detect overage in code:**

```python
# core/authentication.py — in get_user_context()
if "_claim_names" in payload and "groups" in payload["_claim_names"]:
    # Overage condition: groups were omitted from the JWT
    # Must call Microsoft Graph to get the full list
    groups = await _fetch_groups_from_graph(payload["oid"], graph_access_token)
else:
    groups = payload.get("groups", [])
```

**Fetching groups from Microsoft Graph:**

```python
import httpx

async def _fetch_groups_from_graph(
    user_object_id: str,
    access_token: str,            # must have GroupMember.Read.All or Directory.Read.All
) -> list[str]:
    url = f"https://graph.microsoft.com/v1.0/users/{user_object_id}/transitiveMemberOf/microsoft.graph.group"
    headers = {"Authorization": f"Bearer {access_token}"}
    group_ids: list[str] = []

    async with httpx.AsyncClient() as client:
        while url:
            resp = await client.get(url, headers=headers)
            resp.raise_for_status()
            data = resp.json()
            group_ids.extend(item["id"] for item in data.get("value", []))
            url = data.get("@odata.nextLink")   # follow pagination until exhausted

    return group_ids
```

**Required setup to support overage:**

1. Grant the backend app registration the **`GroupMember.Read.All`** (Application permission) or **`Directory.Read.All`** scope in Azure Portal → App registrations → API permissions.
2. Grant admin consent for the permission.
3. Generate a client credential (certificate or secret) so the backend can call Graph independently of the user's own access token.
4. Pass the Graph access token (obtained via client credentials flow using `azure-identity`) into `get_user_context()`.

> **Note:** Group overage is rare in small organisations. For most deployments with fewer than 200 groups, the `groups` claim is always present and no Graph call is needed.

---

## Implementation

### `AuthHelper` in `core/authentication.py`

```python
class AuthHelper:
    def __init__(self, tenant_id: str, server_app_id: str) -> None:
        # PyJWKClient fetches and caches Entra ID's public signing keys.
        # Auto-refreshes when a new key ID (kid) is encountered.
        self._jwks_client = jwt.PyJWKClient(
            f"https://login.microsoftonline.com/{tenant_id}/discovery/v2.0/keys",
            cache_keys=True,
        )
        self._server_app_id = server_app_id

    def get_user_context(self, token: str) -> UserContext:
        signing_key = self._jwks_client.get_signing_key_from_jwt(token)
        payload = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=self._server_app_id,  # must match backend app registration
            options={"verify_exp": True},
        )
        return UserContext(
            user_id=payload.get("oid", ""),
            groups=payload.get("groups", []),
        )
```

The `AuthHelper` is created once in the lifespan (`core/azure_clients.py`) when `USE_AUTHENTICATION=true` and stored in `app.state.auth_helper`.

### `UserContext` Dataclass

```python
@dataclass
class UserContext:
    user_id: str = ""                              # Azure AD oid
    groups: list[str] = field(default_factory=list)  # Azure AD group Object IDs

    @property
    def is_anonymous(self) -> bool:
        return not self.user_id
```

This dataclass travels from the route handler through the RAG pipeline to the retriever, where it controls which documents are visible.

### The `get_current_user` FastAPI Dependency

Every endpoint that needs user identity declares this dependency:

```python
# Pattern used in api/chat.py, api/upload.py, api/documents.py, etc.
@router.post("/chat/stream")
async def chat_stream(
    request: Request,
    body: ChatRequest,
    user: Annotated[UserContext, Depends(get_current_user)],  # ← injected automatically
):
    approach = RAGApproach(user_id=user.user_id, user_groups=user.groups, ...)
```

FastAPI calls `get_current_user(request)` before the handler runs. The logic:

```python
async def get_current_user(request, credentials=None) -> UserContext:
    if not settings.use_authentication:
        return UserContext()                         # anonymous — no JWT needed

    if credentials is None:
        if settings.enable_unauthenticated_access:
            return UserContext()                     # anonymous allowed
        raise HTTPException(status_code=401, ...)   # must provide token

    try:
        return auth_helper.get_user_context(credentials.credentials)
    except AuthenticationError as exc:
        if settings.enable_unauthenticated_access:
            return UserContext()                     # invalid token = anonymous
        raise HTTPException(status_code=401, ...)
```

---

## Document-Level Access Control

### Tagging Documents

Every chunk stored in Azure AI Search has two ACL fields:

```python
# ingestion/indexer.py — every chunk gets these fields
{
    "user_id": chunk.user_id,  # "" = shared;  "<your-azure-ad-object-id>-..." = private to this user
    "groups": chunk.groups,    # [] = shared;  ["group-id"] = group-restricted
}
```

Values are set at ingestion time:

- `prepdocs.py --user-id email@company.com` → looks up oid, tags chunks with it
- `POST /upload` (auth + ACL enabled) → tags with uploading user's oid from JWT
- No user specified → `user_id=""`, `groups=[]` — shared document, visible to all

### ACL Enforcement at Query Time

When `ENFORCE_ACCESS_CONTROL=true`, `rag/retriever.py` builds an OData filter:

```python
conditions = [
    f"user_id eq '{user_id}'",           # user's own documents
    "user_id eq ''",                       # shared documents
]
for group_id in user_groups:
    conditions.append(f"groups/any(g: g eq '{group_id}')")

params["filter"] = " or ".join(conditions)
```

This filter runs inside Azure AI Search — it cannot be bypassed from the application layer.

### Who Sees What

```
Documents in the index:
  employee_handbook.pdf   user_id=""     groups=[]
  hr_policies.pdf         user_id=""     groups=["hr-group-id"]
  alice_report.pdf        user_id="abc"  groups=[]
  finance_data.pdf        user_id=""     groups=["finance-group-id"]

Alice (oid="abc", groups=["hr-group-id"]):
  employee_handbook.pdf   (shared)
  hr_policies.pdf          (her group)
  alice_report.pdf         (her own)
  finance_data.pdf         (not in finance group -- denied)

Bob (oid="xyz", groups=[]):
  employee_handbook.pdf   (shared)
  hr_policies.pdf          (not in hr group -- denied)
  alice_report.pdf         (alice's private document -- denied)
  finance_data.pdf         (not in finance group -- denied)
```

### Content Endpoint ACL

The content endpoint (`GET /v1/content/{filename}`) serves raw files from Blob Storage. When `ENFORCE_ACCESS_CONTROL=true`, the endpoint queries the search index before serving the file to verify the requesting user has access to at least one chunk of that document:

```python
# api/content.py — filter mirrors the retriever's ACL logic
filter_expr = f"title eq '{filename}' and (user_id eq '{user_id}' or user_id eq '' ...)"
result = await search_client.search("*", filter=filter_expr, select=["id"], top=1)
```

If no matching chunks are found, the endpoint returns `403 Forbidden`. This prevents users from bypassing search-level ACL by directly requesting blob URLs.

### Conversation Ownership

Each conversation turn stored in Cosmos DB now includes the `user_id` of the caller. The first turn's `user_id` establishes ownership of the session.

When `USE_AUTHENTICATION=true`, all history endpoints (`GET /v1/history/{session_id}`, `GET /v1/history/{session_id}/export`, `DELETE /v1/history/{session_id}`) verify the requesting user matches the session owner before returning data. Returns `403` if the user does not match.

**Backwards compatibility:** Sessions created before `user_id` tracking was added have no owner (empty string). These remain accessible to all authenticated users.

### Feedback Filtering

When authentication is enabled, `GET /v1/feedback/{session_id}` filters results to only include the current user's feedback records. This prevents users from reading each other's ratings by guessing session IDs. Feedback records without a `user_id` (legacy data) are included for backwards compatibility.

---

## Setting Up App Registrations

App registrations tell Entra ID which applications are allowed to authenticate users. You need two registrations: one for the **backend API** (which validates tokens) and one for the **frontend** (which requests tokens on behalf of the user).

**Requires:** Application Administrator or Global Administrator role in your Entra ID tenant.

**Important:** If you are on a company Azure subscription where you cannot create app registrations, you will need to deploy to a personal Azure subscription where you are the tenant admin. The application itself (without authentication) works on any subscription. Authentication only activates when `USE_AUTHENTICATION=true`.

---

### Step 1: Create the Backend App Registration

The backend registration represents your API. When the frontend acquires a token, it requests a token for this API.

**Navigate to:** Azure Portal → Microsoft Entra ID → App registrations → **+ New registration**

Fill in:
- **Name:** `aoairag-backend` (or any name you choose)
- **Supported account types:** Accounts in this organizational directory only (Single tenant)
- **Redirect URI:** Leave blank (the backend does not need a redirect URI)

Click **Register**.

**Note the Application (client) ID** — you will use this as `azure_server_app_id` in Terraform.

**Set the Application ID URI:**
- Go to **Expose an API** in the left menu
- Click **+ Set** next to "Application ID URI"
- Accept the default (it will look like `api://your-client-id`) or use a custom URI
- Click **Save**

**Add a scope:**
- Still in **Expose an API**, click **+ Add a scope**
- Scope name: `access_as_user`
- Who can consent: Admins and users
- Admin consent display name: `Access RAG API as user`
- User consent display name: `Access RAG API`
- State: **Enabled**
- Click **Add scope**

**Enable group claims in the token manifest:**

This step is critical for group-based ACL to work. Go to **Manifest** in the left menu. Find the `"groupMembershipClaims"` field. It will be `null` by default:

```json
"groupMembershipClaims": null,
```

Change it to:

```json
"groupMembershipClaims": "SecurityGroup",
```

Click **Save**.

**What this does:** When a user authenticates, Entra ID includes a `groups` array in the JWT containing the Object IDs of all Azure AD Security Groups the user belongs to. The backend (`core/authentication.py`) extracts these and passes them to the retriever for ACL filtering. Without this setting, the `groups` claim is absent from the token and group-based ACL cannot work.

---

### Step 2: Create the Frontend App Registration

The frontend registration represents the React single-page application. MSAL uses it to authenticate users and request tokens.

**Navigate to:** Azure Portal → Entra ID → App registrations → **+ New registration**

Fill in:
- **Name:** `aoairag-frontend` (or any name you choose)
- **Supported account types:** Accounts in this organizational directory only (Single tenant)
- **Redirect URI:** Select "Single-page application (SPA)" from the dropdown, then enter `http://localhost:5173`

Click **Register**.

**Note the Application (client) ID** — you will use this as `azure_client_app_id` in Terraform.

**Add the production redirect URI:**

Go to **Authentication** in the left menu. Under "Single-page application", click **+ Add URI** and add your Container App URL:
```
https://ca-aoairag-dev.braveglacier-8503059a.eastus2.azurecontainerapps.io
```

Also add `http://localhost:5173` if you have not already. Click **Save**.

**Why two redirect URIs?** MSAL redirects the user back to your application after login. The redirect URI must exactly match a registered URI — otherwise Entra ID rejects it. You need `localhost:5173` for local development and the Container App URL for production.

**Add API permissions:**

Go to **API permissions** in the left menu. Click **+ Add a permission**:
- Select **My APIs** tab
- Select `aoairag-backend` (the backend registration you created in Step 1)
- Check `access_as_user`
- Click **Add permissions**

If you see a yellow warning about admin consent, click **Grant admin consent for [your tenant]** to approve the permission for all users. This prevents each user from needing to individually approve the permission on first login.

---

### Step 3: Verify the Configuration

Test that the backend will accept tokens before deploying by checking the backend token validation config:

```bash
# Get your tenant ID
az account show --query tenantId -o tsv

# Manually decode a test token (if you have one) to verify claims
# You can use jwt.io in a browser to inspect the token structure
```

The backend validates tokens with these checks:
1. Signature verified against Entra ID's JWKS keys
2. `audience` claim must equal `azure_server_app_id`
3. Token must not be expired
4. `oid` claim must be present

If any check fails, the backend returns HTTP 401. Common causes:
- Frontend configured with wrong `azure_server_app_id` in the scope (`api://wrong-id/access_as_user`)
- Backend configured with wrong `azure_server_app_id` for audience check
- Token expired (MSAL handles silent refresh automatically, but a long-idle session may have issues)

---

### Step 4: Configure Terraform

```hcl
# terraform.tfvars
use_authentication     = true
enforce_access_control = true   # enable per-user document privacy

azure_client_app_id = "<Application (client) ID from the frontend registration>"
azure_server_app_id = "<Application (client) ID from the backend registration>"
azure_tenant_id     = "<Your Entra ID tenant ID — run: az account show --query tenantId>"
```

```bash
cd infra && terraform apply
```

Terraform updates the Container App environment variables automatically. The application will now require authentication on all endpoints.

**Verify it is working:**
```bash
# Without token — should return 401
curl http://localhost:8000/v1/chat/stream \
  -X POST \
  -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"test"}]}'
# Expected: {"detail":"Authorization header required"}

# GET /v1/config should still work (no auth required)
curl http://localhost:8000/v1/config
# Expected: {"use_authentication": true, ...}
```

---

### Understanding Tenant vs Subscription

A common point of confusion: **Entra ID (tenant) and Azure subscriptions are different things**.

```
Entra ID Tenant (identity layer)
  ├── All users, groups, app registrations live here
  ├── Tenant ID: <your-tenant-id>          # az account show --query tenantId
  └── One tenant can have many subscriptions

Azure Subscriptions (resource layer)
  ├── Azure AI Search, OpenAI, Container Apps, etc. live here
  ├── Subscription ID: <your-subscription-id>   # az account show --query id
  └── Multiple subscriptions can belong to the same tenant
```

**Creating app registrations requires a Entra ID tenant admin role** — even if you are Owner on a subscription, you may not be able to create app registrations if the tenant admin has restricted this.

If you are on a company subscription where app registration creation is blocked:
- The application runs perfectly without authentication (`USE_AUTHENTICATION=false`)
- To enable authentication, deploy to a subscription in a tenant where you are admin (your personal Azure account)
- All other features (ingestion, search, chat, evaluation) work on any subscription regardless of tenant permissions

---

## GitHub OIDC Authentication for CI/CD

The CI/CD pipeline needs Azure credentials to run `terraform apply` and deploy to Container Apps. Creating a service principal normally requires an app registration (tenant admin). GitHub OIDC avoids this by attaching a federated credential to the **existing managed identity** created by Terraform.

### How It Works

```
terraform apply (local, one-time):
  Creates managed identity: id-aoairag-dev
  Creates federated credential on it:
    issuer:  https://token.actions.githubusercontent.com
    subject: repo:owner/repo-name:ref:refs/heads/main
  Assigns: Contributor role on resource group to this managed identity

GitHub Actions (every push to main):
  GitHub generates OIDC token signed by GitHub's private key
  azure/login@v2 sends this token to Azure
  Azure validates: "Is this from the trusted GitHub repo and branch?"
  Azure issues access token for the managed identity
  Terraform + az commands run as the managed identity
```

No client secret is needed. No app registration is created. Only `Owner` on the subscription is needed — not tenant admin.

### Terraform Resource

```hcl
# infra/modules/container_apps/main.tf
resource "azurerm_federated_identity_credential" "github_main" {
    name      = "github-actions-main"
    parent_id = azurerm_user_assigned_identity.main.id
    issuer    = "https://token.actions.githubusercontent.com"
    subject   = "repo:${var.github_repo}:ref:refs/heads/main"
    audience  = ["api://AzureADTokenExchange"]
}
```

### GitHub Actions Login Step

```yaml
# .github/workflows/ci.yml
- uses: azure/login@v2
  with:
    client-id: ${{ vars.AZURE_CLIENT_ID }}
    tenant-id: ${{ vars.AZURE_TENANT_ID }}
    subscription-id: ${{ vars.AZURE_SUBSCRIPTION_ID }}
```

These are GitHub **Variables** (non-sensitive IDs), not Secrets. No password is stored anywhere.

→ Official docs: [GitHub OIDC with Azure](https://docs.github.com/en/actions/security-for-github-actions/security-hardening-your-deployments/configuring-openid-connect-in-azure), [Federated identity credentials](https://learn.microsoft.com/azure/active-directory/workload-identities/workload-identity-federation)
