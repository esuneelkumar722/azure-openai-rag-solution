"""
Cosmos DB conversation history store.

Active when USE_CHAT_HISTORY_COSMOS=true.
Each item in the container represents a conversation turn (one user + one assistant message).
Items are partitioned by session_id for fast per-session queries.

Cosmos DB RBAC role required: "Cosmos DB Built-in Data Contributor"
(assigned to the managed identity via Terraform).
"""

import logging
import time
from uuid import uuid4

from azure.cosmos.aio import CosmosClient
from azure.identity.aio import DefaultAzureCredential
from models.chat import Message

logger = logging.getLogger(__name__)


class CosmosConversationStore:
    def __init__(
        self,
        account_name: str,
        database: str,
        container: str,
        credential: DefaultAzureCredential,
    ) -> None:
        account_url = f"https://{account_name}.documents.azure.com:443/"
        self._client = CosmosClient(account_url, credential=credential)
        self._container = (
            self._client
            .get_database_client(database)
            .get_container_client(container)
        )

    async def save_turn(
        self,
        session_id: str,
        user_message: str,
        assistant_message: str,
        user_id: str = "",
    ) -> None:
        """Appends a conversation turn to the session."""
        item = {
            "id": str(uuid4()),
            "session_id": session_id,
            "user_id": user_id,
            "turn": {
                "user": user_message,
                "assistant": assistant_message,
            },
            "timestamp": int(time.time()),
        }
        await self._container.upsert_item(item)
        logger.debug("Saved turn to Cosmos DB session %s", session_id)

    async def get_history(self, session_id: str, max_turns: int = 10) -> list[Message]:
        """
        Returns the last `max_turns` turns as a flat list of Messages,
        ordered oldest-first so they can be prepended to the GPT context.
        """
        query = (
            "SELECT * FROM c WHERE c.session_id = @session_id "
            "ORDER BY c.timestamp DESC OFFSET 0 LIMIT @limit"
        )
        params: list[dict[str, object]] = [
            {"name": "@session_id", "value": session_id},
            {"name": "@limit", "value": max_turns},
        ]

        turns = []
        async for item in self._container.query_items(query=query, parameters=params):
            turns.append(item)

        # Reverse to chronological order, then flatten into Message list
        turns.reverse()
        messages: list[Message] = []
        for turn in turns:
            messages.append(Message(role="user", content=turn["turn"]["user"]))
            messages.append(Message(role="assistant", content=turn["turn"]["assistant"]))
        return messages

    async def get_session_owner(self, session_id: str) -> str | None:
        """
        Returns the user_id that owns this session, or None if the session
        doesn't exist. Items created before the user_id field was added
        return "" (treated as shared / unowned).
        """
        query = (
            "SELECT TOP 1 c.user_id FROM c "
            "WHERE c.session_id = @session_id ORDER BY c.timestamp ASC"
        )
        params: list[dict[str, object]] = [{"name": "@session_id", "value": session_id}]
        async for item in self._container.query_items(query=query, parameters=params):
            return item.get("user_id", "")
        return None

    async def delete_session(self, session_id: str) -> int:
        """Deletes all turns for a session. Returns the number of items deleted."""
        query = "SELECT c.id FROM c WHERE c.session_id = @session_id"
        params: list[dict[str, object]] = [{"name": "@session_id", "value": session_id}]
        deleted = 0
        async for item in self._container.query_items(query=query, parameters=params):
            await self._container.delete_item(item["id"], partition_key=session_id)
            deleted += 1
        return deleted
