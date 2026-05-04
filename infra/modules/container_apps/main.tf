resource "azurerm_user_assigned_identity" "main" {
  name                = var.managed_identity_name
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = var.tags

  # Prevent destroy so the managed identity (and GitHub OIDC trust) survives
  # `terraform destroy` on the application layer. The 3 GitHub Variables
  # (AZURE_CLIENT_ID, AZURE_TENANT_ID, AZURE_SUBSCRIPTION_ID) remain valid
  # forever — no updates needed after destroy + recreate cycles.
  lifecycle {
    prevent_destroy = true
  }
}

# ── GitHub OIDC — no service principal or client secret needed ──────────────
# Allows GitHub Actions to authenticate AS this managed identity using OIDC.
# The CI/CD pipeline uses: azure/login@v2 with client-id + tenant-id + subscription-id.
# No AZURE_CREDENTIALS secret needed — only 3 non-sensitive IDs as GitHub Variables.
#
# Two subjects: one for pushes to main, one for pull requests.
resource "azurerm_federated_identity_credential" "github_main" {
  name                      = "github-actions-main"
  user_assigned_identity_id = azurerm_user_assigned_identity.main.id
  issuer    = "https://token.actions.githubusercontent.com"
  subject   = "repo:${var.github_repo}:ref:refs/heads/main"
  audience  = ["api://AzureADTokenExchange"]
}

resource "azurerm_federated_identity_credential" "github_pr" {
  name                      = "github-actions-pr"
  user_assigned_identity_id = azurerm_user_assigned_identity.main.id
  issuer    = "https://token.actions.githubusercontent.com"
  subject   = "repo:${var.github_repo}:pull_request"
  audience  = ["api://AzureADTokenExchange"]
}

# Deploy job uses environment:production which changes the OIDC subject claim
# from "ref:refs/heads/main" to "environment:production".
# This separate credential allows the deploy job to authenticate while keeping
# the GitHub Environment protection rules (manual approval gates) intact.
resource "azurerm_federated_identity_credential" "github_production_env" {
  name                      = "github-actions-production-env"
  user_assigned_identity_id = azurerm_user_assigned_identity.main.id
  issuer    = "https://token.actions.githubusercontent.com"
  subject   = "repo:${var.github_repo}:environment:production"
  audience  = ["api://AzureADTokenExchange"]
}

# ── Contributor role on the resource group ──────────────────────────────────
# The managed identity needs Contributor to run terraform apply in CI/CD.
# This covers creating/updating/deleting all resources inside the resource group.
resource "azurerm_role_assignment" "mi_contributor" {
  scope                = var.resource_group_id
  role_definition_name = "Contributor"
  principal_id         = azurerm_user_assigned_identity.main.principal_id
}

resource "azurerm_container_app_environment" "main" {
  name                       = var.environment_name
  location                   = var.location
  resource_group_name        = var.resource_group_name
  log_analytics_workspace_id = var.log_analytics_workspace_id
  tags                       = var.tags
}

resource "azurerm_container_app" "backend" {
  name                         = var.app_name
  container_app_environment_id = azurerm_container_app_environment.main.id
  resource_group_name          = var.resource_group_name
  revision_mode                = "Single"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.main.id]
  }

  # Pull image from ACR using managed identity — no admin credentials needed
  registry {
    server   = var.container_registry_server
    identity = azurerm_user_assigned_identity.main.id
  }

  ingress {
    external_enabled = true
    target_port      = 8000
    traffic_weight {
      percentage      = 100
      latest_revision = true
    }
  }

  template {
    container {
      name   = "backend"
      # Placeholder image — replaced after the first docker build + push
      image  = "mcr.microsoft.com/azuredocs/containerapps-helloworld:latest"
      cpu    = var.container_cpu
      memory = var.container_memory

      dynamic "env" {
        for_each = var.app_env_vars
        content {
          name  = env.key
          value = env.value
        }
      }

      # Tell DefaultAzureCredential which managed identity to use
      env {
        name  = "AZURE_CLIENT_ID"
        value = azurerm_user_assigned_identity.main.client_id
      }
    }
  }
}
