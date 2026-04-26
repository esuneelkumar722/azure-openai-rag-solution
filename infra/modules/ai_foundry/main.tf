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
  purge_protection_enabled   = false
  tags                       = var.tags
}

resource "azurerm_key_vault_access_policy" "deployer" {
  key_vault_id = azurerm_key_vault.ai_foundry.id
  tenant_id    = data.azurerm_client_config.current.tenant_id
  object_id    = var.user_object_id != "" ? var.user_object_id : data.azurerm_client_config.current.object_id

  key_permissions    = ["Get", "List", "Create", "Delete", "Purge", "Recover"]
  secret_permissions = ["Get", "List", "Set", "Delete", "Purge", "Recover"]
}

resource "azurerm_key_vault_access_policy" "managed_identity" {
  key_vault_id = azurerm_key_vault.ai_foundry.id
  tenant_id    = data.azurerm_client_config.current.tenant_id
  object_id    = var.managed_identity_principal_id

  key_permissions    = ["Get", "List"]
  secret_permissions = ["Get", "List"]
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
