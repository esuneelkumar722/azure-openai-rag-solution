import mimetypes
from typing import Annotated
from urllib.parse import unquote

from azure.core.exceptions import ResourceNotFoundError
from azure.storage.blob.aio import BlobServiceClient
from core.authentication import UserContext, get_current_user
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

router = APIRouter()

# Mimetypes not always registered on Windows
_EXTRA_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".txt": "text/plain",
    ".md": "text/markdown",
}


@router.get("/content/{filename:path}")
async def get_content(
    request: Request,
    filename: str,
    user: Annotated[UserContext, Depends(get_current_user)],
) -> StreamingResponse:
    """
    Streams a document from Azure Blob Storage.
    Used by the frontend to open source documents from citation links.
    The blob container is private — this endpoint is the only access path.
    """
    filename = unquote(filename)
    blob_client: BlobServiceClient = request.app.state.blob_client
    container: str = request.app.state.settings.azure_storage_container

    try:
        blob = blob_client.get_blob_client(container=container, blob=filename)
        download = await blob.download_blob()
    except ResourceNotFoundError:
        raise HTTPException(status_code=404, detail=f"Document not found: {filename}")

    suffix = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    content_type = _EXTRA_TYPES.get(suffix) or mimetypes.guess_type(filename)[0] or "application/octet-stream"

    async def _stream():
        async for chunk in download.chunks():
            yield chunk

    return StreamingResponse(
        _stream(),
        media_type=content_type,
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )
