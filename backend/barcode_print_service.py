"""资材条码打印记录：双目录 Excel 同步 + 条码区间挂单。"""
from __future__ import annotations

import logging
import os
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

from openpyxl import load_workbook
from sqlalchemy import or_
from sqlalchemy.orm import Session
from sqlalchemy.sql import nulls_last

from models import BarcodeBindRange, BarcodePrintRecord, LaserBatch
from timeutil import now_shanghai

logger = logging.getLogger(__name__)

DEFAULT_ROOT = r"\\192.168.0.10\惠州景立创资材部文件\条码打印记录"
MACHINE_RE = re.compile(r"^(A\d{2,4})", re.I)
HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "order_no": ("工单号", "订单号", "采购订单号"),
    "pcba_code": ("PCBA编码", "PCBA料号", "成品料号"),
    "model_name": ("名称规格", "客户机型", "规格机型", "机型"),
    "bom_version": ("BOM版本", "库管王版本", "客户BOM版本"),
    "qty": ("批量", "数量"),
    "seq_start": ("条码序列号", "起始序列号", "起始条码"),
    "seq_end": ("条码序列号尾", "结束序列号尾", "结束序列号", "结束条码"),
    "printed_at": ("打印时间",),
    "picker": ("领取人",),
    "picked_at": ("领取时间",),
    "reprint_note": ("补打记录", "未到货跟踪记录"),
    "remark": ("备注", "备注（从计划备注复制）", "备注（从计划表备注提取）"),
    "arrived": ("是否到货",),
    "arrived_at": ("到货时间",),
}


def get_barcode_print_root() -> Path:
    raw = (os.environ.get("EMS_BARCODE_PRINT_ROOT") or "").strip()
    if raw:
        return Path(raw)
    try:
        from config import load_config_raw

        saved = load_config_raw()
        nested = ((saved.get("barcode_print") or {}).get("root_path") or "").strip()
        if nested:
            return Path(nested)
        flat = (saved.get("barcode_print_root") or "").strip()
        if flat:
            return Path(flat)
    except Exception:
        pass
    return Path(DEFAULT_ROOT)


def _norm_header(v: Any) -> str:
    return re.sub(r"\s+", "", str(v or "").strip())


