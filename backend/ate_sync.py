"""ATE 测试报告同步：共享目录 Excel/欧力克斯 txt → 生产进度 ATE 工序。

Excel 表头：工单号/治具号/序列号/测试结果/料号/测试程序/开始时间/结束时间/测试人员/测试耗时
欧力克斯 txt：序号/条码/测试内容说明/测量值/下限值/上限值/结果 + 页脚测试结果/测试人员/测试时间/型号
"""
from __future__ import annotations

import io
import json
import logging
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, BinaryIO, Optional

from openpyxl import load_workbook
from sqlalchemy import func
from sqlalchemy.orm import Session

from config import load_config
from models import (
    AteBoardResult,
    AteSyncFile,
    ProductionBarcode,
    ProductionOrder,
    SrmOrder,
)

logger = logging.getLogger(__name__)

LABEL_MAP = {
    "工单号": "work_order_no",
    "治具号": "fixture_no",
    "序列号": "barcode",
    "测试结果": "result",
    "料号": "part_no",
    "测试程序": "program_name",
    "开始时间": "started_at",
    "结束时间": "ended_at",
    "测试人员": "operator",
    "测试耗时": "duration",
}

HEADER_KEYS = ("序号", "内容", "下限", "测量", "上限", "结果")

# 共享盘根下一级产品目录名（完整长名，如 FR01-2S-2.2BDRV1 V100）
_ATE_ROOT_MARKERS = ("ATE测试报告", "ate测试报告", "ATETEST")
_ATE_RESULT_DIRS = {"pass", "fail", "ng", "ok"}


def ate_source_folder(source_file: str | None) -> str | None:
    """从源文件完整路径取出产品文件夹完整名称（ATE测试报告下一级）。"""
    raw = (source_file or "").strip()
    if not raw:
        return None
    parts = [p for p in raw.replace("/", "\\").split("\\") if p]
    if not parts:
        return None
    for i, part in enumerate(parts):
        low = part.lower().replace(" ", "")
        if part in _ATE_ROOT_MARKERS or low in ("ate测试报告", "atetestreports", "atetestreport"):
            if i + 1 < len(parts):
                nxt = parts[i + 1]
                # 跳过误落在根下的日期/结果目录
                if nxt and nxt.lower() not in _ATE_RESULT_DIRS and "年" not in nxt:
                    return nxt
                if i + 2 < len(parts):
                    return parts[i + 2]
        if "ate" in low and ("报告" in part or "report" in low):
            if i + 1 < len(parts):
                return parts[i + 1]
    # 回退：…/<产品文件夹>/<年月>/<Pass|Fail>/<文件>
    body = parts[:-1]
    if body and body[-1].lower() in _ATE_RESULT_DIRS:
        body = body[:-1]
    if body and ("年" in body[-1] or re.match(r"^20\d{2}", body[-1])):
        body = body[:-1]
    return body[-1] if body else None


def _norm_result(raw: Any) -> str:
    s = str(raw or "").strip().upper()
    # 欧力克斯 txt：通过/不通过；页脚 OK/NG
    if s in ("PASS", "OK", "合格", "通过", "PASSSED", "PASSED"):
        return "PASS"
    if s in ("FAIL", "FALL", "NG", "不合格", "失败", "不通过", "FAILLED", "FAILED"):
        return "FAIL"
    if not s:
        return "UNKNOWN"
    return s


