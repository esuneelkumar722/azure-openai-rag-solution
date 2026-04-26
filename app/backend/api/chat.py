from typing import Annotated

from core.authentication import UserContext, get_current_user
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from models.chat import ChatRequest
from rag.approach import RAGApproach

router = APIRouter()


@router.post("/chat/stream")
async def chat_stream(
    request: Request,
    body: ChatRequest,
    user: Annotated[UserContext, Depends(get_current_user)],
) -> StreamingResponse:
    approach = RAGApproach(
        search_client=request.app.state.search_client,
        openai_client=request.app.state.openai_client,
        settings=request.app.state.settings,
        user_id=user.user_id,
        # Pass group memberships so retrieval can apply group-based document ACL.
        # Empty list means no group filtering — user sees all shared + own documents.
        user_groups=user.groups,
        session_id=body.session_id if request.app.state.settings.use_chat_history_cosmos else None,
        conversation_store=getattr(request.app.state, "conversation_store", None),
    )
    return StreamingResponse(
        approach.run(body.messages, body.overrides),
        media_type="application/x-ndjson",
    )
