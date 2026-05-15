locals {
  # Short unique suffix appended to globally-scoped resource names
  # (OpenAI, Search, Storage, ACR, Cosmos) to avoid naming conflicts.
  token = random_string.token.result

  # Resource names follow Azure abbreviation conventions:
  # https://learn.microsoft.com/en-us/azure/cloud-adoption-framework/ready/azure-best-practices/resource-abbreviations
  names = {
    resource_group        = "rg-${var.project_name}-${var.environment}"
    openai                = "oai-${var.project_name}-${var.environment}-${local.token}"
    search                = "srch-${var.project_name}-${var.environment}-${local.token}"
    # Storage account names: lowercase alphanumeric only, max 24 chars, globally unique
    storage               = "st${var.project_name}${var.environment}${local.token}"
    document_intelligence = "doci-${var.project_name}-${var.environment}-${local.token}"
    # Speech accounts must be globally unique on the *.cognitiveservices.azure.com
    # subdomain when AAD auth is enabled, so include the random token.
    speech                = "spch-${var.project_name}-${var.environment}-${local.token}"
    # ACR names: alphanumeric only, max 50 chars, globally unique
    container_registry    = "acr${var.project_name}${var.environment}${local.token}"
    container_apps_env    = "cae-${var.project_name}-${var.environment}"
    container_app_backend = "ca-${var.project_name}-${var.environment}"
    log_analytics         = "log-${var.project_name}-${var.environment}"
    app_insights          = "appi-${var.project_name}-${var.environment}"
    cosmos                = "cosmos-${var.project_name}-${var.environment}-${local.token}"
    managed_identity      = "id-${var.project_name}-${var.environment}"
    content_safety        = "csafe-${var.project_name}-${var.environment}-${local.token}"
    # Redis names: alphanumeric + hyphens, max 63 chars, globally unique
    redis                 = "redis-${var.project_name}-${var.environment}-${local.token}"
    # VNet name (only used when use_private_endpoints = true)
    vnet                  = "vnet-${var.project_name}-${var.environment}"
    # Action group for Azure Monitor alerts (max 12 chars for short_name).
    action_group          = "ag-${var.project_name}-${var.environment}"
  }

  tags = {
    project     = var.project_name
    environment = var.environment
    managed_by  = "terraform"
  }
}
