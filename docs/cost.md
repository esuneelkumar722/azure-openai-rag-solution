# Cost Reference

This page consolidates expected monthly Azure costs for the RAG solution across three deployment profiles: a minimal development environment, a baseline production environment, and a fully hardened production environment.

All figures are **estimates in USD, East US 2 region, retail pricing, May 2026**. Real costs vary with usage, region, reserved instance commitments, and Microsoft promotional credits. Use these numbers as a planning baseline — always verify against the [Azure Pricing Calculator](https://azure.microsoft.com/pricing/calculator/) for your subscription and region.

---

## TL;DR

| Profile | Monthly cost (idle) | Monthly cost (light usage) | What you get |
|---|---|---|---|
| **Dev** (minimum to run) | ~$120–180 | ~$200–300 | Everything to demo / develop / index ~100 docs |
| **Prod baseline** | ~$350–500 | ~$600–900 | Authenticated multi-user with semantic ranker |
| **Prod hardened** | ~$900–1,400 | ~$1,500–2,500 | Private endpoints, Cosmos, Content Safety, Redis, alerts |

"Idle" means the infrastructure exists but no users are calling the API. "Light usage" assumes 1,000 chat requests/day and 50 document ingestions/month.

---

## What Drives Cost

Three components dominate the bill in every profile:

1. **Azure AI Search** — fixed monthly cost per replica/partition, independent of query volume. Standard tier starts at ~$250/month for 1 replica + 1 partition.
2. **Azure OpenAI** — pay-per-token. `gpt-5.1` and `text-embedding-3-large` are billed per 1K input/output tokens consumed.
3. **Azure Container Apps** — billed per vCPU-second and GB-second of memory used. At low traffic with scale-to-zero, this can be a few dollars/month.

Everything else (Storage, Document Intelligence, App Insights, ACR) is small in comparison until you ingest at scale or generate high request volume.

---

## Dev Profile — ~$120–300/month

The smallest configuration that lets you run the full stack against real Azure services. Use this for development, demos, and learning.

| Service | SKU | Cost |
|---|---|---|
| Azure AI Search | Basic (1 SU) | ~$75/month |
| Azure OpenAI — `gpt-5.1` | Pay-as-you-go | $0–80/month (light dev usage) |
| Azure OpenAI — `text-embedding-3-large` | Pay-as-you-go | $0–10/month (ingesting ~100 docs) |
| Azure Container Apps | Consumption, scale-to-zero | $0–15/month |
| Azure Container Registry | Basic | ~$5/month |
| Azure Blob Storage | Standard LRS, ~5 GB | ~$1/month |
| Azure Document Intelligence | S0, ~100 pages | ~$1.50/month |
| Azure Log Analytics + App Insights | Pay-as-you-go, low ingestion | ~$5–15/month |
| **Total** | | **~$120–180 idle, ~$200–300 with usage** |

**Notes:**
- **Basic tier on AI Search has limitations** — no semantic ranker pricing tier-up needed below 1 QPS but throughput is capped. Move to Standard if you go beyond a single developer.
- Container Apps with scale-to-zero costs nothing when idle but incurs cold-start latency (~3–10 seconds on first request after idle).
- This profile leaves **all optional feature flags off** — no Cosmos DB, no Content Safety, no Speech, no AI Foundry.

---

## Prod Baseline Profile — ~$350–900/month

Multi-user production environment with authentication and semantic ranking. Sufficient for a single team (10–100 users).

| Service | SKU | Cost |
|---|---|---|
| Azure AI Search | Standard (1 replica, 1 partition) | ~$250/month |
| Azure OpenAI — `gpt-5.1` | Pay-as-you-go, ~30K requests/month | ~$80–250/month |
| Azure OpenAI — `text-embedding-3-large` | Pay-as-you-go | ~$5–20/month |
| Azure Container Apps | Min 1 replica, 0.5 vCPU / 1 GB | ~$25–40/month |
| Azure Container Registry | Standard (for replication if multi-region) | ~$20/month |
| Azure Blob Storage | Standard LRS, ~50 GB | ~$2/month |
| Azure Document Intelligence | S0, ~1,000 pages/month | ~$15/month |
| Azure Log Analytics + App Insights | Pay-as-you-go, ~5 GB/month ingest | ~$15–40/month |
| **Total** | | **~$350–500 idle, ~$600–900 with usage** |

**Key differences from dev:**
- AI Search **Standard** tier — required for semantic ranker at production query volume and meaningful storage.
- Container Apps **min 1 replica** — eliminates cold-start latency; trades scale-to-zero savings for predictable response times.
- Authentication enabled (`USE_AUTHENTICATION=true`). No extra Azure cost — Entra ID app registrations are free.

---

## Prod Hardened Profile — ~$900–2,500/month

All production-hardening features enabled: private networking, persistent chat history, content safety dual-gate, semantic cache, Redis-backed rate limiting, and alerting.

| Service | SKU | Cost |
|---|---|---|
| Azure AI Search | Standard (2 replicas, 1 partition) — for HA | ~$500/month |
| Azure OpenAI | Pay-as-you-go + PTU option for predictable cost | ~$200–800/month |
| Azure Container Apps | Min 2 replicas, 1 vCPU / 2 GB | ~$70–120/month |
| Azure Cosmos DB | Serverless | ~$25–80/month (varies with sessions) |
| Azure Cache for Redis | Basic C0 | ~$17/month |
| Azure AI Content Safety | S0 | ~$1 per 1,000 requests = ~$30/month at light volume |
| Private Endpoints | 1 per Azure service (~6 services) | ~$45/month total |
| Azure Monitor Alerts | Metric alerts + action group | ~$2–5/month |
| Document Intelligence + Storage + ACR + App Insights | (as Prod baseline) | ~$50–100/month |
| Optional: AI Foundry Hub + Project | For continuous eval | ~$30–60/month |
| Optional: Azure Speech | TTS, pay-as-you-go | ~$5–20/month |
| **Total** | | **~$900–1,400 idle, ~$1,500–2,500 with usage** |

**What this profile adds:**
- `USE_PRIVATE_ENDPOINTS=true` → all data traffic over the VNet, no public access on Search/Storage/OpenAI
- `USE_CHAT_HISTORY_COSMOS=true` → server-side conversation persistence
- `USE_CONTENT_SAFETY=true` → dual-gate input/output filtering
- `USE_SEMANTIC_CACHE=true` → reduces OpenAI cost on repeated questions (often ~20–40% cache hit rate at scale)
- Redis backend for the rate limiter → consistent across multi-replica deployments

---

## How to Reduce Cost

---

## Querying Costs in Application Insights

When `USE_APPLICATION_INSIGHTS=true` the pipeline emits the `rag.estimated_cost_usd` histogram metric to Application Insights. Each request records its own estimated cost so you can query real costs at any grain — per request, per hour, per user, or per day — without waiting for the Azure billing cycle.

The cost estimate is computed as:

```
estimated_cost = (prompt_tokens / 1_000_000 × input_price_per_million)
               + (completion_tokens / 1_000_000 × output_price_per_million)
```

Prices are read from `OPENAI_EMBEDDING_PRICE_PER_1K_TOKENS`, `OPENAI_CHAT_INPUT_PRICE_PER_1K_TOKENS`, and `OPENAI_CHAT_OUTPUT_PRICE_PER_1K_TOKENS` environment variables (defaults match gpt-5.1 retail pricing at time of release).

### KQL Queries

Run these in the **Logs** blade of your Application Insights resource.

```kql
// Hourly cost trend — spot usage spikes before they hit your invoice
customMetrics
| where name == "rag.estimated_cost_usd"
| summarize hourly_cost_usd = sum(valueSum) by bin(timestamp, 1h)
| order by timestamp desc
| render timechart
```

```kql
// Daily rolling cost — compare actual spend against monthly budget
customMetrics
| where name == "rag.estimated_cost_usd"
| summarize daily_usd = sum(valueSum) by bin(timestamp, 1d)
| order by timestamp desc
```

```kql
// Most expensive users — identify top spenders (requires USE_AUTHENTICATION=true)
customMetrics
| where name == "rag.estimated_cost_usd"
| extend user_id = tostring(customDimensions.user_id)
| summarize total_usd = sum(valueSum), requests = count() by user_id
| order by total_usd desc
| take 20
```

```kql
// Per-request cost distribution — identify unexpectedly expensive queries
customMetrics
| where name == "rag.estimated_cost_usd"
| project timestamp, cost_usd = valueSum, session_id = tostring(customDimensions.session_id)
| where cost_usd > 0.01   // filter out cache hits (cost = 0)
| order by cost_usd desc
| take 50
```

```kql
// Cache savings — compare cost on cache misses vs. hits
customMetrics
| where name in ("rag.estimated_cost_usd", "rag.cache_hit")
| summarize
    total_cost = sumif(valueSum, name == "rag.estimated_cost_usd"),
    cache_hits = countif(name == "rag.cache_hit")
  by bin(timestamp, 1d)
```

### Setting a Budget Alert

To receive an email or Teams notification when daily spend exceeds a threshold:

1. Open your Application Insights resource → **Alerts** → **Create alert rule**
2. **Signal:** Custom metric — `rag.estimated_cost_usd`
3. **Aggregation:** Sum over the last 24 hours
4. **Threshold:** e.g. `0.50` (USD 0.50/day alert, `10.00` for $10/day)
5. **Action group:** Email / Logic App → Teams webhook

Alternatively, use Azure Cost Management budget alerts on the subscription or resource group. The Azure billing alert fires 24–48 hours after costs accrue; the App Insights metric alert fires in near-real time (within 5 minutes of exceeding the threshold).

| Tactic | Savings | Trade-off |
|---|---|---|
| **Enable semantic cache** | 20–40% OpenAI cost reduction in steady state | Adds latency on cache miss, small Search index storage |
| **Use Azure OpenAI PTUs** (Provisioned Throughput Units) | Predictable monthly cost, often cheaper at high volume | Requires capacity commitment |
| **Scale Container Apps to zero in dev** | $25+/month per environment | Cold-start latency on first request |
| **Use Basic ACR in dev** | ~$15/month vs Standard | No geo-replication |
| **Reserve AI Search instances (1-year / 3-year)** | Up to 33% off Search cost | Locks in capacity |
| **Set Log Analytics daily cap** | Prevents runaway log cost spikes | Logs dropped above the cap |
| **Disable App Insights sampling overrides** | Reduces telemetry ingestion | Less granular debugging |

---

## Monitoring Cost in Production

Set up an Azure budget at the **resource group** level with email alerts at 50%, 80%, and 100% of expected monthly spend:

```bash
az consumption budget create \
  --budget-name rag-monthly \
  --amount 1000 \
  --time-grain Monthly \
  --start-date 2026-06-01 \
  --resource-group rg-aoairag-prod \
  --category Cost
```

Add cost-anomaly detection in **Cost Management → Cost alerts** to catch unexpected spikes (e.g., a runaway ingestion job re-processing the entire corpus).

---

## Related Pages

- [Azure Services Reference](azure-services.md) — every Azure service used: purpose, SKU choice, official docs
- [Feature Flags](features.md) — which flags add services (and therefore cost)
- [Decisions (ADRs)](decisions.md) — why each SKU/tier was chosen
- [Production Hardening](production-hardening.md) — what the hardened profile actually does
