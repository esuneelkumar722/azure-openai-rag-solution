import logging

from azure.storage.blob.aio import BlobServiceClient
from ingestion.retry import with_retry

logger = logging.getLogger(__name__)


class BlobManager:
    """Handles document upload and download from Azure Blob Storage."""

    def __init__(self, client: BlobServiceClient, container: str) -> None:
        self._client = client
        self._container = container

    async def upload(self, filename: str, data: bytes) -> str:
        """
        Uploads a file to blob storage and returns the blob URL.
        Overwrites if the blob already exists — safe for re-ingestion.
        Retries up to 3 times on transient storage errors.
        """
        container_client = self._client.get_container_client(self._container)
        if not await container_client.exists():
            await container_client.create_container()
            logger.info("Created blob container '%s'.", self._container)

        blob_client = container_client.get_blob_client(filename)

        async def _upload() -> None:
            await blob_client.upload_blob(data, overwrite=True)

        await with_retry(_upload, operation=f"blob upload '{filename}'")

        url = blob_client.url
        logger.info("Uploaded '%s' to blob storage → %s", filename, url)
        return url

    async def download(self, filename: str) -> bytes:
        """Downloads a blob and returns its raw bytes. Retries on transient errors."""
        blob_client = self._client.get_blob_client(
            container=self._container, blob=filename
        )

        async def _download() -> bytes:
            stream = await blob_client.download_blob()
            return await stream.readall()

        return await with_retry(_download, operation=f"blob download '{filename}'")

    async def delete(self, filename: str) -> None:
        """Deletes a blob. No-op if the blob does not exist."""
        blob_client = self._client.get_blob_client(
            container=self._container, blob=filename
        )
        await blob_client.delete_blob(delete_snapshots="include")
        logger.info("Deleted blob '%s'.", filename)

    async def list_blobs(self, user_prefix: str = "") -> list[str]:
        """Lists blob names in the container, optionally filtered by prefix."""
        container_client = self._client.get_container_client(self._container)
        names: list[str] = []
        async for blob in container_client.list_blobs(name_starts_with=user_prefix):
            names.append(blob.name)
        return names
