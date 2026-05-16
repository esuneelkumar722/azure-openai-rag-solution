# Advanced RAG Techniques

This page explains the five optional retrieval enhancements that go beyond standard hybrid search + semantic reranking: HyDE, CRAG, Multi-Query, Contextual Retrieval, and Parent-Child Chunking.

**Prerequisite reading:** [Core Concepts](concepts.md) and [Retrieval Pipeline](retrieval.md). Understanding the baseline pipeline is essential before reading this page.

**Configuration:** Each feature is individually toggled via a feature flag. See [Feature Flags Reference](features.md#advanced-rag-features) for the exact env vars, Terraform variables, and `test it` curl examples.

---

## Why the Baseline Is Not Always Enough

The standard pipeline (hybrid search + semantic reranker) is excellent for the common case: a clear question about content that is well-represented in the index. It fails in four predictable scenarios.

**Scenario 1 — Vocabulary mismatch**
The user says "dental benefits." The document says "oral health coverage." Hybrid search partially handles this through vector similarity, but a single query vector can still miss clusters of synonymous vocabulary.

**Scenario 2 — Out-of-scope queries**
The user asks something your documents do not cover. Azure AI Search always returns `top_k` results — even when the best match has near-zero relevance. The LLM receives weakly-related chunks and either hallucinates or produces a confused answer.

**Scenario 3 — Ambiguous chunks**
"The limit is $500 per quarter." This phrase appears in three different policy sections. All three chunks produce nearly identical embeddings. Retrieval is essentially random among them.

**Scenario 4 — Question-answer embedding gap**
A question vector (`"What is the parental leave policy?"`) and an answer vector (`"Employees receive 20 weeks of paid leave..."`) point in different directions in embedding space — the structural difference between interrogative and declarative text creates a geometric gap.

Each advanced technique targets one or more of these failure modes.

---

## Feature Overview

| Technique | Failure mode it targets | When it runs | Infrastructure cost |
|---|---|---|---|
| **HyDE** | Scenario 4 (embedding gap) | Query time | 0 — uses existing LLM |
| **Multi-Query** | Scenario 1 (vocabulary mismatch) | Query time | 0 — uses existing LLM + Search |
| **CRAG** | Scenario 2 (out-of-scope) | Query time | 0 — pure score comparison |
| **Contextual Retrieval** | Scenario 3 (ambiguous chunks) | Ingestion time | ~$0.005 / 100 chunks (LLM call) |
| **Parent-Child Chunking** | Precision vs context trade-off | Ingestion time | 0 — no external calls |

---

## HyDE — Hypothetical Document Embeddings

### The Problem

Embedding a question and embedding its answer produces vectors that point in different directions. This is not a failure of the model — it is a fundamental property of how embedding space is structured. Interrogative sentences cluster near other questions. Declarative policy statements cluster near other policy passages.

```
QUESTION SPACE                     ANSWER SPACE
"What is parental leave policy?"   "Employees receive 20 weeks of leave..."
"How many weeks off after birth?"  "After 12 months, the policy grants..."
"What leave do new parents get?"   "Birth and adoption entitle staff to..."

These clusters are geometrically separated even though they describe the same topic.
```

A search using the question vector finds chunks structurally similar to a question — which are often FAQ-style headings, not the actual policy text.

### The Fix

Before the vector search, the LLM generates a hypothetical passage — what the answer *might* look like in a real document. Specific values are replaced with `[VALUE]` placeholders so the hypothetical cannot hallucinate real numbers that are later seen as context. The hypothetical text is embedded and used as the search vector. Then the hypothetical is discarded entirely.

```
User:        "What is our parental leave policy?"
                            │
                            ▼
             LLM generates (temperature=0, ~100ms):
             "Employees at [COMPANY] are eligible for [DURATION] weeks of paid
              parental leave after [SERVICE_MONTHS] months of service. The policy
              covers both birth and adoption events."
                            │
                            ▼
             Embed hypothetical text
             → vector now sits INSIDE the answer cluster
                            │
                            ▼
             Vector search finds real policy passages  ← much closer match
                            │
                            ▼
             DISCARD hypothetical ← never reaches LLM or user
                            │
                            ▼
             LLM generates answer from REAL retrieved passages
```

**Why hallucinations cannot propagate:** The hypothetical influences only the 3072-dimensional float vector used to search. Its text content — including any invented numbers — is thrown away immediately after embedding. The `[VALUE]` pattern actively prevents the embedding from being anchored to made-up specifics, keeping it focused on topic and structure.

### Where it sits in the pipeline

```
Step 3 (query rewriting)
  └── Step 3b: HyDE runs here (approach.py)
       → generates hypothetical
       → embeds hypothetical
       → discards hypothetical text
       → passes hypothetical_embedding to retriever
Step 4 (hybrid retrieval)
  └── vector search uses hypothetical_embedding instead of question_embedding
```

**Code location:** `rag/hyde.py:HyDEGenerator.generate()` → `rag/approach.py` → `rag/retriever.py`

→ Configuration: [USE_HYDE flag](features.md#use_hyde--false)

---

## Multi-Query RAG

### The Problem

A single query vector searches one direction in 3072-dimensional embedding space. Documents whose authors used different vocabulary sit in a different cluster — close enough in meaning to be relevant, but far enough in vector space to be missed.

```
User asks: "What dental benefits are included?"

Vector for "dental benefits" points toward → "dental", "oral", "teeth"

Documents use: "oral health coverage", "teeth care plan", "dental insurance"

Each phrase sits in a slightly different cluster. A single search
vector may miss some of them entirely.
```

### The Fix

The LLM generates N alternative phrasings of the same question (default: 3). Each variation uses different vocabulary to express the same intent. All N+1 queries (original + variations) are searched in parallel. The result sets are fused using Reciprocal Rank Fusion (RRF).

```
Original:    "What dental benefits are included?"
Variation 1: "oral health coverage in employee benefits"
Variation 2: "teeth and dental care plan details"
Variation 3: "dental insurance offered by the company"

→ 4 parallel searches
→ 4 result sets, each potentially finding different relevant chunks
→ RRF fusion: chunks appearing in multiple result sets get boosted scores
```

**RRF formula:** For each document, `score = Σ_query 1 / (60 + rank(doc, query))`. A document ranked #1 in two different result sets scores higher than a document ranked #1 in only one. The constant 60 prevents very top-ranked results from dominating the fused score.

**Interaction with HyDE:** When both are enabled, HyDE improves the embedding quality of the original query. The N variations use standard direct embedding — this avoids N additional LLM calls for hypothetical generation on each variation, keeping cost proportional.

### Where it sits in the pipeline

```
Step 3c: Multi-Query runs here
  → generates N variations using the LLM
  → N+1 parallel searches (original + variations)
  → _rrf_merge() fuses all result sets
  → merged results flow into Step 4 (CRAG gate or context budget)
```

**Code location:** `rag/multi_query.py:MultiQueryGenerator` → `rag/retriever.py:search_multi_query()` + `_rrf_merge()`

→ Configuration: [USE_MULTI_QUERY flag](features.md#use_multi_query--false)

---

## CRAG — Corrective RAG

### The Problem

Azure AI Search always returns exactly `top_k` results, regardless of how relevant they are. Sending low-quality chunks to the LLM produces one of two failure modes:

- **Hallucination:** The LLM invents an answer that sounds plausible given the weak context
- **Confusion:** The LLM correctly identifies the context is unhelpful but hedges so heavily the response is useless

Both are worse than a clean "I don't have information about this" message.

```
User: "What is the 401k contribution limit this year?"
(Your document index covers Australian HR policy — no 401k documents)

Without CRAG:
  Search returns: 5 superannuation-related chunks (low but non-zero scores)
  LLM receives: context about superannuation
  LLM generates: confused response mixing 401k and superannuation → dangerous

With CRAG:
  Search returns: 5 superannuation-related chunks (best score: 0.09)
  CRAG checks: 0.09 < threshold 0.25 → blocked
  Response: "I wasn't able to find relevant information about 401k contribution
             limits in the available documents. If this topic should be covered,
             check that the relevant document has been uploaded and indexed."
```

### How Score Normalisation Works

CRAG needs a single 0–1 relevance score to compare against the threshold. Two score types are possible depending on what Azure AI Search returns:

```
When USE_SEMANTIC_RANKER=true:
  reranker_score ∈ [0, 4.0]  (Azure cross-encoder output)
  normalised = reranker_score / 4.0           ← preferred, more accurate

When USE_SEMANTIC_RANKER=false:
  search_score ∈ [0, ~2.0]   (BM25 + vector RRF combined)
  normalised = min(search_score, 1.0)         ← clamped to prevent >1
```

The reranker score is preferred because the cross-encoder model measures the direct relationship between the query and each passage — it is more reliable than the combined BM25 + vector score for gauging actual relevance. The reranker produces scores on a 0–4 scale (0 = irrelevant, 4 = highly relevant) — see [features.md — USE_SEMANTIC_RANKER](features.md#use_semantic_ranker--true) for the full scoring scale and reranker details.

### Where it sits in the pipeline

```
Step 4 (retrieval) produces results
  └── Step 4b: CRAG gate
       → normalise best score
       → best_score < crag_min_score?
         YES → yield "no relevant info" message → return (no GPT call)
         NO  → proceed to Step 5 (context budget)
```

The CRAG check result appears in the frontend's "Show analysis" panel:
`"Best score: 0.71/1.0 | Threshold: 0.25 | Passed"` — giving operators visibility into retrieval quality on every request.

**Code location:** `rag/crag.py:evaluate_relevance()` → called in `rag/approach.py`

→ Configuration: [USE_CRAG flag](features.md#use_crag--false)

---

## Contextual Retrieval

### The Problem

Chunks are embedded in isolation — each piece of text is embedded with no knowledge of where it sits in the original document. This causes retrieval failures for three classes of content.

**Ambiguous text:**
The same sentence appears in multiple sections:
```
"The limit is $500 per quarter."
→ same words in travel expenses, equipment purchases, and client entertainment
→ nearly identical embeddings
→ retrieval is random among three sections — wrong section returned 2 out of 3 times
```

**Unresolved references:**
```
"The Chairman stated that performance exceeded expectations."
→ embedded alone: "chairman" has no identity
→ query "What did John Smith say about Q4?" cannot find this chunk
→ the chunk IS the answer, but its embedding does not reflect that
```

**Repeated structural text:**
```
"Revenue increased 12% year-over-year."
→ appears three times across an annual report
→ all three chunks have identical embeddings
→ retrieval returns whichever chunk scores marginally higher on text similarity
```

### The Fix

During ingestion, after chunking but before embedding, the LLM writes a single sentence describing where this chunk fits in its document — its section, topic, and broader context. This sentence is prepended to the chunk text before computing the embedding.

```
ORIGINAL CHUNK:
  "The limit is $500 per quarter."

AFTER CONTEXTUALISATION:
  "[This chunk is from the Travel Expenses section of the Employee Expense Policy,
    describing quarterly spending limits for business travel reimbursements.]

   The limit is $500 per quarter."

EMBEDDING IS COMPUTED FROM THE ENRICHED TEXT:
  → vector now captures "travel expense, quarterly limit, policy" not just "$500"
  → three identical sentences now have three different embeddings
  → correct section retrieved reliably
```

The context sentence is stored only for embedding — the original `content` field remains unchanged. The LLM never sees the prepended context; it sees the chunk text through `parent_content` (if parent-child is enabled) or `content`.

### Cost Model

One LLM call per chunk, paid once at ingestion time — not per query.

| Document size | ~Chunks | Approximate cost |
|---|---|---|
| 10-page PDF | ~40 chunks | < $0.01 |
| 100-page report | ~400 chunks | ~$0.05–0.10 |
| 1,000-page corpus | ~4,000 chunks | ~$0.50–1.00 |

Calls are parallelised with a semaphore of 20 concurrent requests to stay within Azure OpenAI rate limits. Re-ingesting documents after enabling this flag is required — existing chunks do not have contextualised embeddings.

### Where it sits in the pipeline

```
Ingestion pipeline:
  Step 4: chunker.py creates chunks
      └── Step 4b: contextualizer.py enriches each chunk
           → LLM generates context sentence (semaphore: 20 concurrent)
           → context prepended to chunk.content
  Step 5: embedder.py embeds enriched text
  Step 6: indexer.py stores chunk (original content preserved)
```

**Code location:** `ingestion/contextualizer.py:ChunkContextualizer.enrich()`

→ Configuration: [USE_CONTEXTUAL_RETRIEVAL flag](features.md#use_contextual_retrieval--false)

---

## Parent-Child Chunking

### The Problem: Retrieval Precision vs LLM Context Quality

Embedding quality and LLM context quality have opposite requirements:

- **Small chunks** (128 tokens) → focused, precise embedding. A short passage about one topic produces a strong, specific vector. Retrieval is accurate.
- **Large chunks** (512 tokens) → richer context for the LLM. The model can answer with full surrounding information, not just an isolated snippet.

With a single chunk size you must choose one and accept the downside of the other.

```
SMALL CHUNK (128 tokens) — precision wins, context loses:
  Embedding: "PPO plan deductible: $1,500"   ← highly specific, retrieves correctly
  LLM sees:  "...PPO plan deductible: $1,500. Out-of-pocket max: $6,000."
             (only 128 tokens — LLM lacks context about HMO comparison)

LARGE CHUNK (512 tokens) — context wins, precision loses:
  Embedding: "PPO plan $1,500 deductible + HMO plan $500 deductible + HDHP..."
             (diluted across three plan types — imprecise retrieval)
  LLM sees:  full plan comparison  ← good context
```

### The Fix

Two levels of chunks are created from the same text:

```
Document page content
  │
  ├── PARENT chunk A (512 tokens, 50-token overlap with B)
  │     stored as parent_content on each of its children
  │
  │     ├── child 1 (128 tokens) ─── embedded for retrieval
  │     ├── child 2 (128 tokens) ─── embedded for retrieval
  │     ├── child 3 (128 tokens) ─── embedded for retrieval
  │     └── child 4 (128 tokens) ─── embedded for retrieval
  │
  └── PARENT chunk B (512 tokens)
        ├── child 5 (128 tokens)
        └── child 6 (128 tokens)
```

**At query time:**
1. Vector search finds the best-matching **child** chunk (small, precise embedding)
2. The retriever returns the child's `parent_content` field as the LLM context
3. The LLM answers with the full 512-token parent passage — not just the 128-token snippet

The `llm_content` property on `SearchResult` (in `models/search.py`) handles the fallback transparently: if `parent_content` is populated, it returns that; otherwise it returns `content`. This means existing chunks indexed before enabling this flag continue to work without re-ingestion.

### Where it sits in the pipeline

```
Ingestion:
  chunker.py:chunk_pages(parent_child=True)
  → _chunk_hierarchical(): creates child chunks, each with parent_content set
  → indexer.py stores parent_content field
  → embedder.py embeds child.content (128 tokens)

Retrieval:
  retriever.py returns SearchResult
  → SearchResult.llm_content returns parent_content if present
  context_budget.py + system.jinja2 use llm_content
  → LLM receives 512-token parent passage
```

**Code location:** `ingestion/chunker.py:_chunk_hierarchical()` → `models/search.py:SearchResult.llm_content`

→ Configuration: [USE_PARENT_CHILD_CHUNKING flag](features.md#use_parent_child_chunking--false)

---

## Combining Techniques

These features are independent and can be enabled in any combination. Some combinations are particularly effective.

### Decision Guide

| Your situation | Recommended combination |
|---|---|
| Users ask conceptual questions; documents are formal/declarative | `USE_HYDE=true` |
| Documents have diverse vocabulary across sections | `USE_MULTI_QUERY=true` |
| Users often ask off-topic questions | `USE_CRAG=true` |
| Documents have repetitive structure or ambiguous sentences | `USE_CONTEXTUAL_RETRIEVAL=true` |
| Documents have multi-topic pages with fine-grained questions | `USE_PARENT_CHILD_CHUNKING=true` |
| Highest possible retrieval quality, cost not a concern | All five enabled |
| Best baseline for general-purpose enterprise documents | `USE_HYDE=true`, `USE_CRAG=true`, `USE_PARENT_CHILD_CHUNKING=true` |

### Interaction Matrix

| Combination | Effect | Notes |
|---|---|---|
| HyDE + Multi-Query | HyDE improves original query vector; Multi-Query diversifies search directions | HyDE embedding reused for original query in Multi-Query — no extra LLM call |
| HyDE + CRAG | HyDE improves recall; CRAG gate still fires if all improved results score low | Both active simultaneously, no interference |
| Multi-Query + CRAG | CRAG evaluates the RRF-fused multi-query results | CRAG sees the best score across all fused results |
| Contextual Retrieval + Parent-Child | Context sentence enriches the 128-token child before embedding | Strongest combination for retrieval precision on long, complex documents |
| All five | Maximum retrieval quality | Re-ingest required for Contextual Retrieval + Parent-Child; all query features take effect immediately |

### Query-Time Pipeline with All Features Enabled

```
User question
      │
      ▼
Step 3: Query Rewriting (multi-turn resolution)
      │
      ▼
Step 3b: HyDE
  → LLM generates hypothetical passage
  → hypothetical embedded → hypothetical_embedding
      │
      ▼
Step 3c: Multi-Query
  → LLM generates 3 variations
  → 4 parallel searches (using hypothetical_embedding for original, direct embeddings for variations)
  → RRF fusion of 4 result sets → merged results
      │
      ▼
Step 4b: CRAG gate
  → best score across merged results ≥ crag_min_score? → proceed
  → below threshold? → "no relevant info" message → stop
      │
      ▼
Step 5: Context budget (trim to token limit)
      │
      ▼
Step 6: GPT generation with grounded sources
  (each source uses parent_content if parent-child was used during ingestion)
```

---

## Performance and Cost Impact

| Feature | Extra latency per query | Extra cost per query | Extra cost at ingestion |
|---|---|---|---|
| HyDE | +80–150ms (one LLM call, 200 tokens) | ~$0.001 | None |
| Multi-Query (3 variations) | +80–150ms (variation generation) + parallel search overhead | ~$0.001 + search costs | None |
| CRAG | < 1ms (score comparison) | None | None |
| Contextual Retrieval | None (paid at ingestion) | None | ~$0.005 per 100 chunks |
| Parent-Child Chunking | None | None | None (no LLM calls) |

For a standard enterprise deployment handling 1,000 queries/day with all query-time features enabled, the additional cost from HyDE + Multi-Query is approximately $2–3/day — a small fraction of the underlying GPT generation cost.

---

## Further Reading

- [Feature Flags Reference](features.md#advanced-rag-features) — exact configuration for each flag
- [Retrieval Pipeline](retrieval.md) — the full 11-step pipeline showing where these features plug in
- [Ingestion Pipeline](ingestion.md) — how Contextual Retrieval and Parent-Child Chunking integrate with ingestion
- [Production Hardening](production-hardening.md) — rate limiting, content safety, and semantic caching
