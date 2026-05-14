# Maps Terraform module outputs → Container App environment variable names.
# These must stay in sync with the variable names in core/config.py.
locals {
  app_env_vars = {
    # Azure OpenAI
    AZURE_OPENAI_ENDPOINT              = module.openai.endpoint
    AZURE_OPENAI_CHAT_DEPLOYMENT       = var.openai_chat_model
    AZURE_OPENAI_CHAT_MODEL            = var.openai_chat_model
    AZURE_OPENAI_EMBEDDING_DEPLOYMENT  = var.openai_embedding_model
    AZURE_OPENAI_EMBEDDING_MODEL       = var.openai_embedding_model
    AZURE_OPENAI_API_VERSION           = "2024-12-01-preview"

    # Azure AI Search
    AZURE_SEARCH_ENDPOINT    = module.search.endpoint
    AZURE_SEARCH_INDEX_NAME  = "documents"

    # Azure Blob Storage
    AZURE_STORAGE_ACCOUNT           = module.storage.storage_account_name
    AZURE_STORAGE_CONTAINER         = "documents"
    AZURE_STORAGE_IMAGES_CONTAINER  = "document-images"

    # Azure Document Intelligence
    AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT = module.document_intelligence.endpoint

    # Azure Speech (only meaningful when use_speech_input or use_speech_output = true).
    # try() returns "" when the module has count=0 and the output doesn't exist.
    AZURE_SPEECH_REGION      = try(module.speech[0].region, var.location)
    AZURE_SPEECH_RESOURCE_ID = try(module.speech[0].account_id, "")

    # Azure AI Content Safety (only meaningful when use_content_safety = true)
    # try() returns "" when the module has count=0 and the output doesn't exist.
    AZURE_CONTENT_SAFETY_ENDPOINT    = try(module.content_safety[0].endpoint, "")
    CONTENT_SAFETY_BLOCK_THRESHOLD   = tostring(var.content_safety_block_threshold)

    # Azure Application Insights
    APPLICATIONINSIGHTS_CONNECTION_STRING = module.monitoring.app_insights_connection_string

    # Cosmos DB (only meaningful when use_chat_history_cosmos = true)
    # try() returns "" when the module has count=0 and the output doesn't exist
    AZURE_COSMOS_ACCOUNT    = try(module.cosmos[0].cosmos_account_name, "")
    AZURE_COSMOS_DATABASE   = "chathistory"
    AZURE_COSMOS_CONTAINER  = "conversations"

    # Authentication (only meaningful when use_authentication = true)
    AZURE_CLIENT_APP_ID  = var.azure_client_app_id
    AZURE_SERVER_APP_ID  = var.azure_server_app_id
    AZURE_TENANT_ID      = var.azure_tenant_id

    # Feature Flags
    USE_VECTORS                   = tostring(var.use_vectors)
    USE_SEMANTIC_RANKER           = tostring(var.use_semantic_ranker)
    USE_QUERY_REWRITING           = tostring(var.use_query_rewriting)
    USE_MULTIMODAL                = tostring(var.use_multimodal)
    USE_SPEECH_INPUT              = tostring(var.use_speech_input)
    USE_SPEECH_OUTPUT             = tostring(var.use_speech_output)
    USE_CHAT_HISTORY_COSMOS       = tostring(var.use_chat_history_cosmos)
    USE_USER_UPLOAD               = tostring(var.use_user_upload)
    USE_AUTHENTICATION            = tostring(var.use_authentication)
    ENFORCE_ACCESS_CONTROL        = tostring(var.enforce_access_control)
    ENABLE_UNAUTHENTICATED_ACCESS = tostring(var.enable_unauthenticated_access)
    USE_APPLICATION_INSIGHTS      = tostring(var.use_application_insights)
    USE_LANGUAGE_PICKER              = tostring(var.use_language_picker)
    USE_INTEGRATED_VECTORIZATION     = tostring(var.use_integrated_vectorization)
    USE_CONTENT_SAFETY               = tostring(var.use_content_safety)
    USE_SEMANTIC_CACHE               = tostring(var.use_semantic_cache)
    CACHE_SIMILARITY_THRESHOLD       = tostring(var.cache_similarity_threshold)
    CACHE_TTL_SECONDS                = tostring(var.cache_ttl_seconds)

    # Security
    USE_PROMPT_INJECTION_DETECTION = tostring(var.use_prompt_injection_detection)

    # Environment — controls runtime behaviour like OpenAPI docs exposure.
    # "dev" exposes /docs; "prod" disables it.
    ENVIRONMENT = var.environment

    # Advanced RAG feature flags
    USE_MULTI_QUERY     = tostring(var.use_multi_query)
    MULTI_QUERY_COUNT   = tostring(var.multi_query_count)
    USE_PARENT_CHILD_CHUNKING = tostring(var.use_parent_child_chunking)
    USE_HYDE                  = tostring(var.use_hyde)
    USE_CRAG                  = tostring(var.use_crag)
    CRAG_MIN_SCORE            = tostring(var.crag_min_score)
    USE_CONTEXTUAL_RETRIEVAL  = tostring(var.use_contextual_retrieval)

    # Ingestion reliability
    INGESTION_MAX_RETRIES = tostring(var.ingestion_max_retries)

    # CORS — comma-separated list of allowed browser origins.
    # Defaults to localhost:5173 (Vite dev server) which is safe in production
    # since the frontend is served same-origin from the Container App URL.
    # Set cors_extra_origins in terraform.tfvars to add additional domains.
    CORS_ALLOWED_ORIGINS = var.cors_extra_origins != "" ? "http://localhost:5173,${var.cors_extra_origins}" : "http://localhost:5173"
  }
}
