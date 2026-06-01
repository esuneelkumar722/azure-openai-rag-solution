resource "random_string" "token" {
  length  = 6
  special = false
  upper   = false
  numeric = true
}

resource "azurerm_resource_group" "main" {
  name     = local.names.resource_group
  location = var.location
  tags     = local.tags
}

# ============================================================
# Modules
# ============================================================

module "monitoring" {
  source = "./modules/monitoring"

  resource_group_name      = azurerm_resource_group.main.name
  location                 = var.location
  log_analytics_name       = local.names.log_analytics
  app_insights_name        = local.names.app_insights
  use_application_insights = var.use_application_insights
  tags                     = local.tags

  # Diagnostic settings — ship platform logs from core services to Log Analytics
  openai_account_id       = module.openai.account_id
  search_service_id       = module.search.search_service_id
  storage_account_blob_id = "${module.storage.storage_account_id}/blobServices/default"
  # Optional service diagnostics — empty string when the feature flag is off
  document_intelligence_account_id = module.document_intelligence.account_id
  cosmos_account_id                = try(module.cosmos[0].cosmos_account_id, "")
  redis_account_id                 = try(module.redis[0].account_id, "")
  use_cosmos                       = var.use_chat_history_cosmos
  use_redis                        = var.use_redis_rate_limit
}

module "storage" {
  source = "./modules/storage"

  resource_group_name      = azurerm_resource_group.main.name
  location                 = var.location
  storage_account_name     = local.names.storage
  documents_container_name = "documents"
  images_container_name    = "document-images"
  replication_type         = var.environment == "prod" ? "ZRS" : "LRS"
  tags                     = local.tags
}

module "openai" {
  source = "./modules/openai"

  resource_group_name     = azurerm_resource_group.main.name
  location                = var.location
  openai_account_name     = local.names.openai
  chat_model              = var.openai_chat_model
  chat_model_version      = var.openai_chat_model_version
  chat_capacity           = var.openai_chat_capacity
  embedding_model         = var.openai_embedding_model
  embedding_model_version = var.openai_embedding_model_version
  embedding_capacity      = var.openai_embedding_capacity
  tags                    = local.tags
}

module "search" {
  source = "./modules/search"

  resource_group_name = azurerm_resource_group.main.name
  location            = var.search_location
  search_service_name = local.names.search
  sku                 = var.search_sku
  tags                = local.tags
}

module "document_intelligence" {
  source = "./modules/document_intelligence"

  resource_group_name = azurerm_resource_group.main.name
  location            = var.location
  account_name        = local.names.document_intelligence
  tags                = local.tags
}

# Azure AI Speech — provisioned only when speech features are enabled so
# we don't pay for an idle Cognitive Services account on baseline deployments.
module "speech" {
  count  = (var.use_speech_input || var.use_speech_output) ? 1 : 0
  source = "./modules/speech"

  resource_group_name = azurerm_resource_group.main.name
  location            = var.location
  account_name        = local.names.speech
  tags                = local.tags
}

# Azure AI Content Safety — provisioned only when use_content_safety = true.
module "content_safety" {
  count  = var.use_content_safety ? 1 : 0
  source = "./modules/content_safety"

  resource_group_name = azurerm_resource_group.main.name
  location            = var.location
  account_name        = local.names.content_safety
  tags                = local.tags
}

module "container_registry" {
  source = "./modules/container_registry"

  resource_group_name = azurerm_resource_group.main.name
  location            = var.location
  registry_name       = local.names.container_registry
  sku                 = var.environment == "prod" ? "Standard" : "Basic"
  tags                = local.tags
}

# Azure Cache for Redis — provisioned only when use_redis_rate_limit = true.
# Enables distributed rate-limit counters shared across all Container App replicas.
module "redis" {
  count  = var.use_redis_rate_limit ? 1 : 0
  source = "./modules/redis"

  resource_group_name = azurerm_resource_group.main.name
  location            = var.location
  redis_name          = local.names.redis
  tags                = local.tags
}

# Virtual Network + Private Endpoints — provisioned only when use_private_endpoints = true.
# Isolates PaaS services (OpenAI, Search, Storage) from the public internet.
module "network" {
  count  = var.use_private_endpoints ? 1 : 0
  source = "./modules/network"

