import logging
from dataclasses import dataclass, field

from azure.ai.documentintelligence.aio import DocumentIntelligenceClient
from azure.ai.documentintelligence.models import (
    AnalyzeDocumentRequest,
    AnalyzeResult,
    DocumentTable,
)
from ingestion.models import DocumentPage
from ingestion.retry import with_retry

logger = logging.getLogger(__name__)


@dataclass
class FigureMetadata:
    """A figure extracted from a document — page number and its bounding polygon."""
    page_number: int
    # Polygon points as [(x1,y1), (x2,y2), ...] in inches from top-left
    polygon: list[tuple[float, float]] = field(default_factory=list)
    caption: str = ""


class DocumentParser:
    """
    Parses documents using Azure Document Intelligence v4 prebuilt-layout model.

    Handles PDF, Word (.docx), Excel (.xlsx), PowerPoint (.pptx), and HTML.
    Tables are converted to pipe-delimited text and appended to their page.
    Figures are identified and returned as FigureMetadata for optional multimodal processing.
    """

    def __init__(self, client: DocumentIntelligenceClient) -> None:
        self._client = client

    async def parse(
        self, file_bytes: bytes
    ) -> tuple[list[DocumentPage], list[FigureMetadata]]:
        """
        Returns (pages, figures).
        figures is empty when the document has no detected figures.
        Retries up to 3 times on transient Document Intelligence errors.
        """
        async def _call() -> AnalyzeResult:
            poller = await self._client.begin_analyze_document(
                "prebuilt-layout",
                AnalyzeDocumentRequest(bytes_source=file_bytes),
            )
            return await poller.result()

        result = await with_retry(_call, operation="Document Intelligence analyze")

        # Collect text lines per page
        pages: dict[int, list[str]] = {}
        for page in result.pages or []:
            page_num = page.page_number
            lines = [line.content for line in (page.lines or [])]
            pages[page_num] = lines

        # Append tables
        for table in result.tables or []:
            page_num = (
                table.bounding_regions[0].page_number
                if table.bounding_regions
                else 1
            )
            pages.setdefault(page_num, []).append(self._table_to_text(table))

        # Collect figure metadata for optional multimodal enrichment
        figures: list[FigureMetadata] = []
        for figure in result.figures or []:
            if not figure.bounding_regions:
                continue
            region = figure.bounding_regions[0]
            caption = ""
            for cap in figure.caption.content.split() if figure.caption else []:
                caption += cap + " "
            # SDK v1.x returns polygon as a flat list of floats [x0, y0, x1, y1, ...]
            # not as objects with .x / .y attributes.
            raw = region.polygon or []
            polygon_pairs = [(raw[i], raw[i + 1]) for i in range(0, len(raw) - 1, 2)]
            figures.append(
                FigureMetadata(
                    page_number=region.page_number,
                    polygon=polygon_pairs,
                    caption=caption.strip(),
                )
            )

        if figures:
            logger.info("Found %d figures in document", len(figures))

        doc_pages = [
            DocumentPage(page_number=num, content="\n".join(lines))
            for num, lines in sorted(pages.items())
            if lines
        ]
        return doc_pages, figures

    @staticmethod
    def _table_to_text(table: DocumentTable) -> str:
        """Converts a Document Intelligence table into pipe-delimited rows."""
        rows: dict[int, dict[int, str]] = {}
        for cell in table.cells or []:
            rows.setdefault(cell.row_index, {})[cell.column_index] = cell.content or ""

        lines = []
        for row_idx in sorted(rows):
            row = rows[row_idx]
            max_col = max(row.keys()) + 1
            cells = [row.get(col, "") for col in range(max_col)]
            lines.append(" | ".join(cells))

        return "\n".join(lines)
