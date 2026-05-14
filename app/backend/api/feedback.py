"""
User feedback endpoint — thumbs up / thumbs down on chat responses.

POST /feedback  →  stores the rating in Azure Table Storage.
GET  /feedback/{session_id}  →  returns all ratings for a session
                                 (useful for evaluation pipelines).
"""

from typing import Annotated, Literal

from core.authentication import UserContext, get_current_user
from fastapi import APIRouter, Depends, HTTPException, Request
from ingestion.feedback_store import FeedbackRecord
from pydantic import BaseModel

router = APIRouter(prefix="/feedback")


class FeedbackRequest(BaseModel):
    session_id: str
    message_id: str
    rating: Literal["up", "down"]
    comment: str = ""


class FeedbackResponse(BaseModel):
    saved: bool


@router.post("", response_model=FeedbackResponse)
async def submit_feedback(
    request: Request,
    body: FeedbackRequest,
    user: Annotated[UserContext, Depends(get_current_user)],
) -> FeedbackResponse:
    """
    Stores a thumbs-up or thumbs-down rating for a specific assistant message.
    The message_id should be the id of the ChatMessage in the frontend.
    Ratings are stored in Azure Table Storage and can be queried for evaluation.
    """
    store = getattr(request.app.state, "feedback_store", None)
    if store is None:
        raise HTTPException(status_code=503, detail="Feedback store not available.")

    record = FeedbackRecord(
        session_id=body.session_id,
        message_id=body.message_id,
        rating=body.rating,
        comment=body.comment,
        user_id=user.user_id,
    )
    await store.save(record)
    return FeedbackResponse(saved=True)


@router.get("/{session_id}")
async def get_feedback(
    request: Request,
    session_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
) -> list[dict]:
    """Returns all feedback records for a session. Filtered by user_id when auth is enabled."""
    store = getattr(request.app.state, "feedback_store", None)
    if store is None:
        raise HTTPException(status_code=503, detail="Feedback store not available.")

    # When authentication is on, only return the current user's feedback.
    # Prevents User A from reading User B's ratings by guessing session IDs.
    records = await store.get_for_session(session_id)
    settings = request.app.state.settings
    if settings.use_authentication and user.user_id:
        records = [r for r in records if r.get("user_id", "") in ("", user.user_id)]
    return records