  resource_group_name = azurerm_resource_group.main.name
  location            = var.location
  vnet_name           = local.names.vnet
  openai_account_id   = module.openai.account_id
  search_service_id   = module.search.search_service_id
  storage_account_id  = module.storage.storage_account_id
  tags                = local.tags
}

module "container_apps" {
  source = "./modules/container_apps"

  resource_group_name        = azurerm_resource_group.main.name
  location                   = var.location
  environment_name           = local.names.container_apps_env
  app_name                   = local.names.container_app_backend
  managed_identity_name      = local.names.managed_identity
  log_analytics_workspace_id = module.monitoring.log_analytics_workspace_id
  container_registry_server  = module.container_registry.login_server
  container_registry_id      = module.container_registry.registry_id
  container_cpu              = var.container_cpu
  container_memory           = var.container_memory
  container_min_replicas     = var.container_min_replicas
  container_max_replicas     = var.container_max_replicas
  scale_concurrent_requests  = var.scale_concurrent_requests
  app_env_vars               = local.app_env_vars
  resource_group_id          = azurerm_resource_group.main.id
  # try() returns "" when module.redis has count=0 (flag off) — triggers MemoryStorage fallback.
  redis_url                  = try(module.redis[0].tls_connection_string, "")
  # When VNet is provisioned, Container Apps runs inside the dedicated subnet.
  infrastructure_subnet_id   = try(module.network[0].container_apps_subnet_id, null)
  tags                       = local.tags
}

module "cosmos" {
  count  = var.use_chat_history_cosmos ? 1 : 0
  source = "./modules/cosmos"

  resource_group_name      = azurerm_resource_group.main.name
  location                 = var.location
  cosmos_account_name      = local.names.cosmos
  database_name            = "chathistory"
  container_name           = "conversations"
  conversation_ttl_seconds = var.conversation_ttl_seconds
  tags                     = local.tags
}

# Cosmos DB data-plane RBAC — "Cosmos DB Built-in Data Contributor" is a
# Cosmos-specific role assigned via its own API (not Azure RBAC).
# This allows the managed identity (and developer) to read/write conversation history.
resource "azurerm_cosmosdb_sql_role_assignment" "mi_cosmos" {
  count               = var.use_chat_history_cosmos ? 1 : 0
  resource_group_name = azurerm_resource_group.main.name
  account_name        = module.cosmos[0].cosmos_account_name
  role_definition_id  = "${module.cosmos[0].cosmos_account_id}/sqlRoleDefinitions/00000000-0000-0000-0000-000000000002"
  principal_id        = local.mi_principal_id
  scope               = module.cosmos[0].cosmos_account_id
}

resource "azurerm_cosmosdb_sql_role_assignment" "dev_cosmos" {
  count               = var.use_chat_history_cosmos && local.assign_to_user ? 1 : 0
  resource_group_name = azurerm_resource_group.main.name
  account_name        = module.cosmos[0].cosmos_account_name
  role_definition_id  = "${module.cosmos[0].cosmos_account_id}/sqlRoleDefinitions/00000000-0000-0000-0000-000000000002"
  principal_id        = var.user_object_id
  scope               = module.cosmos[0].cosmos_account_id
}

# ============================================================
# RBAC — Role assignments for the Container App managed identity
# ============================================================

locals {
  mi_principal_id  = module.container_apps.managed_identity_principal_id
  assign_to_user   = var.user_object_id != ""
}

# --- Managed Identity roles (direct assignment — principal_id known after apply) ---

resource "azurerm_role_assignment" "mi_openai_user" {
  scope                = module.openai.account_id
  role_definition_name = "Cognitive Services OpenAI User"
  principal_id         = local.mi_principal_id
}

resource "azurerm_role_assignment" "mi_search_index" {
  scope                = module.search.search_service_id
  role_definition_name = "Search Index Data Contributor"
  principal_id         = local.mi_principal_id
}

resource "azurerm_role_assignment" "mi_search_service" {
  scope                = module.search.search_service_id
  role_definition_name = "Search Service Contributor"
  principal_id         = local.mi_principal_id
}

resource "azurerm_role_assignment" "mi_storage" {
  scope                = module.storage.storage_account_id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = local.mi_principal_id
}

