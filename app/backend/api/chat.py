from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from core.authentication import get_current_user
from models.chat import ChatRequest
from rag.approach import RAGApproach

router = APIRouter()


@router.post("/chat/stream")
async def chat_stream(
    request: Request,
    body: ChatRequest,
    user_id: Annotated[str, Depends(get_current_user)],
) -> StreamingResponse:
    approach = RAGApproach(
        search_client=request.app.state.search_client,
        openai_client=request.app.state.openai_client,
        settings=request.app.state.settings,
        user_id=user_id,
    )
    return StreamingResponse(
        approach.run(body.messages, body.overrides),
        media_type="application/x-ndjson",
    )
