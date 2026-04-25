from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from models.chat import ChatRequest
from rag.approach import RAGApproach

router = APIRouter()


@router.post("/chat/stream")
async def chat_stream(request: Request, body: ChatRequest) -> StreamingResponse:
    approach = RAGApproach(
        search_client=request.app.state.search_client,
        openai_client=request.app.state.openai_client,
        settings=request.app.state.settings,
    )
    return StreamingResponse(
        approach.run(body.messages, body.overrides),
        media_type="application/x-ndjson",
    )
