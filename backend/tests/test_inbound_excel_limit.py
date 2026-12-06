"""来料 Excel 解析上限。"""
from __future__ import annotations

import io

from openpyxl import Workbook

from warehouse_inbound_excel import MAX_INBOUND_IMPORT_ROWS, parse_inbound_excel


def _xlsx_bytes(n_rows: int) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(["物料编码", "数量"])
    for i in range(n_rows):
        ws.append([f"M{i:05d}", 1])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_parse_inbound_excel_allows_max_rows():
    parsed = parse_inbound_excel(_xlsx_bytes(MAX_INBOUND_IMPORT_ROWS))
    assert parsed["parsed_count"] == MAX_INBOUND_IMPORT_ROWS


def test_parse_inbound_excel_rejects_over_max():
    try:
        parse_inbound_excel(_xlsx_bytes(MAX_INBOUND_IMPORT_ROWS + 1))
        assert False, "expected ValueError"
    except ValueError as exc:
        assert str(MAX_INBOUND_IMPORT_ROWS) in str(exc)
