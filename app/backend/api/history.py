import datetime
import logging
from typing import Annotated

from chat_history.cosmos import CosmosConversationStore
from core.authentication import UserContext, get_current_user
from core.config import Settings
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from models.chat import Message
from pydantic import BaseModel

router = APIRouter(prefix="/history")
logger = logging.getLogger(__name__)


class ConversationHistory(BaseModel):
    session_id: str
    messages: list[Message]


class DeleteResponse(BaseModel):
    session_id: str
    turns_deleted: int


async def _verify_session_owner(store: CosmosConversationStore, session_id: str, user: UserContext, settings: Settings) -> None:
    """
    Ensures the authenticated user owns the requested session.
    Skipped when authentication is off (user_id is empty).
    Sessions created before the user_id field was added are treated as unowned (accessible).
    """
    if not settings.use_authentication or user.is_anonymous:
        return
    owner = await store.get_session_owner(session_id)
    if owner is None:
        raise HTTPException(status_code=404, detail=f"No history found for session '{session_id}'")
    # "" = legacy item without user_id — allow access for backwards compatibility
    if owner and owner != user.user_id:
        logger.warning("Ownership denied: user=%s tried to access session=%s (owner=%s)", user.user_id, session_id[:8], owner[:8])
        raise HTTPException(status_code=403, detail="You do not have access to this conversation.")


@router.get("/{session_id}", response_model=ConversationHistory)
async def get_history(
    request: Request,
    session_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
) -> ConversationHistory:
    store = request.app.state.conversation_store
    if store is None:
        raise HTTPException(status_code=404, detail="Chat history is not enabled.")

    await _verify_session_owner(store, session_id, user, request.app.state.settings)
    messages = await store.get_history(session_id)
    return ConversationHistory(session_id=session_id, messages=messages)


@router.get("/{session_id}/export", response_class=PlainTextResponse)
async def export_history(
    request: Request,
    session_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
) -> PlainTextResponse:
    """
    Exports a conversation as a Markdown document.
    Useful for saving research sessions, sharing with colleagues, or record-keeping.

    Returns plain text Markdown — the frontend can trigger a file download.
    Works with both Cosmos DB (server-side history) and localStorage (client-side).
    When Cosmos is not enabled, the client must POST the messages to export.
    """
    store = request.app.state.conversation_store
    if store is None:
        raise HTTPException(
            status_code=404,
            detail="Server-side chat history is not enabled. "
                   "Export from the browser using the frontend download button.",
        )

    await _verify_session_owner(store, session_id, user, request.app.state.settings)
    messages = await store.get_history(session_id)
    if not messages:
        raise HTTPException(status_code=404, detail=f"No history found for session '{session_id}'")

    markdown = _build_markdown(session_id, messages)
    return PlainTextResponse(
        content=markdown,
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="conversation-{session_id[:8]}.md"'},
    )


@router.delete("/{session_id}", response_model=DeleteResponse)
async def delete_history(
    request: Request,
    session_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
) -> DeleteResponse:
    store = request.app.state.conversation_store
    if store is None:
        raise HTTPException(status_code=404, detail="Chat history is not enabled.")

    await _verify_session_owner(store, session_id, user, request.app.state.settings)
    deleted = await store.delete_session(session_id)
    return DeleteResponse(session_id=session_id, turns_deleted=deleted)


def _build_markdown(session_id: str, messages: list[Message]) -> str:
    """
    Formats a conversation as clean Markdown.
    Each turn is a user question followed by the assistant answer, separated by a rule.
    """
    now = datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        "# Conversation Export",
        "",
        f"**Session:** `{session_id}`  ",
        f"**Exported:** {now}",
        "",
        "---",
        "",
    ]

    i = 0
    while i < len(messages):
        msg = messages[i]
        if msg.role == "user":
            lines.append(f"**You:** {msg.content}")
            lines.append("")
            # Look ahead for the assistant response
            if i + 1 < len(messages) and messages[i + 1].role == "assistant":
                lines.append(f"**Assistant:** {messages[i + 1].content}")
                lines.append("")
                lines.append("---")
                lines.append("")
                i += 2
            else:
                i += 1
        else:
            i += 1

    return "\n".join(lines)
