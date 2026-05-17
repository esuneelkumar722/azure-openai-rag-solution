from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


def _find_env_file() -> str | None:
    """Walk up from this file's location to find the project-root .env file.
    Works whether the server is started from app/backend/, the project root,
    or inside Docker (where no .env exists — env vars come from the runtime)."""
    current = Path(__file__).resolve().parent
    for _ in range(6):
        candidate = current / ".env"
        if candidate.exists():
            return str(candidate)
        current = current.parent
    return None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_find_env_file(),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ----- Azure OpenAI -----
    # gpt-5.1 is the current recommended model (GPT-4o retired March 31 2026).
    # Override via AZURE_OPENAI_CHAT_DEPLOYMENT env var to use a different model.
    azure_openai_endpoint: str
    azure_openai_chat_deployment: str = "gpt-5.1"
    azure_openai_chat_model: str = "gpt-5.1"
    azure_openai_embedding_deployment: str = "text-embedding-3-large"
    azure_openai_embedding_model: str = "text-embedding-3-large"
    azure_openai_api_version: str = "2024-10-21"

    # ----- Azure AI Search -----
    azure_search_endpoint: str
    azure_search_index_name: str = "documents"

    # ----- Azure Blob Storage -----
    azure_storage_account: str
    azure_storage_container: str = "documents"
    azure_storage_images_container: str = "document-images"

    # ----- Azure Document Intelligence -----
    azure_document_intelligence_endpoint: str

    # ----- Azure Content Understanding (feature: use_multimodal) -----
    azure_content_understanding_endpoint: str = ""

    # ----- Azure Cosmos DB (feature: use_chat_history_cosmos) -----
    azure_cosmos_account: str = ""
    azure_cosmos_database: str = "chathistory"
    azure_cosmos_container: str = "conversations"

    # ----- Azure Application Insights -----
    applicationinsights_connection_string: str = ""

    # ----- Azure Speech (feature: use_speech_input / use_speech_output) -----
    azure_speech_region: str = "eastus2"
    # Full ARM resource ID of the Speech account, used to mint short-lived
    # Speech tokens via /sts/v1.0/issueToken when authenticating with Entra ID.
    # Populated from `terraform output speech_resource_id` (env: AZURE_SPEECH_RESOURCE_ID).
    azure_speech_resource_id: str = ""

    # ----- Authentication (feature: use_authentication) -----
    azure_client_app_id: str = ""
    azure_server_app_id: str = ""
    azure_tenant_id: str = ""

    # ----- Semantic Cache -----
    # Cosine similarity threshold (0–1). 0.95 means "essentially the same question".
    # Lower values increase hit rate but risk returning mismatched answers.
    cache_similarity_threshold: float = 0.95
    # Cached responses older than this are treated as misses and re-generated.
    cache_ttl_seconds: int = 3600
    use_semantic_cache: bool = False

    # ----- Azure Content Safety -----
    # Endpoint from `terraform output content_safety_endpoint` (env: AZURE_CONTENT_SAFETY_ENDPOINT).
    azure_content_safety_endpoint: str = ""
    # Severity threshold for blocking: 0=safe 2=low 4=medium 6=high. Default blocks medium+.
    content_safety_block_threshold: int = 4
    # Fail-open means a Content Safety outage does not block all chat requests.
    # Set to false (fail-closed) if compliance requirements demand every message
    # must be screened, even at the cost of availability during service outages.
    content_safety_fail_open: bool = True
    use_content_safety: bool = False

    # ----- Context Window -----
    # gpt-5.1 supports 128K tokens. We reserve 4K for the model's reply, leaving
    # 124K for the combined system prompt + sources + history + current message.
    # Adjust CHAT_CONTEXT_LIMIT if you switch to a model with a different window.
    chat_context_limit: int = 128_000
    chat_completion_reserve: int = 4_000

    # ----- Rate Limiting -----
    # slowapi format: "<count>/<period>" — e.g. "20/minute", "100/hour".
    # Override per-environment without a code change via RATE_LIMIT_CHAT / RATE_LIMIT_UPLOAD.
    rate_limit_chat: str = "20/minute"
    rate_limit_upload: str = "5/minute"
    # TLS Redis connection URL for distributed rate-limit counters (use_redis_rate_limit=true).
    # Format: rediss://:{access_key}@{hostname}.redis.cache.windows.net:6380
    # Empty (default) → per-process MemoryStorage (counters not shared across replicas).
    redis_url: str = ""

    # ----- CORS -----
    # Comma-separated list of allowed origins for browser cross-origin requests.
    # In production the frontend is served from the same Container App URL (same origin),
    # so CORS only matters for local development. Add the Container App URL here when
    # calling the API from a separate domain (e.g. a staging frontend).
    cors_allowed_origins: str = "http://localhost:5173"

    # ----- Ingestion Reliability -----
    # Maximum number of times a queue message is attempted before being moved to the
    # dead-letter queue (ingestion-failed). Azure Storage Queue tracks dequeue_count
    # automatically — the job runner checks it on every receive.
    ingestion_max_retries: int = 3

    # ----- Advanced RAG Feature Flags -----

    # Parent-Child Chunking
    # Creates 128-token child chunks for precise retrieval embeddings, each carrying
    # a 512-token parent_content field used for richer LLM context.
    # Requires re-ingesting documents to take effect on existing content.
    use_parent_child_chunking: bool = False

    # HyDE (Hypothetical Document Embeddings)
    # Generates a hypothetical answer passage before vector search.
    # The hypothetical is embedded to find closer document vectors, then discarded.
    # Only the real retrieved documents reach the LLM — hallucinations cannot propagate.
    use_hyde: bool = False

    # CRAG (Corrective RAG)
    # Blocks generation when all retrieved documents score below crag_min_score.
    # Prevents hallucinated answers on off-topic questions.
    use_crag: bool = False
    # Normalised 0–1 relevance threshold (reranker_score/4 or clamped search score).
    # 0.25 blocks the bottom quarter of retrieval quality; raise to 0.40 for stricter gating.
    crag_min_score: float = 0.25

    # Multi-Query RAG
    # Generates query variations to reach synonym-heavy chunks that a single query vector misses.
    # Parallel searches fused with RRF. When HyDE is also enabled, HyDE applies only to the
    # original query — variations use direct embedding to avoid extra LLM calls.
    use_multi_query: bool = False
    # Number of alternative query phrasings to generate and search in parallel.
    multi_query_count: int = 3

    # Contextual Retrieval
    # Prepends a 1-sentence document-position description to each chunk before embedding.
    # Improves retrieval for ambiguous or repeated text (e.g. "The limit is $500 per quarter").
    # One LLM call per chunk during ingestion; ~$0.005 per 100 chunks.
    # Requires re-ingesting documents to take effect on existing content.
    use_contextual_retrieval: bool = False

    # ----- Security -----
    # Pattern-based prompt injection detection — runs before Content Safety and the RAG
    # pipeline. Zero cost, zero latency (regex only). Enabled by default.
    # Disable only if you have a legitimate use case where users discuss AI instructions.
    use_prompt_injection_detection: bool = True

    # ----- Feature Flags -----
    use_vectors: bool = True
    use_semantic_ranker: bool = True
    use_query_rewriting: bool = True
    # Maximum conversation turns sent to the query rewriter prompt.
    # Longer histories are truncated to the most recent N messages to prevent
    # the rewriter prompt from exceeding the model's context window.
    query_rewrite_max_history: int = 10
    use_multimodal: bool = False
    use_speech_input: bool = False
    use_speech_output: bool = False
    use_chat_history_cosmos: bool = False
    use_user_upload: bool = False
    use_authentication: bool = False
    enforce_access_control: bool = False
    enable_unauthenticated_access: bool = False
    use_application_insights: bool = True
    use_language_picker: bool = False
    use_integrated_vectorization: bool = False

    # ----- Environment -----
    # Controls environment-specific behaviour: OpenAPI docs exposure, log verbosity.
    # Set via ENVIRONMENT env var — Terraform passes this from var.environment.
    environment: str = "dev"


settings = Settings()  # type: ignore[call-arg]  # pydantic-settings reads required fields from env/.env file
