"""PMC 订单清尾：差额板码 = Universe − Passed(下一工序)。"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from barcode_print_service import (
    expand_bind_range_codes,
    load_bind_ranges_by_purchase,
    normalize_barcode,
)
from board_gate import is_pass, norm_barcode
from models import (
    AoiBoardResult,
    AteBoardResult,
    ErpSalesOrder,
    ErpSalesOrderLine,
    IctBoardResult,
    LaserBatch,
    PmcClearanceBarcode,
    PmcClearanceItem,
    PmcClearanceRound,
    PostOvenAoiBoardResult,
    PreOvenAoiBoardResult,
    ProcessScanRecord,
    ProductionOrder,
    User,
)
from plant_station import PLANT_STATION_LABELS, station_read_aliases
from so_eng_process_service import parse_so_mrs_route
from sys_todo_service import complete_biz_todos, push_todos

CLEARANCE_DEFAULT_DAYS = 5  # 第一次清尾：从下达起算不得超过 5 天
CLEARANCE_MAX_ROUNDS = 3
CLEARANCE_EXPAND_CAP = 20000
CLEARANCE_WARN_HOURS = 24  # 剩余不足此时数 → 进度告警（预警）
BIZ_CLEARANCE_L1 = "pmc_clearance_l1"
BIZ_CLEARANCE_L2 = "pmc_clearance_l2"
BIZ_CLEARANCE_L3 = "pmc_clearance_l3"
BIZ_CLEARANCE_ALL = (BIZ_CLEARANCE_L1, BIZ_CLEARANCE_L2, BIZ_CLEARANCE_L3)

# 清尾交接站（本厂码）；按工程勾选裁剪后两两相邻成边
HANDOFF_STATIONS: tuple[str, ...] = (
    "smt",
    "plugin",
    "post_solder",
    "ict",
    "ate",
    "coating",
    "packing",
)

_DEFAULT_ENABLED = frozenset({"smt", "plugin", "post_solder", "ate", "coating", "packing"})

_STATION_LABEL = dict(PLANT_STATION_LABELS)
_OVERDUE_LABEL = {0: "", 1: "一次超期", 2: "二次超期", 3: "三次超期"}


def _now() -> datetime:
    return datetime.utcnow()


def _station_label(code: str) -> str:
    return _STATION_LABEL.get((code or "").strip(), code or "")


def _remain_hours(due_at: Optional[datetime], *, now: Optional[datetime] = None) -> Optional[float]:
    if due_at is None:
        return None
    base = now or _now()
    return round((due_at - base).total_seconds() / 3600.0, 1)


def _alert_level(remain_hours: Optional[float], *, remain_qty: int = 0) -> str:
    """none / warn / overdue。仅有差额时才告警。"""
    if int(remain_qty or 0) <= 0 or remain_hours is None:
        return "none"
    if remain_hours < 0:
        return "overdue"
    if remain_hours <= CLEARANCE_WARN_HOURS:
        return "warn"
    return "none"


def release_at_for_order(
    db: Session,
    *,
    so_id: int | None = None,
    purchase_no: str = "",
) -> Optional[datetime]:
    """下达时间 = 最早一张非作废加工单创建时间（与订单进度 pmc_released_at 一致）。"""
    pn = (purchase_no or "").strip()
    q = db.query(ProductionOrder).filter(ProductionOrder.status != "void")
    if so_id and int(so_id) > 0 and pn:
        q = q.filter(
            or_(
                ProductionOrder.source_so_id == int(so_id),
                ProductionOrder.source_so_no == pn,
            )
        )
    elif so_id and int(so_id) > 0:
        q = q.filter(ProductionOrder.source_so_id == int(so_id))
    elif pn:
        q = q.filter(ProductionOrder.source_so_no == pn)
    else:
        return None
    mo = q.order_by(ProductionOrder.created_at.asc(), ProductionOrder.id.asc()).first()
    created = getattr(mo, "created_at", None) if mo else None
    return created if isinstance(created, datetime) else None


def first_round_due_at(
    db: Session,
    *,
    so_id: int | None = None,
    purchase_no: str = "",
    now: Optional[datetime] = None,
) -> datetime:
    """第一次清尾截止：下达时间 + 5 天；无下达则从当前起算。"""
    base = now or _now()
    released = release_at_for_order(db, so_id=so_id, purchase_no=purchase_no)
    start = released or base
    return start + timedelta(days=CLEARANCE_DEFAULT_DAYS)


def _normalize_model(code: str) -> str:
    try:
        from engineering_service import normalize_code

        return normalize_code(code) or (code or "").strip()
    except Exception:
        return (code or "").strip()


def _eng_enabled_stations(so: Optional[ErpSalesOrder], material_code: str = "", db=None) -> set[str]:
    """本料号启用站；多料号禁止用整单 eng_process 并集。"""
    if not so:
        return set(_DEFAULT_ENABLED)
    mrs = None
    mc = (material_code or "").strip()
    try:
        from so_eng_process_service import parse_so_mrs_route, parse_so_mrs_route_for_material

        if db is not None and mc:
            mrs = parse_so_mrs_route_for_material(db, so, mc) or {}
        elif db is not None and not mc:
            # 无料号：仅单明细回落整单
            from models import ErpSalesOrderLine

            n = (
                db.query(ErpSalesOrderLine)
                .filter(ErpSalesOrderLine.so_id == int(so.id))
                .count()
            )
            if n <= 1:
                mrs = parse_so_mrs_route(so) or {}
        else:
            # 无 db 会话时保守：有料号不读整单并集
            if not mc and (so.eng_process_json or "").strip():
                mrs = parse_so_mrs_route(so) or {}
    except Exception:
        mrs = None
    if not mrs:
        return set(_DEFAULT_ENABLED)
    steps = mrs.get("steps") if isinstance(mrs, dict) else None
    out: set[str] = set()
    if isinstance(steps, list):
        for s in steps:
            if not isinstance(s, dict) or not s.get("enabled"):
                continue
            no = str(s.get("route_no") or "").strip().lower()
            # MRS 别名
            if no in ("pre_oven_aoi", "pre_oven"):
                continue  # 清尾交接不单列插件AOI
            if no in ("insert",):
                no = "plugin"
            if no in ("test",):
                no = "ict"
            if no in ("conformal",):
                no = "coating"
            if no in HANDOFF_STATIONS:
                out.add(no)
    return out or set(_DEFAULT_ENABLED)


def handoff_pairs(enabled: set[str]) -> list[tuple[str, str]]:
    ordered = [s for s in HANDOFF_STATIONS if s in enabled]
    return [(ordered[i], ordered[i + 1]) for i in range(len(ordered) - 1)]


def _line_batch_ids(
    db: Session,
    *,
    purchase_no: str,
    model_code: str = "",
    line_key: str = "",
    batch_pur_qty: float | None = None,
) -> set[int] | None:
    """解析本销售行对应的打印批次；无法对齐时返回 None（不收窄）。"""
    lk = (line_key or "").strip()
    if not lk and batch_pur_qty is None:
        return None
    try:
        from device_board_archive import resolve_line_laser_batch_ids

        ids = resolve_line_laser_batch_ids(
            db,
            purchase_no=purchase_no,
            model_code=model_code,
            line_key=lk,
            batch_pur_qty=batch_pur_qty,
        )
        if ids is None:
            return None
        return {int(x) for x in ids if x}
    except Exception:
        return None


def expand_universe(
    db: Session,
    *,
    purchase_no: str,
    model_code: str = "",
    line_key: str = "",
    batch_pur_qty: float | None = None,
    limit: int = CLEARANCE_EXPAND_CAP,
) -> list[str]:
    """贴码区间 → laser → MO 规则码（可按销售行收窄）。"""
    pn = (purchase_no or "").strip()
    model = (model_code or "").strip()
    if not pn:
        return []
    ranges = load_bind_ranges_by_purchase(db, [pn]).get(pn) or []
    want_batches = _line_batch_ids(
        db,
        purchase_no=pn,
        model_code=model,
        line_key=line_key,
        batch_pur_qty=batch_pur_qty,
    )
    if want_batches is not None:
        ranges = [
            r
            for r in ranges
            if r.laser_batch_id and int(r.laser_batch_id) in want_batches
        ]
    codes = expand_bind_range_codes(ranges, model_code=model, limit=limit)
    if codes:
        return codes

    # laser_batches：资材前缀+流水
    batches = (
        db.query(LaserBatch)
        .filter(LaserBatch.purchase_no == pn)
        .order_by(LaserBatch.id.desc())
        .all()
    )
    if want_batches is not None:
        batches = [b for b in batches if int(b.id) in want_batches]
    want = _normalize_model(model).upper()
    out: list[str] = []
    seen: set[str] = set()
    for b in batches:
        mc = (b.model_code or "").strip()
        if want and mc and _normalize_model(mc).upper() != want and want not in mc.upper():
            continue
        prefix = (b.barcode_prefix or "").strip()
        lo, hi = int(b.seq_from or 0), int(b.seq_to or 0)
        if not prefix or hi < lo:
            continue
        # 资材常见 3 位流水
        width = 3 if " " in prefix else 4
        for seq in range(lo, hi + 1):
            code = normalize_barcode(f"{prefix}{str(seq).zfill(width)}-J")
            # 若前缀已含 -J 形态则不再加
            if prefix.upper().endswith("-J") or prefix.endswith("-"):
                code = normalize_barcode(f"{prefix}{str(seq).zfill(width)}")
            key = code.replace(" ", "")
            if key in seen:
                continue
            seen.add(key)
            out.append(code)
            if len(out) >= limit:
                return out
    if out:
        return out

    # MO 规则码
    mos = (
        db.query(ProductionOrder)
        .filter(
            ProductionOrder.source_so_no == pn,
            ProductionOrder.status != "void",
        )
        .all()
    )
    for mo in mos:
        if want:
            mm = _normalize_model(mo.material_code or "").upper()
            if mm and mm != want and want not in mm:
                continue
        if int(mo.code_seq_to or 0) <= 0 or not (mo.code_pcba or "").strip():
            continue
        from process_scan_service import expand_mo_rule_codes

        try:
            data = expand_mo_rule_codes(db, int(mo.id), limit=limit)
        except Exception:
            continue
        for it in data.get("items") or []:
            bc = normalize_barcode(str(it.get("barcode") or ""))
            if not bc:
                continue
            key = bc.replace(" ", "")
            if key in seen:
                continue
            seen.add(key)
            out.append(bc)
            if len(out) >= limit:
                return out
    return out


def _model_match_filter(column, model: str):
    model = (model or "").strip()
    if not model:
        return True
    want = _normalize_model(model)
    return or_(
        column == model,
        column == want,
        column == "",
        column.is_(None),
    )


def _apply_line_scope(q, model, *, line_key: str = "", batch_ids: set[int] | None = None):
    """按销售行收窄：优先 line_key，其次 laser_batch_id。"""
    from sqlalchemy import or_

    lk = (line_key or "").strip()
    if lk and hasattr(model, "line_key"):
        if batch_ids:
            return q.filter(
                or_(
                    model.line_key == lk,
                    model.laser_batch_id.in_(sorted(batch_ids)),
                )
            )
        return q.filter(model.line_key == lk)
    if batch_ids and hasattr(model, "laser_batch_id"):
        return q.filter(model.laser_batch_id.in_(sorted(batch_ids)))
    return q


def passed_barcodes(
    db: Session,
    *,
    purchase_no: str,
    to_station: str,
    model_code: str = "",
    line_key: str = "",
    batch_pur_qty: float | None = None,
) -> set[str]:
    """下一工序合格板码（去重，不含维修开单）。"""
    pn = (purchase_no or "").strip()
    st = (to_station or "").strip().lower()
    if not pn or not st:
        return set()
    out: set[str] = set()
    batch_ids = _line_batch_ids(
        db,
        purchase_no=pn,
        model_code=model_code,
        line_key=line_key,
        batch_pur_qty=batch_pur_qty,
    )

    def _add(raw: str) -> None:
        code = norm_barcode(raw) or normalize_barcode(raw)
        if code:
            out.add(code)

    aliases = list(station_read_aliases(st) or (st,))
    q = db.query(ProcessScanRecord.barcode).filter(
        ProcessScanRecord.purchase_no == pn,
        ProcessScanRecord.station.in_(aliases),
    )
    if model_code:
        q = q.filter(_model_match_filter(ProcessScanRecord.model_code, model_code))
    q = _apply_line_scope(
        q, ProcessScanRecord, line_key=line_key, batch_ids=batch_ids
    )
    for (bc,) in q.all():
        _add(bc or "")

    # 机台 PASS
    if st == "smt":
        aq = db.query(AoiBoardResult.barcode, AoiBoardResult.result).filter(
            AoiBoardResult.purchase_no == pn
        )
        if model_code:
            aq = aq.filter(_model_match_filter(AoiBoardResult.model_code, model_code))
        aq = _apply_line_scope(
            aq, AoiBoardResult, line_key=line_key, batch_ids=batch_ids
        )
        for bc, res in aq.all():
            if is_pass(res):
                _add(bc or "")
    elif st == "pre_oven":
        pq = db.query(PreOvenAoiBoardResult.barcode, PreOvenAoiBoardResult.result).filter(
            PreOvenAoiBoardResult.purchase_no == pn
        )
        if model_code:
            pq = pq.filter(_model_match_filter(PreOvenAoiBoardResult.model_code, model_code))
        pq = _apply_line_scope(
            pq, PreOvenAoiBoardResult, line_key=line_key, batch_ids=batch_ids
        )
        for bc, res in pq.all():
            if is_pass(res):
                _add(bc or "")
    elif st == "post_oven":
        pq = db.query(PostOvenAoiBoardResult.barcode, PostOvenAoiBoardResult.result).filter(
            PostOvenAoiBoardResult.purchase_no == pn
        )
        if model_code:
            pq = pq.filter(_model_match_filter(PostOvenAoiBoardResult.model_code, model_code))
        pq = _apply_line_scope(
            pq, PostOvenAoiBoardResult, line_key=line_key, batch_ids=batch_ids
        )
        for bc, res in pq.all():
            if is_pass(res):
                _add(bc or "")
    elif st == "ict":
        iq = db.query(IctBoardResult.barcode, IctBoardResult.result).filter(
            IctBoardResult.purchase_no == pn
        )
        if model_code:
            iq = iq.filter(_model_match_filter(IctBoardResult.model_code, model_code))
        iq = _apply_line_scope(
            iq, IctBoardResult, line_key=line_key, batch_ids=batch_ids
        )
        for bc, res in iq.all():
            if is_pass(res):
                _add(bc or "")
    elif st == "ate":
        tq = db.query(AteBoardResult.barcode, AteBoardResult.result).filter(
            AteBoardResult.purchase_no == pn
        )
        if model_code:
            # ATE 表用 part_no，无 model_code
            tq = tq.filter(
                or_(
                    AteBoardResult.part_no == model_code,
                    AteBoardResult.part_no == _normalize_model(model_code),
                    AteBoardResult.part_no == "",
                    AteBoardResult.part_no.is_(None),
                )
            )
        tq = _apply_line_scope(
            tq, AteBoardResult, line_key=line_key, batch_ids=batch_ids
        )
        for bc, res in tq.all():
            if is_pass(res):
                _add(bc or "")
    elif st == "packing":
        try:
            from models import OrderScan

            oq = db.query(OrderScan.barcode).filter(OrderScan.purchase_no == pn)
            lk = (line_key or "").strip()
            if lk and hasattr(OrderScan, "line_key"):
                oq = oq.filter(OrderScan.line_key == lk)
            for (bc,) in oq.all():
                _add(bc or "")
        except Exception:
            pass

    return out


def compute_remaining(
    db: Session,
    *,
    purchase_no: str,
    model_code: str,
    to_station: str,
    line_key: str = "",
    batch_pur_qty: float | None = None,
) -> dict[str, Any]:
    universe = expand_universe(
        db,
        purchase_no=purchase_no,
        model_code=model_code,
        line_key=line_key,
        batch_pur_qty=batch_pur_qty,
    )
    passed = passed_barcodes(
        db,
        purchase_no=purchase_no,
        to_station=to_station,
        model_code=model_code,
        line_key=line_key,
        batch_pur_qty=batch_pur_qty,
    )
    if universe:
        u_norm = {norm_barcode(c) or normalize_barcode(c): c for c in universe}
        remain_codes = [u_norm[k] for k in u_norm if k not in passed]
        passed_in_u = sum(1 for k in u_norm if k in passed)
        return {
            "universe_qty": len(u_norm),
            "passed_qty": passed_in_u,
            "remain_qty": len(remain_codes),
            "remain_barcodes": remain_codes,
            "universe_source": "bind_or_laser",
        }
    # 无 Universe：仅用数量差不可列码；若有 passed 仍报 qty
    return {
        "universe_qty": 0,
        "passed_qty": len(passed),
        "remain_qty": 0,
        "remain_barcodes": [],
        "universe_source": "empty",
    }


def _users_by_roles(db: Session, roles: set[str]) -> list[str]:
    rows = (
        db.query(User)
        .filter(User.is_active.is_(True), User.role.in_(list(roles)))
        .all()
    )
    out: list[str] = []
    seen: set[str] = set()
    for u in rows:
        name = (u.username or "").strip()
        key = name.lower()
        if not name or key in seen:
            continue
        seen.add(key)
        out.append(name)
    return out


def _escalation_users(db: Session, level: str, owner: str) -> list[str]:
    users: list[str] = []
    if owner:
        users.append(owner)
    if level == "l1":
        users.extend(_users_by_roles(db, {"pmc", "planner"}))
    elif level == "l2":
        users.extend(_users_by_roles(db, {"pmc", "planner", "admin"}))
    else:
        users.extend(_users_by_roles(db, {"admin", "pmc"}))
    # de-dupe
    seen: set[str] = set()
    out: list[str] = []
    for u in users:
        k = u.lower()
        if k in seen:
            continue
        seen.add(k)
        out.append(u)
    return out


def _biz_for_level(level: str) -> str:
    if level == "l3":
        return BIZ_CLEARANCE_L3
    if level == "l2":
        return BIZ_CLEARANCE_L2
    return BIZ_CLEARANCE_L1


def _level_for_overdue(overdue_count: int) -> str:
    if overdue_count >= 3:
        return "l3"
    if overdue_count >= 2:
        return "l2"
    return "l1"


def item_to_dict(row: PmcClearanceItem, *, include_barcodes: bool = False, db: Session | None = None) -> dict[str, Any]:
    oc = int(row.overdue_count or 0)
    now = _now()
    rh = _remain_hours(row.due_at, now=now) if row.status == "open" else None
    alert = _alert_level(rh, remain_qty=int(row.remain_qty or 0)) if row.status == "open" else "none"
    released = None
    if db is not None:
        released = release_at_for_order(db, so_id=row.so_id, purchase_no=row.purchase_no or "")
    d: dict[str, Any] = {
        "id": row.id,
        "so_id": row.so_id,
        "purchase_no": row.purchase_no,
        "line_key": (getattr(row, "line_key", None) or "") or "",
        "model_code": row.model_code,
        "from_station": row.from_station,
        "from_station_label": _station_label(row.from_station),
        "to_station": row.to_station,
        "to_station_label": _station_label(row.to_station),
        "edge_label": f"{_station_label(row.from_station)}→{_station_label(row.to_station)}",
        "order_qty": float(row.order_qty or 0),
        "universe_qty": int(row.universe_qty or 0),
        "passed_qty": int(row.passed_qty or 0),
        "remain_qty": int(row.remain_qty or 0),
        "status": row.status,
        "overdue_count": oc,
        "overdue_label": _OVERDUE_LABEL.get(min(oc, 3), ""),
        "current_round": int(row.current_round or 1),
        "due_at": row.due_at.isoformat(sep=" ", timespec="seconds") if row.due_at else "",
        "remain_hours": rh,
        "alert_level": alert,
        "released_at": released.isoformat(sep=" ", timespec="seconds") if released else "",
        "owner_user": row.owner_user or "",
        "owner_dept": row.owner_dept or "",
        "escalation_level": row.escalation_level or "l1",
        "first_seen_at": row.first_seen_at.isoformat(sep=" ", timespec="seconds") if row.first_seen_at else "",
        "completed_at": row.completed_at.isoformat(sep=" ", timespec="seconds") if row.completed_at else "",
        "refreshed_at": row.refreshed_at.isoformat(sep=" ", timespec="seconds") if row.refreshed_at else "",
        "remark": row.remark or "",
    }
    if include_barcodes and db is not None:
        codes = (
            db.query(PmcClearanceBarcode)
            .filter(PmcClearanceBarcode.item_id == row.id)
            .order_by(PmcClearanceBarcode.barcode)
            .limit(CLEARANCE_EXPAND_CAP)
            .all()
        )
        d["barcodes"] = [c.barcode for c in codes]
        rounds = (
            db.query(PmcClearanceRound)
            .filter(PmcClearanceRound.item_id == row.id)
            .order_by(PmcClearanceRound.round_no, PmcClearanceRound.id)
            .all()
        )
        d["rounds"] = [
            {
                "id": r.id,
                "round_no": r.round_no,
                "due_at": r.due_at.isoformat(sep=" ", timespec="seconds") if r.due_at else "",
                "owner_user": r.owner_user or "",
                "set_by": r.set_by or "",
                "set_at": r.set_at.isoformat(sep=" ", timespec="seconds") if r.set_at else "",
                "note": r.note or "",
                "result": r.result or "",
            }
            for r in rounds
        ]
    return d


def _replace_barcodes(db: Session, item: PmcClearanceItem, codes: list[str], batch_id: str) -> None:
    db.query(PmcClearanceBarcode).filter(PmcClearanceBarcode.item_id == item.id).delete(
        synchronize_session=False
    )
    for bc in codes:
        db.add(
            PmcClearanceBarcode(
                item_id=item.id,
                barcode=bc,
                refresh_batch_id=batch_id,
                created_at=_now(),
            )
        )
    item.refresh_batch_id = batch_id


def _ensure_round1(db: Session, item: PmcClearanceItem, *, set_by: str = "system") -> None:
    exists = (
        db.query(PmcClearanceRound.id)
        .filter(PmcClearanceRound.item_id == item.id, PmcClearanceRound.round_no == 1)
        .first()
    )
    if exists:
        return
    db.add(
        PmcClearanceRound(
            item_id=item.id,
            round_no=1,
            due_at=item.due_at,
            owner_user=item.owner_user or "",
            set_by=set_by,
            set_at=_now(),
            note="默认清尾期限",
            result="pending",
        )
    )


def upsert_clearance_item(
    db: Session,
    *,
    so: ErpSalesOrder,
    model_code: str,
    order_qty: float,
    from_station: str,
    to_station: str,
    owner_user: str = "",
    line_key: str = "",
) -> Optional[PmcClearanceItem]:
    pn = (so.so_no or "").strip()
    model = (model_code or "").strip()
    lk = (line_key or "").strip()
    if not pn or not from_station or not to_station:
        return None
    calc = compute_remaining(
        db,
        purchase_no=pn,
        model_code=model,
        to_station=to_station,
        line_key=lk,
        batch_pur_qty=float(order_qty or 0) or None,
    )
    remain = int(calc["remain_qty"] or 0)
    batch_id = str(uuid.uuid4())
    now = _now()

    row = (
        db.query(PmcClearanceItem)
        .filter(
            PmcClearanceItem.purchase_no == pn,
            PmcClearanceItem.model_code == model,
            PmcClearanceItem.from_station == from_station,
            PmcClearanceItem.to_station == to_station,
            PmcClearanceItem.line_key == lk,
        )
        .first()
    )
    if row is None and not lk:
        # 兼容旧唯一键（无 line_key）
        row = (
            db.query(PmcClearanceItem)
            .filter(
                PmcClearanceItem.purchase_no == pn,
                PmcClearanceItem.model_code == model,
                PmcClearanceItem.from_station == from_station,
                PmcClearanceItem.to_station == to_station,
            )
            .order_by(PmcClearanceItem.id.asc())
            .first()
        )
    if remain <= 0:
        if row and row.status == "open":
            row.remain_qty = 0
            row.passed_qty = int(calc["passed_qty"] or 0)
            row.universe_qty = int(calc["universe_qty"] or 0)
            row.status = "done"
            row.completed_at = now
            row.refreshed_at = now
            row.updated_at = now
            _replace_barcodes(db, row, [], batch_id)
            # close pending round
            for rnd in (
                db.query(PmcClearanceRound)
                .filter(
                    PmcClearanceRound.item_id == row.id,
                    PmcClearanceRound.result == "pending",
                )
                .all()
            ):
                rnd.result = "cleared"
            complete_biz_todos(db, biz_types=BIZ_CLEARANCE_ALL, biz_id=row.id)
        return row

    round1_due = first_round_due_at(
        db, so_id=int(so.id) if so and so.id else None, purchase_no=pn, now=now
    )

    if not row:
        row = PmcClearanceItem(
            so_id=int(so.id) if so.id else None,
            purchase_no=pn,
            model_code=model,
            line_key=lk,
            from_station=from_station,
            to_station=to_station,
            order_qty=float(order_qty or 0),
            universe_qty=int(calc["universe_qty"] or 0),
            passed_qty=int(calc["passed_qty"] or 0),
            remain_qty=remain,
            status="open",
            overdue_count=0,
            current_round=1,
            due_at=round1_due,
            owner_user=(owner_user or "").strip(),
            owner_dept="",
            escalation_level="l1",
            first_seen_at=now,
            refreshed_at=now,
            created_at=now,
            updated_at=now,
        )
        db.add(row)
        db.flush()
        _ensure_round1(db, row)
        _replace_barcodes(db, row, calc["remain_barcodes"], batch_id)
        return row

    row.so_id = int(so.id) if so.id else row.so_id
    if lk and not (getattr(row, "line_key", None) or "").strip():
        row.line_key = lk
    row.order_qty = float(order_qty or row.order_qty or 0)
    row.universe_qty = int(calc["universe_qty"] or 0)
    row.passed_qty = int(calc["passed_qty"] or 0)
    row.remain_qty = remain
    if row.status in ("done", "closed"):
        # 重新出现差额 → 重新打开；首轮仍按下达+5天
        row.status = "open"
        row.completed_at = None
        row.current_round = 1
        row.due_at = round1_due
        row.overdue_count = 0
        row.escalation_level = "l1"
    elif row.status == "open" and int(row.current_round or 1) <= 1:
        # 第一轮：始终锚定下达+5天（开会改期进入第2轮后不再改写）
        row.due_at = round1_due
        row.current_round = 1
    row.refreshed_at = now
    row.updated_at = now
    if owner_user and not (row.owner_user or "").strip():
        row.owner_user = owner_user.strip()
    _replace_barcodes(db, row, calc["remain_barcodes"], batch_id)
    if row.status == "open":
        _ensure_round1(db, row)
        # 同步第1轮存档上的 due_at
        if int(row.current_round or 1) <= 1:
            rnd1 = (
                db.query(PmcClearanceRound)
                .filter(PmcClearanceRound.item_id == row.id, PmcClearanceRound.round_no == 1)
                .first()
            )
            if rnd1 and rnd1.result == "pending":
                rnd1.due_at = row.due_at
    return row


def refresh_clearance(
    db: Session,
    *,
    purchase_no: str = "",
    so_id: int | None = None,
    limit_orders: int = 200,
) -> dict[str, Any]:
    """扫描在产单，刷新/开项/闭环清尾。"""
    q = db.query(ErpSalesOrder).filter(
        ErpSalesOrder.status.in_(("executing", "partial_shipped", "planning", "confirmed"))
    )
    if so_id:
        q = q.filter(ErpSalesOrder.id == int(so_id))
    elif (purchase_no or "").strip():
        q = q.filter(ErpSalesOrder.so_no == purchase_no.strip())
    orders = q.order_by(ErpSalesOrder.id.desc()).limit(max(1, int(limit_orders or 200))).all()

    opened = updated = closed = 0
    for so in orders:
        lines = (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.so_id == so.id)
            .order_by(ErpSalesOrderLine.id)
            .all()
        )
        if not lines:
            continue
        for ln in lines:
            model = (ln.material_code or "").strip()
            if not model:
                continue
            # 清尾交接按本料号工序，不用整单并集
            enabled = _eng_enabled_stations(so, material_code=model, db=db)
            pairs = handoff_pairs(enabled)
            if not pairs:
                continue
            qty = float(ln.qty or 0)
            lk = f"ems_so|{int(so.id)}|{int(ln.id)}"
            for fr, to in pairs:
                before = (
                    db.query(PmcClearanceItem)
                    .filter(
                        PmcClearanceItem.purchase_no == (so.so_no or ""),
                        PmcClearanceItem.model_code == model,
                        PmcClearanceItem.from_station == fr,
                        PmcClearanceItem.to_station == to,
                        PmcClearanceItem.line_key == lk,
                    )
                    .first()
                )
                if before is None:
                    before = (
                        db.query(PmcClearanceItem)
                        .filter(
                            PmcClearanceItem.purchase_no == (so.so_no or ""),
                            PmcClearanceItem.model_code == model,
                            PmcClearanceItem.from_station == fr,
                            PmcClearanceItem.to_station == to,
                            or_(
                                PmcClearanceItem.line_key == "",
                                PmcClearanceItem.line_key.is_(None),
                            ),
                        )
                        .first()
                    )
                was_open = bool(before and before.status == "open")
                row = upsert_clearance_item(
                    db,
                    so=so,
                    model_code=model,
                    order_qty=qty,
                    from_station=fr,
                    to_station=to,
                    line_key=lk,
                )
                if not row:
                    continue
                if row.status == "done" and was_open:
                    closed += 1
                elif not before and row.status == "open":
                    opened += 1
                elif row.status == "open":
                    updated += 1
    db.flush()
    return {"orders": len(orders), "opened": opened, "updated": updated, "closed": closed}


def reschedule_item(
    db: Session,
    item_id: int,
    *,
    due_at: datetime,
    owner_user: str = "",
    note: str = "",
    set_by: str = "",
) -> PmcClearanceItem:
    row = db.query(PmcClearanceItem).filter(PmcClearanceItem.id == int(item_id)).first()
    if not row:
        raise ValueError("清尾项不存在")
    if row.status != "open":
        raise ValueError("仅进行中的清尾可设二次/三次期限")
    nxt = int(row.current_round or 1) + 1
    if nxt > CLEARANCE_MAX_ROUNDS:
        raise ValueError(f"最多设定 {CLEARANCE_MAX_ROUNDS} 轮清尾")
    # 标记上一轮 overdue（若已到期）或 pending→由开会主动延期
    prev = (
        db.query(PmcClearanceRound)
        .filter(
            PmcClearanceRound.item_id == row.id,
            PmcClearanceRound.round_no == int(row.current_round or 1),
        )
        .order_by(PmcClearanceRound.id.desc())
        .first()
    )
    if prev and prev.result == "pending":
        if row.due_at and row.due_at < _now() and int(row.remain_qty or 0) > 0:
            prev.result = "overdue"
        else:
            prev.result = "cleared"  # 未到期主动改期，上一轮记为已处理

    owner = (owner_user or row.owner_user or "").strip()
    row.current_round = nxt
    row.due_at = due_at
    row.owner_user = owner
    row.escalation_level = _level_for_overdue(int(row.overdue_count or 0))
    row.updated_at = _now()
    db.add(
        PmcClearanceRound(
            item_id=row.id,
            round_no=nxt,
            due_at=due_at,
            owner_user=owner,
            set_by=(set_by or "").strip(),
            set_at=_now(),
            note=(note or "").strip()[:256] or f"第{nxt}次清尾",
            result="pending",
        )
    )
    db.flush()
    return row


def process_overdues(db: Session) -> dict[str, Any]:
    """扫到期未清零项：超期计数 + 升级待办。"""
    now = _now()
    rows = (
        db.query(PmcClearanceItem)
        .filter(
            PmcClearanceItem.status == "open",
            PmcClearanceItem.due_at.isnot(None),
            PmcClearanceItem.due_at < now,
            PmcClearanceItem.remain_qty > 0,
        )
        .all()
    )
    n = 0
    for row in rows:
        # 本轮若仍 pending → 标 overdue 并 +1（每轮只计一次：用 round.result）
        rnd = (
            db.query(PmcClearanceRound)
            .filter(
                PmcClearanceRound.item_id == row.id,
                PmcClearanceRound.round_no == int(row.current_round or 1),
                PmcClearanceRound.result == "pending",
            )
            .first()
        )
        if not rnd:
            continue
        rnd.result = "overdue"
        row.overdue_count = min(CLEARANCE_MAX_ROUNDS, int(row.overdue_count or 0) + 1)
        level = _level_for_overdue(row.overdue_count)
        row.escalation_level = level
        row.updated_at = now
        users = _escalation_users(db, level, row.owner_user or "")
        label = _OVERDUE_LABEL.get(row.overdue_count, "超期")
        push_todos(
            db,
            biz_type=_biz_for_level(level),
            biz_id=row.id,
            to_users=users,
            title=f"清尾{label} {row.purchase_no}",
            summary=(
                f"{row.model_code} {_station_label(row.from_station)}→{_station_label(row.to_station)} "
                f"剩余 {row.remain_qty} 片未交下一工序"
            ),
            path=f"/planning/pmc-clearance?id={row.id}",
            from_user="system",
        )
        n += 1
    db.flush()
    return {"overdue_marked": n}


def list_items(
    db: Session,
    *,
    status: str = "open",
    overdue_min: int | None = None,
    station: str = "",
    owner: str = "",
    q: str = "",
    limit: int = 200,
    offset: int = 0,
) -> dict[str, Any]:
    query = db.query(PmcClearanceItem)
    st = (status or "").strip()
    if st and st != "all":
        query = query.filter(PmcClearanceItem.status == st)
    if overdue_min is not None and int(overdue_min) > 0:
        query = query.filter(PmcClearanceItem.overdue_count >= int(overdue_min))
    if (station or "").strip():
        s = station.strip()
        query = query.filter(
            or_(PmcClearanceItem.from_station == s, PmcClearanceItem.to_station == s)
        )
    if (owner or "").strip():
        query = query.filter(PmcClearanceItem.owner_user.ilike(f"%{owner.strip()}%"))
    if (q or "").strip():
        needle = f"%{q.strip()}%"
        query = query.filter(
            or_(
                PmcClearanceItem.purchase_no.ilike(needle),
                PmcClearanceItem.model_code.ilike(needle),
            )
        )
    total = query.count()
    rows = (
        query.order_by(
            PmcClearanceItem.overdue_count.desc(),
            PmcClearanceItem.due_at.asc(),
            PmcClearanceItem.id.desc(),
        )
        .offset(max(0, int(offset or 0)))
        .limit(max(1, min(1000, int(limit or 200))))
        .all()
    )
    return {
        "total": total,
        "items": [item_to_dict(r, db=db) for r in rows],
    }


def clearance_alert_index(
    db: Session,
    purchase_models: list[tuple[str, str]],
) -> dict[tuple[str, str], dict[str, Any]]:
    """订单进度用：按 (purchase_no, model_code) 取最紧急的一条 open 清尾告警。"""
    pns = sorted({(p or "").strip() for p, _ in purchase_models if (p or "").strip()})
    if not pns:
        return {}
    rows = (
        db.query(PmcClearanceItem)
        .filter(
            PmcClearanceItem.status == "open",
            PmcClearanceItem.remain_qty > 0,
            PmcClearanceItem.purchase_no.in_(pns),
        )
        .all()
    )
    now = _now()
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        key = ((row.purchase_no or "").strip(), _normalize_model(row.model_code or "").upper())
        rh = _remain_hours(row.due_at, now=now)
        level = _alert_level(rh, remain_qty=int(row.remain_qty or 0))
        if level == "none":
            continue
        cand = {
            "clearance_item_id": int(row.id),
            "clearance_alert": True,
            "clearance_alert_level": level,
            "clearance_remain_hours": rh,
            "clearance_due_at": row.due_at.isoformat(sep=" ", timespec="seconds") if row.due_at else "",
            "clearance_remain_qty": int(row.remain_qty or 0),
            "clearance_edge_label": f"{_station_label(row.from_station)}→{_station_label(row.to_station)}",
            "clearance_overdue_label": _OVERDUE_LABEL.get(min(int(row.overdue_count or 0), 3), ""),
            "clearance_path": f"/planning/pmc-clearance?id={row.id}",
        }
        prev = out.get(key)
        if not prev:
            out[key] = cand
            continue
        # 更紧急优先：overdue > warn；同级取剩余更少
        rank = {"overdue": 2, "warn": 1, "none": 0}
        if rank.get(level, 0) > rank.get(str(prev.get("clearance_alert_level") or ""), 0):
            out[key] = cand
        elif level == prev.get("clearance_alert_level") and (rh or 0) < float(
            prev.get("clearance_remain_hours") or 0
        ):
            out[key] = cand
    return out


def get_item(db: Session, item_id: int) -> dict[str, Any]:
    row = db.query(PmcClearanceItem).filter(PmcClearanceItem.id == int(item_id)).first()
    if not row:
        raise ValueError("清尾项不存在")
    return item_to_dict(row, include_barcodes=True, db=db)


def list_archive(
    db: Session,
    *,
    q: str = "",
    limit: int = 200,
    offset: int = 0,
) -> dict[str, Any]:
    return list_items(
        db,
        status="done",
        q=q,
        limit=limit,
        offset=offset,
    )


def tick_clearance(db: Session, *, purchase_no: str = "") -> dict[str, Any]:
    """刷新差额 + 处理超期（可供 cron / 页面触发）。"""
    refreshed = refresh_clearance(db, purchase_no=purchase_no)
    overdue = process_overdues(db)
    db.commit()
    return {**refreshed, **overdue}
