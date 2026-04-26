# Core Concepts

This page explains the theoretical foundations of the system before you look at any code. If you are already familiar with RAG, embeddings, and vector search, you can skip to [Getting Started](getting-started.md). If any of these ideas are new, read this page first — everything else will make much more sense.

---

## What is RAG (Retrieval-Augmented Generation)?

Large Language Models (LLMs) like GPT are trained on vast amounts of public internet text. They are excellent at reasoning, summarising, and writing — but they have two fundamental problems for enterprise use:

**Problem 1: Knowledge cutoff.** The model's knowledge stopped at a specific date. It knows nothing about your internal documents, recent policies, or proprietary data.

**Problem 2: Hallucination.** When a model doesn't know something, it tends to confidently make up a plausible-sounding answer. In an enterprise context, this is dangerous.

**RAG solves both problems** by changing how the model receives questions:

```
WITHOUT RAG:
  User: "What is our parental leave policy?"
  LLM:  "Most companies offer 12 weeks..." (generic, possibly wrong)

WITH RAG:
  User:    "What is our parental leave policy?"
  System:  [searches your documents, finds the relevant paragraph]
           [gives GPT: "Answer ONLY from these sources: '...20 weeks paid leave...'"]
  LLM:     "Your policy provides 20 weeks of paid parental leave, as stated in
            the employee handbook." [cites the source document]
```

The model is not answering from its training data — it is reading your documents and answering from them. If the document says the wrong thing, the model will reflect that. If the document doesn't contain the answer, the model will say so.

**The three components of RAG:**
1. **Retrieval** — find the most relevant passages from your document library
2. **Augmentation** — add those passages to the prompt as context
3. **Generation** — the LLM reads the context and generates a grounded answer

---

## What is a Chunk?

