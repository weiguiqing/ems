"""BOM 导入：整表扫描物料明细，按列名别名猜测，并套用客户已记住的列对应。"""
from __future__ import annotations

import hashlib
import json
import re
from io import BytesIO
from pathlib import Path
from typing import Any, Optional

from openpyxl import Workbook, load_workbook

FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "code": (
        "物料编码",
        "物料编号",
        "物料代码",
        "物料代号",
        "存货编码",
        "货品编号",
        "元件品号",
        "元件料号",
        "子项物料编码",
        "子物料编码",
        "子件品号",
        "子件编码",
        "组件品号",
        "零件编码",
        "零件号",
        "物料号",
        "料号",
        "PartNo",
        "Part Number",
        "Item Number",
    ),
    "name": ("物料名称", "元件品名", "物料描述", "品名", "名称", "描述"),
    "spec": ("型号规格", "型号/规格", "规格型号", "元件规格", "主件规格", "规格", "型号"),
    "qty": (
        "单位组成用量",
        "组成用量",
        "单位用量",
        "单机用量",
        "单台用量",
        "基本用量",
        "需求数量",
        "用量:分子",
        "用量分子",
        "单耗",
        "定额",
        "使用量",
        "用量",
        "数量",
        "QTY",
        "Qty",
    ),
    "position": ("插件位置", "装配位置", "位置号", "位号", "参考标识", "Designator"),
    "unit": ("单位",),
    "seq": ("序号", "项次"),
}

HEADER_WORDS = {
    "序号",
    "料号",
    "物料编码",
    "物料编号",
    "物料名称",
    "品名",
    "描述",
    "规格",
    "型号/规格",
    "型号规格",
    "用量",
    "数量",
    "单位",
    "位号",
    "位置号",
    "备注",
    "合计",
    "小计",
}


def _norm(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).replace("\ufeff", "").replace("\u200b", "")
    return re.sub(r"\s+", "", text.strip())


def _show(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = str(value).strip()
    return text


def _header_sig(names: list[str]) -> str:
    raw = "|".join(n for n in names if n)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def read_workbook_sheets(path: Path) -> list[tuple[str, list[list]]]:
    suffix = path.suffix.lower()
    if suffix == ".xls":
        import xlrd

        book = xlrd.open_workbook(str(path))
        return [
            (book.sheet_by_index(i).name, [[book.sheet_by_index(i).cell_value(r, c) for c in range(book.sheet_by_index(i).ncols)] for r in range(book.sheet_by_index(i).nrows)])
            for i in range(book.nsheets)
        ]
    sheets: list[tuple[str, list[list]]] = []
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            sheets.append((ws.title, [list(row) for row in ws.iter_rows(values_only=True)]))
    finally:
        wb.close()
    return sheets


def _match_alias(header: str, aliases: tuple[str, ...]) -> bool:
    if not header:
        return False
    for alias in sorted(aliases, key=len, reverse=True):
        key = _norm(alias)
        if not key:
            continue
        if header == key or key in header:
            return True
    return False


def guess_mapping(names: list[str]) -> dict[str, int]:
    """列名 -> 字段下标。编码和用量必须都命中才算一张物料表。"""
    used: set[int] = set()
    out: dict[str, int] = {}
    for field, aliases in FIELD_ALIASES.items():
        hit = None
        for idx, name in enumerate(names):
            if idx in used:
                continue
            if _match_alias(name, aliases):
                hit = idx
                break
        if hit is not None:
            used.add(hit)
            out[field] = hit
    if "code" not in out or "qty" not in out:
        return {}
    return out


def _row_names(row: list, nxt: Optional[list] = None) -> list[str]:
    width = max(len(row or []), len(nxt or []))
    names: list[str] = []
    for i in range(width):
        a = _norm(row[i]) if row and i < len(row) else ""
        b = _norm(nxt[i]) if nxt and i < len(nxt) else ""
        names.append(a + b if nxt is not None else a)
    return names


def _cell_code(value: Any) -> str:
    text = _show(value)
    if not text or _norm(text) in HEADER_WORDS:
        return ""
    if len(text) > 64:
        return ""
    return text


def _cell_qty(value: Any) -> float:
    if value is None or value == "":
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "").replace("，", "")
    if not text:
        return 0.0
    try:
        return float(text)
    except ValueError:
        pass
    # 1PCS / 1 pcs / 用量=2 / 1/1
    m = re.search(r"(-?\d+(?:\.\d+)?)\s*/\s*(-?\d+(?:\.\d+)?)", text)
    if m:
        den = float(m.group(2))
        return float(m.group(1)) / den if den else 0.0
    m = re.search(r"-?\d+(?:\.\d+)?", text)
    if m:
        try:
            return float(m.group(0))
        except ValueError:
            return 0.0
    return 0.0


