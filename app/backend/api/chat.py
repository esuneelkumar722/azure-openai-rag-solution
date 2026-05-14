import logging

from core.authentication import UserContext, get_current_user
from core.correlation import get_request_id
from core.rate_limiter import CHAT_RATE_LIMIT, limiter
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from models.chat import ChatRequest
from rag.approach import RAGApproach
from typing import Annotated

router = APIRouter()
logger = logging.getLogger(__name__)


@router.post("/chat/stream")
@limiter.limit(CHAT_RATE_LIMIT)
async def chat_stream(
    request: Request,
    body: ChatRequest,
    user: Annotated[UserContext, Depends(get_current_user)],
) -> StreamingResponse:
    settings = request.app.state.settings
    user_message = body.messages[-1].content if body.messages else ""

    # Gate 0 — prompt injection detection.
    # Catches instruction-override attempts before any Azure service is called.
    # Runs ahead of Content Safety because it is free (regex, no API call).
    if settings.use_prompt_injection_detection and user_message:
        from core.prompt_injection import check_prompt_injection
        injection = check_prompt_injection(user_message)
        if injection.is_injection:
            logger.warning(
                "Prompt injection blocked (pattern: %s) | request_id=%s",
                injection.matched_pattern, get_request_id(),
            )
            raise HTTPException(
                status_code=400,
                detail="Request blocked: potential prompt injection detected.",
            )

    # Gate 1 — Content Safety input check.
    # Catches harmful content categories (hate, violence, etc.) before retrieval.
    content_safety_client = getattr(request.app.state, "content_safety_client", None)
    if settings.use_content_safety and content_safety_client and user_message:
        from core.content_safety import check_text
        result = await check_text(
            client=content_safety_client,
            text=user_message,
            block_threshold=settings.content_safety_block_threshold,
            fail_open=settings.content_safety_fail_open,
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
            # Disable proxy/nginx buffering so tokens stream word-by-word.
            "X-Accel-Buffering": "no",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            # Correlation ID — clients include this in bug reports for fast log lookup.
            "X-Request-ID": get_request_id(),
        },
    )
