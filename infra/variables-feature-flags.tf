# ============================================================
# Feature Flags
# These map 1-to-1 with the USE_* env vars in .env.sample.
# Changing a flag here re-deploys the Container App with the
# updated env var — no code changes needed.
# ============================================================

variable "use_vectors" {
  type    = bool
  default = true
}

variable "use_semantic_ranker" {
  type    = bool
  default = true
}

variable "use_query_rewriting" {
  type    = bool
  default = true
}

variable "use_multimodal" {
  type        = bool
  default     = false
  description = "Enables Azure Content Understanding for image/figure extraction."
}

variable "use_speech_input" {
  type    = bool
  default = false
}

variable "use_speech_output" {
  type    = bool
  default = false
}

variable "use_chat_history_cosmos" {
  type        = bool
  default     = false
  description = "When true, also creates the Cosmos DB account and database."
}

variable "use_user_upload" {
  type    = bool
  default = false
}

variable "use_authentication" {
  type        = bool
  default     = false
  description = "Enables Entra ID login. Requires app registrations in the tenant."
}

variable "enforce_access_control" {
  type        = bool
  default     = false
  description = "Restricts user-uploaded documents to the uploader only. Requires use_authentication = true."
}

variable "enable_unauthenticated_access" {
  type    = bool
  default = false
}

variable "use_application_insights" {
  type    = bool
  default = true
}

variable "use_language_picker" {
  type    = bool
  default = false
}

variable "use_ai_project" {
  type        = bool
  default     = false
  description = <<-EOT
    Creates Azure AI Foundry Hub + Project for production safety evaluation.
    Required for the Adversarial Simulator (evals/safety_evaluate.py --mode adversarial).
    The manual mode (used in CI) works without this flag.
    Adds: Key Vault, AI Foundry Hub, AI Foundry Project, OpenAI connection.
  EOT
}

variable "use_semantic_cache" {
  type        = bool
  default     = false
  description = "Enables semantic response caching via a dedicated rag-cache index on the AI Search service."
}

variable "cache_similarity_threshold" {
  type        = number
  default     = 0.95
  description = "Cosine similarity threshold (0–1) for a cache hit. Higher = stricter matching."
}

variable "cache_ttl_seconds" {
  type        = number
  default     = 3600
  description = "Seconds before a cached response is considered stale and re-generated."
}

variable "use_content_safety" {
  type        = bool
  default     = false
  description = "Provisions Azure AI Content Safety and enables runtime input/output filtering."
}

variable "content_safety_block_threshold" {
  type        = number
  default     = 4
  description = "Severity threshold for blocking content (0-6). 4 = block medium and above."
}

variable "use_integrated_vectorization" {
  type    = bool
  default = false
  description = <<-EOT
    When true: Azure AI Search manages chunking + embedding natively via an Indexer,
    Skillset, and Data Source — no application code runs for ingestion.
    The setup script (scripts/setup_vectorization.py) creates these resources once.

    When false (default): our Container Apps Job pipeline handles ingestion —
    full control over chunking logic, figure descriptions, and ACL tagging.

    Both approaches write to the same index so switching is non-destructive.
    See README for the tradeoff explanation.
  EOT
}

# --- Authentication (only used when use_authentication = true) ---
variable "azure_client_app_id" {
  type        = string
  default     = ""
  description = "App registration client ID for the frontend (MSAL)."
}

variable "azure_server_app_id" {
  type        = string
  default     = ""
  description = "App registration client ID for the backend API."
}

variable "azure_tenant_id" {
  type        = string
  default     = ""
  description = "Entra ID tenant ID. Required when use_authentication = true."
}