A document can be thousands of words long. You cannot send the entire document to an LLM — the context window has a limit (even GPT-5.1's large context window has costs that make sending whole documents impractical for high-volume use).

The solution is to split documents into **chunks** — smaller, overlapping pieces that can be individually searched and retrieved.

```
DOCUMENT: "Employee Handbook" (50 pages)
    ↓ split into chunks
Chunk 1: "Introduction... Zava was founded in 2015..." (page 1, tokens 0-512)
Chunk 2: "...Zava was founded in 2015. Our mission..." (page 1, tokens 462-974) ← overlap
Chunk 3: "Our mission is to provide... Health benefits..." (page 1-2, tokens 924-1436)
...
Chunk 47: "PTO policy: employees receive 15 days per year..." (page 23)
```

**Why overlap?** Without overlap, a sentence that straddles a chunk boundary gets split in half. The overlap (50 tokens in this system) ensures every sentence appears complete in at least one chunk.

**Why 512 tokens?** This is a balance:
- Too small (< 256 tokens): chunks lack context, retrieval results are noisy
- Too large (> 1024 tokens): chunks contain multiple topics, the embedding becomes diluted
- 512 tokens (~2000 characters) gives focused, topic-coherent chunks

**Why token-based, not character-based?** A Chinese character counts as ~1 token. An English word counts as ~1 token. Character limits produce wildly different chunk sizes across languages. Token limits are model-accurate.

This system uses `tiktoken` with the `cl100k_base` encoding — the exact tokenizer used by `text-embedding-3-large`. The chunker lives in `ingestion/chunker.py`.

---

## What is a Vector Embedding?

An embedding is a list of numbers (a vector) that represents the **meaning** of a piece of text. Similar meanings produce similar vectors; different meanings produce different vectors.

```
"What is the parental leave policy?"      → [0.023, -0.147, 0.891, 0.034, ...]  (3072 numbers)
"How many weeks of maternity leave exist?"→ [0.019, -0.141, 0.887, 0.031, ...]  (very similar)
"What is the company's stock price?"     → [0.734, 0.201, -0.023, 0.891, ...]  (very different)
```

**Why 3072 dimensions?** `text-embedding-3-large` produces 3072-dimensional vectors. More dimensions mean more nuanced representation of meaning. The model was trained to capture semantic relationships in this high-dimensional space.

**Why is this useful?** Traditional keyword search (BM25) matches based on exact words. A user might ask "maternity leave" while the document says "parental leave" — keyword search misses this. Vector search finds it because both phrases have similar embeddings.

**How similarity is measured:** Cosine similarity. Two vectors are "similar" if they point in roughly the same direction in 3072-dimensional space, regardless of their length. Azure AI Search uses HNSW (Hierarchical Navigable Small World) indexing to find the nearest vectors efficiently at scale.

This system generates embeddings using `text-embedding-3-large` via `ingestion/embedder.py`.

---

## What is Hybrid Search?

Neither keyword search nor vector search is perfect on its own:

| | Keyword (BM25) | Vector (Semantic) |
|---|---|---|
| **Finds** | Exact word matches | Semantic meaning matches |
| **Misses** | Synonyms, paraphrases | Rare technical terms |
| **Best for** | Specific terms, product codes | Natural language, concepts |

**Hybrid search combines both** and merges the results using **Reciprocal Rank Fusion (RRF)**:

```
BM25 results:                   Vector results:
1. Chunk A (score: 0.92)        1. Chunk B (score: 0.87)
2. Chunk B (score: 0.88)        2. Chunk A (score: 0.84)
3. Chunk C (score: 0.71)        3. Chunk D (score: 0.79)

RRF fusion:
  Chunk A: 1/(60+1) + 1/(60+2) = 0.0164 + 0.0159 = 0.0323  ← best combined
  Chunk B: 1/(60+2) + 1/(60+1) = 0.0159 + 0.0164 = 0.0323
  Chunk C: 1/(60+3) + 0         = 0.0159
  Chunk D: 0        + 1/(60+3) = 0.0159
```

RRF does not depend on the absolute scores from each search method — only the relative rankings matter. This makes it robust to scale differences between BM25 and vector scores.

The hybrid retriever lives in `rag/retriever.py`.

---

## What is the Semantic Ranker?

After hybrid search returns the top N candidates (say, 10 chunks), the semantic ranker re-evaluates and re-orders them using a more powerful but slower cross-encoder model.

**The difference:**
- **Embedding model (retrieval):** Encodes each text independently. Fast — can be precomputed.
- **Cross-encoder (semantic ranker):** Reads the query AND the passage together in one pass. Slower but much more accurate at judging relevance.

```
Hybrid search → 10 candidate chunks
                        ↓
               Semantic Ranker reads:
               "Is this [query] answered by [chunk]?"
               for each of the 10 candidates
                        ↓
               Returns reranker_score (0.0–4.0) for each
               Higher score = more directly relevant
                        ↓
               Final 5 chunks ordered by reranker_score
```

The reranker score is also used to show **relevance percentages** on citations:
`relevance_pct = round((reranker_score / 4.0) * 100)`

So a chunk with reranker score 3.8 shows as "95% relevant" in the UI.

The semantic ranker is Azure AI Search's built-in feature, enabled via `semantic_configuration_name="default"` in search queries. It is powered by Microsoft Research's model trained on Bing search data.

---

## What is Multi-Turn Query Rewriting?

In a conversation, follow-up questions lose context:

```
Turn 1:  User: "What health plans are available?"
Turn 2:  User: "What about dental?"
Turn 3:  User: "And does it cover my dependents?"
```

If you send "And does it cover my dependents?" directly to the search index, it returns poor results — there's no context about what "it" refers to.

**Query rewriting** resolves coreferences by using a fast GPT call to rephrase the question as a standalone search query:

```
Conversation history: [Turn 1, Turn 2]
Follow-up: "And does it cover my dependents?"
            ↓
Query rewriter (rag/query_rewriter.py) calls GPT with the history + follow-up
            ↓
Rewritten query: "Does Northwind Health Plus dental coverage include dependents?"
```

This rewritten query is then sent to Azure AI Search, producing much better results. The rewriting uses a Jinja2 template (`rag/prompts/query_rewrite.jinja2`).

---

## What is NDJSON Streaming?

When GPT generates a response, it produces tokens one at a time. Waiting for the full response (which can take 10-30 seconds) before showing anything creates a poor user experience.

**NDJSON (Newline-Delimited JSON)** streaming sends each event as a separate JSON line the moment it's ready:

```
# Line 1: Immediately — thought steps (query rewriting result, sources found)
{"type":"thoughts","thoughts":[{"title":"Search query","description":"What dental coverage is included in the health plans?"}]}

# Lines 2-N: Streaming token by token as GPT generates them
{"type":"delta","content":"Northwind"}
{"type":"delta","content":" Health"}
{"type":"delta","content":" Plus"}
{"type":"delta","content":" covers"}
...

# Line N+1: After GPT finishes — citations with relevance scores
{"type":"citations","citations":[{"title":"benefits.pdf","relevance_pct":94,"url":"..."}]}

# Final line: Token usage and cost
{"type":"usage","prompt_tokens":1247,"completion_tokens":312,"estimated_cost_usd":0.007814}
```

The frontend reads this stream line-by-line. The user sees the answer building character-by-character instead of waiting for the full response.

The streaming endpoint is `POST /chat/stream`, implemented in `api/chat.py`. The NDJSON format is defined in `models/chat.py`.

---

## What is Managed Identity?

Traditionally, applications authenticate with Azure services using API keys or connection strings — secrets that can be accidentally leaked in source code, logs, or environment variables.

**Managed Identity** is an Azure-native alternative. Instead of a password, Azure gives the application a cryptographic identity. Other Azure services can be configured to trust this identity via RBAC roles.

```
TRADITIONAL (risky):
  App → "Here is my API key: sk-xyz123..." → Azure AI Search

MANAGED IDENTITY (secure):
  App → "Here is a signed token from my Azure identity" → Azure AI Search
  Azure AI Search → verifies the token with Azure AD → grants access
  No secret ever leaves Azure. No key to rotate or leak.
```

In this system:
- Locally: `DefaultAzureCredential` uses your `az login` session as the identity
- In production: `DefaultAzureCredential` uses the Container App's managed identity
- In CI/CD: `DefaultAzureCredential` uses the GitHub OIDC federated credential

All Azure SDK clients in `core/azure_clients.py` use `DefaultAzureCredential`. No connection strings. No API keys.

---

## What is a Feature Flag?

A feature flag is a setting that turns a system capability on or off without changing code. In this system, all optional features are controlled by environment variables:

```bash
# .env
USE_AUTHENTICATION=false       # Entra ID login: off
USE_VECTORS=true               # Vector search: on
USE_CHAT_HISTORY_COSMOS=false  # Conversation history: off
```

When `USE_AUTHENTICATION=false`, the authentication middleware is completely bypassed — no MSAL, no JWT validation, no app registrations needed. When set to `true`, the full Entra ID flow activates.

This approach means:
- The application runs with just the core Azure services (OpenAI, Search, Storage, Doc Intelligence)
- Features can be added incrementally without redeployment
- The same codebase works for a simple demo and a full enterprise deployment

Feature flags are defined in `core/config.py` using Pydantic Settings. Changing a flag in `terraform.tfvars` automatically updates the Container App's environment variables via `infra/locals-app-env.tf`.

→ See [Feature Flags Reference](features.md) for all 11 flags with detailed explanations.
