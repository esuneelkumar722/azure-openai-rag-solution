import logging

from azure.storage.blob.aio import BlobServiceClient

logger = logging.getLogger(__name__)


class BlobManager:
    """Handles document upload and download from Azure Blob Storage."""

    def __init__(
        self,
        client: BlobServiceClient,
        container: str,
    ) -> None:
        self._client = client
        self._container = container

    async def upload(self, filename: str, data: bytes) -> str:
        """
        Uploads a file to blob storage.
        Returns the blob URL (used as source_url in search index entries).
        Overwrites if the blob already exists — safe for re-ingestion.
        """
        container_client = self._client.get_container_client(self._container)

        # Create container if it doesn't exist yet
        if not await container_client.exists():
            await container_client.create_container()
            logger.info("Created blob container '%s'.", self._container)

        blob_client = container_client.get_blob_client(filename)
        await blob_client.upload_blob(data, overwrite=True)

        url = blob_client.url
        logger.info("Uploaded '%s' to blob storage → %s", filename, url)
        return url

    async def download(self, filename: str) -> bytes:
        """Downloads a blob and returns its raw bytes."""
        blob_client = self._client.get_blob_client(
            container=self._container, blob=filename
        )
        stream = await blob_client.download_blob()
        return await stream.readall()
