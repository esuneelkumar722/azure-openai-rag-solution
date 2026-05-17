"""
User feedback storage using Azure Table Storage.

Stores thumbs-up / thumbs-down ratings on individual assistant responses.
Uses the same storage account as the ingestion status table — no extra service.

Table: ragfeedback
  PartitionKey = session_id[:8]  (shard by session for fast per-session queries)
  RowKey       = {session_id}_{message_id}_{timestamp}
  session_id   = str
  message_id   = str
  rating       = "up" | "down"
  comment      = str (optional freetext, max 500 chars)
  user_id      = str (empty when auth is off)

Why this matters for production:
  Thumbs ratings create a ground truth dataset over time.
  When you run evaluation, you can compare model scores vs user scores —
  this tells you which query types the model underperforms on in practice.
"""

import logging
import time

from azure.core.credentials_async import AsyncTokenCredential
from azure.data.tables.aio import TableServiceClient
from pydantic import BaseModel

logger = logging.getLogger(__name__)

_TABLE_NAME = "ragfeedback"


class FeedbackRecord(BaseModel):
    session_id: str
    message_id: str
    rating: str   # "up" or "down"
    comment: str = ""
    user_id: str = ""


class FeedbackStore:
    def __init__(self, storage_account: str, credential: AsyncTokenCredential) -> None:
        self._table = TableServiceClient(
            endpoint=f"https://{storage_account}.table.core.windows.net",
            credential=credential,
        ).get_table_client(_TABLE_NAME)

    async def ensure_table(self) -> None:
        try:
            await self._table.create_table()
        except Exception:
            pass  # table already exists

    async def save(self, record: FeedbackRecord) -> None:
        ts = int(time.time())
        entity = {
            "PartitionKey": record.session_id[:8],
            "RowKey": f"{record.session_id}_{record.message_id}_{ts}",
            "session_id": record.session_id,
            "message_id": record.message_id,
            "rating": record.rating,
            "comment": record.comment[:500],
            "user_id": record.user_id,
            "created_at": ts,
        }
        await self._table.upsert_entity(entity)
        logger.info(
            "Feedback saved: session=%s msg=%s rating=%s",
            record.session_id[:8], record.message_id[:8], record.rating,
        )

    async def get_for_session(self, session_id: str) -> list[dict]:
        query = "session_id eq @sid"
        params = {"sid": session_id}
        results = []
        async for entity in self._table.query_entities(query, parameters=params):
            results.append({k: v for k, v in entity.items() if not k.startswith("odata")})
        return results
