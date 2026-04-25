from azure.ai.documentintelligence.aio import DocumentIntelligenceClient
from azure.ai.documentintelligence.models import AnalyzeDocumentRequest, DocumentTable

from ingestion.models import DocumentPage


class DocumentParser:
    """
    Parses documents using Azure Document Intelligence v4 prebuilt-layout model.

    Handles PDF, Word (.docx), Excel (.xlsx), and PowerPoint (.pptx).
    Tables are converted to pipe-delimited text and appended to the page they appear on.
    This means one parser handles all formats — no local fallback parsers needed.
    """

    def __init__(self, client: DocumentIntelligenceClient) -> None:
        self._client = client

    async def parse(self, file_bytes: bytes) -> list[DocumentPage]:
        poller = await self._client.begin_analyze_document(
            "prebuilt-layout",
            AnalyzeDocumentRequest(bytes_source=file_bytes),
        )
        result = await poller.result()

        # Collect text lines per page number
        pages: dict[int, list[str]] = {}
        for page in result.pages or []:
            page_num = page.page_number
            lines = [line.content for line in (page.lines or [])]
            pages[page_num] = lines

        # Append tables to the page they belong to, as readable text
        for table in result.tables or []:
            page_num = (
                table.bounding_regions[0].page_number
                if table.bounding_regions
                else 1
            )
            pages.setdefault(page_num, []).append(self._table_to_text(table))

        return [
            DocumentPage(page_number=num, content="\n".join(lines))
            for num, lines in sorted(pages.items())
            if lines  # skip empty pages
        ]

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
