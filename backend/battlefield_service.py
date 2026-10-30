"""生产战场棋盘：日排班 × 线体 × 在制订单 × 异常/停线聚合。"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from models import (
    AoiBoardResult,
    BoardRepairTicket,
    ErpSalesOrderLine,
    HrEmployee,
    HrLeaveRecord,
    IctBoardResult,
    ProcessStationRecord,
    ProdLineDayMember,
    ProdLineDayRoster,
    ProdLineStop,
    ProductionOrder,
)
from mrs_master_service import list_process_routes, list_prod_lines
from planning_service import _match_so_line

# 无薪酬主数据时的默认时薪（元/小时）；后续可换费率表
DEFAULT_HOURLY_RATE: dict[str, float] = {
    "SMT": 35.0,
    "DIP": 32.0,
    "TF": 30.0,
    "ATE": 30.0,
    "ZZ": 28.0,
    "BZ": 26.0,
    "WH": 25.0,
}
DEFAULT_SHIFT_HOURS = 8.0

# 旧工位码 → 部门工序（无 MRS 路由时兜底）
_LEGACY_STATION_PROCESS = {
    "smt": "SMT",
    "dip": "DIP",
    "coat": "TF",
    "ict": "ATE",
    "burn": "ATE",
    "fct": "ATE",
    "assy_fct": "ATE",
    "assy": "ZZ",
    "prep": "SMT",
}

# 预警：未关维修≥1 或 当日 FAIL≥此值
FAIL_WARN_THRESHOLD = 5

# 部门链：SMT → DIP → 涂覆 → 测试 → 组装 → 包装 → 仓库
BOARD_PROCESS_ORDER = ("SMT", "DIP", "TF", "ATE", "ZZ", "BZ", "WH")
BOARD_PROCESS_LABEL = {
    "SMT": "SMT",
    "DIP": "DIP",
    "TF": "涂覆",
    "ATE": "测试",
    "ZZ": "组装",
    "BZ": "包装",
    "WH": "仓库",
}
# MRS 无仓库线体：合成一个部门槽位，用于排班/班长/停线
WAREHOUSE_SLOT = {
    "line_no": "WH",
    "line_name": "仓库",
    "process": "WH",
    "process_label": "仓库",
}

MO_ACTIVE = frozenset({"released", "issuing", "in_process", "qa"})


def _norm_shift(shift: str) -> str:
    s = (shift or "day").strip().lower()
    return "night" if s in ("night", "晚", "晚班", "n") else "day"


def _norm_date(work_date: str) -> str:
    raw = (work_date or "").strip()
    if not raw:
        return date.today().isoformat()
    return raw[:10]


def _day_bounds(work_date: str) -> tuple[datetime, datetime]:
    d = datetime.strptime(_norm_date(work_date), "%Y-%m-%d")
    return d, d + timedelta(days=1)


def board_lines() -> list[dict[str, Any]]:
    """部门链线体：SMT/DIP/涂覆/测试/组装/包装 + 仓库槽位。"""
    out: list[dict[str, Any]] = []
    for row in list_prod_lines(include_locked=False):
        t = (row.get("type") or "").strip().upper()
        if t not in BOARD_PROCESS_ORDER or t == "WH":
            continue
        out.append(
            {
                "line_no": row["line_no"],
                "line_name": row.get("line_name") or "",
                "process": t,
                "process_label": BOARD_PROCESS_LABEL.get(t, t),
            }
        )
    out.append(dict(WAREHOUSE_SLOT))
    out.sort(
        key=lambda x: (
            BOARD_PROCESS_ORDER.index(x["process"]) if x["process"] in BOARD_PROCESS_ORDER else 99,
            x["line_no"],
        )
    )
    return out


def _leave_employee_ids(db: Session, work_date: str) -> set[int]:
    d = _norm_date(work_date)
    rows = (
        db.query(HrLeaveRecord.employee_id)
        .filter(
            HrLeaveRecord.status == "approved",
            HrLeaveRecord.start_date <= d,
            HrLeaveRecord.end_date >= d,
        )
        .all()
    )
    return {int(r[0]) for r in rows if r[0]}


def _match_line(mo: ProductionOrder, line_no: str, process: str) -> bool:
    ln = (line_no or "").strip()
    if not ln or process == "WH":
        return False
    smt = (mo.work_line_smt or mo.work_line or "").strip()
    dip = (mo.work_line_dip or "").strip()
    legacy = (mo.work_line or "").strip()
    if process == "SMT":
        return ln == smt or (not mo.work_line_smt and ln == legacy)
    if process == "DIP":
        return ln == dip
    # 涂覆/测试/组装/包装：匹配任一在制线字段
    return ln in {smt, dip, legacy} and ln != ""


def _active_mos(db: Session) -> list[ProductionOrder]:
    return (
        db.query(ProductionOrder)
        .filter(ProductionOrder.status.in_(list(MO_ACTIVE)))
        .order_by(ProductionOrder.id.desc())
        .limit(800)
        .all()
    )


def _mos_for_line(mos: list[ProductionOrder], line_no: str, process: str) -> list[ProductionOrder]:
    return [m for m in mos if _match_line(m, line_no, process)]


def _hourly_rate(process: str) -> float:
    return float(DEFAULT_HOURLY_RATE.get((process or "").strip().upper(), 30.0))


def _labor_cost(present: int, process: str) -> float:
    return round(max(0, int(present or 0)) * DEFAULT_SHIFT_HOURS * _hourly_rate(process), 2)


def _station_process_map() -> dict[str, str]:
    out: dict[str, str] = dict(_LEGACY_STATION_PROCESS)
    for r in list_process_routes():
        code = (r.get("route_no") or "").strip()
        typ = (r.get("type") or "").strip().upper()
        if code and typ in BOARD_PROCESS_ORDER:
            out[code.lower()] = typ
            out[code] = typ
    return out


def _load_so_lines_by_so(db: Session, so_ids: set[int]) -> dict[int, list[ErpSalesOrderLine]]:
    if not so_ids:
        return {}
    rows = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id.in_(list(so_ids)))
        .order_by(ErpSalesOrderLine.so_id, ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
        .all()
    )
    out: dict[int, list[ErpSalesOrderLine]] = {}
    for ln in rows:
        out.setdefault(int(ln.so_id), []).append(ln)
    return out


def _mo_unit_price(
    mo: ProductionOrder, lines_by_so: dict[int, list[ErpSalesOrderLine]]
) -> float:
    sid = int(mo.source_so_id) if mo.source_so_id else 0
    if not sid:
        return 0.0
    matched = _match_so_line(
        lines_by_so.get(sid) or [],
        material_code=mo.material_code or "",
        bom_model_id=getattr(mo, "bom_model_id", None),
    )
    if not matched:
        return 0.0
    return float(matched.unit_price or 0)


def _daily_pass_by_mo_process(
    db: Session, *, work_date: str, mo_ids: set[int]
) -> dict[tuple[int, str], float]:
    """当日工序合格产出：按 (mo_id, process) 汇总。"""
    if not mo_ids:
        return {}
    start, end = _day_bounds(work_date)
    rows = (
        db.query(ProcessStationRecord)
        .filter(
            ProcessStationRecord.mo_id.in_(list(mo_ids)),
            ProcessStationRecord.result == "pass",
            ProcessStationRecord.created_at >= start,
            ProcessStationRecord.created_at < end,
        )
        .all()
    )
    st_map = _station_process_map()
    out: dict[tuple[int, str], float] = {}
    for r in rows:
        proc = st_map.get((r.station or "").strip()) or st_map.get((r.station or "").strip().lower())
        if not proc:
            continue
        key = (int(r.mo_id), proc)
        out[key] = out.get(key, 0.0) + float(r.qty or 0)
    return out


def _line_output_value(
    *,
    process: str,
    line_mos: list[ProductionOrder],
    price_by_mo: dict[int, float],
    daily_pass: dict[tuple[int, str], float],
) -> tuple[float, int]:
    """产值：优先当日过站合格数×单价；SMT/DIP 无过站时回退在制数量×单价。
    返回 (产值, 缺单价的在制单数)。
    """
    value = 0.0
    missing = 0
    for m in line_mos:
        up = float(price_by_mo.get(int(m.id), 0) or 0)
        if up <= 0:
            missing += 1
            continue
        pass_qty = float(daily_pass.get((int(m.id), process), 0) or 0)
        if pass_qty > 0:
            value += pass_qty * up
            continue
        if process in ("SMT", "DIP"):
            q = float(m.issued_sets or 0)
            if q <= 0:
                q = float(m.qty or 0)
            value += q * up
    return round(value, 2), missing


def _fail_counts_for_keys(
    db: Session,
    *,
    work_date: str,
    purchase_nos: set[str],
    mo_nos: set[str],
    line_no: str,
) -> dict[str, int]:
    start, end = _day_bounds(work_date)
    aoi_q = db.query(func.count(AoiBoardResult.id)).filter(
        func.upper(AoiBoardResult.result).in_(("FAIL", "NG", "FALSE")),
        AoiBoardResult.tested_at.isnot(None),
        AoiBoardResult.tested_at >= start,
        AoiBoardResult.tested_at < end,
    )
    conds = []
    if purchase_nos:
        conds.append(AoiBoardResult.purchase_no.in_(list(purchase_nos)))
    if line_no:
        conds.append(AoiBoardResult.line_name.ilike(f"%{line_no}%"))
    if conds:
        aoi_q = aoi_q.filter(or_(*conds))
    else:
        aoi_q = aoi_q.filter(False)
    aoi_n = int(aoi_q.scalar() or 0)

    ict_n = 0
    if purchase_nos:
        ict_n = int(
            db.query(func.count(IctBoardResult.id))
            .filter(
                func.upper(IctBoardResult.result).in_(("FAIL", "NG", "FALSE")),
                IctBoardResult.tested_at.isnot(None),
                IctBoardResult.tested_at >= start,
                IctBoardResult.tested_at < end,
                IctBoardResult.purchase_no.in_(list(purchase_nos)),
            )
            .scalar()
            or 0
        )
    _ = mo_nos  # 预留：ICT 无 mo_no 字段时靠销售单号对齐

    return {"aoi_fail": aoi_n, "ict_fail": ict_n, "fail_total": aoi_n + ict_n}


def _open_repairs(
    db: Session, *, purchase_nos: set[str], mo_nos: set[str]
) -> list[dict[str, Any]]:
    if not purchase_nos and not mo_nos:
        return []
    q = db.query(BoardRepairTicket).filter(BoardRepairTicket.status.in_(("open", "repairing")))
    conds = []
    if purchase_nos:
        conds.append(BoardRepairTicket.purchase_no.in_(list(purchase_nos)))
    if hasattr(BoardRepairTicket, "mo_no") and mo_nos:
        # BoardRepairTicket may not have mo_no — use purchase only
        pass
    if conds:
        q = q.filter(or_(*conds))
    else:
        return []
    rows = q.order_by(BoardRepairTicket.id.desc()).limit(80).all()
    return [
        {
            "id": r.id,
            "barcode": r.barcode,
            "fail_station": r.fail_station or "",
            "purchase_no": r.purchase_no or "",
            "model_code": r.model_code or "",
            "status": r.status,
            "remark": r.remark or "",
            "opened_at": r.opened_at.isoformat() if r.opened_at else "",
        }
        for r in rows
    ]


def _employee_map(db: Session, ids: set[int]) -> dict[int, HrEmployee]:
    if not ids:
        return {}
    rows = db.query(HrEmployee).filter(HrEmployee.id.in_(list(ids))).all()
    return {int(r.id): r for r in rows}


def seed_roster_from_hr(
    db: Session, *, work_date: str, shift: str, user: str = "", line_no: str = ""
) -> dict[str, Any]:
    """按花名册 work_line 带入当日名单；不清空已有手工名单时按线覆盖同步源。"""
    work_date = _norm_date(work_date)
    shift = _norm_shift(shift)
    lines = board_lines()
    if line_no:
        lines = [x for x in lines if x["line_no"] == line_no]
    seeded = 0
    for ln in lines:
        code = ln["line_no"]
        # 清掉本线 roster_sync 来源，保留 manual
        db.query(ProdLineDayMember).filter(
            ProdLineDayMember.work_date == work_date,
            ProdLineDayMember.shift == shift,
            ProdLineDayMember.line_no == code,
            ProdLineDayMember.source == "roster_sync",
        ).delete(synchronize_session=False)
        existing = {
            int(m.employee_id)
            for m in db.query(ProdLineDayMember)
            .filter(
                ProdLineDayMember.work_date == work_date,
                ProdLineDayMember.shift == shift,
                ProdLineDayMember.line_no == code,
            )
            .all()
        }
        emps = (
            db.query(HrEmployee)
            .filter(
                HrEmployee.is_active.is_(True),
                or_(
                    HrEmployee.work_line == code,
                    HrEmployee.work_line.ilike(f"%{code}%"),
                ),
            )
            .all()
        )
        roster = (
            db.query(ProdLineDayRoster)
            .filter(
                ProdLineDayRoster.work_date == work_date,
                ProdLineDayRoster.shift == shift,
                ProdLineDayRoster.line_no == code,
            )
            .first()
        )
        if not roster:
            roster = ProdLineDayRoster(
                work_date=work_date,
                shift=shift,
                line_no=code,
                headcount_plan=0,
                updated_by=user or "",
            )
            db.add(roster)
            db.flush()
        for emp in emps:
            eid = int(emp.id)
            if eid in existing:
                continue
            db.add(
                ProdLineDayMember(
                    work_date=work_date,
                    shift=shift,
                    line_no=code,
                    employee_id=eid,
                    role="worker",
                    source="roster_sync",
                )
            )
            seeded += 1
            existing.add(eid)
        if not roster.headcount_plan:
            roster.headcount_plan = len(existing)
        roster.updated_by = user or ""
        roster.updated_at = datetime.utcnow()
    db.commit()
    return {"ok": True, "seeded": seeded, "work_date": work_date, "shift": shift}


def save_roster(
    db: Session,
    *,
    work_date: str,
    shift: str,
    line_no: str,
    headcount_plan: int = 0,
    leader_employee_id: Optional[int] = None,
    member_ids: Optional[list[int]] = None,
    remark: str = "",
    user: str = "",
) -> dict[str, Any]:
    work_date = _norm_date(work_date)
    shift = _norm_shift(shift)
    line_no = (line_no or "").strip()
    if not line_no:
        raise ValueError("缺少线体")
    roster = (
        db.query(ProdLineDayRoster)
        .filter(
            ProdLineDayRoster.work_date == work_date,
            ProdLineDayRoster.shift == shift,
            ProdLineDayRoster.line_no == line_no,
        )
        .first()
    )
    if not roster:
        roster = ProdLineDayRoster(work_date=work_date, shift=shift, line_no=line_no)
        db.add(roster)
        db.flush()
    roster.headcount_plan = max(0, int(headcount_plan or 0))
    roster.leader_employee_id = int(leader_employee_id) if leader_employee_id else None
    roster.remark = (remark or "")[:256]
    roster.updated_by = user or ""
    roster.updated_at = datetime.utcnow()

    if member_ids is not None:
        want = {int(x) for x in member_ids if int(x) > 0}
        db.query(ProdLineDayMember).filter(
            ProdLineDayMember.work_date == work_date,
            ProdLineDayMember.shift == shift,
            ProdLineDayMember.line_no == line_no,
        ).delete(synchronize_session=False)
        for eid in want:
            role = "leader" if roster.leader_employee_id and eid == roster.leader_employee_id else "worker"
            db.add(
                ProdLineDayMember(
                    work_date=work_date,
                    shift=shift,
                    line_no=line_no,
                    employee_id=eid,
                    role=role,
                    source="manual",
                )
            )
        if roster.leader_employee_id and roster.leader_employee_id not in want:
            db.add(
                ProdLineDayMember(
                    work_date=work_date,
                    shift=shift,
                    line_no=line_no,
                    employee_id=int(roster.leader_employee_id),
                    role="leader",
                    source="manual",
                )
            )
        if not roster.headcount_plan:
            roster.headcount_plan = len(want) or (1 if roster.leader_employee_id else 0)
    elif roster.leader_employee_id:
        # 确保班长在名单里
        exists = (
            db.query(ProdLineDayMember)
            .filter(
                ProdLineDayMember.work_date == work_date,
                ProdLineDayMember.shift == shift,
                ProdLineDayMember.line_no == line_no,
                ProdLineDayMember.employee_id == roster.leader_employee_id,
            )
            .first()
        )
        if not exists:
            db.add(
                ProdLineDayMember(
                    work_date=work_date,
                    shift=shift,
                    line_no=line_no,
                    employee_id=int(roster.leader_employee_id),
                    role="leader",
                    source="manual",
                )
            )
        else:
            exists.role = "leader"
    db.commit()
    return get_battlefield(db, work_date=work_date, shift=shift)


def open_stop(
    db: Session,
    *,
    work_date: str,
    shift: str,
    line_no: str,
    reason: str,
    so_no: str = "",
    mo_no: str = "",
    user: str = "",
    remark: str = "",
) -> dict[str, Any]:
    work_date = _norm_date(work_date)
    shift = _norm_shift(shift)
    line_no = (line_no or "").strip()
    reason = (reason or "").strip()
    if not line_no or not reason:
        raise ValueError("线体与停线原因必填")
    # 同线同班已有 open 则更新原因
    row = (
        db.query(ProdLineStop)
        .filter(
            ProdLineStop.work_date == work_date,
            ProdLineStop.shift == shift,
            ProdLineStop.line_no == line_no,
            ProdLineStop.status == "open",
        )
        .first()
    )
    if row:
        row.reason = reason[:512]
        row.so_no = (so_no or "")[:64]
        row.mo_no = (mo_no or "")[:64]
        row.remark = (remark or "")[:256]
        row.opened_by = user or row.opened_by
    else:
        row = ProdLineStop(
            work_date=work_date,
            shift=shift,
            line_no=line_no,
            reason=reason[:512],
            so_no=(so_no or "")[:64],
            mo_no=(mo_no or "")[:64],
            level="stop",
            status="open",
            opened_by=user or "",
            remark=(remark or "")[:256],
        )
        db.add(row)
    db.commit()
    db.refresh(row)
    return _stop_dict(row)


def release_stop(db: Session, *, stop_id: int, user: str = "") -> dict[str, Any]:
    row = db.query(ProdLineStop).filter(ProdLineStop.id == int(stop_id)).first()
    if not row:
        raise ValueError("停线记录不存在")
    if row.status != "open":
        return _stop_dict(row)
    row.status = "released"
    row.released_by = user or ""
    row.released_at = datetime.utcnow()
    db.commit()
    db.refresh(row)
    return _stop_dict(row)


def _stop_dict(row: ProdLineStop) -> dict[str, Any]:
    return {
        "id": row.id,
        "work_date": row.work_date,
        "shift": row.shift,
        "line_no": row.line_no,
        "so_no": row.so_no or "",
        "mo_no": row.mo_no or "",
        "reason": row.reason or "",
        "level": row.level or "stop",
        "status": row.status,
        "opened_by": row.opened_by or "",
        "released_by": row.released_by or "",
        "opened_at": row.opened_at.isoformat() if row.opened_at else "",
        "released_at": row.released_at.isoformat() if row.released_at else "",
        "remark": row.remark or "",
    }


def get_battlefield(db: Session, *, work_date: str = "", shift: str = "day") -> dict[str, Any]:
    work_date = _norm_date(work_date)
    shift = _norm_shift(shift)
    lines_meta = board_lines()
    leave_ids = _leave_employee_ids(db, work_date)
    mos_all = _active_mos(db)

    rosters = (
        db.query(ProdLineDayRoster)
        .filter(ProdLineDayRoster.work_date == work_date, ProdLineDayRoster.shift == shift)
        .all()
    )
    roster_by = {r.line_no: r for r in rosters}
    members = (
        db.query(ProdLineDayMember)
        .filter(ProdLineDayMember.work_date == work_date, ProdLineDayMember.shift == shift)
        .all()
    )
    members_by: dict[str, list[ProdLineDayMember]] = {}
    emp_ids: set[int] = set()
    for m in members:
        members_by.setdefault(m.line_no, []).append(m)
        emp_ids.add(int(m.employee_id))
    for r in rosters:
        if r.leader_employee_id:
            emp_ids.add(int(r.leader_employee_id))
    emap = _employee_map(db, emp_ids)

    stops = (
        db.query(ProdLineStop)
        .filter(
            ProdLineStop.work_date == work_date,
            ProdLineStop.shift == shift,
            ProdLineStop.status == "open",
        )
        .all()
    )
    stop_by = {s.line_no: s for s in stops}

    so_ids = {int(m.source_so_id) for m in mos_all if m.source_so_id}
    lines_by_so = _load_so_lines_by_so(db, so_ids)
    price_by_mo = {int(m.id): _mo_unit_price(m, lines_by_so) for m in mos_all}
    daily_pass = _daily_pass_by_mo_process(
        db, work_date=work_date, mo_ids={int(m.id) for m in mos_all}
    )

    line_items: list[dict[str, Any]] = []
    total_plan = 0
    total_present = 0
    total_leave = 0
    total_stops = len(stops)
    total_labor = 0.0
    total_output = 0.0
    total_price_missing = 0

    for meta in lines_meta:
        line_no = meta["line_no"]
        process = meta["process"]
        roster = roster_by.get(line_no)
        mems = members_by.get(line_no) or []
        people: list[dict[str, Any]] = []
        on_leave = 0
        present = 0
        for m in mems:
            emp = emap.get(int(m.employee_id))
            if not emp:
                continue
            left = int(m.employee_id) in leave_ids
            if left:
                on_leave += 1
            else:
                present += 1
            people.append(
                {
                    "employee_id": int(m.employee_id),
                    "employee_no": emp.employee_no or "",
                    "name": emp.name or "",
                    "role": m.role or "worker",
                    "on_leave": left,
                    "source": m.source or "",
                }
            )
        leader = None
        lid = int(roster.leader_employee_id) if roster and roster.leader_employee_id else None
        if lid:
            le = emap.get(lid)
            if le:
                leader = {
                    "employee_id": lid,
                    "employee_no": le.employee_no or "",
                    "name": le.name or "",
                    "on_leave": lid in leave_ids,
                }
            if not any(p["employee_id"] == lid for p in people):
                people.insert(
                    0,
                    {
                        "employee_id": lid,
                        "employee_no": (le.employee_no if le else "") or "",
                        "name": (le.name if le else "") or "",
                        "role": "leader",
                        "on_leave": lid in leave_ids,
                        "source": "roster",
                    },
                )
                if lid in leave_ids:
                    on_leave += 1
                else:
                    present += 1

        plan = int(roster.headcount_plan) if roster and roster.headcount_plan else len(people)
        if plan <= 0:
            plan = len(people)

        line_mos = _mos_for_line(mos_all, line_no, process)
        purchase_nos = {(m.source_so_no or "").strip() for m in line_mos if (m.source_so_no or "").strip()}
        # 部分现场 purchase_no = 销售单号
        mo_nos = {(m.mo_no or "").strip() for m in line_mos if (m.mo_no or "").strip()}
        orders = []
        for m in line_mos[:12]:
            up = float(price_by_mo.get(int(m.id), 0) or 0)
            q = float(m.qty or 0)
            orders.append(
                {
                    "mo_id": m.id,
                    "mo_no": m.mo_no,
                    "so_id": m.source_so_id,
                    "so_no": m.source_so_no or "",
                    "customer_code": (m.stock_owner or "").strip()
                    if (m.stock_owner or "") not in ("internal", "kgw")
                    else "",
                    "material_code": m.material_code or "",
                    "material_name": m.material_name or "",
                    "qty": q,
                    "status": m.status or "",
                    "issued_sets": float(m.issued_sets or 0),
                    "unit_price": up,
                    "amount": round(q * up, 2) if up > 0 else 0.0,
                }
            )
        repairs = _open_repairs(db, purchase_nos=purchase_nos, mo_nos=mo_nos)
        fails = _fail_counts_for_keys(
            db, work_date=work_date, purchase_nos=purchase_nos, mo_nos=mo_nos, line_no=line_no
        )
        stop = stop_by.get(line_no)
        status = "normal"
        if stop:
            status = "stopped"
        elif len(repairs) >= 1 or fails["fail_total"] >= FAIL_WARN_THRESHOLD:
            status = "warn"
        if not leader:
            # 无班长仅作轻提示，不单独升预警（停线优先）
            pass

        labor = _labor_cost(present, process)
        output, price_missing = _line_output_value(
            process=process,
            line_mos=line_mos,
            price_by_mo=price_by_mo,
            daily_pass=daily_pass,
        )
        profit = round(output - labor, 2)

        total_plan += plan
        total_present += present
        total_leave += on_leave
        total_labor += labor
        total_output += output
        total_price_missing += price_missing

        line_items.append(
            {
                "line_no": line_no,
                "line_name": meta["line_name"],
                "process": process,
                "process_label": meta["process_label"],
                "status": status,
                "headcount_plan": plan,
                "headcount_present": present,
                "headcount_leave": on_leave,
                "leader": leader,
                "people": people,
                "orders": orders,
                "order_count": len(line_mos),
                "repair_open": len(repairs),
                "repairs": repairs[:20],
                "aoi_fail": fails["aoi_fail"],
                "ict_fail": fails["ict_fail"],
                "fail_total": fails["fail_total"],
                "stop": _stop_dict(stop) if stop else None,
                "remark": (roster.remark if roster else "") or "",
                "hourly_rate": _hourly_rate(process),
                "shift_hours": DEFAULT_SHIFT_HOURS,
                "labor_cost": labor,
                "output_value": output,
                "profit": profit,
                "price_missing": price_missing,
            }
        )

    columns = []
    for proc in BOARD_PROCESS_ORDER:
        cols = [x for x in line_items if x["process"] == proc]
        columns.append(
            {
                "process": proc,
                "process_label": BOARD_PROCESS_LABEL.get(proc, proc),
                "lines": cols,
                "labor_cost": round(sum(float(x.get("labor_cost") or 0) for x in cols), 2),
                "output_value": round(sum(float(x.get("output_value") or 0) for x in cols), 2),
                "profit": round(sum(float(x.get("profit") or 0) for x in cols), 2),
            }
        )

    return {
        "work_date": work_date,
        "shift": shift,
        "shift_label": "晚班" if shift == "night" else "白班",
        "fail_warn_threshold": FAIL_WARN_THRESHOLD,
        "economics_note": "人工=实到×班时×默认时薪；产值=当日过站合格×单价（SMT/DIP无过站则用在制数量）；利润=产值−人工（未扣物料）",
        "summary": {
            "line_count": len(line_items),
            "headcount_plan": total_plan,
            "headcount_present": total_present,
            "headcount_leave": total_leave,
            "stop_count": total_stops,
            "warn_count": sum(1 for x in line_items if x["status"] == "warn"),
            "no_leader_count": sum(1 for x in line_items if not x.get("leader")),
            "labor_cost": round(total_labor, 2),
            "output_value": round(total_output, 2),
            "profit": round(total_output - total_labor, 2),
            "price_missing": total_price_missing,
        },
        "columns": columns,
        "lines": line_items,
        "stops": [_stop_dict(s) for s in stops],
    }
