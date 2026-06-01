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
  rbac_authorization_enabled = true
  tags                       = var.tags

  # Deny-by-default firewall: even an attacker with a stolen identity token
  # cannot reach the vault from outside our networks. bypass=AzureServices
  # lets the AI Foundry Hub and Container Apps managed identities reach the
  # vault; ip_rules can be extended via deployer_ip_rules to allow local
  # developer machines when private endpoints are not deployed.
  network_acls {
    default_action             = "Deny"
    bypass                     = "AzureServices"
    ip_rules                   = var.deployer_ip_rules
    virtual_network_subnet_ids = []
  }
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
# Inherits all Hub connections, including the conn-openai connection below.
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
# AI Foundry Hub — Azure OpenAI connection
#
# azurerm 4.x has no native resource for Hub connections, so we use azapi
# which calls the Azure ML Workspace connections REST API directly.
#
# authType = "AAD" means the Hub authenticates using its system-assigned
# managed identity — no connection string or API key is stored anywhere.
# The identity already has "Cognitive Services OpenAI User" RBAC on the
# OpenAI account (assigned in infra/main.tf).
#
# isSharedToAll = true makes this connection available to all projects under
# this Hub, so the AI Foundry project can resolve the endpoint automatically.
# ─────────────────────────────────────────────────────────────────────────────
resource "azapi_resource" "openai_connection" {
  type      = "Microsoft.MachineLearningServices/workspaces/connections@2024-10-01"
  name      = "conn-openai"
  parent_id = azurerm_ai_foundry.hub.id

  body = {
    properties = {
      category      = "AzureOpenAI"
      target        = var.openai_endpoint
      authType      = "AAD"
      isSharedToAll = true
      metadata = {
        ApiType    = "Azure"
        ResourceId = var.openai_account_id
      }
    }
  }

  # Ignore fields Azure adds on read that are not in the create body.
  ignore_missing_property = true
}
