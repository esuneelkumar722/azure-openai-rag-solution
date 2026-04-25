from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from core.authentication import get_current_user
from models.chat import Message

router = APIRouter(prefix="/history")


class ConversationHistory(BaseModel):
    session_id: str
    messages: list[Message]


class DeleteResponse(BaseModel):
    session_id: str
    turns_deleted: int


@router.get("/{session_id}", response_model=ConversationHistory)
async def get_history(
    request: Request,
    session_id: str,
    user_id: Annotated[str, Depends(get_current_user)],
) -> ConversationHistory:
    store = request.app.state.conversation_store
    if store is None:
        raise HTTPException(status_code=404, detail="Chat history is not enabled.")

    messages = await store.get_history(session_id)
    return ConversationHistory(session_id=session_id, messages=messages)


@router.delete("/{session_id}", response_model=DeleteResponse)
async def delete_history(
    request: Request,
    session_id: str,
    user_id: Annotated[str, Depends(get_current_user)],
) -> DeleteResponse:
    store = request.app.state.conversation_store
    if store is None:
        raise HTTPException(status_code=404, detail="Chat history is not enabled.")

    deleted = await store.delete_session(session_id)
    return DeleteResponse(session_id=session_id, turns_deleted=deleted)