def _cell_str(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    if hasattr(v, "strftime"):
        try:
            return v.strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            pass
    return str(v).strip()


def _parse_dt(v: Any) -> Optional[datetime]:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v
    if hasattr(v, "strftime"):
        try:
            return datetime(v.year, v.month, v.day)
        except Exception:
            return None
    s = str(v).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(s[:19], fmt)
        except ValueError:
            continue
    return None


def _parse_bool(v: Any) -> Optional[bool]:
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    if s in ("是", "y", "yes", "true", "1", "到货"):
        return True
    if s in ("否", "n", "no", "false", "0"):
        return False
    return None


def _machine_from_filename(name: str) -> str:
    m = MACHINE_RE.match((name or "").strip())
    return (m.group(1) if m else "").upper()


def normalize_barcode(raw: str) -> str:
    s = (raw or "").strip()
    # Excel/机台导出残留：前导撇号会导致对不上打印绑定段
    while s and s[0] in "'\"`\u2018\u2019\u201c\u201d":
        s = s[1:].lstrip()
    s = re.sub(r"\s+", " ", s).upper()
    return s


def split_barcode_range(start_raw: str, end_raw: str) -> Optional[dict[str, Any]]:
    """从起止条码拆出 prefix + seq_from/to + suffix。

    规则：等长起止码上取最长公共前缀 + 最长公共后缀，中间等长纯数字为流水。
    例：
      JAZ…0001～JAZ…1504 → prefix=JAZ…, seq=1..1504
      GL-2611070001-00024-A10～GL-2611072400-00024-A10
        → prefix=GL-261107, seq=1..2400, suffix=-00024-A10
    """
    start = normalize_barcode(start_raw)
    end = normalize_barcode(end_raw) or start
    if not start:
        return None
    if not end:
        end = start

    if len(start) != len(end):
        s0, e0 = start.replace(" ", ""), end.replace(" ", "")
        if len(s0) == len(e0):
            start, end = s0, e0
        else:
            return None

    raw_start = normalize_barcode(start_raw)
    raw_end = normalize_barcode(end_raw) or raw_start

    def _pack(prefix: str, seq_from: int, seq_to: int, seq_width: int, suffix: str) -> dict[str, Any]:
        return {
            "barcode_prefix": prefix,
            "seq_from": seq_from,
            "seq_to": seq_to,
            "seq_width": seq_width,
            "seq_suffix": suffix,
            "seq_start_raw": raw_start,
            "seq_end_raw": raw_end,
        }

    if start == end:
        # 单码：优先「YYMMDD + 4位流水」（A061 等），否则末 4 位流水
        m = re.search(r"^(.*?)(\d{6})(\d{4})$", start)
        if m:
            return _pack(m.group(1) + m.group(2), int(m.group(3)), int(m.group(3)), 4, "")
        # GL-2611070001-00024-A10：流水在段中，后缀带 -料号-面别
        m = re.search(r"^(.*?)(\d{4})(-.+)$", start)
        if m:
            return _pack(m.group(1), int(m.group(2)), int(m.group(2)), 4, m.group(3))
        m = re.search(r"^(.*?)(\d{4})$", start)
        if m:
            return _pack(m.group(1), int(m.group(2)), int(m.group(2)), 4, "")
        return _pack(start, 0, 0, 0, "")

    # GL 等「前缀+4位流水+后缀」：按结构拆，避免公共前后缀把流水里的 0 吃掉
    # （否则 0001～0800 会被拆成 prefix=…0、mid=001～800，对不上已登记的 GL-261130）
    m1 = re.search(r"^(.*?)(\d{4})(-.+)$", start)
    m2 = re.search(r"^(.*?)(\d{4})(-.+)$", end)
    if (
        m1
        and m2
        and m1.group(1) == m2.group(1)
        and m1.group(3) == m2.group(3)
    ):
        a, b = int(m1.group(2)), int(m2.group(2))
        if b < a:
            a, b = b, a
        return _pack(m1.group(1), a, b, 4, m1.group(3))

    # 最长公共前缀
    i = 0
    n = len(start)
    while i < n and start[i] == end[i]:
        i += 1
    # 最长公共后缀（不与前缀重叠）
    j = 0
    while j < n - i and start[n - 1 - j] == end[n - 1 - j]:
        j += 1
    mid_s = start[i : n - j] if j else start[i:]
    mid_e = end[i : n - j] if j else end[i:]
    suffix = start[n - j :] if j else ""

    # 兼容旧逻辑：仅短面别后缀 -J/-A/-B 时，若中间仍非纯数字再试剥后缀
    if (not mid_s.isdigit() or not mid_e.isdigit() or not mid_s) and not suffix:
        for cand in ("-J", "-A", "-B"):
            if start.endswith(cand) and end.endswith(cand):
                body_s, body_e = start[: -len(cand)], end[: -len(cand)]
                k = 0
                while k < len(body_s) and body_s[k] == body_e[k]:
                    k += 1
                mid_s, mid_e = body_s[k:], body_e[k:]
                if mid_s.isdigit() and mid_e.isdigit() and mid_s and len(mid_s) == len(mid_e):
                    i, suffix = k, cand
                    break

    if not mid_s or not mid_e or len(mid_s) != len(mid_e) or not mid_s.isdigit() or not mid_e.isdigit():
        return None
    seq_from, seq_to = int(mid_s), int(mid_e)
    if seq_to < seq_from:
        seq_from, seq_to = seq_to, seq_from
    return _pack(start[:i], seq_from, seq_to, len(mid_s), suffix)


def _barcode_match_key(text: str) -> str:
    """匹配键：去空格/点/横线，兼容扫码枪丢掉「315402153.S002489.2611110」中的点。"""
    return re.sub(r"[\s.\-_]", "", normalize_barcode(text))


def extract_seq_from_barcode(
    barcode: str,
    prefix: str,
    seq_width: int,
    suffix: str = "",
    *,
    allow_glued: bool = False,
) -> Optional[int]:
    """从条码取出流水号。位数必须与登记区间一致；默认拒绝多扫/少扫/双码粘连。

    allow_glued=True 时仅用于找单等宽松场景：可抽粘连串的首码流水，不作整码校验。
    过站认单必须默认 False，否则 GL-…A10GL-… 会被当成首码记入本单。
    """
    raw = normalize_barcode(barcode)
    pref = normalize_barcode(prefix)
    suf = (suffix or "").upper()
    bc = raw
    if suf and bc.endswith(suf):
        bc = bc[: -len(suf)]
    elif suf and not bc.endswith(suf):
        return None
    # 空格/点/横线不敏感前缀匹配（扫码常无点）
    bc_cmp, pref_cmp = _barcode_match_key(bc), _barcode_match_key(pref)
    if not pref_cmp:
        return None
    if not bc_cmp.startswith(pref_cmp):
        return None
    rest = bc_cmp[len(pref_cmp) :]
    seq: Optional[int] = None
    glued = False
    if seq_width > 0:
        # 标准：整段恰好 seq_width 位数字（如 0020）
        if len(rest) == seq_width and rest.isdigit():
            seq = int(rest)
        # 兼容无前导零：纯数字且位数更短（如 20）
        elif rest.isdigit() and 0 < len(rest) < seq_width:
            seq = int(rest)
        # 连扫粘连（仅 allow_glued）：去点后「流水+下一整码」
        elif allow_glued and rest.isdigit() and len(rest) > seq_width and pref_cmp:
            head, tail = rest[:seq_width], rest[seq_width:]
            if head.isdigit() and tail.startswith(pref_cmp):
                seq = int(head)
                glued = True
            else:
                return None
        elif allow_glued and bc.startswith(pref):
            rest_raw = bc[len(pref) :]
            if len(rest_raw) >= seq_width and rest_raw[:seq_width].isdigit():
                tail_raw = rest_raw[seq_width:]
                if not tail_raw or not tail_raw.isdigit():
                    seq = int(rest_raw[:seq_width])
                    glued = True
                else:
                    return None
            else:
                return None
        else:
            return None
    else:
        m = re.fullmatch(r"(\d+)", rest)
        if not m:
            return None
        seq = int(m.group(1))

    if allow_glued and glued:
        return seq

    # 整码精确命中：重建条码必须与扫入条码等价（忽略空格/点/横线）
    raw_key = _barcode_match_key(raw)
    cands = [
        f"{pref}{str(seq).zfill(seq_width) if seq_width > 0 else str(seq)}{suf}",
        f"{pref}{seq}{suf}",
    ]
    if any(_barcode_match_key(c) == raw_key for c in cands):
        return seq
    return None


def _header_field(h: str) -> Optional[str]:
    """表头 → 字段；优先精确匹配，避免「条码序列号尾」误入起始列。"""
    if not h:
        return None
    # 先精确
    for field, aliases in HEADER_ALIASES.items():
        for a in aliases:
            if h == _norm_header(a):
                return field
    # PCBA编码列常带换行说明
    if h.startswith("PCBA编码") or h.startswith("PCBA料号"):
        return "pcba_code"
    if h.startswith("名称规格"):
        return "model_name"
    if h.startswith("备注"):
        return "remark"
    if h.startswith("条码序列号尾") or (h.startswith("结束序列号")):
        return "seq_end"
    if h.startswith("条码序列号") or h.startswith("起始序列号"):
        return "seq_start"
    return None


def _map_headers(header_row: tuple[Any, ...]) -> dict[str, list[int]]:
    """field -> column indexes（结束序列号可多列）。"""
    mapped: dict[str, list[int]] = {k: [] for k in HEADER_ALIASES}
    for idx, cell in enumerate(header_row):
        field = _header_field(_norm_header(cell))
        if field:
            mapped[field].append(idx)
    return mapped


def _pick(row: tuple[Any, ...], indexes: list[int]) -> Any:
    for i in indexes:
        if i < len(row) and row[i] not in (None, ""):
            return row[i]
    return None


def _pick_end(row: tuple[Any, ...], indexes: list[int], start_s: str) -> str:
    """多列结束序列号：取能组成合法区间的最大有效值。"""
    cands = []
    for i in indexes:
        if i < len(row) and row[i] not in (None, ""):
            cands.append(_cell_str(row[i]))
    if not cands:
        return start_s
    best = start_s
    best_to = -1
    for c in cands:
        sp = split_barcode_range(start_s, c)
        if sp and sp["seq_to"] >= best_to:
            best_to = sp["seq_to"]
            best = c
    return best or start_s


def resolve_purchase_no(db: Session, order_no: str, pcba_code: str = "") -> str:
    """Excel 订单号 → EMS purchase_no（能映射则映射，否则用原单号）。

    带 PCBA 料号时：若父单不含该料号，纠正到真实子单（PO80-xxx-2）。
    """
    on = (order_no or "").strip()
    if not on:
        return ""
    from models import ErpSalesOrder, SrmOrder

    so = (
        db.query(ErpSalesOrder)
        .filter(
            or_(
                ErpSalesOrder.so_no == on,
                ErpSalesOrder.external_po_no == on,
            )
        )
        .order_by(ErpSalesOrder.id.desc())
        .first()
    )
    if so:
        pn = (so.external_po_no or so.so_no or on).strip()
    else:
        srm = (
            db.query(SrmOrder)
            .filter(or_(SrmOrder.purchase_no == on, SrmOrder.workorder_no == on))
            .order_by(SrmOrder.id.desc())
            .first()
        )
        pn = (srm.purchase_no or on).strip() if srm else on
    pcba = (pcba_code or "").strip()
    if pcba:
        try:
            from aoi_match_service import refine_purchase_with_model

            pn = refine_purchase_with_model(db, pn, pcba) or pn
        except Exception:
            pass
    return pn


def _upsert_laser_bridge(db: Session, bind: BarcodeBindRange) -> Optional[LaserBatch]:
    """写入 laser_batches，供现有 ICT/AOI find_laser_batch 路径使用。"""
    prefix = (bind.barcode_prefix or "").strip()
    if not prefix:
        return None
    pn = (bind.purchase_no or bind.order_no or "").strip()
    if not pn:
        return None
    # 用前缀派生 mid/ver/date 占位，真正匹配走 barcode_prefix+seq
    mid = re.sub(r"[^0-9A-Z]", "", prefix.upper())[:6] or "PRINT0"
    row = (
        db.query(LaserBatch)
        .filter(
            LaserBatch.customer_id == "barcode_print",
            LaserBatch.barcode_prefix == prefix[:64],
            LaserBatch.purchase_no == pn,
            LaserBatch.seq_from == bind.seq_from,
            LaserBatch.seq_to == bind.seq_to,
        )
        .first()
    )
    now = now_shanghai()
    # 生产进度按 product_goods_no（料号）对齐：优先 PCBA 料号，避免中文名称规格串行
    pcba = (getattr(bind, "pcba_code", None) or "").strip()
    name = (bind.model_code or "").strip()
    if re.fullmatch(r"\d{6,}", pcba):
        model = pcba[:64]
    elif re.fullmatch(r"\d{6,}", name):
        model = name[:64]
    else:
        model = (pcba or name or prefix)[:64]
    if row:
        row.model_code = model
        row.model_mid = mid[:16]
        row.order_qty = float(bind.seq_to - bind.seq_from + 1) if bind.seq_to >= bind.seq_from else row.order_qty
        row.remark = f"{bind.machine_code} {bind.source_type}".strip()
        row.source = "barcode_print"
        row.updated_at = now
    else:
        row = LaserBatch(
            customer_id="barcode_print",
            customer_name="条码打印登记",
            laser_date="000101",
            model_code=model,
            model_mid=mid[:16],
            model_ver="00",
            purchase_no=pn,
            order_qty=float(max(0, bind.seq_to - bind.seq_from + 1)),
            seq_from=bind.seq_from,
            seq_to=bind.seq_to,
            barcode_prefix=prefix[:64],
            remark=f"{bind.machine_code} {bind.source_type}".strip() or None,
            source="barcode_print",
            created_by="barcode_print_sync",
            created_at=now,
            updated_at=now,
        )
        db.add(row)
        db.flush()
    bind.laser_batch_id = row.id
    return row


def find_bind_range_for_barcode(db: Session, barcode: str) -> Optional[BarcodeBindRange]:
    bc = normalize_barcode(barcode)
    if not bc:
        return None
    # 候选：前缀是条码前缀（按前缀长度倒序）
    # 先取所有有前缀的区间再内存匹配（量级千～万级可接受）；后续可加前缀哈希优化
    rows = (
        db.query(BarcodeBindRange)
        .filter(BarcodeBindRange.barcode_prefix != "")
        .order_by(BarcodeBindRange.id.desc())
        .limit(20000)
        .all()
    )
    hits: list[BarcodeBindRange] = []
    for r in rows:
        seq = extract_seq_from_barcode(bc, r.barcode_prefix, r.seq_width, r.seq_suffix)
        if seq is None:
            continue
        if r.seq_from <= seq <= r.seq_to:
            hits.append(r)
    if not hits:
        return None
    # 更长前缀优先
    hits.sort(key=lambda x: (len(x.barcode_prefix or ""), x.id), reverse=True)
    return hits[0]


def load_bind_ranges_by_purchase(
    db: Session, purchase_nos: list[str]
) -> dict[str, list[BarcodeBindRange]]:
    """本单正式打印区间（barcode_bind_ranges），按采购单号分组。"""
    pns = sorted({(p or "").strip() for p in purchase_nos if (p or "").strip()})
    out: dict[str, list[BarcodeBindRange]] = {p: [] for p in pns}
    if not pns:
        return out
    rows = (
        db.query(BarcodeBindRange)
        .filter(
            BarcodeBindRange.purchase_no.in_(pns),
            BarcodeBindRange.barcode_prefix != "",
        )
        .order_by(BarcodeBindRange.id.desc())
        .all()
    )
    for r in rows:
        pk = (r.purchase_no or "").strip()
        if pk in out:
            out[pk].append(r)
    return out


def expand_bind_range_codes(
    ranges: list[BarcodeBindRange],
    *,
    model_code: str = "",
    limit: int = 20000,
) -> list[str]:
    """把贴码区间展开为板码列表（清尾 Universe）。

    优先按 pcba_code / model_code 收窄；超过 limit 截断。
    """
    want = (model_code or "").strip().upper()
    out: list[str] = []
    seen: set[str] = set()
    for r in ranges or []:
        if want:
            pcba = (r.pcba_code or "").strip().upper()
            mc = (r.model_code or "").strip().upper()
            # model_code 字段有时存客户型号名，pcba 才是 B 码；都对不上则不硬滤掉无 pcba 行
            if pcba and pcba != want and mc and want not in mc and mc not in want:
                continue
            if pcba and pcba != want and not mc:
                continue
        prefix = (r.barcode_prefix or "").strip()
        if not prefix:
            continue
        lo = int(r.seq_from or 0)
        hi = int(r.seq_to or 0)
        if hi < lo:
            lo, hi = hi, lo
        width = int(r.seq_width or 0)
        suffix = (r.seq_suffix or "") or ""
        for seq in range(lo, hi + 1):
            if width > 0:
                mid = str(seq).zfill(width)
            else:
                mid = str(seq)
            code = normalize_barcode(f"{prefix}{mid}{suffix}")
            key = _barcode_match_key(code)
            if not key or key in seen:
                continue
            seen.add(key)
            out.append(code)
            if len(out) >= max(1, int(limit or 20000)):
                return out
    return out


def barcode_in_bind_ranges(
    barcode: str, ranges: list[BarcodeBindRange], *, pcba_code: str = ""
) -> bool:
    """条码是否落在给定打印区间内；可选再按 PCBA/料号收窄。"""
    bc = normalize_barcode(barcode)
    if not bc or not ranges:
        return False
    want = (pcba_code or "").strip().upper()
    for r in ranges:
        if want:
            pcba = (r.pcba_code or "").strip().upper()
            if pcba and pcba != want:
                continue
        seq = extract_seq_from_barcode(bc, r.barcode_prefix, r.seq_width, r.seq_suffix)
        if seq is None:
            continue
        if int(r.seq_from) <= int(seq) <= int(r.seq_to):
            return True
    return False


def purchase_has_bind_ranges(ranges_by_pn: dict[str, list[BarcodeBindRange]], purchase_no: str) -> bool:
    return bool(ranges_by_pn.get((purchase_no or "").strip()))


def find_overlapping_bind_ranges(
    db: Session,
    *,
    barcode_prefix: str,
    seq_from: int,
    seq_to: int,
    seq_suffix: str = "",
    exclude_print_record_id: Optional[int] = None,
    limit: int = 10,
) -> list[BarcodeBindRange]:
    """同前缀+后缀下，流水号区间有交集的已有挂单（可排除当前登记行自身）。"""
    prefix = (barcode_prefix or "").strip()
    if not prefix:
        return []
    a = int(seq_from or 0)
    b = int(seq_to or 0)
    if b < a:
        a, b = b, a
    suffix = (seq_suffix or "")[:16]
    q = db.query(BarcodeBindRange).filter(
        BarcodeBindRange.barcode_prefix == prefix[:96],
        BarcodeBindRange.seq_suffix == suffix,
        BarcodeBindRange.seq_from <= b,
        BarcodeBindRange.seq_to >= a,
    )
    if exclude_print_record_id:
        q = q.filter(
            or_(
                BarcodeBindRange.print_record_id.is_(None),
                BarcodeBindRange.print_record_id != int(exclude_print_record_id),
            )
        )
    return q.order_by(BarcodeBindRange.id.desc()).limit(max(1, int(limit or 10))).all()


def _range_conflict_kind(
    *,
    new_from: int,
    new_to: int,
    hit_from: int,
    hit_to: int,
) -> str:
    """完全相同号段 → duplicate（重复）；有交集但不全等 → overlap（重叠）。"""
    a, b = int(new_from or 0), int(new_to or 0)
    if b < a:
        a, b = b, a
    x, y = int(hit_from or 0), int(hit_to or 0)
    if y < x:
        x, y = y, x
    if a == x and b == y:
        return "duplicate"
    return "overlap"


def _format_conflict_message(
    conflicts: list[dict[str, Any]],
    *,
    default_kind: str = "overlap",
) -> str:
    """重复 / 重叠 分开展示。"""
    if not conflicts:
        return "条码号段与已有登记冲突"
    kinds = {(c.get("conflict_kind") or default_kind) for c in conflicts}
    if kinds == {"duplicate"}:
        head = "条码号段重复"
    elif kinds == {"overlap"}:
        head = "条码号段重叠"
    else:
        head = "条码号段重复/重叠"
    parts = [
        f"{(c.get('order_no') or '?')}（{c.get('range') or ''}）" for c in conflicts[:3]
    ]
    more = f" 等{len(conflicts)}条" if len(conflicts) > 3 else ""
    return f"{head}：{'; '.join(parts)}{more}"


def format_overlap_conflict(
    hits: list[BarcodeBindRange],
    *,
    new_from: int | None = None,
    new_to: int | None = None,
) -> str:
    """给人看的冲突提示：完全相同说重复，交叉说重叠。"""
    if not hits:
        return "条码号段与已有登记冲突"
    conflicts: list[dict[str, Any]] = []
    for h in hits[:3]:
        raw = f"{h.seq_start_raw or ''}~{h.seq_end_raw or ''}".strip("~")
        if not raw:
            raw = f"{h.barcode_prefix}[{h.seq_from}-{h.seq_to}]{h.seq_suffix or ''}"
        hf, ht = int(h.seq_from or 0), int(h.seq_to or 0)
        if new_from is not None and new_to is not None:
            kind = _range_conflict_kind(
                new_from=int(new_from),
                new_to=int(new_to),
                hit_from=hf,
                hit_to=ht,
            )
        else:
            kind = "overlap"
        conflicts.append(
            {
                "order_no": (h.order_no or h.purchase_no or "").strip() or "?",
                "range": raw,
                "conflict_kind": kind,
            }
        )
    return _format_conflict_message(conflicts)


def find_overlapping_laser_batches(
    db: Session,
    *,
    barcode_prefix: str,
    seq_from: int,
    seq_to: int,
    exclude_laser_ids: Optional[set[int]] = None,
    limit: int = 10,
) -> list[LaserBatch]:
    """同前缀下流水号有交集的镭雕/贴码登记。"""
    prefix = (barcode_prefix or "").strip()
    if not prefix:
        return []
    a = int(seq_from or 0)
    b = int(seq_to or 0)
    if b < a:
        a, b = b, a
    q = db.query(LaserBatch).filter(
        LaserBatch.barcode_prefix == prefix[:64],
        LaserBatch.seq_from <= b,
        LaserBatch.seq_to >= a,
    )
    skip = {int(x) for x in (exclude_laser_ids or set()) if int(x or 0) > 0}
    if skip:
        q = q.filter(~LaserBatch.id.in_(list(skip)))
    return q.order_by(LaserBatch.id.desc()).limit(max(1, int(limit or 10))).all()


def check_barcode_range_conflict(
    db: Session,
    *,
    seq_start: str,
    seq_end: str = "",
    exclude_print_record_id: int = 0,
) -> dict[str, Any]:
    """新建/修改前检查号段是否与已有登记重叠（供前端即时提示）。"""
    split = split_barcode_range(seq_start, seq_end or seq_start)
    if not split:
        return {
            "ok": True,
            "parseable": False,
            "conflict": False,
            "message": "起止序列号无法解析为号段" if (seq_start or "").strip() else "",
            "conflicts": [],
        }
    exclude_id = int(exclude_print_record_id or 0) or None
    bind_hits = find_overlapping_bind_ranges(
        db,
        barcode_prefix=split["barcode_prefix"],
        seq_from=split["seq_from"],
        seq_to=split["seq_to"],
        seq_suffix=split.get("seq_suffix") or "",
        exclude_print_record_id=exclude_id,
        limit=20,
    )
    exclude_laser: set[int] = set()
    if exclude_id:
        for br in (
            db.query(BarcodeBindRange)
            .filter(BarcodeBindRange.print_record_id == int(exclude_id))
            .all()
        ):
            if br.laser_batch_id:
                exclude_laser.add(int(br.laser_batch_id))
    # 已由 bind 覆盖的 laser 桥接不再重复报
    for h in bind_hits:
        if h.laser_batch_id:
            exclude_laser.add(int(h.laser_batch_id))
    # GL 等「前缀+流水+后缀」格式：正式冲突以 bind（含 seq_suffix）为准。
    # laser_batches 不存后缀，同日期前缀不同料号（-00100 vs -00171）会被误判重叠。
    suffix = (split.get("seq_suffix") or "").strip()
    if suffix:
        laser_hits = []
    else:
        laser_hits = find_overlapping_laser_batches(
            db,
            barcode_prefix=split["barcode_prefix"],
            seq_from=split["seq_from"],
            seq_to=split["seq_to"],
            exclude_laser_ids=exclude_laser,
            limit=10,
        )
    new_from = int(split["seq_from"])
    new_to = int(split["seq_to"])
    conflicts: list[dict[str, Any]] = []
    for h in bind_hits:
        raw = f"{h.seq_start_raw or ''}~{h.seq_end_raw or ''}".strip("~")
        if not raw:
            raw = f"{h.barcode_prefix}[{h.seq_from}-{h.seq_to}]{h.seq_suffix or ''}"
        hf, ht = int(h.seq_from or 0), int(h.seq_to or 0)
        conflicts.append(
            {
                "kind": "bind",
                "conflict_kind": _range_conflict_kind(
                    new_from=new_from, new_to=new_to, hit_from=hf, hit_to=ht
                ),
                "order_no": (h.order_no or h.purchase_no or "").strip(),
                "range": raw,
                "seq_from": hf,
                "seq_to": ht,
            }
        )
    for lb in laser_hits:
        hf, ht = int(lb.seq_from or 0), int(lb.seq_to or 0)
        conflicts.append(
            {
                "kind": "laser",
                "conflict_kind": _range_conflict_kind(
                    new_from=new_from, new_to=new_to, hit_from=hf, hit_to=ht
                ),
                "order_no": (lb.purchase_no or "").strip(),
                "range": f"{lb.barcode_prefix or ''}[{lb.seq_from}-{lb.seq_to}]",
                "seq_from": hf,
                "seq_to": ht,
            }
        )
    if not conflicts:
        return {
            "ok": True,
            "parseable": True,
            "conflict": False,
            "message": "",
            "conflict_kind": "",
            "split": {
                "barcode_prefix": split["barcode_prefix"],
                "seq_from": split["seq_from"],
                "seq_to": split["seq_to"],
                "seq_suffix": split.get("seq_suffix") or "",
            },
            "conflicts": [],
        }
    kinds = {str(c.get("conflict_kind") or "") for c in conflicts}
    if kinds == {"duplicate"}:
        conflict_kind = "duplicate"
    elif kinds == {"overlap"}:
        conflict_kind = "overlap"
    else:
        conflict_kind = "mixed"
    msg = _format_conflict_message(conflicts)
    return {
        "ok": False,
        "parseable": True,
        "conflict": True,
        "conflict_kind": conflict_kind,
        "message": msg,
        "split": {
            "barcode_prefix": split["barcode_prefix"],
            "seq_from": split["seq_from"],
            "seq_to": split["seq_to"],
            "seq_suffix": split.get("seq_suffix") or "",
        },
        "conflicts": conflicts,
    }


def find_laser_batch_via_print_bind(db: Session, barcode: str) -> Optional[LaserBatch]:
    br = find_bind_range_for_barcode(db, barcode)
    if not br:
        return None
    if br.laser_batch_id:
        batch = db.query(LaserBatch).filter(LaserBatch.id == br.laser_batch_id).first()
        if batch:
            return batch
    return _upsert_laser_bridge(db, br)


def _sync_one_file(
    db: Session,
    path: Path,
    *,
    source_type: str,
    machine_code: str,
    skip_existing: bool = False,
    only_printed_date: Optional[date] = None,
) -> dict[str, int]:
    stats = {"rows": 0, "upserted": 0, "ranges": 0, "skipped": 0, "errors": 0}
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except Exception as e:
        logger.warning("打开失败 %s: %s", path, e)
        stats["errors"] += 1
        return stats

    mtime = path.stat().st_mtime
    try:
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows_iter = ws.iter_rows(values_only=True)
            try:
                header = next(rows_iter)
            except StopIteration:
                continue
            mapped = _map_headers(tuple(header or ()))
            if not mapped["order_no"] and not mapped["seq_start"]:
                continue
            empty_streak = 0
            for row_no, row in enumerate(rows_iter, start=2):
                stats["rows"] += 1
                row_t = tuple(row or ())
                order_no = _cell_str(_pick(row_t, mapped["order_no"]))
                seq_start = _cell_str(_pick(row_t, mapped["seq_start"]))
                if not order_no and not seq_start:
                    stats["skipped"] += 1
                    empty_streak += 1
                    if empty_streak >= 80:
                        break
                    continue
                empty_streak = 0
                # 表头提示行
                if (
                    "从计划" in order_no
                    or "不要重复" in order_no
                    or "不要复" in order_no
                    or order_no in ("订单号", "工单号")
                    or "一单一款" in order_no
                ):
                    stats["skipped"] += 1
                    continue
                seq_end = _pick_end(row_t, mapped["seq_end"], seq_start) if seq_start else ""
                pcba = _cell_str(_pick(row_t, mapped["pcba_code"]))
                model = _cell_str(_pick(row_t, mapped["model_name"]))
                bom = _cell_str(_pick(row_t, mapped["bom_version"]))
                qty_raw = _pick(row_t, mapped["qty"])
                try:
                    qty = float(qty_raw or 0)
                except (TypeError, ValueError):
                    qty = 0
                printed_at = _parse_dt(_pick(row_t, mapped["printed_at"]))
                # 定时增量：只收指定日（通常=当天）打印；无打印时间或更早/更晚一律跳过
                if only_printed_date is not None:
                    if printed_at is None or printed_at.date() != only_printed_date:
                        stats["skipped"] += 1
                        continue
                picker = _cell_str(_pick(row_t, mapped["picker"]))
                picked_at = _parse_dt(_pick(row_t, mapped["picked_at"]))
                reprint = _cell_str(_pick(row_t, mapped["reprint_note"]))[:512]
                remark = _cell_str(_pick(row_t, mapped["remark"]))[:512]
                arrived = _parse_bool(_pick(row_t, mapped["arrived"]))
                arrived_at = _parse_dt(_pick(row_t, mapped["arrived_at"]))

                parse_status = "ok"
                parse_message = ""
                split = split_barcode_range(seq_start, seq_end) if seq_start else None
                if not seq_start:
                    parse_status = "no_range"
                    parse_message = "无起始序列号"
                elif not split:
                    parse_status = "bad_range"
                    parse_message = "起止序列号无法解析"

                rec = (
                    db.query(BarcodePrintRecord)
                    .filter(
                        BarcodePrintRecord.source_type == source_type,
                        BarcodePrintRecord.machine_code == machine_code,
                        BarcodePrintRecord.source_file == path.name,
                        BarcodePrintRecord.sheet_name == str(sheet_name)[:64],
                        BarcodePrintRecord.row_no == row_no,
                    )
                    .first()
                )
                # 增量补缺：系统已有行不覆盖、不重建挂单
                if skip_existing and rec:
                    stats["skipped"] += 1
                    continue

                purchase_no = resolve_purchase_no(db, order_no, pcba_code=pcba)
                now = now_shanghai()
                if not rec:
                    rec = BarcodePrintRecord(
                        source_type=source_type,
                        machine_code=machine_code,
                        source_file=path.name,
                        sheet_name=str(sheet_name)[:64],
                        row_no=row_no,
                        created_at=now,
                    )
                    db.add(rec)
                rec.order_no = order_no[:128]
                rec.purchase_no = (purchase_no or None) and purchase_no[:64]
                rec.pcba_code = pcba[:128]
                rec.model_name = model[:256]
                rec.bom_version = bom[:64]
                rec.qty = qty
                rec.seq_start = seq_start[:128]
                rec.seq_end = (seq_end or seq_start)[:128]
                rec.printed_at = printed_at
                rec.picker = picker[:64]
                rec.picked_at = picked_at
                rec.reprint_note = reprint
                rec.arrived = arrived
                rec.arrived_at = arrived_at
                rec.remark = remark
                rec.parse_status = parse_status
                rec.parse_message = parse_message[:256]
                rec.file_mtime = mtime
                rec.updated_at = now
                db.flush()
                stats["upserted"] += 1

                # 重建该行的 bind range；与其它登记区间重叠则不挂单
                db.query(BarcodeBindRange).filter(BarcodeBindRange.print_record_id == rec.id).delete()
                if split and parse_status == "ok":
                    overlaps = find_overlapping_bind_ranges(
                        db,
                        barcode_prefix=split["barcode_prefix"],
                        seq_from=split["seq_from"],
                        seq_to=split["seq_to"],
                        seq_suffix=split.get("seq_suffix") or "",
                        exclude_print_record_id=rec.id,
                    )
                    if overlaps:
                        rec.parse_status = "dup_range"
                        rec.parse_message = format_overlap_conflict(
                            overlaps,
                            new_from=int(split["seq_from"]),
                            new_to=int(split["seq_to"]),
                        )[:256]
                        stats["skipped"] += 1
                    else:
                        br = BarcodeBindRange(
                            print_record_id=rec.id,
                            source_type=source_type,
                            machine_code=machine_code,
                            order_no=order_no[:128],
                            purchase_no=(purchase_no or order_no)[:64],
                            pcba_code=pcba[:128],
                            # model_code 给下游认料用，必须落 PCBA 料号（品名另存在 model_name）
                            model_code=(pcba or model)[:128],
                            barcode_prefix=split["barcode_prefix"][:96],
                            seq_from=split["seq_from"],
                            seq_to=split["seq_to"],
                            seq_width=split["seq_width"],
                            seq_suffix=(split.get("seq_suffix") or "")[:16],
                            seq_start_raw=split["seq_start_raw"][:128],
                            seq_end_raw=split["seq_end_raw"][:128],
                            created_at=now,
                            updated_at=now,
                        )
                        db.add(br)
                        db.flush()
                        _upsert_laser_bridge(db, br)
                        stats["ranges"] += 1
    finally:
        wb.close()
    return stats


def sync_barcode_print_from_share(
    db: Session,
    *,
    root: str | Path | None = None,
    only_machines: Optional[list[str]] = None,
    skip_existing: bool = False,
    only_today: bool = False,
    only_printed_date: Optional[date] = None,
) -> dict[str, Any]:
    base = Path(root) if root else get_barcode_print_root()
    if not base.is_dir():
        return {"ok": False, "message": f"目录不可访问：{base}", "files": 0}

    day_filter = only_printed_date
    if day_filter is None and only_today:
        day_filter = now_shanghai().date()

    only = {m.upper() for m in (only_machines or []) if m}
    folders = (
        (base / "景立创条码", "jlc_print"),
        (base / "客供条码", "customer_supply"),
    )
    summary = {
        "ok": True,
        "root": str(base),
        "skip_existing": bool(skip_existing),
        "only_printed_date": day_filter.isoformat() if day_filter else None,
        "files": 0,
        "rows": 0,
        "upserted": 0,
        "ranges": 0,
        "skipped": 0,
        "errors": 0,
        "file_results": [],
    }
    for folder, source_type in folders:
        if not folder.is_dir():
            summary["file_results"].append({"folder": str(folder), "error": "missing"})
            continue
        files = sorted(
            [p for p in folder.glob("*.xlsx") if not p.name.startswith("~$")],
            key=lambda p: p.name,
        )
        for path in files:
            machine = _machine_from_filename(path.name)
            if only and machine not in only:
                continue
            try:
                st = _sync_one_file(
                    db,
                    path,
                    source_type=source_type,
                    machine_code=machine or "UNKNOWN",
                    skip_existing=skip_existing,
                    only_printed_date=day_filter,
                )
                db.commit()
            except Exception as e:
                db.rollback()
                logger.exception("同步失败 %s", path)
                st = {"rows": 0, "upserted": 0, "ranges": 0, "skipped": 0, "errors": 1}
                summary["file_results"].append(
                    {
                        "file": path.name,
                        "machine": machine,
                        "source_type": source_type,
                        **st,
                        "error": str(e)[:200],
                    }
                )
                summary["errors"] += 1
                continue
            summary["files"] += 1
            for k in ("rows", "upserted", "ranges", "skipped", "errors"):
                summary[k] += st[k]
            summary["file_results"].append(
                {"file": path.name, "machine": machine, "source_type": source_type, **st}
            )
    mode_bits = []
    if skip_existing:
        mode_bits.append("补缺")
    if day_filter:
        mode_bits.append(f"仅{day_filter.isoformat()}")
    mode = "+".join(mode_bits) if mode_bits else "覆盖"
    summary["message"] = (
        f"同步完成（{mode}）：{summary['files']} 文件，"
        f"{summary['upserted']} 行新增/更新，{summary['skipped']} 行跳过，"
        f"{summary['ranges']} 个挂单区间"
    )
    # 无新增时不做 AOI 重挂，避免夜间空跑占库
    if int(summary["upserted"] or 0) <= 0 and int(summary["ranges"] or 0) <= 0:
        summary["aoi_rematch"] = {"skipped": True, "reason": "no_new_rows"}
        return summary
    # 打印登记入库后立刻纠正 SMT-AOI 错挂（空单 / 无批次 / 与批次冲突）
    try:
        from laser_service import rematch_aoi_to_laser

        total_fixed = 0
        last: dict[str, int] = {}
        for _ in range(5):
            last = rematch_aoi_to_laser(db, limit=10000)
            fixed = int(last.get("fixed") or 0)
            total_fixed += fixed
            if fixed <= 0:
                break
        db.commit()
        summary["aoi_rematch"] = {**last, "fixed_total": total_fixed}
        if total_fixed:
            summary["message"] += f"；AOI 重挂纠正 {total_fixed} 条"
    except Exception as e:
        logger.exception("barcode_print sync 后 AOI rematch 失败")
        summary["aoi_rematch_error"] = str(e)[:200]
    return summary


def list_print_records(
    db: Session,
    *,
    q: str = "",
    source_type: str = "",
    machine_code: str = "",
    order_no: str = "",
    barcode: str = "",
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    query = db.query(BarcodePrintRecord)
    if source_type:
        query = query.filter(BarcodePrintRecord.source_type == source_type)
    if machine_code:
        query = query.filter(BarcodePrintRecord.machine_code == machine_code.upper())
    if order_no:
        like = f"%{order_no.strip()}%"
        query = query.filter(
            or_(
                BarcodePrintRecord.order_no.ilike(like),
                BarcodePrintRecord.purchase_no.ilike(like),
            )
        )
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(
                BarcodePrintRecord.order_no.ilike(like),
                BarcodePrintRecord.purchase_no.ilike(like),
                BarcodePrintRecord.pcba_code.ilike(like),
                BarcodePrintRecord.model_name.ilike(like),
                BarcodePrintRecord.seq_start.ilike(like),
                BarcodePrintRecord.seq_end.ilike(like),
                BarcodePrintRecord.source_file.ilike(like),
            )
        )
    if barcode:
        br = find_bind_range_for_barcode(db, barcode)
        if br and br.print_record_id:
            query = query.filter(BarcodePrintRecord.id == br.print_record_id)
        else:
            like = f"%{normalize_barcode(barcode)}%"
            query = query.filter(
                or_(
                    BarcodePrintRecord.seq_start.ilike(like),
                    BarcodePrintRecord.seq_end.ilike(like),
                )
            )
    total = query.count()
    page = max(1, page)
    page_size = min(200, max(1, page_size))
    rows = (
        query.order_by(nulls_last(BarcodePrintRecord.printed_at.desc()), BarcodePrintRecord.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    items = []
    for r in rows:
        items.append(
            {
                "id": r.id,
                "source_type": r.source_type,
                "machine_code": r.machine_code,
                "source_file": r.source_file,
                "sheet_name": r.sheet_name,
                "row_no": r.row_no,
                "order_no": r.order_no,
                "purchase_no": r.purchase_no,
                "pcba_code": r.pcba_code,
                "model_name": r.model_name,
                "bom_version": r.bom_version,
                "qty": r.qty,
                "seq_start": r.seq_start,
                "seq_end": r.seq_end,
                "printed_at": r.printed_at.isoformat(sep=" ", timespec="seconds") if r.printed_at else "",
                "picker": r.picker,
                "picked_at": r.picked_at.isoformat(sep=" ", timespec="seconds") if r.picked_at else "",
                "reprint_note": r.reprint_note,
                "arrived": r.arrived,
                "arrived_at": r.arrived_at.isoformat(sep=" ", timespec="seconds") if r.arrived_at else "",
                "remark": r.remark,
                "parse_status": r.parse_status,
                "parse_message": r.parse_message,
            }
        )
    return {"total": total, "page": page, "page_size": page_size, "items": items}


def upsert_manual_record(db: Session, payload: dict[str, Any]) -> BarcodePrintRecord:
    now = now_shanghai()
    rid = int(payload.get("id") or 0)
    rec = db.query(BarcodePrintRecord).filter(BarcodePrintRecord.id == rid).first() if rid else None
    if not rec:
        rec = BarcodePrintRecord(
            source_type="manual",
            machine_code=str(payload.get("machine_code") or "MANUAL").upper()[:32],
            source_file="manual",
            sheet_name="manual",
            row_no=int(payload.get("row_no") or 0) or int(now.timestamp()),
            created_at=now,
        )
        db.add(rec)
    for field in (
        "machine_code",
        "order_no",
        "pcba_code",
        "model_name",
        "bom_version",
        "picker",
        "reprint_note",
        "remark",
        "seq_start",
        "seq_end",
    ):
        if field in payload and payload[field] is not None:
            setattr(rec, field, str(payload[field])[:256] if field != "machine_code" else str(payload[field]).upper()[:32])
    if "qty" in payload:
        try:
            rec.qty = float(payload.get("qty") or 0)
        except (TypeError, ValueError):
            rec.qty = 0
    if "printed_at" in payload:
        rec.printed_at = _parse_dt(payload.get("printed_at"))
    order_no = rec.order_no
    rec.purchase_no = resolve_purchase_no(db, order_no, pcba_code=(rec.pcba_code or ""))[:64] or None
    split = split_barcode_range(rec.seq_start, rec.seq_end or rec.seq_start)
    if split:
        conflict = check_barcode_range_conflict(
            db,
            seq_start=rec.seq_start or "",
            seq_end=rec.seq_end or rec.seq_start or "",
            exclude_print_record_id=int(rec.id) if getattr(rec, "id", None) else 0,
        )
        if conflict.get("conflict"):
            raise ValueError(str(conflict.get("message") or "条码号段重复/重叠"))
        rec.parse_status = "ok"
        rec.parse_message = ""
    else:
        rec.parse_status = "bad_range" if rec.seq_start else "no_range"
        rec.parse_message = "起止序列号无法解析" if rec.seq_start else "无起始序列号"
    rec.updated_at = now
    db.flush()
    db.query(BarcodeBindRange).filter(BarcodeBindRange.print_record_id == rec.id).delete()
    if split and rec.parse_status == "ok":
        br = BarcodeBindRange(
            print_record_id=rec.id,
            source_type=rec.source_type,
            machine_code=rec.machine_code,
            order_no=rec.order_no[:128],
            purchase_no=(rec.purchase_no or rec.order_no)[:64],
            pcba_code=rec.pcba_code[:128],
            model_code=(rec.pcba_code or rec.model_name or "")[:128],
            barcode_prefix=split["barcode_prefix"][:96],
            seq_from=split["seq_from"],
            seq_to=split["seq_to"],
            seq_width=split["seq_width"],
            seq_suffix=(split.get("seq_suffix") or "")[:16],
            seq_start_raw=split["seq_start_raw"][:128],
            seq_end_raw=split["seq_end_raw"][:128],
            created_at=now,
            updated_at=now,
        )
        db.add(br)
        db.flush()
        _upsert_laser_bridge(db, br)
    db.commit()
    db.refresh(rec)
    return rec


def delete_print_record(db: Session, record_id: int) -> dict[str, Any]:
    rid = int(record_id or 0)
    if rid <= 0:
        raise ValueError("无效记录 id")
    rec = db.query(BarcodePrintRecord).filter(BarcodePrintRecord.id == rid).first()
    if not rec:
        raise ValueError("记录不存在")
    binds = (
        db.query(BarcodeBindRange)
        .filter(BarcodeBindRange.print_record_id == rid)
        .all()
    )
    laser_ids = [int(b.laser_batch_id) for b in binds if b.laser_batch_id]
    for b in binds:
        db.delete(b)
    if laser_ids:
        db.query(LaserBatch).filter(
            LaserBatch.id.in_(laser_ids),
            LaserBatch.customer_id == "barcode_print",
        ).delete(synchronize_session=False)
    order_no = rec.order_no or ""
    db.delete(rec)
    db.commit()
    return {"ok": True, "id": rid, "order_no": order_no}


def lookup_barcode(db: Session, barcode: str) -> dict[str, Any]:
    br = find_bind_range_for_barcode(db, barcode)
    if not br:
        return {"ok": False, "barcode": normalize_barcode(barcode), "message": "未匹配到打印登记区间"}
    rec = None
    if br.print_record_id:
        rec = db.query(BarcodePrintRecord).filter(BarcodePrintRecord.id == br.print_record_id).first()
    return {
        "ok": True,
        "barcode": normalize_barcode(barcode),
        "order_no": br.order_no,
        "purchase_no": br.purchase_no,
        "pcba_code": br.pcba_code,
        "model_code": (br.pcba_code or br.model_code or "").strip(),
        "machine_code": br.machine_code,
        "source_type": br.source_type,
        "seq_from": br.seq_from,
        "seq_to": br.seq_to,
        "seq_start_raw": br.seq_start_raw,
        "seq_end_raw": br.seq_end_raw,
        "print_record_id": br.print_record_id,
        "source_file": rec.source_file if rec else "",
    }
