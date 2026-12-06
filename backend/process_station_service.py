"""工序记录。上一道没合格，下一道不能判合格。"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from models import ProcessStationRecord, ProductionOrder
from mrs_master_service import find_route, list_process_routes, type_label
from plant_station import PLANT_CATALOG_ORDER, PLANT_STATION_LABELS, to_plant_station

# MRS 工序类型顺序
_TYPE_SEQ = ("SMT", "DIP", "ATE", "TF", "ZZ", "BZ")


def _all_stations() -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for code in PLANT_CATALOG_ORDER:
        if code in seen or code not in PLANT_STATION_LABELS:
            continue
        seen.add(code)
        out.append((code, PLANT_STATION_LABELS[code]))
    for code, name in PLANT_STATION_LABELS.items():
        if code not in seen:
            out.append((code, name))
    return out


STATIONS: list[tuple[str, str]] = _all_stations()


def _station_name_map() -> dict[str, str]:
    return {code: name for code, name in _all_stations()}


STATION_NAME = _station_name_map()


def station_options() -> list[dict]:
    rows = list_process_routes()
    return [
        {
            "code": r["route_no"],
            "name": r["route_name"],
            "type": r.get("type") or "",
            "type_label": r.get("type_label") or "",
            "label": r.get("label") or r["route_no"],
        }
        for r in rows
    ]


def _now() -> datetime:
    return datetime.utcnow()


def _last(db: Session, mo_id: int, station: str) -> Optional[ProcessStationRecord]:
    return (
        db.query(ProcessStationRecord)
        .filter(ProcessStationRecord.mo_id == mo_id, ProcessStationRecord.station == station)
        .order_by(ProcessStationRecord.id.desc())
        .first()
    )


def _has(db: Session, mo_id: int, station: str) -> bool:
    return _last(db, mo_id, station) is not None


def _require_pass(db: Session, mo_id: int, station: str, label: str) -> None:
    row = _last(db, mo_id, station)
    if not row or row.result != "pass":
        raise ValueError(f"{label}还没合格，不能往下")


def _type_has_pass(db: Session, mo_id: int, type_code: str) -> bool:
    from plant_station import station_read_aliases

    codes: set[str] = set()
    for r in list_process_routes():
        if (r.get("type") or "") != type_code:
            continue
        for a in station_read_aliases(str(r.get("route_no") or "")):
            codes.add(a)
    if not codes:
        return False
    return (
        db.query(ProcessStationRecord)
        .filter(
            ProcessStationRecord.mo_id == mo_id,
            ProcessStationRecord.station.in_(list(codes)),
            ProcessStationRecord.result == "pass",
        )
        .first()
        is not None
    )


def _assert_can_pass(db: Session, mo: ProductionOrder, station: str) -> None:
    issued = float(mo.issued_sets or 0)
    plant = to_plant_station(station) or (station or "").strip()
    route = find_route(plant) or find_route(station)

    # 本厂工序：按大类链卡控（同类型内可平行；允许跨类型跳过中间段若更早类型已有合格）
    if route:
        t = (route.get("type") or "").strip()
        if t in ("SMT", "DIP") and issued <= 1e-6:
            raise ValueError("还没领料，不能上线")
        if t in _TYPE_SEQ:
            idx = _TYPE_SEQ.index(t)
            if idx > 0:
                earlier_ok = any(_type_has_pass(db, mo.id, _TYPE_SEQ[i]) for i in range(idx))
                if not earlier_ok:
                    prev = _TYPE_SEQ[idx - 1]
                    raise ValueError(
                        f"{type_label(prev)}还没合格，不能做{route.get('route_name') or plant or station}"
                    )
        return

    if station in ("prep", "smt") and issued <= 1e-6:
        raise ValueError("还没领料，不能上线")
    # 成型在 SMT AOI 之后：做成型需先过 SMT AOI（若路线勾了）
    if station == "prep" and _has(db, mo.id, "smt"):
        _require_pass(db, mo.id, "smt", "SMT AOI")
    elif station == "dip":
        _require_pass(db, mo.id, "smt", "SMT")
    elif station == "ict":
        _require_pass(db, mo.id, "smt", "SMT")
        if _has(db, mo.id, "dip"):
            _require_pass(db, mo.id, "dip", "DIP")
    elif station == "burn":
        _require_pass(db, mo.id, "ict", "ICT")
    elif station == "fct":
        if _has(db, mo.id, "burn"):
            _require_pass(db, mo.id, "burn", "烧录")
        else:
            _require_pass(db, mo.id, "ict", "ICT")
    elif station == "coat":
        _require_pass(db, mo.id, "fct", "FCT")
    elif station == "assy":
        _require_pass(db, mo.id, "fct", "单板FCT")
    elif station == "assy_fct":
        _require_pass(db, mo.id, "assy", "组装")


def record_to_dict(row: ProcessStationRecord) -> dict:
    return {
        "id": row.id,
        "mo_id": row.mo_id,
        "mo_no": row.mo_no,
        "so_no": row.so_no,
        "material_code": row.material_code,
        "material_name": row.material_name,
        "station": row.station,
        "station_name": row.station_name,
        "result": row.result,
        "result_name": "合格" if row.result == "pass" else "不合格",
        "qty": row.qty,
        "fail_qty": row.fail_qty,
        "lot_no": row.lot_no,
        "fixture_no": row.fixture_no,
        "operator": row.operator,
        "remark": row.remark,
        "created_by": row.created_by,
        "created_at": row.created_at.isoformat(timespec="seconds") if row.created_at else "",
    }


def create_station_record(
    db: Session,
    *,
    mo_no: str,
    station: str,
    result: str,
    qty: float,
    fail_qty: float = 0,
    lot_no: str = "",
    fixture_no: str = "",
    operator: str = "",
    remark: str = "",
    user: str = "",
) -> ProcessStationRecord:
    code = (station or "").strip()
    names = _station_name_map()
    if code not in names:
        raise ValueError("工序不对")
    verdict = (result or "").strip()
    if verdict not in ("pass", "fail"):
        raise ValueError("结果只能是合格或不合格")
    q = float(qty or 0)
    if q <= 0:
        raise ValueError("数量须大于 0")
    mo = db.query(ProductionOrder).filter(ProductionOrder.mo_no == (mo_no or "").strip()).first()
    if not mo:
        raise ValueError(f"找不到加工单 {mo_no}")
    if mo.status in ("void", "draft"):
        raise ValueError("加工单还没下达，不能记工序")
    if q > float(mo.qty or 0) + 1e-6:
        raise ValueError(f"数量 {q:g} 超过加工数量 {float(mo.qty or 0):g}")
    bad = float(fail_qty or 0)
    if verdict == "fail" and bad <= 0:
        bad = q
    if bad < 0 or bad > q + 1e-6:
        raise ValueError("不合格数量不能大于本次数")
    if verdict == "pass":
        _assert_can_pass(db, mo, code)
    row = ProcessStationRecord(
        mo_id=mo.id,
        mo_no=mo.mo_no,
        so_no=mo.source_so_no or "",
        material_code=mo.material_code or "",
        material_name=mo.material_name or "",
        station=code,
        station_name=names[code],
        result=verdict,
        qty=q,
        fail_qty=bad if verdict == "fail" else 0,
        lot_no=(lot_no or "").strip(),
        fixture_no=(fixture_no or "").strip(),
        operator=(operator or user or "").strip(),
        remark=(remark or "").strip(),
        created_by=user,
        created_at=_now(),
    )
    db.add(row)
    db.flush()
    return row


_STATUS_NAME = {
    "draft": "草稿",
    "released": "已下达",
    "issuing": "领料中",
    "in_process": "在制",
    "qa": "待检",
    "fg_done": "已入库",
    "closed": "已结案",
    "void": "作废",
}
_LABEL_CODE = {name: code for code, name in _all_stations()}


def board_rows(db: Session, *, q: str = "", station: str = "", limit: int = 200) -> list[dict]:
    """打开页面就看到加工单，不用先录入才有数据。"""
    query = db.query(ProductionOrder).filter(ProductionOrder.status.notin_(("void", "draft")))
    text = (q or "").strip()
    if text:
        like = f"%{text}%"
        query = query.filter(
            or_(
                ProductionOrder.mo_no.like(like),
                ProductionOrder.source_so_no.like(like),
                ProductionOrder.material_code.like(like),
                ProductionOrder.material_name.like(like),
            )
        )
    mos = query.order_by(ProductionOrder.id.desc()).limit(limit).all()
    want = (station or "").strip()
    items = []
    for mo in mos:
        done = mo.status in ("fg_done", "closed")
        label = "" if done else stuck_label(db, mo)
        code = "" if done else _LABEL_CODE.get(label, "")
        if want and code != want:
            continue
        if done:
            hint = "已入库"
        elif label == "领料":
            hint = "还没领料"
        elif not label:
            hint = "测试已合格，可以入库"
        else:
            hint = f"卡在{label}"
        items.append(
            {
                "id": mo.id,
                "mo_no": mo.mo_no,
                "so_no": mo.source_so_no or "",
                "material_code": mo.material_code or "",
                "material_name": mo.material_name or "",
                "qty": mo.qty,
                "issued_sets": mo.issued_sets,
                "fg_qty": mo.fg_qty,
                "status": mo.status,
                "status_name": _STATUS_NAME.get(mo.status, mo.status),
                "stuck": label,
                "next_station": code,
                "hint": hint,
                "can_record": bool(code),
            }
        )
    items.sort(key=lambda x: (0 if x["can_record"] or x["hint"] == "还没领料" else 1, -int(x["id"])))
    return items


def list_station_records(
    db: Session,
    *,
    q: str = "",
    station: str = "",
    limit: int = 300,
) -> list[ProcessStationRecord]:
    query = db.query(ProcessStationRecord)
    text = (q or "").strip()
    if text:
        like = f"%{text}%"
        query = query.filter(
            or_(
                ProcessStationRecord.mo_no.like(like),
                ProcessStationRecord.so_no.like(like),
                ProcessStationRecord.material_code.like(like),
                ProcessStationRecord.lot_no.like(like),
            )
        )
    if (station or "").strip():
        query = query.filter(ProcessStationRecord.station == station.strip())
    return query.order_by(ProcessStationRecord.id.desc()).limit(limit).all()


def stuck_label(db: Session, mo: ProductionOrder) -> str:
    """空字符串表示测试已经合格，可以入库。否则返回卡着的工序名。"""
    if float(mo.issued_sets or 0) <= 1e-6:
        return "领料"
    if not _passed(db, mo.id, "smt"):
        return "SMT"
    if _has(db, mo.id, "prep") and not _passed(db, mo.id, "prep"):
        return "成型"
    if _has(db, mo.id, "dip") and not _passed(db, mo.id, "dip"):
        return "DIP"
    if not _passed(db, mo.id, "ict"):
        return "ICT"
    if _has(db, mo.id, "burn") and not _passed(db, mo.id, "burn"):
        return "烧录"
    if not _passed(db, mo.id, "fct"):
        return "FCT"
    if _has(db, mo.id, "coat") and not _passed(db, mo.id, "coat"):
        return "三防"
    if _has(db, mo.id, "assy") or _has(db, mo.id, "assy_fct"):
        if not _passed(db, mo.id, "assy"):
            return "组装"
        if not _passed(db, mo.id, "assy_fct"):
            return "整机测试"
    return ""


def _passed(db: Session, mo_id: int, station: str) -> bool:
    row = _last(db, mo_id, station)
    return bool(row and row.result == "pass")


def assert_can_inbound(db: Session, mo: ProductionOrder, add_qty: float) -> None:
    issued = float(mo.issued_sets or 0)
    already = float(mo.fg_qty or 0)
    nxt = round(already + float(add_qty or 0), 4)
    if issued + 1e-6 < nxt:
        raise ValueError(f"已领套数 {issued:g}，不能入到 {nxt:g}")
    label = stuck_label(db, mo)
    if label and label != "领料":
        raise ValueError(f"卡在{label}，还没合格，不能入库")
    if label == "领料":
        raise ValueError("还没领料，不能入库")


_STATUS_NAME = {
    "draft": "草稿",
    "released": "已下达",
    "issuing": "领料中",
    "in_process": "在制",
    "qa": "待检",
    "fg_done": "已入库",
    "closed": "结案",
    "void": "作废",
}
_LABEL_CODE = {name: code for code, name in _all_stations()}


def list_station_board(db: Session, *, q: str = "", station: str = "", limit: int = 200) -> list[dict]:
    query = db.query(ProductionOrder).filter(~ProductionOrder.status.in_(["void", "draft"]))
    text = (q or "").strip()
    if text:
        like = f"%{text}%"
        query = query.filter(
            or_(
                ProductionOrder.mo_no.like(like),
                ProductionOrder.source_so_no.like(like),
                ProductionOrder.material_code.like(like),
                ProductionOrder.material_name.like(like),
            )
        )
    mos = query.order_by(ProductionOrder.id.desc()).limit(limit).all()
    want = (station or "").strip()
    items = []
    for mo in mos:
        done = mo.status in ("fg_done", "closed")
        label = "" if done else stuck_label(db, mo)
        code = _LABEL_CODE.get(label, "")
        if want and code != want:
            continue
        if label == "领料":
            action = "去发料"
        elif label:
            action = f"记{label}"
        elif done:
            action = "已入库"
        else:
            action = "可入库"
        items.append(
            {
                "id": mo.id,
                "mo_no": mo.mo_no,
                "so_no": mo.source_so_no or "",
                "material_code": mo.material_code or "",
                "material_name": mo.material_name or "",
                "qty": mo.qty,
                "issued_sets": mo.issued_sets,
                "fg_qty": mo.fg_qty,
                "status": mo.status,
                "status_name": _STATUS_NAME.get(mo.status, mo.status),
                "stuck": label,
                "next_station": code,
                "action": action,
            }
        )
    items.sort(key=lambda x: (0 if x["stuck"] else 1, -int(x["id"])))
    return items


def trace_order(db: Session, q: str) -> dict:
    text = (q or "").strip()
    if not text:
        raise ValueError("请输入订单号、加工单号或料号")
    like = f"%{text}%"
    mos = (
        db.query(ProductionOrder)
        .filter(
            or_(
                ProductionOrder.mo_no.like(like),
                ProductionOrder.source_so_no.like(like),
                ProductionOrder.material_code.like(like),
            )
        )
        .order_by(ProductionOrder.id.desc())
        .limit(20)
        .all()
    )
    if not mos:
        raise ValueError("没有查到这张单")
    out = []
    for mo in mos:
        rows = (
            db.query(ProcessStationRecord)
            .filter(ProcessStationRecord.mo_id == mo.id)
            .order_by(ProcessStationRecord.id.asc())
            .all()
        )
        latest: dict[str, str] = {}
        for row in rows:
            latest[row.station] = row.result
        out.append(
            {
                "mo_no": mo.mo_no,
                "so_no": mo.source_so_no or "",
                "material_code": mo.material_code,
                "material_name": mo.material_name,
                "qty": mo.qty,
                "issued_sets": mo.issued_sets,
                "fg_qty": mo.fg_qty,
                "status": mo.status,
                "stations": [record_to_dict(r) for r in rows],
                "latest": [
                    {"station": code, "station_name": name, "result": latest.get(code, "")}
                    for code, name in _all_stations()
                ],
            }
        )
    return {"items": out}
