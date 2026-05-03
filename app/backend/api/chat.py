from typing import Annotated

from core.authentication import UserContext, get_current_user
from core.rate_limiter import CHAT_RATE_LIMIT, limiter
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from models.chat import ChatRequest
from rag.approach import RAGApproach

router = APIRouter()


@router.post("/chat/stream")
@limiter.limit(CHAT_RATE_LIMIT)
async def chat_stream(
    request: Request,
    body: ChatRequest,
    user: Annotated[UserContext, Depends(get_current_user)],
) -> StreamingResponse:
    settings = request.app.state.settings

    # Gate 1 — input safety check.
    # Runs before the RAG pipeline so harmful prompts never reach Azure OpenAI.
    content_safety_client = getattr(request.app.state, "content_safety_client", None)
    if settings.use_content_safety and content_safety_client:
        from core.content_safety import check_text
        result = await check_text(
            client=content_safety_client,
            text=body.messages[-1].content,
            block_threshold=settings.content_safety_block_threshold,
        )
        if not result.is_safe:
            raise HTTPException(
                status_code=400,
                detail=f"Message blocked by content safety policy ({result.flagged_category}).",
            )

    approach = RAGApproach(
        search_client=request.app.state.search_client,
        openai_client=request.app.state.openai_client,
        settings=settings,
        user_id=user.user_id,
        user_groups=user.groups,
        session_id=body.session_id if settings.use_chat_history_cosmos else None,
        conversation_store=getattr(request.app.state, "conversation_store", None),
        content_safety_client=content_safety_client,
        semantic_cache=getattr(request.app.state, "semantic_cache", None),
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
