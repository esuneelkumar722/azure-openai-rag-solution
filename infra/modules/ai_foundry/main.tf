data "azurerm_client_config" "current" {}

# ─────────────────────────────────────────────────────────────────────────────
# Key Vault — required by Azure AI Foundry Hub.
# Standard tier is production-grade.
# IMPORTANT: azurerm_machine_learning_workspace is the OLD ML workspace resource.
# AI Foundry Hub uses azurerm_ai_foundry (added in azurerm 4.x).
# ─────────────────────────────────────────────────────────────────────────────
resource "azurerm_key_vault" "ai_foundry" {
  name                       = "kv-${var.project_name}-${var.resource_token}"
  location                   = var.location
  resource_group_name        = var.resource_group_name
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = "standard"
  soft_delete_retention_days = 7
  # Purge protection prevents permanent deletion of the vault and its contents
  # during the soft-delete retention window. Required for production compliance.
  purge_protection_enabled   = var.environment == "prod"
  # RBAC authorization replaces legacy vault access policies with Azure IAM roles,
  # enabling Conditional Access, PIM, and consistent auditing across all resources.
  enable_rbac_authorization  = true
  tags                       = var.tags
}

# RBAC role assignments replace legacy vault access policies.
# "Key Vault Administrator" for the deployer, "Key Vault Secrets User" for the managed identity.
resource "azurerm_role_assignment" "kv_deployer" {
  scope                = azurerm_key_vault.ai_foundry.id
  role_definition_name = "Key Vault Administrator"
  principal_id         = var.user_object_id != "" ? var.user_object_id : data.azurerm_client_config.current.object_id
}

resource "azurerm_role_assignment" "kv_managed_identity" {
  scope                = azurerm_key_vault.ai_foundry.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = var.managed_identity_principal_id
}

# ─────────────────────────────────────────────────────────────────────────────
# Azure AI Foundry Hub — parent workspace for AI projects.
# azurerm_ai_foundry is the correct resource in azurerm 4.x for AI Foundry
# (not azurerm_machine_learning_workspace which is the legacy ML resource).
# ─────────────────────────────────────────────────────────────────────────────
resource "azurerm_ai_foundry" "hub" {
  name                = "hub-${var.project_name}-${var.environment}"
  location            = var.location
  resource_group_name = var.resource_group_name
  storage_account_id  = var.storage_account_id
  key_vault_id        = azurerm_key_vault.ai_foundry.id
  tags                = var.tags

  identity {
    type = "SystemAssigned"
  }
}

# ─────────────────────────────────────────────────────────────────────────────
# Azure AI Foundry Project — where AdversarialSimulator and
# ContentSafetyEvaluator evaluations run.
# Inherits the hub's connections including our Azure OpenAI deployment.
# ─────────────────────────────────────────────────────────────────────────────
resource "azurerm_ai_foundry_project" "project" {
  name               = "proj-${var.project_name}-${var.environment}"
  location           = var.location
  ai_services_hub_id = azurerm_ai_foundry.hub.id
  tags               = var.tags

  identity {
    type = "SystemAssigned"
  }
}

# ─────────────────────────────────────────────────────────────────────────────
# AI Foundry Hub OpenAI connection
#
# An explicit connection between this Hub and the Azure OpenAI deployment would
# make the OpenAI endpoint visible in the AI Foundry portal (Hub -> Connections)
# and allow SDK-based workflows to discover it without reading env vars.
#
# azurerm 4.x does not yet have a native resource for AI Foundry connections.
# The correct approach is to use the azapi provider:
#
#   resource "azapi_resource" "openai_connection" {
#     type      = "Microsoft.MachineLearningServices/workspaces/connections@2024-07-01-preview"
#     name      = "openai-connection"
#     parent_id = azurerm_ai_foundry.hub.id
#     body = {
#       properties = {
#         category     = "AzureOpenAI"
#         target       = var.openai_endpoint
#         authType     = "AAD"
#         isSharedToAll = true
#       }
#     }
#   }
#
# Adding azapi as a provider is deferred — the safety evaluation SDK reads
# AZURE_OPENAI_ENDPOINT from the environment variable (set in the CI pipeline
# from terraform output) and works correctly without a registered connection.
# The Hub's system-assigned identity already has "Cognitive Services OpenAI User"
# RBAC on the OpenAI account (see azurerm_role_assignment.ai_foundry_openai in main.tf).
# ─────────────────────────────────────────────────────────────────────────────