def _header_quality(names: list[str]) -> int:
    """表头干净程度：纯表头词加分，标题/元数据串减分。"""
    score = 0
    for name in names:
        n = _norm(name)
        if not n:
            continue
        if n in HEADER_WORDS or any(_norm(w) == n for w in HEADER_WORDS):
            score += 3
            continue
        if any(_match_alias(n, aliases) for aliases in FIELD_ALIASES.values()):
            score += 2
        if ":" in name or "：" in name or len(n) > 18:
            score -= 2
    return score


def _parse_lines(rows: list[list], start: int, mapping: dict[str, int]) -> list[dict]:
    lines: list[dict] = []
    idx_code = mapping["code"]
    idx_qty = mapping["qty"]
    for row in rows[start:]:
        if not row:
            continue
        code = _cell_code(row[idx_code] if idx_code < len(row) else None)
        if not code:
            continue
        qty = _cell_qty(row[idx_qty] if idx_qty < len(row) else None)
        if qty <= 0:
            continue
        def pick(field: str) -> str:
            idx = mapping.get(field)
            if idx is None or idx < 0 or idx >= len(row):
                return ""
            return _show(row[idx])

        name = pick("name")
        if (pick("seq") or "").strip() in {"*", "＊"} or name.upper() == "PCBA":
            continue
        lines.append(
            {
                "seq": pick("seq") or str(len(lines) + 1),
                "material_code": code,
                "material_name": name,
                "spec": pick("spec"),
                "unit": pick("unit") or "PCS",
                "qty_per": qty,
                "position": pick("position"),
                "remark": "",
            }
        )
        if len(lines) >= 2000:
            break
    return lines


def _title_meta(rows: list[list], header_idx: int) -> dict[str, str]:
    blob_parts: list[str] = []
    for row in rows[: max(header_idx, 0)]:
        for cell in row or []:
            text = _show(cell)
            if text:
                blob_parts.append(text)
    blob = " ".join(blob_parts)
    meta: dict[str, str] = {}
    for key, pat in {
        "customer_name": r"客户名称[：:\s]*([^\s]+)",
        "product_model": r"产品型号[：:\s]*([^\s]+)",
        "model_code": r"成品编码[：:\s]*([0-9A-Za-z\-]+)",
    }.items():
        m = re.search(pat, blob)
        if m:
            meta[key] = m.group(1).strip()
    return meta


def _shown_columns(rows: list[list], idx: int, offset: int, names: list[str]) -> list[str]:
    width = max(len(rows[idx] or []), len(rows[idx + offset] or []) if offset else 0)
    shown: list[str] = []
    for i in range(width):
        a = _show(rows[idx][i]) if i < len(rows[idx] or []) else ""
        b = ""
        if offset and idx + 1 < len(rows) and i < len(rows[idx + 1] or []):
            b = _show(rows[idx + 1][i])
        shown.append((a + b).strip() or names[i])
    return shown


