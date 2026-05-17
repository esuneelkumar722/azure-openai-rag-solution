"""
Ingestion status tracking using Azure Table Storage.

Stores per-document ingestion state so users and the job runner can
check progress without polling Azure AI Search.

Table: ingstatus
  PartitionKey = first character of filename (for even distribution)
  RowKey       = filename
  status       = "pending" | "processing" | "completed" | "failed"
  chunks       = int (0 until completed)
  error        = string (only on failed)
  user_id      = string (empty = shared document)
  started_at   = unix timestamp
  updated_at   = unix timestamp

No extra Azure service needed — Table Storage is part of the
existing Storage Account.
"""

import logging
import time
from enum import StrEnum

from azure.core.credentials_async import AsyncTokenCredential
from azure.core.exceptions import ResourceNotFoundError
from azure.data.tables.aio import TableServiceClient

logger = logging.getLogger(__name__)

_TABLE_NAME = "ingstatus"


class IngestionStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class IngestionStatusStore:
    """Reads and writes ingestion status records to Azure Table Storage."""

    def __init__(self, storage_account: str, credential: AsyncTokenCredential) -> None:
        self._table = TableServiceClient(
            endpoint=f"https://{storage_account}.table.core.windows.net",
            credential=credential,
        ).get_table_client(_TABLE_NAME)

    async def ensure_table(self) -> None:
        """Creates the table if it does not exist — safe to call on every startup."""
        try:
            await self._table.create_table()
        except Exception:
            pass  # table already exists

    async def set_pending(self, filename: str, user_id: str = "") -> None:
        await self._upsert(filename, IngestionStatus.PENDING, user_id=user_id)

    async def set_processing(self, filename: str, user_id: str = "") -> None:
        await self._upsert(filename, IngestionStatus.PROCESSING, user_id=user_id)

    async def set_completed(self, filename: str, chunks: int, user_id: str = "") -> None:
        await self._upsert(
            filename, IngestionStatus.COMPLETED, chunks=chunks, user_id=user_id
        )

    async def set_failed(self, filename: str, error: str, user_id: str = "") -> None:
        await self._upsert(
            filename, IngestionStatus.FAILED, error=error[:500], user_id=user_id
        )

    async def get(self, filename: str) -> dict | None:
        try:
            entity = await self._table.get_entity(
                partition_key=_pk(filename), row_key=filename
            )
            return {k: v for k, v in entity.items() if not k.startswith("odata")}
        except ResourceNotFoundError:
            return None

    async def list_by_user(self, user_id: str) -> list[dict]:
        """Returns all ingestion records for a specific user."""
        query = "user_id eq @uid"
        params = {"uid": user_id}
        results = []
        async for entity in self._table.query_entities(query, parameters=params):
            results.append(
                {k: v for k, v in entity.items() if not k.startswith("odata")}
            )
        return results

    async def delete(self, filename: str) -> None:
        try:
            await self._table.delete_entity(_pk(filename), filename)
        except ResourceNotFoundError:
            pass

    async def _upsert(
        self,
        filename: str,
        status: IngestionStatus,
        chunks: int = 0,
        error: str = "",
        user_id: str = "",
    ) -> None:
        now = int(time.time())
        entity: dict = {
            "PartitionKey": _pk(filename),
            "RowKey": filename,
            "status": status,
            "chunks": chunks,
            "error": error,
            "user_id": user_id,
            "updated_at": now,
        }
        # Preserve started_at from an earlier record if it exists
        existing = await self.get(filename)
        entity["started_at"] = existing.get("started_at", now) if existing else now
        await self._table.upsert_entity(entity)
        logger.debug("Status for '%s' → %s", filename, status)


def _pk(filename: str) -> str:
    """Partition key — first uppercase letter of filename for even distribution."""
    return filename[0].upper() if filename else "0"
