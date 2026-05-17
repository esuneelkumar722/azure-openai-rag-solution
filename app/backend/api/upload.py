import tempfile
from pathlib import Path
from typing import Annotated

from azure.ai.documentintelligence.aio import DocumentIntelligenceClient
from azure.identity.aio import DefaultAzureCredential
from core.authentication import UserContext, get_current_user
from core.config import settings
from core.rate_limiter import UPLOAD_RATE_LIMIT, limiter
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile
from ingestion.pipeline import IngestionPipeline
from pydantic import BaseModel

router = APIRouter()

_ALLOWED_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".pptx", ".txt"}
_MAX_FILE_SIZE_MB = 50


class UploadResponse(BaseModel):
    filename: str
    chunks_indexed: int
    user_scoped: bool  # True when document is private to the uploading user


@router.post("/upload", response_model=UploadResponse)
@limiter.limit(UPLOAD_RATE_LIMIT)
async def upload_document(
    request: Request,
    file: UploadFile,
    user: Annotated[UserContext, Depends(get_current_user)],
) -> UploadResponse:
    """
    Accepts a document upload, runs the full ingestion pipeline, and indexes it.

    When USE_AUTHENTICATION=true and ENFORCE_ACCESS_CONTROL=true:
      The document is tagged with the uploader's user_id so only they can retrieve it.

    When USE_AUTHENTICATION=false:
      The document is shared (user_id = ""), visible to all users.
    """
    if not settings.use_user_upload:
        raise HTTPException(status_code=403, detail="Document upload is not enabled.")

    if not file.filename:
        raise HTTPException(status_code=400, detail="Filename is required.")

    suffix = Path(file.filename).suffix.lower()
    if suffix not in _ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"File type '{suffix}' not supported. Allowed: {', '.join(_ALLOWED_EXTENSIONS)}",
        )

    content = await file.read()
    size_mb = len(content) / (1024 * 1024)
    if size_mb > _MAX_FILE_SIZE_MB:
        raise HTTPException(
            status_code=413,
            detail=f"File too large ({size_mb:.1f} MB). Maximum is {_MAX_FILE_SIZE_MB} MB.",
        )

    # Determine the effective user_id for ACL tagging:
    # - If auth is on and access control is enforced → scope to this user
    # - Otherwise → shared document (empty user_id)
    effective_user_id = (
        user.user_id
        if settings.use_authentication and settings.enforce_access_control and user.user_id
        else ""
    )

    # Mark as pending immediately so the status endpoint returns something
    # before ingestion completes (which can take 30–120 seconds for large files).
    status_store = getattr(request.app.state, "status_store", None)
    if status_store:
        await status_store.set_pending(file.filename, user_id=effective_user_id)

    # Write to a temp file so the pipeline can read it by path
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)

    try:
        credential = DefaultAzureCredential()
        async with (
            DocumentIntelligenceClient(
                endpoint=settings.azure_document_intelligence_endpoint,
                credential=credential,
            ) as doc_intel_client,
        ):
            pipeline = IngestionPipeline(
                blob_client=request.app.state.blob_client,
                doc_intel_client=doc_intel_client,
                openai_client=request.app.state.openai_client,
                search_client=request.app.state.search_client,
                index_client=request.app.state.index_client,
                settings=settings,
                status_store=status_store,
            )
            tmp_path = tmp_path.rename(tmp_path.parent / file.filename)
            chunks = await pipeline.ingest_file(tmp_path, user_id=effective_user_id)
    finally:
        tmp_path.unlink(missing_ok=True)
        await credential.close()

    return UploadResponse(
        filename=file.filename,
        chunks_indexed=chunks,
        user_scoped=bool(effective_user_id),
    )
