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
        user_groups=user.groups,
        session_id=body.session_id if request.app.state.settings.use_chat_history_cosmos else None,
        conversation_store=getattr(request.app.state, "conversation_store", None),
    )
    return StreamingResponse(
        approach.run(body.messages, body.overrides),
        media_type="application/x-ndjson",
        headers={
            # Disable proxy/nginx buffering so tokens stream word-by-word
            # instead of being held until the full response is complete.
            # Required for Azure Container Apps and any nginx-fronted deployment.
            "X-Accel-Buffering": "no",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )
