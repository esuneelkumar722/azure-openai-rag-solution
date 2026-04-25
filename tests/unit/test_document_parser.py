from ingestion.document_parser import DocumentParser


class _MockCell:
    def __init__(self, row: int, col: int, content: str):
        self.row_index = row
        self.column_index = col
        self.content = content


class _MockTable:
    def __init__(self, cells):
        self.cells = cells


def test_table_to_text_basic():
    cells = [
        _MockCell(0, 0, "Name"),
        _MockCell(0, 1, "Age"),
        _MockCell(1, 0, "Alice"),
        _MockCell(1, 1, "30"),
    ]
    table = _MockTable(cells)
    result = DocumentParser._table_to_text(table)
    lines = result.strip().split("\n")
    assert lines[0] == "Name | Age"
    assert lines[1] == "Alice | 30"


def test_table_to_text_empty_cells():
    cells = [
        _MockCell(0, 0, "Col1"),
        _MockCell(0, 1, ""),
        _MockCell(0, 2, "Col3"),
    ]
    table = _MockTable(cells)
    result = DocumentParser._table_to_text(table)
    assert result == "Col1 |  | Col3"


def test_table_to_text_single_cell():
    cells = [_MockCell(0, 0, "Only")]
    table = _MockTable(cells)
    result = DocumentParser._table_to_text(table)
    assert result == "Only"


def test_table_to_text_empty_table():
    table = _MockTable([])
    result = DocumentParser._table_to_text(table)
    assert result == ""