def _candidate_result(
    *,
    sheet_name: str,
    rows: list[list],
    idx: int,
    offset: int,
    shown: list[str],
    mapping: dict[str, int],
    source: str,
    lines: list[dict],
) -> dict:
    meta = _title_meta(rows, idx)
    columns = [{"index": i, "name": shown[i] or f"列{i + 1}"} for i in range(len(shown)) if shown[i]]
    return {
        "found": bool(lines),
        "sheet": sheet_name,
        "header_index": idx,
        "header_span": offset + 1,
        "columns": columns,
        "mapping": {k: v for k, v in mapping.items()},
        "mapping_source": source,
        "header_sig": _header_sig([_norm(n) for n in shown]),
        "header_names": [_norm(n) for n in shown],
        "line_count": len(lines),
        "preview": lines[:12],
        "lines": lines,
        "model_code": meta.get("model_code") or "",
        "model_name": meta.get("product_model") or "",
        "customer_name": meta.get("customer_name") or "",
        "header_quality": _header_quality([_norm(n) for n in shown]),
    }


def detect_material_table(path: Path, saved_map: Optional[dict[str, str]] = None) -> dict:
    """在全部工作表里找物料明细。saved_map 是字段名 -> 表头原文。"""
    sheets = read_workbook_sheets(path)
    best: Optional[dict] = None
    best_empty: Optional[dict] = None  # 表头能对上但明细行为空
    best_header_only: Optional[dict] = None  # 仅像表头，供手工选列
    for sheet_name, rows in sheets:
        limit = min(len(rows), 800)
        for idx in range(limit):
            candidates = [_row_names(rows[idx])]
            if idx + 1 < len(rows):
                candidates.append(_row_names(rows[idx], rows[idx + 1]))
            for offset, names in enumerate(candidates):
                shown = _shown_columns(rows, idx, offset, names)
                norms = [_norm(n) for n in shown]
                quality = _header_quality(norms)
                mapping = _mapping_from_saved(shown, saved_map) if saved_map else {}
                source = "saved" if mapping else "guess"
                if not mapping:
                    mapping = guess_mapping(norms)
                    source = "guess"
                if mapping:
                    start = idx + 1 + offset
                    lines = _parse_lines(rows, start, mapping)
                    cand = _candidate_result(
                        sheet_name=sheet_name,
                        rows=rows,
                        idx=idx,
                        offset=offset,
                        shown=shown,
                        mapping=mapping,
                        source=source,
                        lines=lines,
                    )
                    if lines:
                        better = False
                        if not best:
                            better = True
                        else:
                            if len(lines) > int(best["line_count"]):
                                better = True
                            elif len(lines) == int(best["line_count"]) and quality > int(best.get("header_quality") or 0):
                                better = True
                        if better:
                            best = cand
                    else:
                        if not best_empty or quality > int(best_empty.get("header_quality") or 0):
                            best_empty = cand
                    continue
                # 没自动对上编码+用量，但行看起来像表头 → 留给手工选列
                if quality < 4:
                    continue
                stub = _candidate_result(
                    sheet_name=sheet_name,
                    rows=rows,
                    idx=idx,
                    offset=offset,
                    shown=shown,
                    mapping={},
                    source="manual",
                    lines=[],
                )
                stub["found"] = False
                stub["need_template"] = False
                stub["allow_manual"] = True
                stub["message"] = "已找到疑似表头，但自动对不上「物料编码+用量」。请在下方选列后再点识别预览。"
                if not best_header_only or quality > int(best_header_only.get("header_quality") or 0):
                    best_header_only = stub
    if best:
        return best
    if best_empty:
        best_empty["found"] = False
        best_empty["need_template"] = False
        best_empty["allow_manual"] = True
        best_empty["message"] = (
            "表头疑似已对上，但明细里没有读到有效用量（编码+用量>0）。"
            "请改下方列对应后重试，或下载模板填写后再导入。"
        )
        return best_empty
    if best_header_only:
        return best_header_only
    return {
        "found": False,
        "need_template": True,
        "allow_manual": False,
        "message": "这份文件里没有找到物料明细（需要能对上物料编码和用量）。请下载模板填写后再导入。",
        "columns": [],
        "mapping": {},
        "preview": [],
        "line_count": 0,
        "lines": [],
    }