def _decode_ate_text(raw: bytes) -> str:
    for enc in ("gbk", "gb18030", "utf-8-sig", "utf-8"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("gbk", errors="replace")


def _ate_sync_key(rel_or_name: str) -> str:
    """ate_sync_files.filename 最长 256；过长则截断并附哈希。"""
    import hashlib

    s = (rel_or_name or "").replace("\\", "/").strip()
    if len(s) <= 240:
        return s
    h = hashlib.sha1(s.encode("utf-8")).hexdigest()[:16]
    return s[:200] + "~" + h


def parse_ate_txt(
    stream: BinaryIO | bytes,
    *,
    source_name: str = "",
    source_path: str = "",
) -> dict[str, Any]:
    """解析欧力克斯 ATE 文本报告（Pass/Fail 目录下 .txt）。

    行格式示例：
      序号:14;条码:99.05.0060.260700010;测试内容说明:...;测量值:...;下限值:...;上限值:...;结果:通过;
    页脚：
      测试结果:OK;测试人员:...;测试时间:20261010153044#1;型号:ATE100;
    """
    data = stream if isinstance(stream, (bytes, bytearray)) else stream.read()
    text = _decode_ate_text(bytes(data))
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    # 内容说明偶发换行，拼回完整「序号:/步骤:…」/「测试结果:…」记录
    _rec_prefixes = ("序号:", "步骤:", "测试结果:")
    lines: list[str] = []
    for line in text.split("\n"):
        s = line.strip()
        if not s:
            continue
        if s.startswith(_rec_prefixes) or not lines:
            lines.append(s)
        else:
            lines[-1] = lines[-1] + s

    items: list[dict[str, Any]] = []
    meta: dict[str, Any] = {}
    for line in lines:
        parts = [p.strip() for p in line.split(";") if p.strip()]
        kv: dict[str, str] = {}
        for p in parts:
            if ":" not in p:
                continue
            k, v = p.split(":", 1)
            kv[k.strip()] = v.strip()
        if not kv:
            continue
        if "测试结果" in kv:
            meta["result"] = _norm_result(kv.get("测试结果"))
            if kv.get("测试人员"):
                meta["operator"] = kv["测试人员"]
            if kv.get("型号"):
                meta["program_name"] = kv["型号"]
            ts_raw = (kv.get("测试时间") or "").split("#", 1)[0].strip()
            if len(ts_raw) >= 14 and ts_raw[:14].isdigit():
                try:
                    meta["tested_at"] = datetime.strptime(ts_raw[:14], "%Y%m%d%H%M%S")
                    meta["ended_at"] = meta["tested_at"]
                except ValueError:
                    pass
            continue
        if "条码" in kv or "序号" in kv or "步骤" in kv:
            bc = (kv.get("条码") or "").strip()
            if bc:
                meta["barcode"] = bc
            items.append(
                {
                    "seq": kv.get("序号") or kv.get("步骤") or "",
                    "content": kv.get("测试内容说明")
                    or kv.get("测试项目说明")
                    or "",
                    "lo": kv.get("下限值", ""),
                    "meas": kv.get("测量值", ""),
                    "hi": kv.get("上限值", ""),
                    "result": _norm_result(kv.get("结果", "")),
                    "unit": kv.get("单位", ""),
                }
            )

    barcode = (meta.get("barcode") or "").strip()
    path_hint = (source_path or source_name or "").replace("/", "\\")
    if not barcode and source_name:
        m = re.match(
            r"^(.+?)-(\d{14})(?:#\d+)?\.txt$",
            Path(source_name).name,
            re.I,
        )
        if m:
            barcode = m.group(1).strip()
            meta["barcode"] = barcode
            if not meta.get("tested_at"):
                try:
                    meta["tested_at"] = datetime.strptime(m.group(2), "%Y%m%d%H%M%S")
                    meta["ended_at"] = meta["tested_at"]
                except ValueError:
                    pass

    if not barcode:
        raise ValueError(f"未解析到条码: {source_name or source_path or 'txt'}")

    result = meta.get("result") or "UNKNOWN"
    # 目录名 Pass/Fail 兜底
    path_parts = {p.lower() for p in Path(path_hint).parts} if path_hint else set()
    if result == "UNKNOWN":
        if "fail" in path_parts:
            result = "FAIL"
        elif "pass" in path_parts:
            result = "PASS"
    if result == "UNKNOWN" and items:
        if any(it.get("result") == "FAIL" for it in items):
            result = "FAIL"
        elif all(it.get("result") in ("PASS", "") for it in items):
            result = "PASS"

    return {
        "barcode": barcode,
        "result": result,
        "work_order_no": meta.get("work_order_no") or "",
        "fixture_no": meta.get("fixture_no") or "",
        "part_no": meta.get("part_no") or "",
        "program_name": meta.get("program_name") or "",
        "operator": meta.get("operator") or "",
        "started_at": meta.get("started_at"),
        "ended_at": meta.get("ended_at"),
        "duration": meta.get("duration") or "",
        "tested_at": meta.get("tested_at") or meta.get("ended_at"),
        "items": items,
    }


def parse_ate_file(
    stream: BinaryIO | bytes,
    *,
    source_name: str = "",
    source_path: str = "",
) -> dict[str, Any]:
    name = (source_name or source_path or "").lower()
    if name.endswith(".txt"):
        return parse_ate_txt(stream, source_name=source_name, source_path=source_path or source_name)
    return parse_ate_excel(stream, source_name=source_name)


def _cell_str(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v).strip()


def _parse_dt(raw: Any) -> Optional[datetime]:
    if isinstance(raw, datetime):
        return raw
    s = _cell_str(raw)
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M"):
        try:
            return datetime.strptime(s[:19], fmt)
        except ValueError:
            continue
    return None


def parse_ate_excel(stream: BinaryIO | bytes, *, source_name: str = "") -> dict[str, Any]:
    """解析单份 ATE Excel 测试报告。"""
    data = stream if isinstance(stream, (bytes, bytearray)) else stream.read()
    wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    ws = wb.active
    meta: dict[str, Any] = {}
    items: list[dict[str, Any]] = []
    header_row: Optional[int] = None
    col_map: dict[str, int] = {}

    max_row = ws.max_row or 0
    max_col = min(ws.max_column or 12, 16)
    for r in range(1, min(max_row, 40) + 1):
        for c in range(1, max_col + 1):
            label = _cell_str(ws.cell(r, c).value)
            if label in LABEL_MAP:
                val = ws.cell(r, c + 1).value
                key = LABEL_MAP[label]
                if key in ("started_at", "ended_at"):
                    meta[key] = _parse_dt(val)
                elif key == "result":
                    meta[key] = _norm_result(val)
                else:
                    meta[key] = _cell_str(val)
            # 明细表头
            if label == "序号" and _cell_str(ws.cell(r, c + 1).value).startswith("内容"):
                header_row = r
                for cc in range(c, max_col + 1):
                    h = _cell_str(ws.cell(r, cc).value)
                    if not h:
                        continue
                    if "序号" in h:
                        col_map["seq"] = cc
                    elif h.startswith("内容"):
                        col_map["content"] = cc
                    elif "下限" in h:
                        col_map["lo"] = cc
                    elif "测量" in h:
                        col_map["meas"] = cc
                    elif "上限" in h:
                        col_map["hi"] = cc
                    elif h.startswith("结果") or h == "结果":
                        col_map["result"] = cc
                break
        if header_row:
            break

    if header_row and col_map.get("content"):
        for r in range(header_row + 1, (max_row or header_row) + 1):
            content = _cell_str(ws.cell(r, col_map["content"]).value)
            if not content:
                continue
            item = {
                "seq": _cell_str(ws.cell(r, col_map["seq"]).value) if col_map.get("seq") else "",
                "content": content,
                "lo": _cell_str(ws.cell(r, col_map["lo"]).value) if col_map.get("lo") else "",
                "meas": _cell_str(ws.cell(r, col_map["meas"]).value) if col_map.get("meas") else "",
                "hi": _cell_str(ws.cell(r, col_map["hi"]).value) if col_map.get("hi") else "",
                "result": _norm_result(ws.cell(r, col_map["result"]).value) if col_map.get("result") else "",
            }
            items.append(item)

    wb.close()

    barcode = (meta.get("barcode") or "").strip()
    if not barcode and source_name:
        m = re.search(r"SN[_-]?([A-Za-z0-9]+)", source_name, re.I)
        if m:
            barcode = m.group(1)
            meta["barcode"] = barcode

    if not barcode:
        raise ValueError(f"未解析到序列号: {source_name or 'upload'}")

    result = meta.get("result") or "UNKNOWN"
    tested_at = meta.get("ended_at") or meta.get("started_at")
    return {
        "barcode": barcode,
        "result": result,
        "work_order_no": meta.get("work_order_no") or "",
        "fixture_no": meta.get("fixture_no") or "",
        "part_no": meta.get("part_no") or "",
        "program_name": meta.get("program_name") or "",
        "operator": meta.get("operator") or "",
        "started_at": meta.get("started_at"),
        "ended_at": meta.get("ended_at"),
        "duration": meta.get("duration") or "",
        "tested_at": tested_at,
        "items": items,
    }


def _upsert_result(
    db: Session,
    parsed: dict[str, Any],
    *,
    machine_id: str,
    source_host: str,
    source_file: str,
) -> AteBoardResult:
    bc = (parsed["barcode"] or "").strip()
    row = db.query(AteBoardResult).filter(AteBoardResult.barcode == bc).first()
    if not row:
        row = AteBoardResult(barcode=bc)
        db.add(row)
    row.result = parsed.get("result") or "UNKNOWN"
    # txt 无工单/治具/耗时等时，不要冲掉已挂单或历史 Excel 字段
    if (parsed.get("work_order_no") or "").strip():
        row.work_order_no = (parsed.get("work_order_no") or "").strip()
    if (parsed.get("fixture_no") or "").strip():
        row.fixture_no = (parsed.get("fixture_no") or "").strip()
    if (parsed.get("part_no") or "").strip():
        row.part_no = (parsed.get("part_no") or "").strip()
    if (parsed.get("program_name") or "").strip():
        row.program_name = (parsed.get("program_name") or "").strip()
    if (parsed.get("operator") or "").strip():
        row.operator = (parsed.get("operator") or "").strip()
    if parsed.get("started_at"):
        row.started_at = parsed.get("started_at")
    if parsed.get("ended_at"):
        row.ended_at = parsed.get("ended_at")
    if (parsed.get("duration") or "").strip():
        row.duration = (parsed.get("duration") or "").strip()
    if parsed.get("tested_at"):
        row.tested_at = parsed.get("tested_at")
    row.machine_id = machine_id or None
    row.source_host = source_host or None
    row.source_file = source_file or None
    row.detail_json = json.dumps(parsed.get("items") or [], ensure_ascii=False)
    row.synced_at = datetime.utcnow()
    db.flush()
    return row


def rematch_ate_to_orders(db: Session, *, limit: int = 5000) -> dict[str, int]:
    """把 ATE 结果挂到采购单号 / 加工单号，并补料号（避免一单多机型串数）。

    优先顺序：报告工单号 → 条码打印登记区间 → 生产条码 → 唯一料号。
    已挂单但缺 part_no 的也会按条码打印回填料号。
    """
    from barcode_print_service import (
        extract_seq_from_barcode,
        normalize_barcode,
    )
    from models import BarcodeBindRange

    linked = 0
    via_print = 0
    part_filled = 0
    # 区间只查一次，避免每条 ATE 都全表扫描
    bind_rows = (
        db.query(BarcodeBindRange)
        .filter(BarcodeBindRange.barcode_prefix != "")
        .order_by(BarcodeBindRange.id.desc())
        .limit(20000)
        .all()
    )

    def _find_br(barcode: str):
        bc = normalize_barcode(barcode)
        if not bc:
            return None
        hits = []
        for r in bind_rows:
            seq = extract_seq_from_barcode(bc, r.barcode_prefix, r.seq_width, r.seq_suffix)
            if seq is None:
                continue
            if r.seq_from <= seq <= r.seq_to:
                hits.append(r)
        if not hits:
            return None
        hits.sort(key=lambda x: (len(x.barcode_prefix or ""), x.id), reverse=True)
        return hits[0]

    rows = (
        db.query(AteBoardResult)
        .filter(
            (AteBoardResult.purchase_no.is_(None))
            | (AteBoardResult.purchase_no == "")
            | (AteBoardResult.part_no.is_(None))
            | (AteBoardResult.part_no == "")
            | (AteBoardResult.work_order_no.is_(None))
            | (AteBoardResult.work_order_no == "")
        )
        .order_by(AteBoardResult.id.desc())
        .limit(limit)
        .all()
    )
    for row in rows:
        pn = (row.purchase_no or "").strip()
        cid = (row.customer_id or "").strip()
        mo_no = (row.mo_no or "").strip()
        part = (row.part_no or "").strip()
        laser_batch_id = row.laser_batch_id
        need_pn = not pn
        need_part = not part
        need_wo = not (row.work_order_no or "").strip()
        if not need_pn and not need_part and not need_wo:
            continue

        wo = (row.work_order_no or "").strip()
        if need_pn and wo:
            so = (
                db.query(SrmOrder)
                .filter((SrmOrder.purchase_no == wo) | (SrmOrder.workorder_no == wo))
                .order_by(SrmOrder.id.desc())
                .first()
            )
            if so:
                pn = (so.purchase_no or "").strip()
                cid = (so.customer_id or "").strip() or cid
                mo_no = (so.workorder_no or "").strip() or mo_no

        # 条码打印登记（与 ICT 同款区间）— 同时取料号
        bc = (row.barcode or "").strip()
        br = _find_br(bc) if bc and (need_pn or need_part) else None
        if br:
            if need_part:
                part = (br.pcba_code or br.model_code or "").strip() or part
            if need_pn:
                pn = (br.purchase_no or "").strip() or pn
                order_hint = (br.order_no or "").strip()
                if br.laser_batch_id:
                    laser_batch_id = br.laser_batch_id
                if not pn and order_hint:
                    so = (
                        db.query(SrmOrder)
                        .filter(
                            (SrmOrder.purchase_no == order_hint)
                            | (SrmOrder.workorder_no == order_hint)
                        )
                        .order_by(SrmOrder.id.desc())
                        .first()
                    )
                    if so:
                        pn = (so.purchase_no or "").strip()
                        cid = (so.customer_id or "").strip() or cid
                        mo_no = (so.workorder_no or "").strip() or mo_no
                    else:
                        pn = order_hint
                if pn:
                    via_print += 1
                    if not cid:
                        so = (
                            db.query(SrmOrder)
                            .filter(SrmOrder.purchase_no == pn)
                            .order_by(SrmOrder.id.desc())
                            .first()
                        )
                        if so:
                            cid = (so.customer_id or "").strip()
                            mo_no = mo_no or (so.workorder_no or "").strip()
                        else:
                            cid = "barcode_print"
            elif need_part and part:
                # 仅补料号也算打印挂接
                via_print += 1
                if br.laser_batch_id and not laser_batch_id:
                    laser_batch_id = br.laser_batch_id

        if need_pn and not pn:
            pbc = db.query(ProductionBarcode).filter(ProductionBarcode.barcode == bc).first()
            if pbc:
                mo = db.query(ProductionOrder).filter(ProductionOrder.id == pbc.mo_id).first()
                if mo:
                    mo_no = mo.mo_no or mo_no
                    pn = (mo.source_so_no or mo.mo_no or "").strip()
                    if not part:
                        part = (mo.material_code or "").strip() or part
                    progress = (
                        db.query(SrmOrder)
                        .filter(SrmOrder.workorder_no == mo.mo_no)
                        .order_by(SrmOrder.id.desc())
                        .first()
                    )
                    if progress:
                        pn = (progress.purchase_no or pn).strip()
                        cid = (progress.customer_id or "").strip() or cid

        if need_pn and not pn and part:
            cands = (
                db.query(SrmOrder)
                .filter(SrmOrder.product_goods_no == part, SrmOrder.is_completed == False)  # noqa: E712
                .order_by(SrmOrder.id.desc())
                .limit(3)
                .all()
            )
            if len(cands) == 1:
                pn = (cands[0].purchase_no or "").strip()
                cid = (cands[0].customer_id or "").strip() or cid
                mo_no = (cands[0].workorder_no or "").strip() or mo_no

        changed = False
        if pn and pn != (row.purchase_no or "").strip():
            row.purchase_no = pn
            changed = True
        if cid and cid != (row.customer_id or "").strip():
            row.customer_id = cid
            changed = True
        if mo_no and mo_no != (row.mo_no or "").strip():
            row.mo_no = mo_no
            changed = True
        if part and part != (row.part_no or "").strip():
            row.part_no = part
            part_filled += 1
            changed = True
        # 工单号：优先加工单，否则采购/销售单号（条码打印挂准）
        wo_display = (mo_no or pn or "").strip()
        if wo_display and wo_display != (row.work_order_no or "").strip():
            row.work_order_no = wo_display
            changed = True
        if laser_batch_id and laser_batch_id != row.laser_batch_id:
            row.laser_batch_id = laser_batch_id
            changed = True
        if changed and pn:
            linked += 1
    db.flush()
    return {
        "linked": linked,
        "via_barcode_print": via_print,
        "part_filled": part_filled,
        "scanned": len(rows),
    }


def _mark_sync_file(
    db: Session,
    *,
    machine_id: str,
    filename: str,
    mtime: Optional[float],
    size: Optional[int],
    row_count: int,
) -> None:
    rec = (
        db.query(AteSyncFile)
        .filter(AteSyncFile.machine_id == machine_id, AteSyncFile.filename == filename)
        .first()
    )
    if not rec:
        rec = AteSyncFile(machine_id=machine_id, filename=filename)
        db.add(rec)
    rec.file_mtime = mtime
    rec.file_size = size
    rec.row_count = row_count
    rec.processed_at = datetime.utcnow()
    db.flush()


def _already_synced(db: Session, machine_id: str, filename: str, mtime: Optional[float], size: Optional[int]) -> bool:
    rec = (
        db.query(AteSyncFile)
        .filter(AteSyncFile.machine_id == machine_id, AteSyncFile.filename == filename)
        .first()
    )
    if not rec:
        return False
    if mtime is not None and rec.file_mtime and abs(float(rec.file_mtime) - float(mtime)) > 1:
        return False
    if size is not None and rec.file_size and int(rec.file_size) != int(size):
        return False
    return True


_ATE_SUFFIXES = (".xlsx", ".xlsm", ".txt")
_WATERMARK_PATH = Path(__file__).resolve().parent / "data" / "ate_sync_watermark.json"


def _load_synced_index(db: Session, machine_id: str) -> dict[str, tuple[Optional[float], Optional[int]]]:
    """一次载入已处理文件索引，避免逐文件查库。"""
    rows = (
        db.query(AteSyncFile.filename, AteSyncFile.file_mtime, AteSyncFile.file_size)
        .filter(AteSyncFile.machine_id == machine_id)
        .all()
    )
    out: dict[str, tuple[Optional[float], Optional[int]]] = {}
    for name, mtime, size in rows:
        out[str(name)] = (mtime, size)
    return out


def _index_hit(
    index: dict[str, tuple[Optional[float], Optional[int]]],
    filename: str,
    mtime: Optional[float],
    size: Optional[int],
) -> bool:
    prev = index.get(filename)
    if not prev:
        return False
    pm, ps = prev
    if mtime is not None and pm is not None and abs(float(pm) - float(mtime)) > 1:
        return False
    if size is not None and ps is not None and int(ps) != int(size):
        return False
    return True


def _read_watermark(machine_id: str) -> float:
    try:
        if not _WATERMARK_PATH.exists():
            return 0.0
        data = json.loads(_WATERMARK_PATH.read_text(encoding="utf-8"))
        return float((data.get(machine_id) or {}).get("mtime") or 0)
    except Exception:
        return 0.0


def _write_watermark(machine_id: str, mtime: float) -> None:
    try:
        _WATERMARK_PATH.parent.mkdir(parents=True, exist_ok=True)
        data: dict[str, Any] = {}
        if _WATERMARK_PATH.exists():
            try:
                data = json.loads(_WATERMARK_PATH.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        prev = float((data.get(machine_id) or {}).get("mtime") or 0)
        data[machine_id] = {"mtime": max(prev, float(mtime)), "updated_at": datetime.now().isoformat(timespec="seconds")}
        _WATERMARK_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        logger.warning("ATE watermark 写入失败: %s", e)


def _collect_local_ate_candidates(
    root: Path,
    *,
    synced_index: dict[str, tuple[Optional[float], Optional[int]]],
    lookback_days: int,
    watermark_mtime: float,
    overlap_hours: int,
) -> list[tuple[Path, str, float, int]]:
    """scandir 快扫：跳过索引命中；水位以下且已处理的不再进候选。"""
    if not root.exists():
        return []
    cutoff_ts = (datetime.now() - timedelta(days=max(1, lookback_days))).timestamp()
    overlap = max(0, int(overlap_hours)) * 3600
    floor_ts = max(0.0, float(watermark_mtime) - overlap) if watermark_mtime > 0 else 0.0
    out: list[tuple[Path, str, float, int]] = []
    stack = [root]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for ent in it:
                    try:
                        if ent.is_dir(follow_symlinks=False):
                            stack.append(Path(ent.path))
                            continue
                        if not ent.is_file(follow_symlinks=False):
                            continue
                        name = ent.name
                        if name.startswith("~$"):
                            continue
                        low = name.lower()
                        if not low.endswith(_ATE_SUFFIXES):
                            continue
                        st = ent.stat(follow_symlinks=False)
                        mtime = float(st.st_mtime)
                        size = int(st.st_size)
                        if mtime < cutoff_ts:
                            continue
                        p = Path(ent.path)
                        try:
                            rel = str(p.relative_to(root))
                        except ValueError:
                            rel = name
                        sync_name = _ate_sync_key(rel)
                        if _index_hit(synced_index, sync_name, mtime, size):
                            # 已处理且落在水位之下：可安心跳过
                            continue
                        # 未处理但很旧：仍要收（追积压）；已处理变更的也会进来
                        if floor_ts and mtime < floor_ts and sync_name in synced_index:
                            continue
                        out.append((p, sync_name, mtime, size))
                    except OSError:
                        continue
        except OSError as e:
            logger.warning("ATE 扫目录失败 %s: %s", cur, e)
    out.sort(key=lambda x: x[2], reverse=True)
    return out


def _sync_local_dir(
    db: Session,
    root: Path,
    *,
    machine_id: str,
    source_host: str,
    max_files: int,
    lookback_days: int,
    overlap_hours: int = 48,
) -> dict[str, int]:
    synced_index = _load_synced_index(db, machine_id)
    watermark = _read_watermark(machine_id)
    candidates = _collect_local_ate_candidates(
        root,
        synced_index=synced_index,
        lookback_days=lookback_days,
        watermark_mtime=watermark,
        overlap_hours=overlap_hours,
    )
    scanned = upserted = skipped = errors = 0
    max_seen_mtime = watermark
    for p, sync_name, mtime, size in candidates:
        if max_files and scanned >= max_files:
            break
        scanned += 1
        max_seen_mtime = max(max_seen_mtime, mtime)
        if _index_hit(synced_index, sync_name, mtime, size):
            skipped += 1
            continue
        try:
            parsed = parse_ate_file(
                p.read_bytes(),
                source_name=p.name,
                source_path=str(p),
            )
            _upsert_result(
                db,
                parsed,
                machine_id=machine_id,
                source_host=source_host,
                source_file=str(p),
            )
            _mark_sync_file(
                db,
                machine_id=machine_id,
                filename=sync_name,
                mtime=mtime,
                size=size,
                row_count=len(parsed.get("items") or []),
            )
            synced_index[sync_name] = (mtime, size)
            upserted += 1
            if upserted % 200 == 0:
                db.commit()
        except Exception as e:
            errors += 1
            logger.warning("ATE 解析失败 %s: %s", p, e)
    if max_seen_mtime > watermark:
        _write_watermark(machine_id, max_seen_mtime)
    return {
        "scanned": scanned,
        "upserted": upserted,
        "skipped": skipped,
        "errors": errors,
        "candidates": len(candidates),
        "indexed": len(synced_index),
    }


def _sync_smb_machine(
    db: Session,
    machine: dict,
    *,
    username: str,
    password: str,
    max_files: int,
    lookback_days: int,
) -> dict[str, Any]:
    from smbclient import listdir, open_file, register_session, reset_connection_cache, stat, walk

    host = (machine.get("host") or "").strip()
    mid = (machine.get("id") or host or "ate").strip()
    share = (machine.get("share") or "D$").strip().strip("\\/")
    subpath = (machine.get("subpath") or "").strip().strip("\\/")
    if not host or host.upper() in ("ATE-HOST", "AOI-HOST", "ICT-HOST"):
        return {"machine_id": mid, "ok": False, "error": "host 未配置或仍为占位"}

    user = (machine.get("username") or username or "").strip()
    pwd = machine.get("password") if machine.get("password") is not None else password
    try:
        if user:
            register_session(host, username=user, password=pwd or "", connection_timeout=15)
        root = rf"\\{host}\{share}"
        if subpath:
            root = root + "\\" + subpath.replace("/", "\\")
        cutoff = datetime.now() - timedelta(days=max(1, lookback_days))
        candidates: list[tuple[str, float, int]] = []
        try:
            walker = walk(root)
        except Exception:
            # 非递归：仅当前目录
            names = listdir(root)
            walker = [(root, [], names)]
        for dirpath, _dirs, files in walker:
            for name in files:
                low = name.lower()
                if not low.endswith(_ATE_SUFFIXES) or name.startswith("~$"):
                    continue
                full = f"{dirpath}\\{name}" if not dirpath.endswith("\\") else f"{dirpath}{name}"
                try:
                    st = stat(full)
                    mtime = float(getattr(st, "st_mtime", 0) or 0)
                    size = int(getattr(st, "st_size", 0) or 0)
                    if datetime.fromtimestamp(mtime) < cutoff:
                        continue
                    candidates.append((full, mtime, size))
                except Exception:
                    continue
        candidates.sort(key=lambda x: x[1], reverse=True)
        scanned = upserted = skipped = errors = 0
        for full, mtime, size in candidates:
            if max_files and scanned >= max_files:
                break
            scanned += 1
            fname = full.rsplit("\\", 1)[-1]
            rel = full
            if full.lower().startswith(root.lower()):
                rel = full[len(root) :].lstrip("\\/")
            sync_name = _ate_sync_key(rel or fname)
            if _already_synced(db, mid, sync_name, mtime, size):
                skipped += 1
                continue
            try:
                with open_file(full, mode="rb") as f:
                    raw = f.read()
                parsed = parse_ate_file(raw, source_name=fname, source_path=full)
                _upsert_result(
                    db,
                    parsed,
                    machine_id=mid,
                    source_host=host,
                    source_file=full,
                )
                _mark_sync_file(
                    db,
                    machine_id=mid,
                    filename=sync_name,
                    mtime=mtime,
                    size=size,
                    row_count=len(parsed.get("items") or []),
                )
                upserted += 1
            except Exception as e:
                errors += 1
                logger.warning("ATE SMB 解析失败 %s: %s", full, e)
        return {
            "machine_id": mid,
            "ok": True,
            "scanned": scanned,
            "upserted": upserted,
            "skipped": skipped,
            "errors": errors,
            "root": root,
        }
    except Exception as e:
        logger.exception("ATE SMB 同步失败 host=%s", host)
        return {"machine_id": mid, "ok": False, "error": str(e)}
    finally:
        try:
            reset_connection_cache()
        except Exception:
            pass


def sync_ate_from_shares(db: Session, *, force_all: bool = False) -> dict[str, Any]:
    cfg = load_config().get("ate") or {}
    username = (cfg.get("username") or "").strip()
    password = cfg.get("password") or ""
    max_files = int(cfg.get("max_files_per_sync") or 0)
    if force_all:
        max_files = 0
    lookback = int(cfg.get("lookback_days") or 60)
    overlap_hours = int(cfg.get("mtime_overlap_hours") or 48)
    machines = cfg.get("machines") or []
    results = []
    total = {"scanned": 0, "upserted": 0, "skipped": 0, "errors": 0}

    # 本机/映射盘路径优先
    for lp in cfg.get("local_paths") or []:
        root = Path(str(lp))
        r = _sync_local_dir(
            db,
            root,
            machine_id="ate-local",
            source_host="local",
            max_files=max_files,
            lookback_days=lookback,
            overlap_hours=overlap_hours,
        )
        results.append({"path": str(root), "ok": root.exists(), **r})
        for k in total:
            total[k] += int(r.get(k) or 0)

    for m in machines:
        # 机台级 local_path
        lp = (m.get("local_path") or "").strip()
        if lp:
            root = Path(lp)
            mid = (m.get("id") or "ate").strip()
            r = _sync_local_dir(
                db,
                root,
                machine_id=mid,
                source_host=(m.get("host") or m.get("computer_name") or "local"),
                max_files=max_files,
                lookback_days=lookback,
                overlap_hours=overlap_hours,
            )
            results.append({"path": str(root), "ok": root.exists(), **r, "machine_id": mid})
            for k in total:
                total[k] += int(r.get(k) or 0)
            continue
        r = _sync_smb_machine(
            db,
            m,
            username=username,
            password=password,
            max_files=max_files,
            lookback_days=lookback,
        )
        results.append(r)
        for k in total:
            total[k] += int(r.get(k) or 0)

    rematch = rematch_ate_to_orders(db)
    return {"machines": results, "totals": total, "rematch": rematch}


def ingest_ate_upload(
    db: Session,
    raw: bytes,
    *,
    filename: str,
    user: str = "",
) -> dict[str, Any]:
    parsed = parse_ate_file(raw, source_name=filename, source_path=filename)
    row = _upsert_result(
        db,
        parsed,
        machine_id="upload",
        source_host="upload",
        source_file=filename,
    )
    _mark_sync_file(
        db,
        machine_id="upload",
        filename=filename,
        mtime=None,
        size=len(raw),
        row_count=len(parsed.get("items") or []),
    )
    rematch_ate_to_orders(db)
    db.refresh(row)
    return {
        "id": row.id,
        "barcode": row.barcode,
        "result": row.result,
        "purchase_no": row.purchase_no,
        "uploaded_by": user,
    }


def ingest_ate_machine_push(
    db: Session,
    raw: bytes,
    *,
    filename: str,
    machine_id: str,
    rel_path: str = "",
    file_mtime: Optional[float] = None,
) -> dict[str, Any]:
    """机台直推：解析入库并轻量挂单（不扫共享）。"""
    mid = (machine_id or "machine").strip()[:64] or "machine"
    fname = (filename or "ate.bin").strip() or "ate.bin"
    rel = (rel_path or fname).replace("\\", "/").strip() or fname
    sync_name = _ate_sync_key(f"{mid}/{rel}")
    parsed = parse_ate_file(raw, source_name=fname, source_path=rel)
    row = _upsert_result(
        db,
        parsed,
        machine_id=mid,
        source_host=mid,
        source_file=rel[:512],
    )
    _mark_sync_file(
        db,
        machine_id=mid,
        filename=sync_name,
        mtime=file_mtime,
        size=len(raw),
        row_count=len(parsed.get("items") or []),
    )
    # 只扫最近未挂单记录，避免每文件全表 rematch
    rematch = rematch_ate_to_orders(db, limit=200)
    db.refresh(row)
    return {
        "ok": True,
        "id": row.id,
        "barcode": row.barcode,
        "result": row.result,
        "purchase_no": row.purchase_no,
        "part_no": row.part_no,
        "machine_id": mid,
        "rel_path": rel,
        "rematch": rematch,
    }


def _normalize_code(code: Optional[str]) -> str:
    return re.sub(r"[\s\-_/]+", "", (code or "").strip()).upper()


def counts_by_purchase_model(db: Session, purchase_nos: list[str]) -> dict[tuple[str, str], int]:
    out: dict[tuple[str, str], int] = {}
    if not purchase_nos:
        return out
    rows = (
        db.query(AteBoardResult.purchase_no, AteBoardResult.part_no, func.count())
        .filter(AteBoardResult.purchase_no.in_(purchase_nos))
        .group_by(AteBoardResult.purchase_no, AteBoardResult.part_no)
        .all()
    )
    for pn, part, n in rows:
        key = ((pn or "").strip(), _normalize_code(part))
        out[key] = out.get(key, 0) + int(n or 0)
    # 也按采购单合计（机型空时兜底）
    rows2 = (
        db.query(AteBoardResult.purchase_no, func.count())
        .filter(AteBoardResult.purchase_no.in_(purchase_nos))
        .group_by(AteBoardResult.purchase_no)
        .all()
    )
    for pn, n in rows2:
        key = ((pn or "").strip(), "")
        out[key] = int(n or 0)
    return out


def ate_qty_for_order(db: Session, purchase_no: str, product_goods_no: str = "") -> int:
    pn = (purchase_no or "").strip()
    if not pn:
        return 0
    model = _normalize_code(product_goods_no)
    q = db.query(func.count(AteBoardResult.id)).filter(AteBoardResult.purchase_no == pn)
    if model:
        # 只计同料号，不再把空料号算进某一机型（避免一单多机型串数）
        rows = (
            db.query(AteBoardResult.part_no)
            .filter(AteBoardResult.purchase_no == pn)
            .filter(AteBoardResult.part_no.isnot(None), AteBoardResult.part_no != "")
            .all()
        )
        n = sum(1 for (p,) in rows if _normalize_code(p) == model)
        return int(n)
    return int(q.scalar() or 0)


def boards_for_ate_purchase(
    db: Session,
    purchase_no: str,
    *,
    customer_id: str = "",
    keyword: str = "",
    result: str = "",
    include_items: bool = True,
    limit: int = 5000,
) -> dict[str, Any]:
    """按采购单返回 ATE 合计 + 明细。

    与 AOI/ICT 一致：不按 customer_id 过滤（机台/打印挂单客户码常与订单行不一致）。
    """
    pn = (purchase_no or "").strip()
    _ = customer_id  # 保留参数兼容前端，故意不用作过滤
    base = db.query(AteBoardResult).filter(AteBoardResult.purchase_no == pn)

    result_u = func.upper(AteBoardResult.result)
    total_n = base.count()
    pass_n = base.filter(result_u == "PASS").count()
    fail_n = base.filter(result_u.in_(("FAIL", "FALL", "NG"))).count()
    unknown_n = max(0, total_n - pass_n - fail_n)

    items: list[dict] = []
    items_truncated = False
    result_filter = (result or "").strip().upper()
    kw = (keyword or "").strip()
    # 默认也返回编码列表（用户要能点开报告）；可用 include_items=false 只要汇总
    if include_items:
        q = base
        if kw:
            q = q.filter(AteBoardResult.barcode.like(f"%{kw}%"))
        if result_filter in ("FAIL", "FALL", "NG"):
            q = q.filter(result_u.in_(("FAIL", "FALL", "NG")))
        elif result_filter == "PASS":
            q = q.filter(result_u == "PASS")
        rows = q.order_by(AteBoardResult.tested_at.desc(), AteBoardResult.id.desc()).limit(limit + 1).all()
        if len(rows) > limit:
            items_truncated = True
            rows = rows[:limit]
        for r in rows:
            items.append(
                {
                    "id": r.id,
                    "barcode": r.barcode,
                    "result": r.result,
                    "part_no": r.part_no,
                    "work_order_no": r.work_order_no,
                    "program_name": r.program_name,
                    "operator": r.operator,
                    "machine_id": r.machine_id,
                    "tested_at": r.tested_at.isoformat(sep=" ") if r.tested_at else None,
                    "duration": r.duration,
                    "source_folder": ate_source_folder(r.source_file),
                    "source_file": r.source_file,
                }
            )

    return {
        "purchase_no": pn,
        "total": total_n,
        "pass_count": pass_n,
        "fail_count": fail_n,
        "unknown_count": unknown_n,
        "items": items,
        "items_truncated": items_truncated,
        "result_filter": result_filter,
    }


def get_ate_report(db: Session, report_id: int) -> dict[str, Any]:
    row = db.query(AteBoardResult).filter(AteBoardResult.id == report_id).first()
    if not row:
        raise ValueError("ATE 报告不存在")
    items = []
    try:
        items = json.loads(row.detail_json or "[]")
    except Exception:
        items = []
    wo = (row.work_order_no or row.mo_no or row.purchase_no or "").strip() or None
    ended = row.ended_at or row.tested_at
    return {
        "id": row.id,
        "barcode": row.barcode,
        "result": row.result,
        "work_order_no": wo,
        "fixture_no": (row.fixture_no or "").strip() or None,
        "part_no": (row.part_no or "").strip() or None,
        "program_name": (row.program_name or "").strip() or None,
        "operator": (row.operator or "").strip() or None,
        "started_at": row.started_at.isoformat(sep=" ") if row.started_at else None,
        "ended_at": ended.isoformat(sep=" ") if ended else None,
        "duration": (row.duration or "").strip() or None,
        "tested_at": row.tested_at.isoformat(sep=" ") if row.tested_at else None,
        "machine_id": row.machine_id,
        "source_host": row.source_host,
        "source_folder": ate_source_folder(row.source_file),
        "source_file": row.source_file,
        "purchase_no": row.purchase_no,
        "mo_no": row.mo_no,
        "items": items,
    }


def get_ate_report_by_barcode(db: Session, barcode: str) -> dict[str, Any]:
    bc = (barcode or "").strip()
    row = db.query(AteBoardResult).filter(AteBoardResult.barcode == bc).first()
    if not row:
        raise ValueError(f"未找到序列号 {bc} 的 ATE 报告")
    return get_ate_report(db, row.id)
