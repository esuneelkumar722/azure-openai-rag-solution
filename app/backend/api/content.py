import logging
import mimetypes
from typing import Annotated
from urllib.parse import unquote

from azure.core.exceptions import ResourceNotFoundError
from azure.storage.blob.aio import BlobServiceClient
from core.authentication import UserContext, get_current_user
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

router = APIRouter()
logger = logging.getLogger(__name__)

# Mimetypes not always registered on Windows
_EXTRA_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".txt": "text/plain",
    ".md": "text/markdown",
}


async def _user_can_access_document(request: Request, filename: str, user: UserContext) -> bool:
    """
    Checks if the authenticated user can access a document by verifying at least one
    chunk from this file is visible under the user's ACL filter in the search index.

    Returns True when:
      - enforce_access_control is off (all documents are shared)
      - At least one chunk with matching title passes the user's ACL filter
    """
    settings = request.app.state.settings
    if not settings.enforce_access_control:
        return True
    if not user.user_id:
        return False  # anonymous users cannot access ACL-protected documents

    from azure.search.documents.aio import SearchClient
    from models.search import IndexFields, odata_quote

    search_client: SearchClient = request.app.state.search_client
    # Every value embedded in the OData filter is single-quote-escaped to prevent
    # filter injection. filename comes from the URL path (attacker-controlled);
    # user_id and group_id are JWT claims (currently safe, escaped for defense
    # in depth in case claim sources change).
    conditions = [
        f"user_id eq '{odata_quote(user.user_id)}'",
        "user_id eq ''",
    ]
    for group_id in user.groups:
        conditions.append(f"groups/any(g: g eq '{odata_quote(group_id)}')")
    acl_filter = f"title eq '{odata_quote(filename)}' and ({' or '.join(conditions)})"

    results = await search_client.search(
        search_text="*",
        filter=acl_filter,
        select=[IndexFields.ID],
        top=1,
    )
    async for _ in results:
        return True
    return False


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

    # ACL check: verify the user can access at least one chunk from this document.
    # Without this, a user could bypass search-level ACL by guessing blob filenames.
    if not await _user_can_access_document(request, filename, user):
        logger.warning("ACL denied: user=%s tried to access '%s'", user.user_id, filename)
        raise HTTPException(status_code=403, detail="You do not have access to this document.")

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
