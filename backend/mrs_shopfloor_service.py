"""现场补充能力：绑料、在制品 WIP、维修回流。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from models import BoardRepairTicket, ProcessScanRecord, ProductionOrder, SmtBindRecord
from mrs_master_service import find_route
from mrs_route_exec import (
    canonical_w,
    normalize_station_code,
    station_label,
)


def station_needs_bind(station: str) -> bool:
    code = normalize_station_code(station)
    hit = find_route(code)
    if hit and str(hit.get("smt_bind") or "0") == "1":
        return True
    return False


def station_is_repair(station: str) -> bool:
    code = normalize_station_code(station)
    hit = find_route(code)
    if hit and str(hit.get("repair") or "0") == "1":
        return True
    # 兜底：W40/W41 即使 JSON 未改也当维修站
    return code.upper() in ("W40", "W41")


def open_repair_ticket(
    db: Session,
    *,
    barcode: str,
    fail_station: str,
    purchase_no: str = "",
    model_code: str = "",
    remark: str = "",
    operator: str = "",
) -> BoardRepairTicket:
    code = (barcode or "").strip()
    st = normalize_station_code(fail_station)
    seg = repair_segment_of_station(st or fail_station) or ""
    existing = (
        db.query(BoardRepairTicket)
        .filter(
            BoardRepairTicket.barcode == code,
            BoardRepairTicket.status.in_(("open", "repairing")),
        )
        .order_by(BoardRepairTicket.id.desc())
        .first()
    )
    if existing:
        existing.fail_station = st or existing.fail_station
        if seg:
            existing.repair_segment = seg
        elif not (getattr(existing, "repair_segment", None) or "").strip():
            existing.repair_segment = repair_segment_of_station(existing.fail_station or "") or ""
        if remark:
            existing.remark = (remark or "").strip()
        return existing
    row = BoardRepairTicket(
        barcode=code,
        fail_station=st,
        repair_segment=seg,
        purchase_no=(purchase_no or "").strip() or None,
        model_code=(model_code or "").strip(),
        status="open",
        remark=(remark or "").strip(),
        opened_by=(operator or "").strip(),
        opened_at=datetime.utcnow(),
    )
    db.add(row)
    db.flush()
    return row


def active_repair_ticket(db: Session, barcode: str) -> Optional[BoardRepairTicket]:
    code = (barcode or "").strip()
    if not code:
        return None
    return (
        db.query(BoardRepairTicket)
        .filter(
            BoardRepairTicket.barcode == code,
            BoardRepairTicket.status.in_(("open", "repairing")),
        )
        .order_by(BoardRepairTicket.id.desc())
        .first()
    )


def touch_repair_on_station(
    db: Session,
    *,
    barcode: str,
    station: str,
    operator: str = "",
) -> Optional[BoardRepairTicket]:
    """扫维修站：open→repairing；W41 关闭并清失败站过站记录以便重测。"""
    ticket = active_repair_ticket(db, barcode)
    if not ticket:
        return None
    st = normalize_station_code(station).upper()
    if st == "W40" or (station_is_repair(station) and st != "W41"):
        if ticket.status == "open":
            ticket.status = "repairing"
            if not (getattr(ticket, "started_by", None) or "").strip():
                ticket.started_by = (operator or "").strip()
            if not getattr(ticket, "started_at", None):
                ticket.started_at = datetime.utcnow()
        # W40 过站要求已填维修留档
        if st == "W40" and not (
            (getattr(ticket, "defect_symptom", None) or "").strip()
            and (getattr(ticket, "repair_refdes", None) or "").strip()
            and (getattr(ticket, "repair_action", None) or "").strip()
        ):
            raise ValueError("请先填写不良现象、维修位号、怎么修好的，再过维修站")
    if st == "W41":
        if not (
            (getattr(ticket, "defect_symptom", None) or "").strip()
            and (getattr(ticket, "repair_refdes", None) or "").strip()
            and (getattr(ticket, "repair_action", None) or "").strip()
        ):
            raise ValueError("维修留档未填全，请先在返工维修填写不良现象、位号、怎么修好的")
        _close_ticket(db, ticket, operator=operator, clear_fail_scan=True)
    return ticket


def close_repair_ticket(
    db: Session,
    *,
    barcode: str = "",
    ticket_id: int = 0,
    operator: str = "",
    clear_fail_scan: bool = True,
) -> BoardRepairTicket:
    row = None
    if ticket_id:
        row = db.query(BoardRepairTicket).filter(BoardRepairTicket.id == ticket_id).first()
    if not row and barcode:
        row = active_repair_ticket(db, barcode)
    if not row:
        raise ValueError("没有未关闭的维修单")
    _close_ticket(db, row, operator=operator, clear_fail_scan=clear_fail_scan)
    return row


def _close_ticket(
    db: Session,
    ticket: BoardRepairTicket,
    *,
    operator: str,
    clear_fail_scan: bool,
) -> None:
    ticket.status = "closed"
    ticket.closed_by = (operator or "").strip()
    ticket.closed_at = datetime.utcnow()
    if clear_fail_scan and (ticket.fail_station or "").strip():
        fail = normalize_station_code(ticket.fail_station)
        aliases = {fail, fail.lower(), fail.upper(), canonical_w(fail), canonical_w(fail).lower()}
        (
            db.query(ProcessScanRecord)
            .filter(
                ProcessScanRecord.barcode == ticket.barcode,
                ProcessScanRecord.station.in_(list(aliases)),
            )
            .delete(synchronize_session=False)
        )
    db.flush()


def record_bind(
    db: Session,
    *,
    barcode: str,
    station: str,
    material_lot: str,
    material_code: str = "",
    purchase_no: str = "",
    mo_no: str = "",
    model_code: str = "",
    operator: str = "",
    require_unique_lot: bool = True,
    lot_rule: str = "",
) -> SmtBindRecord:
    lot = (material_lot or "").strip()
    if not lot:
        raise ValueError("绑料站必须扫物料批次")
    rule = (lot_rule or "").strip()
    if rule and rule not in lot:
        raise ValueError(f"物料序列号未包含校验关键字「{rule}」，不能绑定")
    if require_unique_lot:
        hit = (
            db.query(SmtBindRecord)
            .filter(SmtBindRecord.material_lot == lot)
            .order_by(SmtBindRecord.id.desc())
            .first()
        )
        if hit:
            raise ValueError(
                f"物料序列号已绑定过：{lot}"
                + (f"（板码 {hit.barcode}）" if hit.barcode else "")
            )
    row = SmtBindRecord(
        barcode=(barcode or "").strip(),
        station=normalize_station_code(station),
        material_lot=lot,
        material_code=(material_code or "").strip(),
        purchase_no=(purchase_no or "").strip() or None,
        mo_no=(mo_no or "").strip(),
        model_code=(model_code or "").strip(),
        operator=(operator or "").strip() or None,
        scanned_at=datetime.utcnow(),
    )
    db.add(row)
    db.flush()
    return row


def delete_bind(db: Session, bind_id: int) -> dict[str, Any]:
    """删除一条绑料明细。"""
    bid = int(bind_id or 0)
    if bid <= 0:
        raise ValueError("无效的绑料记录")
    row = db.query(SmtBindRecord).filter(SmtBindRecord.id == bid).first()
    if not row:
        raise ValueError("绑料记录不存在或已删除")
    info = {
        "id": row.id,
        "barcode": row.barcode or "",
        "material_lot": row.material_lot or "",
        "station": row.station or "",
    }
    db.delete(row)
    db.flush()
    return info


def has_bind(db: Session, barcode: str, station: str) -> bool:
    code = (barcode or "").strip()
    st = normalize_station_code(station)
    if not code or not st:
        return False
    return (
        db.query(SmtBindRecord.id)
        .filter(SmtBindRecord.barcode == code, SmtBindRecord.station == st)
        .first()
        is not None
    )


def list_binds(
    db: Session,
    *,
    barcode: str = "",
    station: str = "",
    purchase_no: str = "",
    material_lot: str = "",
    material_code: str = "",
    keyword: str = "",
    date_from: str = "",
    date_to: str = "",
    limit: int = 200,
) -> list[dict[str, Any]]:
    from datetime import timedelta

    from sqlalchemy import or_

    q = db.query(SmtBindRecord)
    if (barcode or "").strip():
        q = q.filter(SmtBindRecord.barcode == barcode.strip())
    if (station or "").strip():
        q = q.filter(SmtBindRecord.station == normalize_station_code(station))
    if (purchase_no or "").strip():
        q = q.filter(SmtBindRecord.purchase_no == purchase_no.strip())
    if (material_lot or "").strip():
        q = q.filter(SmtBindRecord.material_lot.contains(material_lot.strip()))
    if (material_code or "").strip():
        q = q.filter(SmtBindRecord.material_code.contains(material_code.strip()))
    kw = (keyword or "").strip()
    if kw:
        like = f"%{kw}%"
        q = q.filter(
            or_(
                SmtBindRecord.barcode.ilike(like),
                SmtBindRecord.material_lot.ilike(like),
                SmtBindRecord.material_code.ilike(like),
                SmtBindRecord.purchase_no.ilike(like),
                SmtBindRecord.mo_no.ilike(like),
                SmtBindRecord.model_code.ilike(like),
                SmtBindRecord.operator.ilike(like),
            )
        )

    def _parse_day(raw: str, *, end: bool = False) -> datetime | None:
        s = (raw or "").strip()[:10]
        if not s:
            return None
        try:
            d = datetime.strptime(s, "%Y-%m-%d")
        except ValueError:
            return None
        if end:
            return d + timedelta(days=1)
        return d

    df = _parse_day(date_from)
    dt = _parse_day(date_to, end=True)
    if df:
        q = q.filter(SmtBindRecord.scanned_at >= df)
    if dt:
        q = q.filter(SmtBindRecord.scanned_at < dt)

    rows = q.order_by(SmtBindRecord.id.desc()).limit(max(1, min(int(limit or 200), 2000))).all()
    return [
        {
            "id": r.id,
            "barcode": r.barcode,
            "station": r.station,
            "station_label": station_label(r.station),
            "material_lot": r.material_lot,
            "material_code": r.material_code,
            "purchase_no": r.purchase_no or "",
            "mo_no": r.mo_no or "",
            "model_code": r.model_code or "",
            "operator": r.operator or "",
            "scanned_at": r.scanned_at.isoformat(sep=" ", timespec="seconds") if r.scanned_at else "",
        }
        for r in rows
    ]


def ticket_segment(r: BoardRepairTicket) -> str:
    """本单所属维修段：优先持久化字段，否则按不良站推算。"""
    stored = (getattr(r, "repair_segment", None) or "").strip().lower()
    if stored in ("smt", "dip", "assy"):
        return stored
    if stored in ("整机", "zz"):
        return "assy"
    return repair_segment_of_station(r.fail_station or "") or ""


def _ticket_dict(r: BoardRepairTicket, *, aoi_defects: dict[str, Any] | None = None) -> dict[str, Any]:
    seg = ticket_segment(r)
    symptom = getattr(r, "defect_symptom", None) or ""
    refdes = getattr(r, "repair_refdes", None) or ""
    defects = aoi_defects or {}
    return {
        "id": r.id,
        "barcode": r.barcode,
        "fail_station": r.fail_station,
        "fail_station_label": station_label(r.fail_station) if r.fail_station else "",
        "repair_segment": seg,
        "purchase_no": r.purchase_no or "",
        "model_code": r.model_code or "",
        "status": r.status,
        "status_label": {"open": "待修", "repairing": "维修中", "closed": "已关闭"}.get(
            (r.status or "").strip(), r.status or ""
        ),
        "remark": r.remark or "",
        "defect_symptom": symptom,
        "repair_refdes": refdes,
        "repair_action": getattr(r, "repair_action", None) or "",
        "opened_by": r.opened_by or "",
        "started_by": getattr(r, "started_by", None) or "",
        "closed_by": r.closed_by or "",
        "opened_at": r.opened_at.isoformat(sep=" ", timespec="seconds") if r.opened_at else "",
        "started_at": (
            r.started_at.isoformat(sep=" ", timespec="seconds")
            if getattr(r, "started_at", None)
            else ""
        ),
        "closed_at": r.closed_at.isoformat(sep=" ", timespec="seconds") if r.closed_at else "",
        "has_repair_log": bool(
            (symptom or "").strip()
            and (refdes or "").strip()
            and (getattr(r, "repair_action", None) or "").strip()
        ),
        "defect_phenomenon": defects.get("defect_phenomenon")
        or (symptom if seg == "smt" else "")
        or "",
        "defect_refdes": defects.get("defect_refdes") or (refdes if seg == "smt" else "") or "",
        "defect_pairs": defects.get("defect_pairs") or "",
        "defect_images": defects.get("defect_images") or [],
        "defect_image_hint": defects.get("defect_image_hint") or "",
        "source": "ticket",
    }


# 维修台分段：按不良来源站归入 SMT / DIP / 整机
_SEGMENT_LEGACY: dict[str, str] = {
    "prep": "smt",
    "smt": "smt",
    "plugin": "dip",
    "pre_oven": "dip",
    "post_solder": "dip",
    "ict": "dip",
    "burn": "assy",
    "ate": "assy",
    "coating": "assy",
    "assy": "assy",
    "assy_fct": "assy",
}
_SEGMENT_ROUTE_TYPE: dict[str, str] = {
    "SMT": "smt",
    "DIP": "dip",
    "ATE": "assy",
    "TF": "assy",
    "ZZ": "assy",
    "BZ": "assy",
}


def repair_segment_of_station(station: str) -> str:
    """不良站 → smt / dip / assy（未知归 dip，现场插件段最常见）。"""
    code = normalize_station_code(station)
    if not code:
        return ""
    if code.upper() in ("W40", "W41"):
        return ""
    if code in _SEGMENT_LEGACY:
        return _SEGMENT_LEGACY[code]
    leg = (station or "").strip().lower()
    if leg in _SEGMENT_LEGACY:
        return _SEGMENT_LEGACY[leg]
    w = canonical_w(code)
    try:
        hit = find_route(w) or find_route(code)
        typ = ((hit or {}).get("type") or "").strip().upper()
        if typ in _SEGMENT_ROUTE_TYPE:
            return _SEGMENT_ROUTE_TYPE[typ]
    except Exception:
        pass
    # 按 W 号粗分：W01–W07 SMT；W08–W14 DIP；其余整机
    if w.startswith("W") and w[1:].isdigit():
        n = int(w[1:])
        if n <= 7 or n in (30, 31, 34, 35):
            return "smt"
        if n <= 14 or n in (36, 38, 39, 42, 44):
            return "dip"
        if n not in (40, 41):
            return "assy"
    return "dip"


def _aoi_defect_fields_from_row(r: Any) -> dict[str, Any]:
    """从 AOI 行解析现象 / 位号 / 配对；图片暂无入库则返回空列表。"""
    from aoi_yield_export import (
        format_aoi_defect_pairs,
        format_aoi_defect_phenomena,
        format_aoi_defect_refdes,
    )

    remark = (getattr(r, "aoi_remark", None) or "").strip()
    detail = (getattr(r, "defect_detail", None) or "").strip() or remark
    summary = (getattr(r, "defect_summary", None) or "").strip()
    raw = (detail or remark or summary or "").strip()
    try:
        phenomenon = format_aoi_defect_phenomena(raw) or ""
        pairs = format_aoi_defect_pairs(raw) or ""
        refdes = format_aoi_defect_refdes(raw) or ""
    except Exception:
        phenomenon, pairs, refdes = "", "", ""
    if not phenomenon and raw:
        phenomenon = raw[:200]
    if not pairs and raw:
        pairs = raw[:240]
    return {
        "defect_phenomenon": phenomenon,
        "defect_refdes": refdes,
        "defect_pairs": pairs,
        # 机台不良图尚未同步入库；前端有槽位，有图后再填 URL
        "defect_images": [],
        "defect_image_hint": "暂无机台不良图（AOI 当前仅同步文本结果）",
    }


def _latest_aoi_row_any(db: Session, barcode: str):
    """按板码取最近一条 AOI（优先 FAIL）。"""
    from sqlalchemy import func

    from models import AoiBoardResult

    code = (barcode or "").strip()
    if not code:
        return None
    result_u = func.upper(AoiBoardResult.result)
    fail = (
        db.query(AoiBoardResult)
        .filter(AoiBoardResult.barcode == code, result_u.in_(("FAIL", "FALL", "NG")))
        .order_by(AoiBoardResult.tested_at.desc(), AoiBoardResult.id.desc())
        .first()
    )
    if fail:
        return fail
    return (
        db.query(AoiBoardResult)
        .filter(AoiBoardResult.barcode == code)
        .order_by(AoiBoardResult.tested_at.desc(), AoiBoardResult.id.desc())
        .first()
    )


def _aoi_fail_pending_items(
    db: Session,
    *,
    purchase_no: str = "",
    barcode: str = "",
    exclude_barcodes: set[str] | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """SMT-AOI 当前 result=FAIL、且尚无进行中维修单的板 → 并入 SMT 维修台。"""
    from sqlalchemy import func

    from models import AoiBoardResult

    result_u = func.upper(AoiBoardResult.result)
    q = db.query(AoiBoardResult).filter(result_u.in_(("FAIL", "FALL", "NG")))
    pn = (purchase_no or "").strip()
    if pn:
        root = pn.split("-")[0] if "-" in pn else pn
        q = q.filter(
            (AoiBoardResult.purchase_no == pn) | (AoiBoardResult.purchase_no.like(root + "%"))
        )
    bc = (barcode or "").strip()
    if bc:
        q = q.filter(AoiBoardResult.barcode == bc)
    rows = q.order_by(AoiBoardResult.tested_at.desc(), AoiBoardResult.id.desc()).limit(max(limit * 3, 300)).all()
    skip = exclude_barcodes or set()
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for r in rows:
        code = (r.barcode or "").strip()
        if not code or code in skip or code in seen:
            continue
        seen.add(code)
        defects = _aoi_defect_fields_from_row(r)
        tested = r.tested_at.isoformat(sep=" ", timespec="seconds") if r.tested_at else ""
        out.append(
            {
                "id": 0,
                "aoi_id": int(r.id),
                "barcode": code,
                "fail_station": "W07",
                "fail_station_label": station_label("W07") or "SMT-AOI",
                "repair_segment": "smt",
                "purchase_no": (r.purchase_no or "").strip(),
                "model_code": (r.model_code or "").strip(),
                "status": "open",
                "status_label": "AOI待修",
                "remark": "SMT-AOI FAIL",
                "defect_symptom": (defects.get("defect_phenomenon") or defects.get("defect_pairs") or "")[:512],
                "repair_refdes": (defects.get("defect_refdes") or "")[:256],
                "repair_action": "",
                "opened_by": "",
                "started_by": "",
                "closed_by": "",
                "opened_at": tested,
                "started_at": "",
                "closed_at": "",
                "has_repair_log": False,
                "source": "aoi",
                **defects,
            }
        )
        if len(out) >= limit:
            break
    return out


def list_repairs(
    db: Session,
    *,
    status: str = "",
    barcode: str = "",
    purchase_no: str = "",
    so_id: int = 0,
    segment: str = "",
    keyword: str = "",
    date_from: str = "",
    date_to: str = "",
    limit: int = 200,
) -> list[dict[str, Any]]:
    from datetime import datetime as _dt
    from datetime import timedelta

    from sqlalchemy import or_

    q = db.query(BoardRepairTicket)
    st = (status or "").strip().lower()
    active_only = st in ("active", "pending", "open,repairing")
    if active_only:
        q = q.filter(BoardRepairTicket.status.in_(("open", "repairing")))
    elif st in ("done", "finished", "repaired"):
        # 维修管理：已留档或已关单
        q = q.filter(
            or_(
                BoardRepairTicket.status == "closed",
                BoardRepairTicket.defect_symptom != "",
            )
        )
    elif st:
        q = q.filter(BoardRepairTicket.status == st)
    if (barcode or "").strip():
        q = q.filter(BoardRepairTicket.barcode == barcode.strip())
    pn = (purchase_no or "").strip()
    if not pn and so_id:
        try:
            from models import ErpSalesOrder

            so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == int(so_id)).first()
            if so and (so.so_no or "").strip():
                pn = (so.external_po_no or so.so_no or "").strip()
        except Exception:
            pn = ""
    if pn:
        root = pn.split("-")[0] if "-" in pn else pn
        q = q.filter(
            or_(
                BoardRepairTicket.purchase_no == pn,
                BoardRepairTicket.purchase_no.like(root + "%"),
            )
        )
    kw = (keyword or "").strip()
    if kw:
        like = f"%{kw}%"
        q = q.filter(
            or_(
                BoardRepairTicket.barcode.like(like),
                BoardRepairTicket.purchase_no.like(like),
                BoardRepairTicket.model_code.like(like),
                BoardRepairTicket.defect_symptom.like(like),
                BoardRepairTicket.repair_refdes.like(like),
                BoardRepairTicket.repair_action.like(like),
                BoardRepairTicket.remark.like(like),
            )
        )

    def _parse_day(raw: str, *, end: bool = False) -> _dt | None:
        s = (raw or "").strip()[:10]
        if not s:
            return None
        try:
            d = _dt.strptime(s, "%Y-%m-%d")
        except ValueError:
            return None
        if end:
            return d + timedelta(days=1)
        return d

    df = _parse_day(date_from)
    dt = _parse_day(date_to, end=True)
    if df or dt:
        # 优先关单时间，其次开工/开单时间
        time_col = BoardRepairTicket.closed_at
        if df:
            q = q.filter(
                or_(
                    time_col >= df,
                    (time_col.is_(None) & (BoardRepairTicket.started_at >= df)),
                    (
                        time_col.is_(None)
                        & BoardRepairTicket.started_at.is_(None)
                        & (BoardRepairTicket.opened_at >= df)
                    ),
                )
            )
        if dt:
            q = q.filter(
                or_(
                    time_col < dt,
                    (time_col.is_(None) & (BoardRepairTicket.started_at < dt)),
                    (
                        time_col.is_(None)
                        & BoardRepairTicket.started_at.is_(None)
                        & (BoardRepairTicket.opened_at < dt)
                    ),
                )
            )
    # 按维修段过滤：SMT / DIP / 整机互不串单
    want_seg = (segment or "").strip().lower()
    if want_seg in ("整机", "zz"):
        want_seg = "assy"
    out: list[dict[str, Any]] = []
    if want_seg in ("smt", "dip", "assy"):
        fetch_n = min(max(limit * 8, 400), 3000)
        rows = q.order_by(BoardRepairTicket.id.desc()).limit(fetch_n).all()
        for r in rows:
            seg = ticket_segment(r)
            if not (getattr(r, "repair_segment", None) or "").strip() and seg:
                try:
                    r.repair_segment = seg
                except Exception:
                    pass
            if seg == want_seg:
                aoi_def = None
                if seg == "smt":
                    aoi_row = _latest_aoi_row_any(db, r.barcode or "")
                    if aoi_row:
                        aoi_def = _aoi_defect_fields_from_row(aoi_row)
                out.append(_ticket_dict(r, aoi_defects=aoi_def))
            if len(out) >= limit:
                break
        try:
            db.flush()
        except Exception:
            pass
    else:
        rows = q.order_by(BoardRepairTicket.id.desc()).limit(limit).all()
        out = []
        for r in rows:
            aoi_def = None
            if ticket_segment(r) == "smt":
                aoi_row = _latest_aoi_row_any(db, r.barcode or "")
                if aoi_row:
                    aoi_def = _aoi_defect_fields_from_row(aoi_row)
            out.append(_ticket_dict(r, aoi_defects=aoi_def))

    # SMT 维修台：并入尚未开维修单的 AOI FAIL（生产进度里那批待修板）
    if active_only and want_seg in ("", "smt") and len(out) < limit:
        have = {(x.get("barcode") or "").strip() for x in out if (x.get("barcode") or "").strip()}
        # 已有任意进行中维修单的板也不再当 AOI 虚单列出
        active_codes = {
            (r.barcode or "").strip()
            for r in db.query(BoardRepairTicket.barcode)
            .filter(BoardRepairTicket.status.in_(("open", "repairing")))
            .all()
            if (r.barcode or "").strip()
        }
        aoi_items = _aoi_fail_pending_items(
            db,
            purchase_no=pn,
            barcode=(barcode or "").strip(),
            exclude_barcodes=have | active_codes,
            limit=limit - len(out),
        )
        out.extend(aoi_items)
    return out[:limit]


_SEG_TITLE = {"smt": "SMT", "dip": "DIP", "assy": "整机"}


def _latest_aoi_fail(db: Session, barcode: str):
    from sqlalchemy import func

    from models import AoiBoardResult

    code = (barcode or "").strip()
    if not code:
        return None
    result_u = func.upper(AoiBoardResult.result)
    return (
        db.query(AoiBoardResult)
        .filter(AoiBoardResult.barcode == code, result_u.in_(("FAIL", "FALL", "NG")))
        .order_by(AoiBoardResult.tested_at.desc(), AoiBoardResult.id.desc())
        .first()
    )


def start_repair_ticket(
    db: Session,
    *,
    barcode: str = "",
    ticket_id: int = 0,
    operator: str = "",
    segment: str = "",
) -> BoardRepairTicket:
    """扫码认板开始修：open → repairing。可按维修台分段校验，禁止跨段开工。"""
    row = None
    if ticket_id:
        row = db.query(BoardRepairTicket).filter(BoardRepairTicket.id == int(ticket_id)).first()
    code = (barcode or "").strip()
    if not row and code:
        row = active_repair_ticket(db, code)
    # SMT 台：AOI FAIL 尚未开单时，扫码/点编码直接开 SMT 维修单
    if not row and code:
        want0 = (segment or "").strip().lower()
        if want0 in ("", "smt"):
            aoi = _latest_aoi_fail(db, code)
            if aoi:
                row = open_repair_ticket(
                    db,
                    barcode=code,
                    fail_station="W07",
                    purchase_no=(aoi.purchase_no or "").strip(),
                    model_code=(aoi.model_code or "").strip(),
                    remark="SMT-AOI FAIL",
                    operator=operator,
                )
                defs = _aoi_defect_fields_from_row(aoi)
                if not (row.defect_symptom or "").strip():
                    row.defect_symptom = (defs.get("defect_phenomenon") or defs.get("defect_pairs") or "")[:512]
                if not (row.repair_refdes or "").strip():
                    row.repair_refdes = (defs.get("defect_refdes") or "")[:256]
    if not row:
        raise ValueError("没有待修/维修中的维修单，请先在工序判不良送修")
    if (row.status or "") == "closed":
        raise ValueError("该维修单已关闭")
    want = (segment or "").strip().lower()
    if want in ("整机", "zz"):
        want = "assy"
    if want in ("smt", "dip", "assy"):
        got = ticket_segment(row)
        if not (getattr(row, "repair_segment", None) or "").strip() and got:
            row.repair_segment = got
        if got and got != want:
            raise ValueError(
                f"该板属于{_SEG_TITLE.get(got, got)}段不良，请到{_SEG_TITLE.get(got, got)}维修台处理"
                f"（本台为{_SEG_TITLE.get(want, want)}）"
            )
    # SMT 单若留档字段空，用 AOI 文本预填，方便师傅对照改
    if ticket_segment(row) == "smt" and (
        not (row.defect_symptom or "").strip() or not (row.repair_refdes or "").strip()
    ):
        aoi2 = _latest_aoi_row_any(db, row.barcode or "")
        if aoi2:
            defs2 = _aoi_defect_fields_from_row(aoi2)
            if not (row.defect_symptom or "").strip():
                row.defect_symptom = (defs2.get("defect_phenomenon") or defs2.get("defect_pairs") or "")[:512]
            if not (row.repair_refdes or "").strip():
                row.repair_refdes = (defs2.get("defect_refdes") or "")[:256]
    if (row.status or "") == "open":
        row.status = "repairing"
        row.started_by = (operator or "").strip()
        row.started_at = datetime.utcnow()
    db.flush()
    return row


def complete_repair_work(
    db: Session,
    *,
    barcode: str = "",
    ticket_id: int = 0,
    defect_symptom: str = "",
    repair_refdes: str = "",
    repair_action: str = "",
    operator: str = "",
) -> BoardRepairTicket:
    """修好留档：必须填不良现象、位号、怎么修好；仍为 repairing，下一步去 W41 关单。"""
    symptom = (defect_symptom or "").strip()
    refdes = (repair_refdes or "").strip()
    action = (repair_action or "").strip()
    if not symptom:
        raise ValueError("请填写不良现象")
    if not refdes:
        raise ValueError("请填写维修位号")
    if not action:
        raise ValueError("请填写怎么修好的")
    row = start_repair_ticket(db, barcode=barcode, ticket_id=ticket_id, operator=operator, segment="")
    row.defect_symptom = symptom[:512]
    row.repair_refdes = refdes[:256]
    row.repair_action = action[:512]
    if not (row.started_by or "").strip():
        row.started_by = (operator or "").strip()
    if not row.started_at:
        row.started_at = datetime.utcnow()
    row.status = "repairing"
    db.flush()
    return row


def record_repair_from_device(
    db: Session,
    *,
    barcode: str,
    fail_station: str = "W07",
    purchase_no: str = "",
    model_code: str = "",
    remark: str = "",
    defect_symptom: str = "",
    repair_refdes: str = "",
    repair_action: str = "",
    operator: str = "",
) -> BoardRepairTicket:
    """设备不良（如 SMT-AOI FAIL）点编码登记维修：开单（若无）+ 留档。"""
    code = (barcode or "").strip()
    if not code:
        raise ValueError("缺少板码")
    open_repair_ticket(
        db,
        barcode=code,
        fail_station=fail_station or "W07",
        purchase_no=purchase_no,
        model_code=model_code,
        remark=remark or "设备不良送修",
        operator=operator,
    )
    return complete_repair_work(
        db,
        barcode=code,
        defect_symptom=defect_symptom,
        repair_refdes=repair_refdes,
        repair_action=repair_action,
        operator=operator,
    )


def list_wip(
    db: Session,
    *,
    q: str = "",
    station: str = "",
    purchase_no: str = "",
    limit: int = 300,
) -> dict[str, Any]:
    """按板最新过站推断当前在哪一站（在制品）。"""
    key = (q or "").strip()
    want_st = normalize_station_code(station) if station else ""
    pn = (purchase_no or "").strip()

    # 取每个条码最新一条扫码
    sub = (
        db.query(
            ProcessScanRecord.barcode.label("barcode"),
            func.max(ProcessScanRecord.id).label("max_id"),
        )
        .group_by(ProcessScanRecord.barcode)
        .subquery()
    )
    rows = (
        db.query(ProcessScanRecord)
        .join(sub, ProcessScanRecord.id == sub.c.max_id)
        .order_by(ProcessScanRecord.id.desc())
        .limit(min(limit * 3, 2000))
        .all()
    )

    # 有未关维修单的板：当前站标为维修
    open_repairs = {
        t.barcode: t
        for t in db.query(BoardRepairTicket)
        .filter(BoardRepairTicket.status.in_(("open", "repairing")))
        .all()
    }

    items: list[dict[str, Any]] = []
    by_station: dict[str, int] = {}
    for r in rows:
        code = r.barcode or ""
        cur = normalize_station_code(r.station)
        repair = open_repairs.get(code)
        if repair:
            cur_label = "维修中"
            cur_station = "W40"
            state = repair.status
        else:
            cur_label = station_label(cur)
            cur_station = cur
            state = "wip"
        if want_st and cur_station.upper() != want_st.upper() and not (
            repair and want_st.upper() in ("W40", "W41")
        ):
            continue
        if pn and (r.purchase_no or "") != pn:
            continue
        if key:
            blob = f"{code} {r.purchase_no or ''} {r.model_code or ''} {cur_station}".lower()
            if key.lower() not in blob:
                continue
        items.append(
            {
                "barcode": code,
                "purchase_no": r.purchase_no or "",
                "model_code": r.model_code or "",
                "station": cur_station,
                "station_label": cur_label,
                "state": state,
                "operator": r.operator or "",
                "scanned_at": r.scanned_at.isoformat(sep=" ", timespec="seconds") if r.scanned_at else "",
                "repair_id": repair.id if repair else None,
                "fail_station": repair.fail_station if repair else "",
            }
        )
        by_station[cur_station] = int(by_station.get(cur_station, 0) or 0) + 1
        if len(items) >= limit:
            break

    # 已领料未扫过的加工单套数（粗 WIP）
    mo_waiting = (
        db.query(ProductionOrder)
        .filter(~ProductionOrder.status.in_(["void", "draft", "closed", "fg_done"]))
        .filter(ProductionOrder.issued_sets > 0)
        .order_by(ProductionOrder.id.desc())
        .limit(80)
        .all()
    )
    mo_hint = [
        {
            "mo_no": m.mo_no,
            "so_no": m.source_so_no or "",
            "material_code": m.material_code or "",
            "qty": float(m.qty or 0),
            "issued_sets": float(m.issued_sets or 0),
            "fg_qty": float(m.fg_qty or 0),
        }
        for m in mo_waiting
    ]

    summary = [
        {"station": k, "station_label": station_label(k) if k != "W40" or by_station.get(k) else "维修中", "qty": v}
        for k, v in sorted(by_station.items(), key=lambda x: x[0])
    ]
    # fix W40 label
    for s in summary:
        if s["station"] == "W40":
            s["station_label"] = "维修中"

    return {"items": items, "summary": summary, "mo_issued": mo_hint, "total": len(items)}
