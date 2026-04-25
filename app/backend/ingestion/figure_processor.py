"""
Azure Content Understanding — extracts descriptions from document figures.

Active when USE_MULTIMODAL=true. Called after Document Intelligence parses a file:
  1. Document Intelligence identifies figure bounding boxes in the document.
  2. This module sends each figure image to Azure Content Understanding.
  3. Content Understanding returns a natural-language description.
  4. Descriptions are appended to the page content so they become searchable.

Azure Content Understanding replaced Azure AI Vision (which retires Sept 2026).
It uses the prebuilt 'documentFigureDescription' analyzer.

Required env var: AZURE_CONTENT_UNDERSTANDING_ENDPOINT
"""

import base64
import logging
from dataclasses import dataclass

import httpx
from azure.identity.aio import DefaultAzureCredential

logger = logging.getLogger(__name__)

_ANALYZER_ID = "prebuilt-documentFigureDescription"
_API_VERSION = "2024-12-01-preview"


@dataclass
class FigureDescription:
    page_number: int
    description: str


class ContentUnderstandingProcessor:
    """Sends document figure images to Azure Content Understanding and returns descriptions."""

    def __init__(self, endpoint: str, credential: DefaultAzureCredential) -> None:
        self._endpoint = endpoint.rstrip("/")
        self._credential = credential

    async def describe_figures(
        self, figure_images: list[tuple[int, bytes]]
    ) -> list[FigureDescription]:
        """
        figure_images: list of (page_number, image_bytes) tuples
        Returns a list of FigureDescription with the natural language descriptions.
        """
        token = await self._credential.get_token("https://cognitiveservices.azure.com/.default")
        headers = {
            "Authorization": f"Bearer {token.token}",
            "Content-Type": "application/json",
        }

        descriptions: list[FigureDescription] = []
        async with httpx.AsyncClient(timeout=30) as client:
            for page_number, image_bytes in figure_images:
                description = await self._describe_one(client, headers, page_number, image_bytes)
                if description:
                    descriptions.append(FigureDescription(page_number=page_number, description=description))

        return descriptions

    async def _describe_one(
        self,
        client: httpx.AsyncClient,
        headers: dict,
        page_number: int,
        image_bytes: bytes,
    ) -> str | None:
        b64 = base64.b64encode(image_bytes).decode()
        url = (
            f"{self._endpoint}/contentunderstanding/analyzers"
            f"/{_ANALYZER_ID}:analyze?api-version={_API_VERSION}"
        )
        body = {"data": b64}

        try:
            response = await client.post(url, json=body, headers=headers)
            response.raise_for_status()
            result = response.json()
            # Navigate the Content Understanding response schema
            fields = result.get("result", {}).get("fields", {})
            description = fields.get("description", {}).get("valueString", "")
            if description:
                logger.debug("Figure on page %d described: %s...", page_number, description[:60])
            return description
        except Exception as exc:
            logger.warning("Content Understanding failed for figure on page %d: %s", page_number, exc)
            return None