# Status store + feedback store live in Azure Table Storage on the same
# account. The Blob role does not grant Table data plane access, so we
# need this separate assignment to read/write Table entities.
resource "azurerm_role_assignment" "mi_storage_table" {
  scope                = module.storage.storage_account_id
  role_definition_name = "Storage Table Data Contributor"
  principal_id         = local.mi_principal_id
}

resource "azurerm_role_assignment" "mi_doc_intel" {
  scope                = module.document_intelligence.account_id
  role_definition_name = "Cognitive Services User"
  principal_id         = local.mi_principal_id
}

# Container App managed identity → call Azure AI Content Safety via AAD token
resource "azurerm_role_assignment" "mi_content_safety" {
  count                = var.use_content_safety ? 1 : 0
  scope                = module.content_safety[0].account_id
  role_definition_name = "Cognitive Services User"
  principal_id         = local.mi_principal_id
}

# Container App managed identity → call Azure Speech via AAD token
resource "azurerm_role_assignment" "mi_speech" {
  count                = (var.use_speech_input || var.use_speech_output) ? 1 : 0
  scope                = module.speech[0].account_id
  role_definition_name = "Cognitive Services Speech User"
  principal_id         = local.mi_principal_id
}

resource "azurerm_role_assignment" "mi_acr_pull" {
  scope                = module.container_registry.registry_id
  role_definition_name = "AcrPull"
  principal_id         = local.mi_principal_id
}

# --- Developer user roles (count = 0 when user_object_id is not set) ---
# These let you run prepdocs.py locally with 'az login' without any extra setup.

resource "azurerm_role_assignment" "dev_openai_user" {
  count                = local.assign_to_user ? 1 : 0
  scope                = module.openai.account_id
  role_definition_name = "Cognitive Services OpenAI User"
  principal_id         = var.user_object_id
}

resource "azurerm_role_assignment" "dev_search_index" {
  count                = local.assign_to_user ? 1 : 0
  scope                = module.search.search_service_id
  role_definition_name = "Search Index Data Contributor"
  principal_id         = var.user_object_id
}

resource "azurerm_role_assignment" "dev_search_service" {
  count                = local.assign_to_user ? 1 : 0
  scope                = module.search.search_service_id
  role_definition_name = "Search Service Contributor"
  principal_id         = var.user_object_id
}

resource "azurerm_role_assignment" "dev_storage" {
  count                = local.assign_to_user ? 1 : 0
  scope                = module.storage.storage_account_id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = var.user_object_id
}

# Same Table-data-plane gap for the developer running locally with `az login`.
resource "azurerm_role_assignment" "dev_storage_table" {
  count                = local.assign_to_user ? 1 : 0
  scope                = module.storage.storage_account_id
  role_definition_name = "Storage Table Data Contributor"
  principal_id         = var.user_object_id
}

resource "azurerm_role_assignment" "dev_doc_intel" {
  count                = local.assign_to_user ? 1 : 0
  scope                = module.document_intelligence.account_id
  role_definition_name = "Cognitive Services User"
  principal_id         = var.user_object_id
}

# Developer (running app locally with `az login`) → call Azure AI Content Safety via AAD token
resource "azurerm_role_assignment" "dev_content_safety" {
  count                = (local.assign_to_user && var.use_content_safety) ? 1 : 0
  scope                = module.content_safety[0].account_id
  role_definition_name = "Cognitive Services User"
  principal_id         = var.user_object_id
}

# Developer (running app locally with `az login`) → call Azure Speech via AAD token
resource "azurerm_role_assignment" "dev_speech" {
  count                = (local.assign_to_user && (var.use_speech_input || var.use_speech_output)) ? 1 : 0
  scope                = module.speech[0].account_id
  role_definition_name = "Cognitive Services Speech User"
  principal_id         = var.user_object_id
}

# ============================================================
# Event-driven ingestion — Container Apps Job + Event Grid
# ============================================================

module "ingestion_job" {
  source = "./modules/ingestion_job"

  resource_group_name          = azurerm_resource_group.main.name
  location                     = var.location
  container_app_environment_id = module.container_apps.environment_id
  job_name                     = "job-ingestion-${var.environment}"
  registry_server              = module.container_registry.login_server
  managed_identity_id          = module.container_apps.managed_identity_id
  managed_identity_client_id   = module.container_apps.managed_identity_client_id
  storage_account_id           = module.storage.storage_account_id
  storage_account_name         = module.storage.storage_account_name
  storage_connection_string    = module.storage.primary_connection_string
  documents_container_name     = "documents"
  ingestion_max_retries        = var.ingestion_max_retries
  app_env_vars                 = local.app_env_vars
  tags                         = local.tags
}

