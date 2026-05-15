# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

---

## [Unreleased]

---

## [0.1.0] - 2026-05-15

### Added
- Initial open-source release of the Azure OpenAI RAG Solution
- Full RAG pipeline with 11-step orchestration (query rewriting, retrieval, grounded generation, citations)
- Advanced RAG techniques: HyDE, Multi-Query with RRF, CRAG relevance gate, Contextual Retrieval, Parent-Child Chunking
- 4 ingestion paths: CLI (`prepdocs.py`), Upload API, Event-driven (KEDA), Integrated Vectorization
- Microsoft Entra ID authentication with document-level ACL (user + group claims)
- Semantic response cache backed by Azure AI Search (dedicated `rag-cache` index)
- Azure AI Content Safety dual-gate (input screening + output audit)
- Prompt injection detection (16 regex patterns, zero-cost pre-flight)
- Per-user rate limiting with Redis backend support (slowapi)
- Context window budget management (tiktoken, 128K token limit)
- NDJSON streaming responses with 6 chunk types (thoughts, delta, citations, usage, error)
- Conversation history with Cosmos DB (optional) or localStorage
- Speech input/output via Azure Neural TTS
- File upload with ingestion status tracking (Azure Table Storage)
- User feedback (thumbs up/down) with Table Storage persistence
- Blue-green index migration via Azure AI Search aliases (`migrate_index.py`)
- Integrated vectorization alternative (`setup_vectorization.py`)
- 25+ feature flags configurable via environment variables
- Terraform infrastructure with 15 modules (OpenAI, Search, Storage, Container Apps, etc.)
- Optional VNet isolation with private endpoints (OpenAI, Search, Storage)
- GitHub Actions CI/CD with OIDC authentication (3 workflows)
- Quality evaluation (Groundedness + Relevance) with CI threshold gates
- Safety evaluation (21 manual scenarios + adversarial simulator)
- OpenTelemetry observability with 13 custom metrics
- Docker multi-stage build (React frontend + Python backend)
- Comprehensive documentation (19 docs covering all subsystems)
