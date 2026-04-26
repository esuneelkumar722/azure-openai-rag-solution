"""
Document management endpoints for user-uploaded files.

GET  /documents                  — list documents uploaded by the current user
GET  /documents/{filename}/status — get ingestion status for a document
DELETE /documents/{filename}     — delete a document from blob storage + search index
"""

from typing import Annotated

from core.authentication import UserContext, get_current_user
from fastapi import APIRouter, Depends, HTTPException, Request
from ingestion.indexer import delete_chunks_by_title
from pydantic import BaseModel

router = APIRouter(prefix="/documents")


class DocumentInfo(BaseModel):
    filename: str
    status: str
    chunks: int = 0
    error: str = ""
    started_at: int = 0
    updated_at: int = 0


class DeleteResponse(BaseModel):
    filename: str
    chunks_deleted: int


@router.get("", response_model=list[DocumentInfo])
async def list_documents(
    request: Request,
    user: Annotated[UserContext, Depends(get_current_user)],
) -> list[DocumentInfo]:
    """
    Returns all documents uploaded by the current user.
    When authentication is off, returns all shared documents.
    """
    store = request.app.state.status_store
    records = await store.list_by_user(user.user_id)
    return [
        DocumentInfo(
            filename=r.get("RowKey", ""),
            status=r.get("status", "unknown"),
            chunks=r.get("chunks", 0),
            error=r.get("error", ""),
            started_at=r.get("started_at", 0),
            updated_at=r.get("updated_at", 0),
        )
        for r in records
    ]


@router.get("/{filename}/status", response_model=DocumentInfo)
async def get_document_status(
    request: Request,
    filename: str,
    user: Annotated[UserContext, Depends(get_current_user)],
) -> DocumentInfo:
    """
    Returns the ingestion status for a specific document.
    Useful for polling after upload to know when indexing is complete.
    """
    store = request.app.state.status_store
    record = await store.get(filename)
    if not record:
        raise HTTPException(status_code=404, detail=f"No status found for '{filename}'")
    return DocumentInfo(
        filename=record.get("RowKey", filename),
        status=record.get("status", "unknown"),
        chunks=record.get("chunks", 0),
        error=record.get("error", ""),
        started_at=record.get("started_at", 0),
        updated_at=record.get("updated_at", 0),
    )


@router.delete("/{filename}", response_model=DeleteResponse)
async def delete_document(
    request: Request,
    filename: str,
    user: Annotated[UserContext, Depends(get_current_user)],
) -> DeleteResponse:
    """
    Deletes a document from:
      1. Azure Blob Storage (original file)
      2. Azure AI Search index (all chunks with this title)
      3. Ingestion status table

    When enforce_access_control=true, only the document owner can delete it.
    """
    settings = request.app.state.settings

    # ACL check — if access control is on, verify ownership
    if settings.enforce_access_control and user.user_id:
        store = request.app.state.status_store
        record = await store.get(filename)
        if record and record.get("user_id", "") not in ("", user.user_id):
            raise HTTPException(
                status_code=403,
                detail="You do not have permission to delete this document.",
            )

    # 1. Remove from blob storage
    from ingestion.blob_manager import BlobManager
    blob_mgr = BlobManager(
        request.app.state.blob_client, settings.azure_storage_container
    )
    try:
        await blob_mgr.delete(filename)
    except Exception:
        pass  # Blob may not exist — continue with index cleanup

    # 2. Remove all indexed chunks
    chunks_deleted = await delete_chunks_by_title(
        request.app.state.search_client, title=filename
    )

    # 3. Remove from status table
    store = request.app.state.status_store
    await store.delete(filename)

    return DeleteResponse(filename=filename, chunks_deleted=chunks_deleted)
