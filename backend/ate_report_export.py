"""ATE 测试报告导出：一码一份 xlsx；整批打成 zip。"""
from __future__ import annotations

import re
import zipfile
from io import BytesIO
from typing import Any, Iterable, Optional
from urllib.parse import quote

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, Side
from sqlalchemy.orm import Session

from ate_sync import get_ate_report
from models import AteBoardResult

_SAFE_NAME = re.compile(r'[\\/:*?"<>|\s]+')


def _thin() -> Border:
    side = Side(style="thin", color="000000")
    return Border(left=side, right=side, top=side, bottom=side)


def _safe_filename_part(raw: str, fallback: str = "ATE") -> str:
    s = _SAFE_NAME.sub("_", (raw or "").strip())
    return (s[:80] or fallback)


def ate_report_xlsx_filename(report: dict[str, Any]) -> str:
    bc = _safe_filename_part(str(report.get("barcode") or ""), "SN")
    result = _safe_filename_part(str(report.get("result") or "UNKNOWN"), "UNKNOWN")
    return f"ATE报告_{bc}_{result}.xlsx"


def ate_reports_zip_filename(purchase_no: str) -> str:
    pn = _safe_filename_part(purchase_no, "order")
    return f"ATE报告_{pn}.zip"


def content_disposition_attachment(filename: str) -> str:
    ascii_name = filename.encode("ascii", "ignore").decode("ascii") or "download.bin"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


def build_ate_report_xlsx(report: dict[str, Any]) -> bytes:
    """单份 ATE 报告：表头信息 + 测试步骤明细。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "ATE报告"

    header_font = Font(bold=True)
    border = _thin()
    meta_rows = [
        ("序列号", report.get("barcode") or ""),
        ("测试结果", report.get("result") or ""),
        ("工单号", report.get("work_order_no") or report.get("mo_no") or report.get("purchase_no") or ""),
        ("采购/销售单", report.get("purchase_no") or ""),
        ("料号", report.get("part_no") or ""),
        ("治具号", report.get("fixture_no") or ""),
        ("测试程序", report.get("program_name") or ""),
        ("测试人员", report.get("operator") or ""),
        ("开始时间", report.get("started_at") or ""),
        ("结束时间", report.get("ended_at") or report.get("tested_at") or ""),
        ("测试耗时", report.get("duration") or ""),
        ("机台", report.get("machine_id") or ""),
        ("来源文件夹", report.get("source_folder") or ""),
        ("源文件", report.get("source_file") or ""),
    ]
    for i, (label, value) in enumerate(meta_rows, start=1):
        c1 = ws.cell(row=i, column=1, value=label)
        c2 = ws.cell(row=i, column=2, value=value)
        c1.font = header_font
        c1.border = border
        c2.border = border
        c1.alignment = Alignment(vertical="center")
        c2.alignment = Alignment(vertical="center", wrap_text=True)

    start = len(meta_rows) + 2
    cols = ["序号", "测试内容", "下限值", "测量值", "上限值", "结果", "单位"]
    for col, title in enumerate(cols, start=1):
        cell = ws.cell(row=start, column=col, value=title)
        cell.font = header_font
        cell.border = border
        cell.alignment = Alignment(horizontal="center", vertical="center")

    items = report.get("items") or []
    if not isinstance(items, list):
        items = []
    for offset, it in enumerate(items):
        if not isinstance(it, dict):
            continue
        row_i = start + 1 + offset
        values = [
            it.get("seq") or "",
            it.get("content") or "",
            it.get("lo") or "",
            it.get("meas") or "",
            it.get("hi") or "",
            it.get("result") or "",
            it.get("unit") or "",
        ]
        for col, val in enumerate(values, start=1):
            cell = ws.cell(row=row_i, column=col, value=val)
            cell.border = border
            cell.alignment = Alignment(vertical="center", wrap_text=col == 2)

    ws.column_dimensions["A"].width = 14
    ws.column_dimensions["B"].width = 36
    ws.column_dimensions["C"].width = 12
    ws.column_dimensions["D"].width = 12
    ws.column_dimensions["E"].width = 12
    ws.column_dimensions["F"].width = 10
    ws.column_dimensions["G"].width = 10

    bio = BytesIO()
    wb.save(bio)
    return bio.getvalue()


def _query_ate_rows(
    db: Session,
    *,
    purchase_no: str = "",
    keyword: str = "",
    result: str = "",
    report_ids: Optional[Iterable[int]] = None,
    limit: int = 5000,
) -> list[AteBoardResult]:
    q = db.query(AteBoardResult)
    ids = [int(x) for x in (report_ids or []) if int(x) > 0]
    if ids:
        q = q.filter(AteBoardResult.id.in_(ids))
    else:
        pn = (purchase_no or "").strip()
        if not pn:
            return []
        q = q.filter(AteBoardResult.purchase_no == pn)
        kw = (keyword or "").strip()
        if kw:
            q = q.filter(AteBoardResult.barcode.like(f"%{kw}%"))
        result_u = (result or "").strip().upper()
        if result_u in ("PASS", "FAIL", "FALL", "NG"):
            if result_u in ("FAIL", "FALL", "NG"):
                from sqlalchemy import func

                q = q.filter(func.upper(AteBoardResult.result).in_(("FAIL", "FALL", "NG")))
            else:
                from sqlalchemy import func

                q = q.filter(func.upper(AteBoardResult.result) == "PASS")
    return q.order_by(AteBoardResult.tested_at.desc(), AteBoardResult.id.desc()).limit(limit).all()


def build_ate_report_xlsx_by_id(db: Session, report_id: int) -> tuple[bytes, str]:
    report = get_ate_report(db, report_id)
    data = build_ate_report_xlsx(report)
    return data, ate_report_xlsx_filename(report)


def build_ate_reports_zip(
    db: Session,
    *,
    purchase_no: str = "",
    keyword: str = "",
    result: str = "",
    report_ids: Optional[list[int]] = None,
    limit: int = 5000,
) -> tuple[bytes, str]:
    rows = _query_ate_rows(
        db,
        purchase_no=purchase_no,
        keyword=keyword,
        result=result,
        report_ids=report_ids,
        limit=limit,
    )
    if not rows:
        raise ValueError("没有可导出的 ATE 报告")

    buf = BytesIO()
    used_names: set[str] = set()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for row in rows:
            report = get_ate_report(db, int(row.id))
            raw_name = ate_report_xlsx_filename(report)
            name = raw_name
            if name in used_names:
                stem = raw_name.rsplit(".", 1)[0]
                name = f"{stem}_{row.id}.xlsx"
            used_names.add(name)
            zf.writestr(name, build_ate_report_xlsx(report))

    pn = (purchase_no or "").strip() or (rows[0].purchase_no or "ATE")
    return buf.getvalue(), ate_reports_zip_filename(pn)