# Storage Queue RBAC — the managed identity needs to read and process queue messages
resource "azurerm_role_assignment" "mi_queue_reader" {
  scope                = module.storage.storage_account_id
  role_definition_name = "Storage Queue Data Reader"
  principal_id         = local.mi_principal_id
}

resource "azurerm_role_assignment" "mi_queue_processor" {
  scope                = module.storage.storage_account_id
  role_definition_name = "Storage Queue Data Message Processor"
  principal_id         = local.mi_principal_id
}

# Sender role — allows the ingestion job to enqueue failed messages to the DLQ.
# Storage Queue Data Message Processor only grants read/delete; enqueue needs Sender.
resource "azurerm_role_assignment" "mi_queue_sender" {
  scope                = module.storage.storage_account_id
  role_definition_name = "Storage Queue Data Message Sender"
  principal_id         = local.mi_principal_id
}

resource "azurerm_role_assignment" "dev_queue_reader" {
  count                = local.assign_to_user ? 1 : 0
  scope                = module.storage.storage_account_id
  role_definition_name = "Storage Queue Data Reader"
  principal_id         = var.user_object_id
}

resource "azurerm_role_assignment" "dev_queue_processor" {
  count                = local.assign_to_user ? 1 : 0
  scope                = module.storage.storage_account_id
  role_definition_name = "Storage Queue Data Message Processor"
  principal_id         = var.user_object_id
}

resource "azurerm_role_assignment" "dev_queue_sender" {
  count                = local.assign_to_user ? 1 : 0
  scope                = module.storage.storage_account_id
  role_definition_name = "Storage Queue Data Message Sender"
  principal_id         = var.user_object_id
}

# ============================================================
# Azure AI Foundry — for production safety evaluation
# Required for: evals/safety_evaluate.py --mode adversarial
# Manual mode (CI) works without this — set use_ai_project=true
# only when you need to run the full Adversarial Simulator.
# ============================================================

module "ai_foundry" {
  count  = var.use_ai_project ? 1 : 0
  source = "./modules/ai_foundry"

  resource_group_name          = azurerm_resource_group.main.name
  location                     = var.location
  project_name                 = var.project_name
  environment                  = var.environment
  resource_token               = local.token
  storage_account_id           = module.storage.storage_account_id
  app_insights_id              = module.monitoring.app_insights_id
  openai_endpoint              = module.openai.endpoint
  openai_account_id            = module.openai.account_id
  managed_identity_principal_id = local.mi_principal_id
  user_object_id               = var.user_object_id
  tags                         = local.tags
}

# Cognitive Services OpenAI User role for AI Foundry Hub managed identity
# (needed for the Hub to call GPT-4o during adversarial simulation)
resource "azurerm_role_assignment" "ai_foundry_openai" {
  count                = var.use_ai_project ? 1 : 0
  scope                = module.openai.account_id
  role_definition_name = "Cognitive Services OpenAI User"
  principal_id         = module.ai_foundry[0].hub_principal_id
}

# ============================================================
# Azure Monitor alerts
# One action group plus a focused set of metric alerts on the services that
# actually fail in production (Cosmos throttling, OpenAI errors, Container
# App restarts, Search throttling, ingestion DLQ depth). Each alert is
# conditional on its target resource ID so disabled feature flags do not
# create alerts that have nothing to monitor.
# ============================================================
module "alerts" {
  source = "./modules/alerts"

  resource_group_name = azurerm_resource_group.main.name
  resource_group_id   = azurerm_resource_group.main.id
  location            = var.location
  action_group_name   = local.names.action_group
  tags                = local.tags

  alert_email_addresses = var.alert_email_addresses
  alert_webhook_url     = var.alert_webhook_url

  openai_account_id  = module.openai.account_id
  search_service_id  = module.search.search_service_id
  container_app_id   = module.container_apps.app_id
  cosmos_account_id  = try(module.cosmos[0].cosmos_account_id, "")
  storage_account_id = module.storage.storage_account_id
  use_cosmos         = var.use_chat_history_cosmos
}
