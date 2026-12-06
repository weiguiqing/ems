"""订单行级工序人工确认（成型等不走扫码）。"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Iterable

from sqlalchemy.orm import Session

from models import OpsAuditLog, ProcessScanRecord, SrmOrder, StationManualConfirm

STATION_PREP = "prep"
STATUS_PENDING = "pending"
STATUS_DONE = "done"

# 成型确认权限在 API 层按角色管理勾选（订单进度：修改/审核=完成，反审核=改回）


def _norm(s: str | None) -> str:
    return (s or "").strip()


def get_confirm(db: Session, line_key: str, station: str = STATION_PREP) -> StationManualConfirm | None:
    lk = _norm(line_key)
    st = _norm(station) or STATION_PREP
    if not lk:
        return None
    return (
        db.query(StationManualConfirm)
        .filter(StationManualConfirm.line_key == lk, StationManualConfirm.station == st)
        .first()
    )


def confirms_by_line_keys(
    db: Session,
    line_keys: Iterable[str],
    station: str = STATION_PREP,
) -> dict[str, StationManualConfirm]:
    keys = sorted({_norm(k) for k in line_keys if _norm(k)})
    st = _norm(station) or STATION_PREP
    if not keys:
        return {}
    rows = (
        db.query(StationManualConfirm)
        .filter(StationManualConfirm.line_key.in_(keys), StationManualConfirm.station == st)
        .all()
    )
    return {r.line_key: r for r in rows}


def confirm_payload(row: StationManualConfirm | None) -> dict[str, Any]:
    if not row:
        return {
            "status": STATUS_PENDING,
            "confirmed_by": "",
            "confirmed_at": None,
            "remark": "",
        }
    return {
        "status": (row.status or STATUS_PENDING).strip() or STATUS_PENDING,
        "confirmed_by": row.confirmed_by or "",
        "confirmed_at": row.confirmed_at.isoformat() if row.confirmed_at else None,
        "remark": row.remark or "",
    }


def _legacy_prep_scan_qty(db: Session, purchase_no: str, model_code: str = "") -> int:
    """历史成型扫码数（过渡：无确认记录时仍可视为已完成）。"""
    from engineering_service import normalize_code
    from plant_station import station_read_aliases

    pn = _norm(purchase_no)
    if not pn:
        return 0
    aliases = station_read_aliases(STATION_PREP)
    mk = normalize_code(model_code)
    rows = (
        db.query(ProcessScanRecord.model_code)
        .filter(ProcessScanRecord.purchase_no == pn, ProcessScanRecord.station.in_(aliases))
        .all()
    )
    if not mk:
        return len(rows)
    n = 0
    for (mc,) in rows:
        mc_n = normalize_code(mc)
        if not mc_n or mc_n == mk:
            n += 1
    return n


def effective_prep_status(
    db: Session,
    *,
    line_key: str,
    purchase_no: str = "",
    model_code: str = "",
    scan_prep_qty: int | None = None,
    confirm: StationManualConfirm | None = None,
) -> dict[str, Any]:
    """列表/进度用：有确认记录以记录为准；否则历史扫码>0 视为完成。"""
    row = confirm if confirm is not None else get_confirm(db, line_key, STATION_PREP)
    if row is not None:
        payload = confirm_payload(row)
        payload["source"] = "confirm"
        return payload
    qty = int(scan_prep_qty) if scan_prep_qty is not None else _legacy_prep_scan_qty(
        db, purchase_no, model_code
    )
    if qty > 0:
        return {
            "status": STATUS_DONE,
            "confirmed_by": "",
            "confirmed_at": None,
            "remark": "",
            "source": "legacy_scan",
        }
    return {
        "status": STATUS_PENDING,
        "confirmed_by": "",
        "confirmed_at": None,
        "remark": "",
        "source": "none",
    }


def resolve_line_key(
    db: Session,
    *,
    purchase_no: str = "",
    model_code: str = "",
    line_key: str = "",
) -> str:
    lk = _norm(line_key)
    if lk:
        return lk
    pn = _norm(purchase_no)
    if not pn:
        return ""
    from engineering_service import normalize_code

    mk = normalize_code(model_code)
    q = db.query(SrmOrder).filter(SrmOrder.purchase_no == pn)
    if mk:
        for row in q.all():
            if normalize_code(row.product_goods_no) == mk:
                return _norm(row.line_key)
    hit = q.first()
    return _norm(hit.line_key) if hit else ""


def _resolve_pn_model_for_barcode(
    db: Session,
    barcode: str,
    *,
    purchase_no: str = "",
    model_code: str = "",
) -> tuple[str, str]:
    pn = _norm(purchase_no)
    mc = _norm(model_code)
    if pn and mc:
        return pn, mc
    code = _norm(barcode)
    if not code:
        return pn, mc
    try:
        from order_barcode_lookup import lookup_order_by_barcode

        hit = lookup_order_by_barcode(db, code)
        if hit.get("ok"):
            pn = pn or _norm(hit.get("purchase_no"))
            mc = mc or _norm(hit.get("model_code"))
    except Exception:
        pass
    if not pn:
        try:
            from laser_service import find_laser_batch_for_barcode

            batch = find_laser_batch_for_barcode(db, code)
            if batch:
                pn = pn or _norm(getattr(batch, "purchase_no", None))
                mc = mc or _norm(getattr(batch, "model_code", None))
        except Exception:
            pass
    return pn, mc


def is_prep_done_for_barcode(
    db: Session,
    barcode: str,
    *,
    purchase_no: str = "",
    model_code: str = "",
) -> bool:
    """下游卡控：确认完成，或历史成型扫码过站。"""
    from board_gate import has_station

    code = _norm(barcode)
    if code and has_station(db, code, STATION_PREP):
        return True
    pn, mc = _resolve_pn_model_for_barcode(
        db, code, purchase_no=purchase_no, model_code=model_code
    )
    lk = resolve_line_key(db, purchase_no=pn, model_code=mc)
    if not lk and not pn:
        return False
    status = effective_prep_status(
        db,
        line_key=lk,
        purchase_no=pn,
        model_code=mc,
    )
    return status.get("status") == STATUS_DONE


def is_prep_done_for_line(
    db: Session,
    *,
    line_key: str = "",
    purchase_no: str = "",
    model_code: str = "",
    confirm: StationManualConfirm | None = None,
    scan_prep_qty: int | None = None,
) -> bool:
    st = effective_prep_status(
        db,
        line_key=line_key,
        purchase_no=purchase_no,
        model_code=model_code,
        confirm=confirm,
        scan_prep_qty=scan_prep_qty,
    )
    return st.get("status") == STATUS_DONE


def set_prep_confirm(
    db: Session,
    *,
    line_key: str,
    status: str,
    actor: str = "",
    remark: str = "",
    role: str = "",
) -> dict[str, Any]:
    """设置成型确认。status=done|pending。"""
    lk = _norm(line_key)
    if not lk:
        raise ValueError("缺少订单行")
    want = _norm(status).lower()
    if want in ("完成", "done", "ok", "pass", "confirmed"):
        want = STATUS_DONE
    elif want in ("未完成", "pending", "undo", "open"):
        want = STATUS_PENDING
    else:
        raise ValueError("状态只能是完成或未完成")

    _ = role  # 权限由路由层按角色管理勾选校验

    order = db.query(SrmOrder).filter(SrmOrder.line_key == lk).first()
    if not order:
        raise ValueError("订单行不存在")

    row = get_confirm(db, lk, STATION_PREP)
    before = (row.status if row else STATUS_PENDING) or STATUS_PENDING
    now = datetime.utcnow()
    actor_n = _norm(actor)
    if row is None:
        row = StationManualConfirm(
            line_key=lk,
            station=STATION_PREP,
            status=want,
            purchase_no=_norm(order.purchase_no),
            model_code=_norm(order.product_goods_no),
            confirmed_by=actor_n if want == STATUS_DONE else "",
            confirmed_at=now if want == STATUS_DONE else None,
            remark=_norm(remark)[:256],
            updated_at=now,
        )
        db.add(row)
    else:
        row.status = want
        row.purchase_no = _norm(order.purchase_no)
        row.model_code = _norm(order.product_goods_no)
        row.remark = _norm(remark)[:256] if remark is not None else (row.remark or "")
        row.updated_at = now
        if want == STATUS_DONE:
            row.confirmed_by = actor_n or row.confirmed_by or ""
            row.confirmed_at = now
        else:
            # 改回未完成：保留上次确认人痕迹在审计里，行上清空当前确认
            row.confirmed_by = actor_n or row.confirmed_by or ""
            row.confirmed_at = now

    detail = {
        "station": STATION_PREP,
        "from": before,
        "to": want,
        "purchase_no": order.purchase_no,
        "model_code": order.product_goods_no,
        "remark": _norm(remark)[:256],
    }
    db.add(
        OpsAuditLog(
            action="prep_manual_confirm",
            actor=actor_n,
            target_type="srm_order",
            target_id=lk,
            detail_json=json.dumps(detail, ensure_ascii=False),
            created_at=now,
        )
    )
    try:
        from ops_audit_service import write_audit

        write_audit(
            db,
            action="prep_manual_confirm",
            actor=actor_n,
            target_type="srm_order",
            target_id=lk,
            detail=detail,
        )
    except Exception:
        pass

    db.flush()
    try:
        from stuck_snapshot_service import safe_touch_stuck

        safe_touch_stuck(
            db,
            purchase_no=_norm(order.purchase_no),
            model_code=_norm(order.product_goods_no),
        )
    except Exception:
        pass
    out = confirm_payload(row)
    out["line_key"] = lk
    out["purchase_no"] = order.purchase_no
    out["model_code"] = order.product_goods_no
    out["batch_pur_qty"] = float(order.batch_pur_qty or 0)
    return out
