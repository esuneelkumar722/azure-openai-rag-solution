# Search Index Migration Guide

This guide explains how to change the Azure AI Search index schema without downtime using a blue-green migration strategy.

---

## Why Migration Is Needed

Azure AI Search does not support adding or removing fields from an existing index. When the application schema changes — for example, adding a new field like `parent_content` for parent-child chunking — the only way to apply the change is to:

1. Create a new index with the updated schema
2. Re-ingest all documents into the new index
3. Switch the application to use the new index

Without a migration strategy, this causes a downtime window where users see empty results or errors — the period between deleting the old index and completing re-ingestion of all documents.

**Blue-green migration eliminates this window** by building the new index in parallel, then switching over atomically.

---

## How Azure AI Search Aliases Work

An alias is a stable name that resolves to a physical index. The application always uses one logical name (`AZURE_SEARCH_INDEX_NAME=documents-live`), and the alias points to whichever physical index is currently active.

```
App config: AZURE_SEARCH_INDEX_NAME = "documents-live"   ← never changes

Alias "documents-live" → physical index "documents-20260514"

When schema changes:
  1. Create physical index "documents-20260601"
  2. Re-ingest all documents into "documents-20260601"
  3. Update alias: "documents-live" → "documents-20260601"  ← atomic
  4. Delete "documents-20260514"
```

From the application's perspective, nothing changes. The alias swap is instantaneous.

---

## Migration Script

The migration script `scripts/migrate_index.py` orchestrates the full procedure.

**Prerequisites:**
- Python environment with application dependencies installed: `pip install -e .`
- Azure credentials configured: `az login` (local) or managed identity (deployed)
- `.env` file with `AZURE_SEARCH_ENDPOINT`, `AZURE_OPENAI_ENDPOINT`, `AZURE_STORAGE_ACCOUNT`

### Commands

**1. Plan — show what would happen without creating anything:**

```bash
python scripts/migrate_index.py --plan
```

Output:
```
=== Migration Plan ===
  Current AZURE_SEARCH_INDEX_NAME: documents-live
  Type: ALIAS pointing to physical index 'documents-20260514'
  New physical index to create: documents-20260601
  After migration: alias 'documents-live' → 'documents-20260601'
  Config change needed: NONE

  Documents to re-ingest: 47
  Estimated time: 11–23 minutes
```

**2. Execute — create new index and re-ingest all documents:**

```bash
python scripts/migrate_index.py --execute
```

This command:
- Creates the new versioned physical index (e.g. `documents-20260601`)
- Lists all blobs in the `documents` container in Blob Storage
- Re-ingests each blob through the full Python pipeline (Document Intelligence → chunking → embedding → indexing) directly into the new index
- Prints a summary with chunk counts and any failed documents

The old index continues serving traffic throughout. Users see no disruption.

**3. Swap alias — point the alias to the new index:**

```bash
python scripts/migrate_index.py --swap --new-index documents-20260601
```

Run this after `--execute` completes and you have verified the new index has the expected number of chunks. After this command, all search queries go to the new index.

**4. Cleanup — delete the old physical index:**

```bash
python scripts/migrate_index.py --cleanup --old-index documents-20260514
```

The script asks you to type the index name to confirm before deleting. Run this after verifying the swap is working correctly in production.

---

## First-Time Setup (From Physical Index to Alias)

If `AZURE_SEARCH_INDEX_NAME` currently points to a physical index (not yet an alias), the first migration requires one additional configuration step.

Example current state:
```
AZURE_SEARCH_INDEX_NAME = "documents"   ← this is a physical index
```

Run `--execute` then `--swap`. The `--swap` command will detect that "documents" is a physical index (not an alias) and:
1. Create a new alias `documents-live` pointing to the new index
2. Print instructions to update your configuration

After running `--swap`, update `terraform.tfvars`:
```hcl
azure_search_index_name = "documents-live"
```

Then run `terraform apply` to push the config change to the Container App. Once the Container App restarts with the new index name, run `--cleanup` to delete the old physical index.

From this point forward, future migrations only require `--execute`, `--swap`, and `--cleanup` — no config changes.

---

## Monitoring Progress

During `--execute`, the script logs each document as it processes:

```
[1/47] Ingesting 'benefits_guide.pdf'...
  → 23 chunks indexed.
[2/47] Ingesting 'employee_handbook.pdf'...
  → 41 chunks indexed.
...
```

To check how many chunks are in the new index before swapping:

```bash
az rest \
  --method GET \
  --url "https://<your-search-service>.search.windows.net/indexes/documents-20260601/stats?api-version=2024-07-01" \
  --headers "Content-Type=application/json"
```

Compare the `documentCount` with the old index. When the counts match (±5% for any re-ingestion differences), it is safe to swap.

---

## Rollback

If you swap the alias and discover an issue with the new index, rollback is one command:

```bash
python scripts/migrate_index.py --swap --new-index documents-20260514
```

This points the alias back to the old index immediately. Do not delete the old index until you are fully satisfied with the new one.

---

## When to Migrate

A migration is needed when any of the following change:
- A new field is added to the index schema
- A field is renamed or removed
- The embedding model or vector dimensions change (requires re-embedding all chunks)
- The HNSW algorithm configuration changes

**Changing the embedding model or dimensions** affects three places that must all be updated together:

| Location | What to change |
|---|---|
| `app/backend/models/search.py` | `EMBEDDING_DIMENSIONS` constant — single source of truth for all code |
| Azure AI Search main index | Vector field dimension is immutable — delete and recreate the index, then re-ingest all documents |
| Azure AI Search `rag-cache` index | Same — delete and recreate, the cache will warm up naturally |

`indexer.py`, `semantic_cache.py`, and the integration tests all import `EMBEDDING_DIMENSIONS` from `models/search.py`. Updating that one constant is the only code change required. The critical operational step is deleting and recreating both indexes before running ingestion.

A migration is **not** needed for:
- Changes to ingestion pipeline logic that don't affect the index schema
- Changes to retrieval or generation code
- Feature flag changes
- Updating chunk content (re-ingest the affected documents using `prepdocs.py` or re-upload)

---

## Index Naming Convention

Physical indexes follow the pattern: `{base_name}-{YYYYMMDD}` (e.g. `documents-20260601`).

The `create_versioned_index()` function in `ingestion/indexer.py` generates this name automatically using today's date. If you run multiple migrations on the same day, pass a custom suffix:

```python
from ingestion.indexer import create_versioned_index
new_name = await create_versioned_index(
    index_client, "documents", suffix="20260601b"
)
```
