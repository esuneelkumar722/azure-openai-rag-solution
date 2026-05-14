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

variable "conversation_ttl_seconds" {
  type        = number
  default     = -1
  description = "TTL in seconds for Cosmos conversation items. -1 = no expiry. 7776000 = 90 days."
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

# ── Advanced RAG feature flags ────────────────────────────────────────────────

variable "use_multi_query" {
  type        = bool
  default     = false
  description = <<-EOT
    Generates N alternative query phrasings and runs parallel searches, fusing results
    with Reciprocal Rank Fusion. Catches documents that synonym-heavy vocabulary prevents
    a single query vector from reaching. N is controlled by multi_query_count (default 3).
    Pairs well with HyDE — HyDE improves the original query vector; multi-query diversifies
    the search directions.
  EOT
}

variable "multi_query_count" {
  type        = number
  default     = 3
  description = "Number of alternative query variations to generate when use_multi_query=true."
}

variable "use_parent_child_chunking" {
  type        = bool
  default     = false
  description = <<-EOT
    Creates 128-token child chunks for embedding precision alongside 512-token parent
    passages returned to the LLM for richer context. Requires re-ingesting documents.
    Improves answer completeness by ~20–35% for multi-sentence questions.
  EOT
}

variable "use_hyde" {
  type        = bool
  default     = false
  description = <<-EOT
    Generates a fact-neutral hypothetical answer before vector search (HyDE technique).
    Embeds the hypothetical to find geometrically closer document vectors, then discards it.
    The LLM only ever sees real retrieved documents — hallucinations cannot reach the user.
    Improves recall by ~15–30% for short or ambiguous queries.
  EOT
}

variable "use_crag" {
  type        = bool
  default     = false
  description = <<-EOT
    Blocks LLM generation when retrieved documents score below crag_min_score (CRAG technique).
    Prevents hallucinated answers when the query topic is not covered by the indexed documents.
    Returns a clear "no relevant information found" message instead of a confabulated answer.
  EOT
}

variable "crag_min_score" {
  type        = number
  default     = 0.25
  description = "Normalised 0–1 relevance threshold for CRAG. Below this score, generation is blocked."
}

variable "use_contextual_retrieval" {
  type        = bool
  default     = false
  description = <<-EOT
    Prepends a 1-sentence document-position description to each chunk before embedding
    (Anthropic Contextual Retrieval technique). Fixes retrieval failures for ambiguous or
    repeated text. One LLM call per chunk during ingestion (~$0.005/100 chunks).
    Requires re-ingesting documents to take effect on existing content.
  EOT
}

variable "use_prompt_injection_detection" {
  type        = bool
  default     = true
  description = <<-EOT
    Pattern-based prompt injection detection — blocks known instruction-override
    syntax before any Azure service is called. Zero cost (regex only), zero latency.
    Enabled by default. Disable only when users legitimately discuss AI instruction syntax.
  EOT
}

variable "cors_extra_origins" {
  type        = string
  default     = ""
  description = <<-EOT
    Comma-separated list of additional CORS origins (beyond http://localhost:5173).
    Only needed when the API is called from a domain separate from the Container App URL.
    Example: "https://staging.mycompany.com,https://admin.mycompany.com"
  EOT
}

variable "ingestion_max_retries" {
  type        = number
  default     = 3
  description = "Maximum delivery attempts before a queue message is forwarded to the dead-letter queue (ingestion-failed). Azure Storage Queue dequeue_count is checked on each receive."
}

variable "use_redis_rate_limit" {
  type        = bool
  default     = false
  description = <<-EOT
    Provisions Azure Cache for Redis (Basic C0) and enables distributed rate limiting
    shared across all Container App replicas.

    When false (default): each replica tracks its own in-process counters. Users can
    slightly exceed the configured limit if requests land on different replicas — still
    prevents runaway abuse but is not strictly enforced at scale.

    When true: all replicas share one Redis counter per user, making the rate limit
    exact regardless of how many replicas Container Apps spins up.
  EOT
}

variable "use_private_endpoints" {
  type        = bool
  default     = false
  description = <<-EOT
    Provisions a VNet with private endpoints for OpenAI, AI Search, and Storage.
    All traffic between Container Apps and PaaS services routes over private IPs,
    removing public internet exposure. Adds ~$7/month per private endpoint.
  EOT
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
