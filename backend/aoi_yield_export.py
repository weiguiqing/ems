"""SMT AOI 良率统计表导出（对齐现场《SMT AOI良率统计表》三页模板）。"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, Side
from sqlalchemy.orm import Session

from models import AoiBoardResult, LaserBatch, SrmOrder

TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "SMT_AOI良率统计表.xlsx"

# 机台 remark 后缀数字 → 模板不良类型（可按现场校准）
# 例：U53_1 → 缺件；C360_12 → 少锡；F1_62 → 其它
SMT_AOI_DEFECT_CODE_ZH: dict[str, str] = {
    "1": "缺件",
    "2": "错件",
    "4": "反向",
    "6": "反贴",
    "12": "少锡",
    "13": "连锡",
    "17": "立碑",
    "62": "其它",
}

# 日报不良清单：有「数量 + 位号」双列的类型（与模板表头顺序一致）
_PAIR_TYPES = (
    "缺件",
    "错件",
    "反向",
    "偏移",
    "反贴",
    "立碑",
    "少锡",
    "连锡",
    "翘脚",
    "假焊",
)
# 仅数量列（位号并入「其它」或本列文字）
_COUNT_ONLY_TYPES = ("空焊", "浮高", "破损", "多件", "锡珠", "其它")

_YIELD_TARGET = 0.99


def _thin_border() -> Border:
    side = Side(style="thin", color="000000")
    return Border(left=side, right=side, top=side, bottom=side)


def _shift_of(dt: Optional[datetime]) -> str:
    if not dt:
        return ""
    h = dt.hour
    return "白班" if 8 <= h < 20 else "晚班"


def _normalize_line(line_name: str = "", site_no: str = "") -> str:
    raw = (line_name or site_no or "").strip()
    if not raw:
        return ""
    # HZJLC/SMT-L02 → SMT-L02
    if "/" in raw:
        raw = raw.split("/")[-1]
    return raw


def _is_fail(result: Optional[str], ori: Optional[str] = None) -> bool:
    for v in (result, ori):
        t = (v or "").strip().upper()
        if t in ("FAIL", "FALL", "NG"):
            return True
    return False


def _final_fail(result: Optional[str]) -> bool:
    t = (result or "").strip().upper()
    return t in ("FAIL", "FALL", "NG")


def parse_aoi_defect_tokens(remark: str = "") -> list[tuple[str, str]]:
    """解析 remark → [(不良类型中文, 位号), ...]。

    支持机台原码 U53_1 / 展示态 U53(1) / 英文现象名。
    """
    text = (remark or "").strip()
    if not text:
        return []
    out: list[tuple[str, str]] = []
    for part in re.split(r"[,;，；\|、]\s*", text):
        p = part.strip()
        if not p:
            continue
        m = re.match(r"^([A-Za-z]+[0-9A-Za-z]*?)_(\d+)$", p)
        if not m:
            m = re.match(r"^([A-Za-z]+[0-9A-Za-z]*?)\((\d+)\)$", p)
        if m:
            ref, code = m.group(1), m.group(2)
            kind = SMT_AOI_DEFECT_CODE_ZH.get(code, f"其它({code})")
            out.append((kind, ref))
            continue
        # 英文现象
        low = p.lower()
        mapped = None
        for key, zh in (
            ("missing", "缺件"),
            ("wrong", "错件"),
            ("polarity", "反向"),
            ("reverse", "反向"),
            ("skew", "偏移"),
            ("offset", "偏移"),
            ("tombstone", "立碑"),
            ("bridge", "连锡"),
            ("insufficient", "少锡"),
            ("lift", "翘脚"),
        ):
            if key in low:
                mapped = zh
                break
        out.append((mapped or "其它", p))
    return out


def format_aoi_defect_phenomena(remark: str = "") -> str:
    """机台 remark → 不良现象中文摘要，如「反向、连锡」。"""
    tokens = parse_aoi_defect_tokens(remark)
    if not tokens:
        return ""
    seen: list[str] = []
    for kind, _ref in tokens:
        k = (kind or "").strip()
        if k and k not in seen:
            seen.append(k)
    return "、".join(seen)


def format_aoi_defect_pairs(remark: str = "") -> str:
    """机台 remark → 位号+现象配对，如「U8 连锡；U6 反向」。"""
    tokens = parse_aoi_defect_tokens(remark)
    if not tokens:
        return ""
    parts: list[str] = []
    for kind, ref in tokens:
        r = (ref or "").strip()
        k = (kind or "").strip()
        if r and k:
            parts.append(f"{r} {k}")
        elif r:
            parts.append(r)
        elif k:
            parts.append(k)
    return "；".join(parts)


def format_aoi_defect_items(remark: str = "") -> list[dict[str, str]]:
    """机台 remark → [{refdes, part_type, phenomenon}, ...]。"""
    tokens = parse_aoi_defect_tokens(remark)
    if not tokens:
        return []
    items: list[dict[str, str]] = []
    for kind, ref in tokens:
        items.append(
            {
                "refdes": (ref or "").strip(),
                "part_type": "",
                "phenomenon": (kind or "").strip(),
            }
        )
    return items


def format_aoi_defect_refdes(remark: str = "") -> str:
    """机台 remark → 不良位号列表，如「U105,U103,Q129」。"""
    tokens = parse_aoi_defect_tokens(remark)
    if not tokens:
        return ""
    seen: list[str] = []
    for _kind, ref in tokens:
        r = (ref or "").strip()
        if r and r not in seen:
            seen.append(r)
    return ",".join(seen)


def _load_boards(db: Session, purchase_no: str) -> list[AoiBoardResult]:
    pn = (purchase_no or "").strip()
    if not pn:
        return []
    return (
        db.query(AoiBoardResult)
        .filter(AoiBoardResult.purchase_no == pn)
        .order_by(AoiBoardResult.tested_at.asc(), AoiBoardResult.id.asc())
        .all()
    )


def _batch_qty(db: Session, purchase_no: str, model_code: str = "") -> float:
    pn = (purchase_no or "").strip()
    mk = (model_code or "").strip()
    q = db.query(SrmOrder).filter(SrmOrder.purchase_no == pn)
    if mk:
        rows = q.filter(SrmOrder.product_goods_no == mk).all()
        if rows:
            return float(sum(float(r.batch_pur_qty or 0) for r in rows))
    rows = q.all()
    if rows:
        return float(sum(float(r.batch_pur_qty or 0) for r in rows))
    bq = db.query(LaserBatch).filter(LaserBatch.purchase_no == pn)
    if mk:
        bq = bq.filter(LaserBatch.model_code == mk)
    batches = bq.all()
    if batches:
        return float(sum(float(b.order_qty or 0) for b in batches))
    return 0.0


def _board_defect_text(row: AoiBoardResult) -> str:
    return (
        (getattr(row, "defect_detail", None) or "").strip()
        or (getattr(row, "aoi_remark", None) or "").strip()
        or (getattr(row, "defect_summary", None) or "").strip()
    )


def build_aoi_yield_workbook(db: Session, purchase_no: str) -> bytes:
    pn = (purchase_no or "").strip()
    boards = _load_boards(db, pn)

    # --- 按机型汇总（以工单方式统计）---
    by_model: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"test": 0, "fail": 0, "points": []}
    )
    # --- 日报：日期+班次+线别+机型 ---
    daily: dict[tuple, dict[str, Any]] = {}
    # --- 合格率：日期+线体 ---
    yield_map: dict[tuple, dict[str, Any]] = defaultdict(lambda: {"test": 0, "fail": 0})

    for row in boards:
        model = (row.model_code or "").strip() or "未知机型"
        line = _normalize_line(row.line_name or "", row.site_no or "")
        tested = row.tested_at
        day = tested.strftime("%Y-%m-%d") if tested else ""
        shift = _shift_of(tested)
        final_ng = _final_fail(row.result)
        # 日报不良：终判 FAIL，或有位号的原始 FAIL（复判 PASS 仍保留现象）
        has_defect = bool(_board_defect_text(row)) or _is_fail(row.result, row.ori_result)

        by_model[model]["test"] += 1
        if final_ng:
            by_model[model]["fail"] += 1
        if row.point_qty:
            by_model[model]["points"].append(int(row.point_qty))

        if day:
            ykey = (day, line or "未标识线体")
            yield_map[ykey]["test"] += 1
            if final_ng:
                yield_map[ykey]["fail"] += 1

        if not day:
            continue
        dkey = (day, shift, line, model)
        if dkey not in daily:
            daily[dkey] = {
                "test": 0,
                "fail": 0,
                "points": [],
                "type_count": defaultdict(int),
                "type_refs": defaultdict(list),
            }
        slot = daily[dkey]
        slot["test"] += 1
        if final_ng:
            slot["fail"] += 1
        if row.point_qty:
            slot["points"].append(int(row.point_qty))
        if has_defect:
            tokens = parse_aoi_defect_tokens(_board_defect_text(row))
            if not tokens and _is_fail(row.result, row.ori_result):
                tokens = [("其它", "")]
            for kind, ref in tokens:
                slot["type_count"][kind] += 1
                if ref:
                    slot["type_refs"][kind].append(ref)

    # 打开模板或新建
    if TEMPLATE_PATH.exists():
        wb = load_workbook(TEMPLATE_PATH)
        # 清掉图表/多余页干扰（模板含图可能告警，忽略）
        for name in list(wb.sheetnames):
            if name not in ("以工单方式统计", "日报不良清单", "合格率统计"):
                try:
                    del wb[name]
                except Exception:
                    pass
    else:
        wb = Workbook()

    thin = _thin_border()
    header_font = Font(bold=True)

    # ===== 以工单方式统计 =====
    if "以工单方式统计" in wb.sheetnames:
        ws1 = wb["以工单方式统计"]
    else:
        ws1 = wb.active
        ws1.title = "以工单方式统计"
    # 保留标题行，清空数据区
    if ws1.max_row < 2:
        ws1["A1"] = "SMT AOI良率统计表"
        for i, h in enumerate(["机型", "工单", "批量数量", "测试数量", "不良数量", "不良率"], 1):
            ws1.cell(2, i, h)
    for r in range(3, max(ws1.max_row, 3) + 1):
        for c in range(1, 7):
            ws1.cell(r, c).value = None
    r = 3
    for model, st in sorted(by_model.items(), key=lambda x: x[0]):
        batch = _batch_qty(db, pn, model)
        test_n = int(st["test"])
        fail_n = int(st["fail"])
        rate = (fail_n / test_n) if test_n else 0.0
        vals = [model, pn, batch or None, test_n, fail_n, rate]
        for c, v in enumerate(vals, 1):
            cell = ws1.cell(r, c, v)
            cell.border = thin
            if c == 6 and test_n:
                cell.number_format = "0.00%"
        r += 1
    if r == 3:
        # 无数据也留一行工单
        ws1.cell(3, 1, "")
        ws1.cell(3, 2, pn)
        for c in range(1, 7):
            ws1.cell(3, c).border = thin

    # ===== 日报不良清单 =====
    if "日报不良清单" in wb.sheetnames:
        ws2 = wb["日报不良清单"]
    else:
        ws2 = wb.create_sheet("日报不良清单")
    headers2 = [
        "日期",
        "班次",
        "线别",
        "产品型号",
        "单板点数",
        "工单总数",
        "生产数",
        "不良数",
        "DPPM",
        "缺件",
        "位号",
        "错件",
        "位号",
        "反向",
        "位号",
        "偏移",
        "位号",
        "反贴",
        "位号",
        "立碑",
        "位号",
        "少锡",
        "位号",
        "连锡",
        "位号",
        "空焊",
        "浮高",
        "破损",
        "翘脚",
        "位号",
        "假焊",
        "位号",
        "多件",
        "锡珠",
        "其它",
    ]
    ws2["A1"] = "SMT AOI不良统计"
    for i, h in enumerate(headers2, 1):
        cell = ws2.cell(2, i, h)
        cell.font = header_font
        cell.border = thin
        cell.alignment = Alignment(wrap_text=True, horizontal="center")
    for r in range(3, max(ws2.max_row, 3) + 1):
        for c in range(1, len(headers2) + 1):
            ws2.cell(r, c).value = None

    def _refs(slot: dict, kind: str) -> str:
        refs = slot["type_refs"].get(kind) or []
        # 去重保序
        seen = set()
        out = []
        for x in refs:
            if x and x not in seen:
                seen.add(x)
                out.append(x)
        return "、".join(out)

    r = 3
    for (day, shift, line, model) in sorted(daily.keys()):
        slot = daily[(day, shift, line, model)]
        test_n = int(slot["test"])
        fail_n = int(slot["fail"])
        pts = slot["points"]
        avg_pts = round(sum(pts) / len(pts), 1) if pts else None
        batch = _batch_qty(db, pn, model)
        dppm = round(fail_n / test_n * 1_000_000, 2) if test_n else None
        row_vals: list[Any] = [
            day,
            shift,
            line,
            model,
            avg_pts,
            batch or None,
            test_n,
            fail_n,
            dppm,
        ]
        # 双列类型
        for kind in (
            "缺件",
            "错件",
            "反向",
            "偏移",
            "反贴",
            "立碑",
            "少锡",
            "连锡",
        ):
            cnt = int(slot["type_count"].get(kind) or 0)
            row_vals.append(cnt or None)
            row_vals.append(_refs(slot, kind) or None)
        # 空焊 浮高 破损（仅数量）
        for kind in ("空焊", "浮高", "破损"):
            cnt = int(slot["type_count"].get(kind) or 0)
            row_vals.append(cnt or None)
        # 翘脚 + 位号
        row_vals.append(int(slot["type_count"].get("翘脚") or 0) or None)
        row_vals.append(_refs(slot, "翘脚") or None)
        # 假焊 + 位号
        row_vals.append(int(slot["type_count"].get("假焊") or 0) or None)
        row_vals.append(_refs(slot, "假焊") or None)
        # 多件 锡珠
        for kind in ("多件", "锡珠"):
            cnt = int(slot["type_count"].get(kind) or 0)
            row_vals.append(cnt or None)
        # 其它：数量用计数，位号拼进单元格
        other_n = int(slot["type_count"].get("其它") or 0)
        other_refs = _refs(slot, "其它")
        if other_refs:
            row_vals.append(f"{other_n}:{other_refs}" if other_n else other_refs)
        else:
            row_vals.append(other_n or None)

        for c, v in enumerate(row_vals, 1):
            cell = ws2.cell(r, c, v)
            cell.border = thin
        r += 1

    # ===== 合格率统计（重建工作表，避开模板合并单元格/图表）=====
    if "合格率统计" in wb.sheetnames:
        del wb["合格率统计"]
    ws3 = wb.create_sheet("合格率统计")
    ws3["A2"] = "SMT AOI合格率统计"
    ws3["A3"] = f"工单 {pn}"
    for i, h in enumerate(["日期", "线体", "测试数量", "不良数", "合格率", "目标值"], 1):
        cell = ws3.cell(4, i, h)
        cell.font = header_font
        cell.border = thin
    r = 5
    for (day, line) in sorted(yield_map.keys()):
        st = yield_map[(day, line)]
        test_n = int(st["test"])
        fail_n = int(st["fail"])
        pass_rate = ((test_n - fail_n) / test_n) if test_n else None
        vals = [day, line, test_n, fail_n, pass_rate, _YIELD_TARGET]
        for c, v in enumerate(vals, 1):
            cell = ws3.cell(r, c, v)
            cell.border = thin
            if c in (5, 6) and isinstance(v, float):
                cell.number_format = "0.00%"
        r += 1

    # 日报页也可能有标题合并，写表头前解除以免后续扩展冲突
    if "日报不良清单" in wb.sheetnames:
        try:
            wb["日报不良清单"].unmerge_cells("A1:AI1")
            wb["日报不良清单"].merge_cells("A1:AI1")
        except Exception:
            pass

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def aoi_yield_export_filename(purchase_no: str) -> str:
    pn = (purchase_no or "AOI").strip() or "AOI"
    safe = re.sub(r'[\\/:*?"<>|]+', "_", pn)
    return f"SMT_AOI良率统计表_{safe}.xlsx"


def content_disposition_attachment(filename: str) -> str:
    """兼容中文文件名的 Content-Disposition。"""
    ascii_name = re.sub(r"[^\x20-\x7E]", "_", filename) or "export.xlsx"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"
