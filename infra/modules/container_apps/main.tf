locals {
  redis_url_list = var.redis_url != "" ? [var.redis_url] : []
}

resource "azurerm_user_assigned_identity" "main" {
  name                = var.managed_identity_name
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = var.tags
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
  name                           = var.environment_name
  location                       = var.location
  resource_group_name            = var.resource_group_name
  log_analytics_workspace_id     = var.log_analytics_workspace_id
  # When a VNet is provisioned, the environment runs inside the Container Apps subnet.
  # null = default Azure-managed networking (no VNet).
  infrastructure_subnet_id       = var.infrastructure_subnet_id != null ? var.infrastructure_subnet_id : null
  internal_load_balancer_enabled = var.infrastructure_subnet_id != null ? true : null
  tags                           = var.tags
}

resource "azurerm_container_app" "backend" {
  name                         = var.app_name
  container_app_environment_id = azurerm_container_app_environment.main.id
  resource_group_name          = var.resource_group_name
  # Multiple revision mode enables traffic splitting and instant rollback without
  # a redeploy — the CI/CD deploy step updates only the active revision's image.
  revision_mode                = "Multiple"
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

  # Redis connection string stored as a secret (not a plain env var) so it
  # does not appear in Container Apps environment variable listings.
  dynamic "secret" {
    for_each = nonsensitive(local.redis_url_list)
    content {
      name  = "redis-url"
      value = secret.value
    }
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

      # Inject Redis URL via secretRef so the value stays masked in the portal.
      dynamic "env" {
        for_each = nonsensitive(local.redis_url_list)
        content {
          name        = "REDIS_URL"
          secret_name = "redis-url"
        }
      }

      # ── Health Probes ────────────────────────────────────────────────────────
      # startup_probe: allows up to 90s (18 × 5s) for the lifespan function to
      # finish initialising Azure clients before liveness kicks in.
      startup_probe {
        transport        = "HTTP"
        path             = "/health/live"
        port             = 8000
        interval_seconds = 5
        timeout          = 3
        failure_count_threshold = 18
      }

      # liveness_probe: restarts the container if the process stops responding.
      # Uses /health/live (always 200) — not the dependency-checking /health/ready.
      liveness_probe {
        transport        = "HTTP"
        path             = "/health/live"
        port             = 8000
        interval_seconds = 15
        timeout          = 5
        failure_count_threshold = 3
      }

      # readiness_probe: removes the instance from load balancing when an Azure
      # service dependency is unreachable. Uses /health/ready which pings Search
      # and Blob Storage and returns 503 if either is down.
      readiness_probe {
        transport               = "HTTP"
        path                    = "/health/ready"
        port                    = 8000
        interval_seconds        = 30
        timeout                 = 10
        failure_count_threshold = 3
        success_count_threshold = 1
      }
    }

    # min_replicas = 1 keeps one replica always warm to avoid cold start latency.
    # max_replicas caps spend while allowing burst capacity under load.
    # The http_scale_rule adds a replica each time concurrent requests per replica
    # exceed the threshold — keeps p95 latency flat as traffic grows.
    min_replicas = var.container_min_replicas
    max_replicas = var.container_max_replicas

    http_scale_rule {
      name                = "http-concurrency"
      concurrent_requests = var.scale_concurrent_requests
    }
  }
}