def _mapping_from_saved(shown: list[str], saved_map: dict[str, str]) -> dict[str, int]:
    norms = [_norm(n) for n in shown]
    out: dict[str, int] = {}
    for field, header in saved_map.items():
        key = _norm(header)
        if not key:
            continue
        if key in norms:
            out[field] = norms.index(key)
    if "code" in out and "qty" in out:
        return out
    return {}


def apply_index_mapping(path: Path, sheet: str, header_index: int, header_span: int, mapping: dict[str, int]) -> dict:
    sheets = dict(read_workbook_sheets(path))
    rows = sheets.get(sheet)
    if rows is None and sheets:
        rows = next(iter(sheets.values()))
        sheet = next(iter(sheets))
    if not rows:
        raise ValueError("Excel 里没有可读取的工作表")
    if "code" not in mapping or "qty" not in mapping:
        raise ValueError("请指定物料编码列和用量列")
    clean = {k: int(v) for k, v in mapping.items() if v is not None and int(v) >= 0}
    start = int(header_index) + max(int(header_span or 1), 1)
    lines = _parse_lines(rows, start, clean)
    width = max((len(r or []) for r in rows[int(header_index) : int(header_index) + 2]), default=0)
    names = _row_names(rows[int(header_index)], rows[int(header_index) + 1] if int(header_span or 1) > 1 and int(header_index) + 1 < len(rows) else None)
    base = rows[int(header_index)]
    nxt = rows[int(header_index) + 1] if int(header_span or 1) > 1 and int(header_index) + 1 < len(rows) else None
    columns = []
    for i in range(max(width, len(base or []))):
        a = _show(base[i]) if base and i < len(base) else ""
        b = _show(nxt[i]) if nxt and i < len(nxt) else ""
        label = (a + b).strip() or (names[i] if i < len(names) else "") or f"列{i + 1}"
        columns.append({"index": i, "name": label})
    meta = _title_meta(rows, int(header_index))
    out = {
        "found": bool(lines),
        "sheet": sheet,
        "header_index": int(header_index),
        "header_span": int(header_span or 1),
        "mapping": clean,
        "mapping_source": "manual",
        "header_sig": _header_sig([_norm(n) for n in names]),
        "header_names": names,
        "line_count": len(lines),
        "preview": lines[:12],
        "lines": lines,
        "model_code": meta.get("model_code") or "",
        "model_name": meta.get("product_model") or "",
        "customer_name": meta.get("customer_name") or "",
        "columns": columns,
        "allow_manual": True,
        "need_template": False,
    }
    if not lines:
        out["message"] = "按当前列对应没有读到物料明细（需有物料编码且用量>0），请改列后再预览"
    return out


def build_template(kind: str) -> bytes:
    title = "组装BOM导入模板" if kind == "assembly" else "单板BOM导入模板"
    wb = Workbook()
    ws = wb.active
    ws.title = "BOM"
    ws["A1"] = "成品编码"
    ws["C1"] = "成品名称"
    ws["E1"] = "客户名称"
    ws["A2"] = title
    headers = ["序号", "物料编码", "物料名称", "规格", "单位", "用量", "位号", "备注"]
    for col, name in enumerate(headers, 1):
        ws.cell(3, col, name)
    ws.cell(4, 1, 1)
    ws.cell(4, 2, "示例料号")
    ws.cell(4, 3, "示例名称")
    ws.cell(4, 4, "示例规格")
    ws.cell(4, 5, "PCS")
    ws.cell(4, 6, 1)
    ws.cell(4, 7, "R1")
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def mapping_names(columns: list[dict], mapping: dict[str, int]) -> dict[str, str]:
    by_idx = {int(c["index"]): c["name"] for c in columns}
    return {field: by_idx.get(int(idx), "") for field, idx in mapping.items() if int(idx) >= 0 and by_idx.get(int(idx))}


def public_preview(result: dict) -> dict:
    data = dict(result)
    data.pop("lines", None)
    data.pop("header_names", None)
    return data
