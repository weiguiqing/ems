"""SOP 扫码服务：material_lot / pcba_sn / scan_event 落库。"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, Optional
from uuid import uuid4

from sqlalchemy.orm import Session

from timeutil import now_shanghai
from models import (
    MaterialLot,
    PcbaSn,
    ProductionOrder,
    ScanEvent,
    ScanPickDoc,
    ScanPickLine,
    SnProcessLog,
)

DEFAULT_ROUTE = ["smt", "prep", "plugin", "post_solder", "ict", "assy", "packing"]


def _now_iso() -> str:
    return datetime.utcnow().isoformat(timespec="seconds") + "Z"


def detect_barcode_type(code: str) -> str:
    c = (code or "").strip().upper()
    if c.startswith("LOT:") or (c.startswith("L") and not c.startswith("SN")):
        return "lot"
    if c.startswith("WO:") or c.startswith("WO"):
        return "wo"
    if c.startswith("SN:") or c.startswith("SN"):
        return "sn"
    return "unknown"


def _fmt_dt(v: Optional[datetime]) -> Optional[str]:
    if not v:
        return None
    return v.isoformat(timespec="seconds") + "Z"


def append_scan_event(
    db: Session,
    *,
    scene: str,
    barcode: str = "",
    barcode_type: str = "",
    title: str = "",
    operator: str = "",
    wo_no: str = "",
    work_order_id: Optional[int] = None,
    station_code: str = "",
    sn: str = "",
    lot_barcode: str = "",
    outcome: str = "ok",
    device_id: str = "",
    payload: Optional[dict] = None,
) -> ScanEvent:
    btype = barcode_type or (detect_barcode_type(barcode) if barcode else "")
    row = ScanEvent(
        event_id=str(uuid4()),
        scene=scene,
        barcode_raw=(barcode or "").strip(),
        barcode_type=btype,
        work_order_id=work_order_id,
        wo_no=wo_no or "",
        sn=sn or "",
        lot_barcode=lot_barcode or "",
        station_code=station_code or "",
        outcome=outcome,
        message=(title or "")[:256],
        operator=operator or "",
        device_id=device_id or "",
        payload_json=json.dumps(payload or {}, ensure_ascii=False),
        created_at=datetime.utcnow(),
    )
    db.add(row)
    db.flush()
    return row


def event_to_timeline(row: ScanEvent) -> dict[str, Any]:
    return {
        "at": _fmt_dt(row.created_at) or _now_iso(),
        "biz_type": row.scene or "",
        "title": row.message or "",
        "barcode": row.barcode_raw or "",
        "barcode_type": row.barcode_type or "",
        "operator": row.operator or "",
        "wo_no": row.wo_no or "",
        "station_code": row.station_code or "",
        "outcome": row.outcome or "",
    }


def lot_to_dict(lot: MaterialLot) -> dict[str, Any]:
    return {
        "id": lot.id,
        "lot_no": lot.lot_no or "",
        "lot_barcode": lot.lot_barcode or "",
        "material_code": lot.material_code or "",
        "material_name": lot.material_name or "",
        "qty_init": float(lot.qty_initial or 0),
        "qty_remain": float(lot.qty_remain or 0),
        "unit": lot.unit or "PCS",
        "status": lot.status or "open",
        "warehouse": lot.warehouse or "",
        "inbound_at": _fmt_dt(lot.inbound_at),
    }


def sn_to_dict(row: PcbaSn) -> dict[str, Any]:
    passed: list[str] = []
    raw = (row.passed_stations or "").strip()
    if raw:
        try:
            passed = list(json.loads(raw))
        except Exception:
            passed = []
    return {
        "id": row.id,
        "sn": row.sn or "",
        "sn_barcode": row.sn_barcode or f"SN:{row.sn}",
        "wo_id": row.work_order_id or 0,
        "wo_no": row.wo_no or "",
        "product_code": row.product_code or "",
        "status": row.status or "created",
        "current_station": row.current_station or "",
        "last_result": row.last_result or "",
        "passed": passed,
    }


def find_lot(db: Session, barcode: str) -> Optional[MaterialLot]:
    raw = (barcode or "").strip()
    if not raw:
        return None
    row = db.query(MaterialLot).filter(MaterialLot.lot_barcode == raw).first()
    if row:
        return row
    key = raw.upper().removeprefix("LOT:")
    row = db.query(MaterialLot).filter(MaterialLot.lot_no == key).first()
    if row:
        return row
    return db.query(MaterialLot).filter(MaterialLot.lot_barcode == f"LOT:{key}").first()


def find_sn(db: Session, barcode: str) -> Optional[PcbaSn]:
    raw = (barcode or "").strip()
    if not raw:
        return None
    row = db.query(PcbaSn).filter(PcbaSn.sn_barcode == raw).first()
    if row:
        return row
    sn = raw.upper().removeprefix("SN:")
    row = db.query(PcbaSn).filter(PcbaSn.sn == sn).first()
    if row:
        return row
    return db.query(PcbaSn).filter(PcbaSn.sn_barcode == f"SN:{sn}").first()


def ensure_wo_barcode(db: Session, mo: ProductionOrder) -> str:
    code = (mo.wo_barcode or "").strip()
    if not code:
        code = f"WO:{mo.mo_no}"
        mo.wo_barcode = code
        mo.updated_at = datetime.utcnow()
        db.flush()
    return code


def find_work_order(
    db: Session,
    *,
    wo_barcode: str = "",
    wo_id: Optional[int] = None,
    wo_no: str = "",
) -> Optional[ProductionOrder]:
    if wo_id:
        mo = db.query(ProductionOrder).filter(ProductionOrder.id == int(wo_id)).first()
        if mo:
            return mo
    code = (wo_barcode or "").strip()
    if code:
        mo = db.query(ProductionOrder).filter(ProductionOrder.wo_barcode == code).first()
        if mo:
            return mo
        no = code.upper().removeprefix("WO:")
        mo = db.query(ProductionOrder).filter(ProductionOrder.mo_no == no).first()
        if mo:
            return mo
        mo = db.query(ProductionOrder).filter(ProductionOrder.wo_barcode == f"WO:{no}").first()
        if mo:
            return mo
    no2 = (wo_no or "").strip()
    if no2:
        return db.query(ProductionOrder).filter(ProductionOrder.mo_no == no2).first()
    return None


def resolve_barcode(db: Session, code: str) -> dict[str, Any]:
    raw = (code or "").strip()
    btype = detect_barcode_type(raw)
    out: dict[str, Any] = {
        "barcode": raw,
        "barcode_type": btype,
        "lot": None,
        "wo": None,
        "sn": None,
        "message": "",
    }
    if btype == "lot":
        lot = find_lot(db, raw)
        if lot:
            out["lot"] = lot_to_dict(lot)
            out["message"] = f"批次 {lot.lot_no or lot.lot_barcode}"
        else:
            out["message"] = "未找到批次，请先生成批次码"
    elif btype == "wo":
        mo = find_work_order(db, wo_barcode=raw)
        if mo:
            bc = ensure_wo_barcode(db, mo)
            out["wo"] = {
                "wo_id": mo.id,
                "wo_barcode": bc,
                "wo_no": mo.mo_no,
                "product_model": mo.material_code or "",
                "product_name": mo.material_name or "",
                "qty": float(mo.qty or 0),
                "status": mo.status or "",
            }
            out["message"] = f"工单 {mo.mo_no}"
            db.commit()
        else:
            out["wo"] = {
                "wo_barcode": raw,
                "wo_no": raw.upper().removeprefix("WO:"),
                "product_model": "",
                "status": "not_found",
            }
            out["message"] = "未找到工单，请确认 WO 码或加工单号"
    elif btype == "sn":
        row = find_sn(db, raw)
        if row:
            out["sn"] = sn_to_dict(row)
            out["message"] = f"SN {row.sn}"
        else:
            out["sn"] = {
                "sn": raw.upper().removeprefix("SN:"),
                "sn_barcode": raw if raw.upper().startswith("SN") else f"SN:{raw}",
                "status": "unknown",
            }
            out["message"] = "SN 未登记（过站时可自动登记）"
    else:
        out["message"] = "无法识别码类型，请使用 LOT:/WO:/SN: 前缀"
    return out


def list_events(
    db: Session,
    *,
    barcode: str = "",
    biz_type: str = "",
    wo_id: Optional[int] = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    q = db.query(ScanEvent)
    if barcode.strip():
        q = q.filter(ScanEvent.barcode_raw == barcode.strip())
    if biz_type.strip():
        q = q.filter(ScanEvent.scene == biz_type.strip())
    if wo_id is not None:
        q = q.filter(ScanEvent.work_order_id == int(wo_id))
    rows = q.order_by(ScanEvent.id.desc()).limit(limit).all()
    return [event_to_timeline(r) for r in rows]


def trace_barcode(db: Session, code: str) -> dict[str, Any]:
    raw = (code or "").strip()
    btype = detect_barcode_type(raw)
    timeline = list_events(db, barcode=raw, limit=50)
    if not timeline:
        # SN 过站日志补充
        sn_row = find_sn(db, raw) if btype == "sn" else None
        if sn_row:
            logs = (
                db.query(SnProcessLog)
                .filter(SnProcessLog.sn_id == sn_row.id)
                .order_by(SnProcessLog.id.desc())
                .limit(50)
                .all()
            )
            timeline = [
                {
                    "at": _fmt_dt(lg.scanned_at) or _now_iso(),
                    "biz_type": "station_pass",
                    "title": f"{lg.station_code} {lg.result}",
                    "operator": lg.operator or "",
                    "wo_no": lg.wo_no or "",
                    "station_code": lg.station_code or "",
                }
                for lg in logs
            ]
    if not timeline:
        timeline = [
            {
                "at": _now_iso(),
                "biz_type": "resolve",
                "title": f"查询 {btype}",
                "operator": "",
            }
        ]
    resolved = resolve_barcode(db, raw)
    return {
        "barcode": raw,
        "barcode_type": btype,
        "timeline": timeline,
        "lot": resolved.get("lot"),
        "wo": resolved.get("wo"),
        "sn": resolved.get("sn"),
    }


def create_lot(
    db: Session,
    *,
    material_code: str,
    qty: float,
    operator: str = "",
    arrival_id: Optional[int] = None,
    supplier_id: Optional[int] = None,
    po_id: Optional[int] = None,
) -> dict[str, Any]:
    lot_no = f"L{datetime.utcnow().strftime('%Y%m%d%H%M%S')}"
    barcode = f"LOT:{lot_no}"
    # 秒级碰撞保护
    if db.query(MaterialLot).filter(MaterialLot.lot_barcode == barcode).first():
        lot_no = f"L{datetime.utcnow().strftime('%Y%m%d%H%M%S')}{uuid4().hex[:4].upper()}"
        barcode = f"LOT:{lot_no}"
    row = MaterialLot(
        lot_no=lot_no,
        lot_barcode=barcode,
        material_code=(material_code or "").strip(),
        qty_initial=float(qty),
        qty_remain=float(qty),
        status="open",
        remark=json.dumps(
            {"arrival_id": arrival_id, "supplier_id": supplier_id, "po_id": po_id},
            ensure_ascii=False,
        ),
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    db.add(row)
    db.flush()
    append_scan_event(
        db,
        scene="lot_create",
        barcode=barcode,
        barcode_type="lot",
        title=f"生成批次 {lot_no} {material_code}",
        operator=operator,
        lot_barcode=barcode,
    )
    db.commit()
    db.refresh(row)
    return {
        "lot_id": row.id,
        "lot_no": lot_no,
        "lot_barcode": barcode,
        "qty_remain": float(qty),
        "print_label": {"title": material_code, "barcode": barcode},
    }


def inbound_lots(
    db: Session,
    *,
    wh_code: str,
    lines: list[dict[str, Any]],
    operator: str = "",
    remark: str = "",
) -> dict[str, Any]:
    if not lines:
        raise ValueError("请至少一行")
    for ln in lines:
        bc = str(ln.get("lot_barcode") or "").strip()
        qty = float(ln.get("qty") or 0)
        lot = find_lot(db, bc)
        if not lot:
            raise ValueError(f"批次不存在：{bc}")
        if (lot.status or "") == "closed":
            raise ValueError(f"批次已关闭：{bc}")
        lot.inbound_at = datetime.utcnow()
        lot.warehouse = (wh_code or "").strip() or lot.warehouse
        if qty > 0 and float(lot.qty_remain or 0) <= 0:
            lot.qty_remain = qty
            lot.qty_initial = max(float(lot.qty_initial or 0), qty)
        lot.updated_at = datetime.utcnow()
        append_scan_event(
            db,
            scene="inbound",
            barcode=bc,
            barcode_type="lot",
            title=f"入库 {lot.material_code} ×{qty} → {wh_code}",
            operator=operator,
            lot_barcode=bc,
            payload={"remark": remark},
        )
    inbound_no = f"IN{datetime.utcnow().strftime('%Y%m%d%H%M%S')}"
    db.commit()
    return {"ok": True, "inbound_no": inbound_no, "message": f"已入库过账 {inbound_no}"}


def _pick_lines_from_mo(db: Session, mo: ProductionOrder) -> list[dict[str, Any]]:
    try:
        from production_service import _bom_issue_lines

        bom_lines = _bom_issue_lines(db, mo)
        return [
            {
                "material_code": x.get("material_code") or "",
                "material_name": x.get("material_name") or "",
                "qty_required": float(x.get("qty") or 0),
                "unit": x.get("unit") or "PCS",
            }
            for x in bom_lines
            if float(x.get("qty") or 0) > 0
        ]
    except Exception:
        mat = (mo.material_code or "PCBA").strip()
        return [
            {
                "material_code": mat,
                "material_name": mo.material_name or "",
                "qty_required": float(mo.qty or 1),
                "unit": mo.unit or "PCS",
            }
        ]


def _line_side_stock_by_material(db: Session, material_codes: list[str]) -> dict[str, dict[str, float]]:
    """料号 → {LS-SMT/LS-DIP/LS-ASSY: 结存合计}（含 LS-*|客户|订单 分仓）。"""
    from sqlalchemy import or_

    from engineering_service import normalize_code
    from master_data_service import LINE_SIDE_OWNERS, is_line_side_owner, line_side_bin
    from models import WarehouseMaterial

    codes = [(c or "").strip() for c in material_codes if (c or "").strip()]
    out: dict[str, dict[str, float]] = {}
    if not codes:
        return out
    # 大小写不敏感：取原码与大写，再按 normalize 归并
    raw_set = set(codes) | {c.upper() for c in codes}
    rows = (
        db.query(WarehouseMaterial)
        .filter(
            WarehouseMaterial.material_code.in_(tuple(raw_set)),
            or_(
                *[WarehouseMaterial.customer_id == b for b in LINE_SIDE_OWNERS],
                *[WarehouseMaterial.customer_id.like(f"{b}|%") for b in LINE_SIDE_OWNERS],
            ),
        )
        .all()
    )
    for r in rows:
        if not is_line_side_owner(r.customer_id or ""):
            continue
        bin_u = line_side_bin(r.customer_id or "")
        if bin_u not in LINE_SIDE_OWNERS:
            continue
        key = normalize_code(r.material_code)
        if not key:
            continue
        bucket = out.setdefault(key, {b: 0.0 for b in LINE_SIDE_OWNERS})
        bucket[bin_u] = round(float(bucket.get(bin_u) or 0) + float(r.qty or 0), 4)
    return out


def _issue_pick_dict(db: Session, mo: ProductionOrder, mat, lines) -> dict[str, Any]:
    from master_data_service import line_side_bin, line_side_owner_label
    from production_service import (
        fill_issue_line_profiles,
        line_side_owner_for_doc,
        material_doc_to_dict,
        mount_group_label,
        parse_doc_mount_group,
    )

    bc = ensure_wo_barcode(db, mo)
    mg = parse_doc_mount_group(mat.remark)
    owner = line_side_owner_for_doc(mat, db)
    # 复用发料单画像：补规格/品名；再兜底仓库物料档案规格；补主仓结存/锁定
    doc_d = material_doc_to_dict(mat, lines)
    fill_issue_line_profiles(db, [doc_d])
    profile_by_id = {int(ln.get("id") or 0): ln for ln in (doc_d.get("lines") or [])}
    ls_map = _line_side_stock_by_material(
        db, [str(ln.material_code or "") for ln in lines]
    )
    from engineering_service import normalize_code
    from models import WarehouseMaterial
    from production_service import (
        _available,
        _customer_stock_owners,
        _resolve_stock_material,
        _so_customer_code,
    )

    wh_spec: dict[str, str] = {}
    codes = [(ln.material_code or "").strip() for ln in lines if (ln.material_code or "").strip()]
    if codes:
        for row in (
            db.query(WarehouseMaterial)
            .filter(WarehouseMaterial.material_code.in_(tuple(set(codes) | {c.upper() for c in codes})))
            .all()
        ):
            key = normalize_code(row.material_code)
            sp = (row.spec or "").strip()
            if key and sp and key not in wh_spec:
                wh_spec[key] = sp

    stock_owner = (mo.stock_owner or "kgw").strip() or "kgw"
    cust_owners = _customer_stock_owners(_so_customer_code(db, mo.source_so_id))
    soft_lock_for_so = False
    try:
        from mc_kitting_lock import active_lock_for_so, is_soft_material_lock

        lk = active_lock_for_so(db, int(mo.source_so_id)) if mo.source_so_id else None
        soft_lock_for_so = bool(lk) and is_soft_material_lock(db, lk)
    except Exception:
        soft_lock_for_so = False

    out_lines = []
    for ln in lines:
        prof = profile_by_id.get(int(ln.id)) or {}
        key = normalize_code(ln.material_code)
        ls = ls_map.get(key) or {}
        spec = (prof.get("spec") or "").strip() or wh_spec.get(key, "")
        wh_qty = 0.0
        wh_locked = 0.0
        wh_avail = 0.0
        try:
            wh = _resolve_stock_material(
                db,
                preferred_owner=stock_owner,
                material_code=ln.material_code or "",
                material_name=ln.material_name or "",
                extra_owners=cust_owners or None,
                # 本单软锁：全锁后可用=0，仍展示/校验有结存的货主行
                prefer_physical=soft_lock_for_so,
            )
            wh_qty = round(float(wh.qty or 0), 4)
            wh_locked = round(float(wh.locked_qty or 0), 4)
            wh_avail = _available(wh)
        except Exception:
            pass
        out_lines.append(
            {
                "line_id": ln.id,
                "material_code": ln.material_code,
                "material_name": (prof.get("material_name") or ln.material_name or ""),
                "spec": spec,
                "position": (prof.get("position") or ""),
                "need_qty": float(ln.qty or 0),
                "picked_qty": float(ln.received_qty or 0) if ln.received_qty is not None else 0.0,
                "expected_material_code": ln.material_code,
                "unit": (prof.get("unit") or ln.unit or "PCS"),
                "status": ln.remark or "",
                "ls_smt_qty": float(ls.get("LS-SMT") or 0),
                "ls_dip_qty": float(ls.get("LS-DIP") or 0),
                "ls_assy_qty": float(ls.get("LS-ASSY") or 0),
                "wh_qty": wh_qty,
                "wh_locked": wh_locked,
                "wh_avail": wh_avail,
            }
        )
    return {
        "pick_id": mat.id,
        "source": "issue_plan",
        "doc_no": mat.doc_no,
        "status": mat.status,
        "mount_group": mg,
        "mount_group_label": mount_group_label(mg) if mg else "整BOM",
        # SMT 可整盘超发（实发>计划）；DIP/组装仍卡计划
        "allow_over_issue": mg == "SMT",
        # 本单软锁：结存未扣，锁量留给本单发，实发仍不得超过结存
        "soft_lock_for_so": soft_lock_for_so,
        "line_wh_code": line_side_bin(owner) or owner,
        "line_wh_name": line_side_owner_label(owner),
        "wo": {
            "wo_id": mo.id,
            "wo_barcode": bc,
            "wo_no": mo.mo_no,
            "product_model": mo.material_code or "",
        },
        "lines": out_lines,
    }


def get_or_create_pick_by_wo(
    db: Session,
    *,
    wo_barcode: str = "",
    wo_id: Optional[int] = None,
    operator: str = "",
    mount_group: str = "",
    doc_id: Optional[int] = None,
) -> dict[str, Any]:
    from production_service import get_material_doc, list_material_docs, mount_group_label, parse_doc_mount_group

    mat = None
    mo = None
    if doc_id:
        mat, _lines = get_material_doc(db, int(doc_id))
        mo = db.query(ProductionOrder).filter(ProductionOrder.id == int(mat.mo_id)).first()
        if not mo:
            raise ValueError("发料单未绑定工单")
    else:
        mo = find_work_order(db, wo_barcode=wo_barcode, wo_id=wo_id)
    if not mo:
        raise ValueError("未找到工单，请扫工单码 WO:加工单号，或从发料计划点扫码领料")
    if mat is None:
        docs = [
            d
            for d in list_material_docs(db, mo_id=mo.id)
            if d.kind in ("issue", "supplement")
        ]
        audited = [d for d in docs if (d.status or "") == "audited"]
        want = (mount_group or "").strip().upper()
        if want:
            picked = []
            for d in audited:
                g = parse_doc_mount_group(d.remark)
                if g == want or (want == "SMT" and not g):
                    picked.append(d)
            audited = picked
        if not audited:
            if any((d.status or "") == "draft" for d in docs):
                raise ValueError(
                    "还有发料草稿（含分批调拨剩余），请先在「发料计划」审核后再扫码调拨入线边"
                )
            if any((d.status or "") == "confirmed" for d in docs):
                raise ValueError("该工单对应发料已全部调入线边仓（无剩余可发）")
            raise ValueError("该工单没有待扫码领料的发料单")
        if len(audited) > 1 and not want:
            groups = []
            for d in audited:
                g = parse_doc_mount_group(d.remark) or "SMT"
                groups.append(
                    {
                        "doc_id": d.id,
                        "doc_no": d.doc_no,
                        "mount_group": g,
                        "mount_group_label": mount_group_label(g),
                    }
                )
            bc = ensure_wo_barcode(db, mo)
            return {
                "need_group": True,
                "pick_id": 0,
                "wo": {
                    "wo_id": mo.id,
                    "wo_barcode": bc,
                    "wo_no": mo.mo_no,
                    "product_model": mo.material_code or "",
                },
                "groups": groups,
                "lines": [],
            }
        mat = audited[0]
    if (mat.status or "") != "audited":
        raise ValueError("发料单须已审核后才能扫码领料（审核不是上板）")
    _, lines = get_material_doc(db, mat.id)
    db.commit()
    return _issue_pick_dict(db, mo, mat, lines)


def _legacy_open_scan_pick(
    db: Session,
    *,
    wo_barcode: str = "",
    wo_id: Optional[int] = None,
    operator: str = "",
) -> dict[str, Any]:
    mo = find_work_order(db, wo_barcode=wo_barcode, wo_id=wo_id)
    if not mo:
        raise ValueError("未找到工单，请提供有效 wo_barcode 或 wo_id")
    bc = ensure_wo_barcode(db, mo)
    open_doc = (
        db.query(ScanPickDoc)
        .filter(
            ScanPickDoc.work_order_id == mo.id,
            ScanPickDoc.status.in_(("open", "picking")),
        )
        .order_by(ScanPickDoc.id.desc())
        .first()
    )
    if open_doc:
        lines = (
            db.query(ScanPickLine)
            .filter(ScanPickLine.pick_doc_id == open_doc.id)
            .order_by(ScanPickLine.id)
            .all()
        )
    else:
        specs = _pick_lines_from_mo(db, mo)
        doc_no = f"PK{datetime.utcnow().strftime('%Y%m%d%H%M%S')}{mo.id}"
        open_doc = ScanPickDoc(
            doc_no=doc_no,
            work_order_id=mo.id,
            wo_no=mo.mo_no,
            status="open",
            created_by=operator or "",
            created_at=datetime.utcnow(),
        )
        db.add(open_doc)
        db.flush()
        lines = []
        for sp in specs:
            ln = ScanPickLine(
                pick_doc_id=open_doc.id,
                material_code=sp["material_code"],
                material_name=sp.get("material_name") or "",
                qty_required=float(sp["qty_required"]),
                qty_picked=0,
                unit=sp.get("unit") or "PCS",
                status="pending",
            )
            db.add(ln)
            lines.append(ln)
        db.flush()
        append_scan_event(
            db,
            scene="pick_open",
            barcode=bc,
            barcode_type="wo",
            title=f"开备料单 {open_doc.doc_no}",
            operator=operator,
            wo_no=mo.mo_no,
            work_order_id=mo.id,
        )
    db.commit()
    return {
        "pick_id": open_doc.id,
        "doc_no": open_doc.doc_no,
        "status": open_doc.status,
        "wo": {
            "wo_id": mo.id,
            "wo_barcode": bc,
            "wo_no": mo.mo_no,
            "product_model": mo.material_code or "",
        },
        "lines": [
            {
                "line_id": ln.id,
                "material_code": ln.material_code,
                "material_name": ln.material_name,
                "need_qty": float(ln.qty_required or 0),
                "picked_qty": float(ln.qty_picked or 0),
                "expected_material_code": ln.material_code,
                "unit": ln.unit or "PCS",
                "status": ln.status or "pending",
            }
            for ln in lines
        ],
    }


def pick_scan_line(
    db: Session,
    *,
    pick_id: int,
    line_id: int,
    lot_barcode: str,
    qty: float,
    operator: str = "",
) -> dict[str, Any]:
    from models import ProdMaterialDoc
    from production_service import get_material_doc
    from engineering_service import normalize_code

    mat = db.query(ProdMaterialDoc).filter(ProdMaterialDoc.id == int(pick_id)).first()
    if mat and (mat.status or "") == "audited":
        from production_service import parse_doc_mount_group

        _, lines = get_material_doc(db, mat.id)
        from production_service import _required_map, get_mo

        mo = get_mo(db, int(mat.mo_id)) if mat.mo_id else None
        allow_over = parse_doc_mount_group(mat.remark) == "SMT" and bool(
            mo and _required_map(db, mo)
        )
        lot = find_lot(db, lot_barcode)
        raw_code = (lot.material_code if lot else (lot_barcode or "")).strip()
        btype = detect_barcode_type(lot_barcode)
        if btype == "wo":
            raise ValueError("这是工单码，请扫物料批次码或料号")
        if btype == "sn":
            raise ValueError("这是板码，发料请扫物料码")
        key = normalize_code(raw_code.upper().removeprefix("LOT:").removeprefix("PN:"))
        if not key:
            raise ValueError("无法识别物料码")
        target = None
        if int(line_id or 0) > 0:
            target = next((ln for ln in lines if ln.id == int(line_id)), None)
            if not target:
                raise ValueError("备料行不存在")
            if normalize_code(target.material_code) != key:
                append_scan_event(
                    db,
                    scene="pick_reject",
                    barcode=lot_barcode,
                    barcode_type="lot" if lot else "unknown",
                    title=f"错料：应为 {target.material_code}，实扫 {raw_code}",
                    operator=operator,
                    wo_no=mat.mo_no,
                    work_order_id=mat.mo_id,
                    lot_barcode=(lot.lot_barcode if lot else ""),
                    outcome="reject",
                )
                db.commit()
                raise ValueError(f"错料：应为 {target.material_code}，实扫 {raw_code}")
        else:
            hits = [ln for ln in lines if normalize_code(ln.material_code) == key]
            if not hits:
                append_scan_event(
                    db,
                    scene="pick_reject",
                    barcode=lot_barcode,
                    barcode_type="lot" if lot else "unknown",
                    title=f"错料：本发料单无 {raw_code}",
                    operator=operator,
                    wo_no=mat.mo_no,
                    work_order_id=mat.mo_id,
                    outcome="reject",
                )
                db.commit()
                raise ValueError(f"错料：本发料单无此料 {raw_code}")
            target = next(
                (
                    ln
                    for ln in hits
                    if float(ln.received_qty or 0) + 1e-9 < float(ln.qty or 0)
                ),
                hits[0],
            )
        plan = float(target.qty or 0)
        already = float(target.received_qty or 0)
        remain = round(max(0.0, plan - already), 4)
        add = float(qty or 0)
        lot_remain = float(lot.qty_remain or 0) if lot else 0.0
        # SMT：数量填 0 + 扫批次 = 整盘发出；也可手改任意数（可超计划）
        if allow_over and lot and add <= 1e-9:
            add = lot_remain
        if add <= 1e-9:
            if allow_over:
                raise ValueError("请填发料数量，或扫批次码按整盘发出（数量填 0）")
            raise ValueError("发料数须大于 0")
        if lot:
            if add > lot_remain + 1e-9:
                raise ValueError(f"数量超批次剩余 {lot_remain:g}")
        if (not allow_over) and add > remain + 1e-9:
            raise ValueError(f"{target.material_code} 还能发 {remain:g}，本次 {add:g}")
        # 主仓库存校验：累计已扫+本次不得超过可发量
        # 本单软锁：可发=结存；否则可发=可用（结存-锁定）
        try:
            from models import ProductionOrder
            from production_service import (
                _available,
                _customer_stock_owners,
                _resolve_stock_material,
                _so_customer_code,
            )
            from mc_kitting_lock import active_lock_for_so, is_soft_material_lock

            mo = db.query(ProductionOrder).filter(ProductionOrder.id == int(mat.mo_id)).first()
            stock_owner = ((mo.stock_owner if mo else None) or "kgw").strip() or "kgw"
            cust_owners = (
                _customer_stock_owners(_so_customer_code(db, mo.source_so_id)) if mo else []
            )
            soft = False
            if mo and mo.source_so_id:
                lk = active_lock_for_so(db, int(mo.source_so_id))
                soft = bool(lk) and is_soft_material_lock(db, lk)
            wh = _resolve_stock_material(
                db,
                preferred_owner=stock_owner,
                material_code=target.material_code or "",
                material_name=target.material_name or "",
                extra_owners=cust_owners or None,
                prefer_physical=soft,
            )
            wh_qty = round(float(wh.qty or 0), 4)
            cap = wh_qty if soft else round(float(_available(wh)), 4)
            will = round(already + add, 4)
            if will > cap + 1e-9:
                raise ValueError(
                    f"{target.material_code} 库存不足：{'结存' if soft else '可用'} {cap:g}，"
                    f"已扫 {already:g}，本次 {add:g}（合计 {will:g}）"
                )
        except ValueError:
            raise
        except Exception:
            pass
        target.received_qty = round(already + add, 4)
        if lot:
            lot.qty_remain = round(float(lot.qty_remain or 0) - add, 4)
            if lot.qty_remain <= 1e-9:
                lot.qty_remain = 0
                lot.status = "empty"
            lot.updated_at = datetime.utcnow()
        append_scan_event(
            db,
            scene="pick",
            barcode=lot_barcode,
            barcode_type="lot" if lot else "unknown",
            title=f"扫码发料 {target.material_code} ×{add} → {mat.doc_no}",
            operator=operator,
            wo_no=mat.mo_no,
            work_order_id=mat.mo_id,
            lot_barcode=(lot.lot_barcode if lot else ""),
            payload={
                "doc_id": int(mat.id),
                "doc_no": mat.doc_no,
                "line_id": int(target.id),
                "material_code": target.material_code or "",
                "qty": add,
            },
        )
        db.commit()
        picked = float(target.received_qty or 0)
        over = round(max(0.0, picked - plan), 4)
        left = round(max(0.0, plan - picked), 4)
        if over > 1e-9:
            msg = f"已扫 {target.material_code} ×{add:g}（计划 {plan:g}，已发 {picked:g}，超发 {over:g}）"
        else:
            msg = f"已扫 {target.material_code} ×{add:g}（本行已发 {picked:g}/{plan:g}，还差 {left:g}）"
        return {
            "ok": True,
            "match_ok": True,
            "line_id": target.id,
            "picked_qty": picked,
            "need_qty": plan,
            "over_qty": over,
            "lot_remain": round(float(lot.qty_remain or 0), 4) if lot else None,
            "allow_over_issue": allow_over,
            "message": msg,
        }


def _pick_event_qty(ev: ScanEvent) -> float:
    """从 payload 或标题解析本次扫入数量。"""
    try:
        raw = json.loads(ev.payload_json or "{}") or {}
        q = float(raw.get("qty") or 0)
        if q > 1e-9:
            return q
    except Exception:
        pass
    m = re.search(r"×\s*([\d.]+)", ev.message or "")
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            return 0.0
    return 0.0


def _pick_event_line_id(ev: ScanEvent) -> int:
    try:
        raw = json.loads(ev.payload_json or "{}") or {}
        return int(raw.get("line_id") or 0)
    except Exception:
        return 0


def _pick_event_doc_id(ev: ScanEvent) -> int:
    try:
        raw = json.loads(ev.payload_json or "{}") or {}
        return int(raw.get("doc_id") or 0)
    except Exception:
        return 0


def _restore_lot_qty(db: Session, *, lot_barcode: str, qty: float) -> None:
    if not (lot_barcode or "").strip() or qty <= 1e-9:
        return
    lot = find_lot(db, lot_barcode)
    if not lot:
        return
    lot.qty_remain = round(float(lot.qty_remain or 0) + qty, 4)
    if (lot.status or "") in ("empty", "closed") and float(lot.qty_remain or 0) > 1e-9:
        lot.status = "open"
    lot.updated_at = datetime.utcnow()


def unpick_scan_lines(
    db: Session,
    *,
    pick_id: int,
    line_id: int = 0,
    operator: str = "",
) -> dict[str, Any]:
    """退回已扫：清实发数，并把对应批次剩余加回。仅已审核待发的发料单可操作。"""
    from models import ProdMaterialDoc, ScanEvent
    from production_service import get_material_doc

    mat = db.query(ProdMaterialDoc).filter(ProdMaterialDoc.id == int(pick_id)).first()
    if not mat:
        raise ValueError("发料单不存在")
    if (mat.status or "") != "audited":
        raise ValueError("仅「已审核待发」的发料单可退回已扫；已调入请走反审")
    _, lines = get_material_doc(db, mat.id)
    want_line = int(line_id or 0)
    targets = [ln for ln in lines if want_line <= 0 or int(ln.id) == want_line]
    if want_line > 0 and not targets:
        raise ValueError("发料行不存在")
    targets = [ln for ln in targets if float(ln.received_qty or 0) > 1e-9]
    if not targets:
        raise ValueError("没有可退回的已扫数量")

    target_ids = {int(ln.id) for ln in targets}
    events = (
        db.query(ScanEvent)
        .filter(
            ScanEvent.scene == "pick",
            ScanEvent.outcome == "ok",
            ScanEvent.work_order_id == int(mat.mo_id or 0),
        )
        .order_by(ScanEvent.id.asc())
        .all()
    )
    restored = 0.0
    undone_ev = 0
    for ev in events:
        doc_id = _pick_event_doc_id(ev)
        if doc_id and doc_id != int(mat.id):
            continue
        if not doc_id and mat.doc_no and mat.doc_no not in (ev.message or ""):
            continue
        ev_line = _pick_event_line_id(ev)
        if want_line > 0 and ev_line and ev_line not in target_ids:
            continue
        if want_line > 0 and not ev_line:
            # 旧事件无 line_id：用料号匹配，避免误冲其他行
            code = (targets[0].material_code or "").strip()
            if not code or code not in (ev.message or ""):
                continue
        if want_line <= 0 and ev_line and ev_line not in target_ids:
            continue
        q = _pick_event_qty(ev)
        _restore_lot_qty(db, lot_barcode=ev.lot_barcode or "", qty=q)
        restored = round(restored + q, 4)
        ev.outcome = "undone"
        undone_ev += 1

    cleared = 0
    for ln in targets:
        cleared = round(cleared + float(ln.received_qty or 0), 4)
        ln.received_qty = 0.0

    # 无批次事件可回补时：仍清已扫数（手改/扫料号场景）
    append_scan_event(
        db,
        scene="pick_unpick",
        barcode=f"DOC:{mat.doc_no}",
        barcode_type="doc",
        title=(
            f"退回已扫 {mat.doc_no}"
            + (f" 行{want_line}" if want_line > 0 else " 全部")
            + f" 清 {cleared:g}"
            + (f" 回补批次 {restored:g}" if restored > 1e-9 else "")
        ),
        operator=operator,
        wo_no=mat.mo_no,
        work_order_id=mat.mo_id,
        payload={
            "doc_id": int(mat.id),
            "line_id": want_line,
            "cleared_qty": cleared,
            "restored_lot_qty": restored,
            "undone_events": undone_ev,
        },
    )
    db.commit()
    _, lines2 = get_material_doc(db, mat.id)
    return {
        "ok": True,
        "message": (
            f"已退回已扫 {cleared:g}"
            + (f"，批次回补 {restored:g}" if restored > 1e-9 else "")
        ),
        "cleared_qty": cleared,
        "restored_lot_qty": restored,
        "lines": [
            {
                "line_id": ln.id,
                "material_code": ln.material_code,
                "need_qty": float(ln.qty or 0),
                "picked_qty": float(ln.received_qty or 0) if ln.received_qty is not None else 0.0,
            }
            for ln in lines2
        ],
    }

    doc = db.query(ScanPickDoc).filter(ScanPickDoc.id == int(pick_id)).first()
    if not doc or (doc.status or "") in ("closed", "cancelled"):
        raise ValueError("备料单不存在或已关闭，请重新扫工单码")
    line = (
        db.query(ScanPickLine)
        .filter(ScanPickLine.id == int(line_id), ScanPickLine.pick_doc_id == doc.id)
        .first()
    )
    if not line:
        raise ValueError("备料行不存在")
    lot = find_lot(db, lot_barcode)
    if not lot:
        raise ValueError(f"批次不存在：{lot_barcode}，请先生成批次码")
    expected = (line.material_code or "").strip().upper()
    actual = (lot.material_code or "").strip().upper()
    if expected and actual and expected != actual:
        append_scan_event(
            db,
            scene="pick_reject",
            barcode=lot.lot_barcode,
            barcode_type="lot",
            title=f"错料：应为 {expected}，实扫 {actual}",
            operator=operator,
            wo_no=doc.wo_no,
            work_order_id=doc.work_order_id,
            lot_barcode=lot.lot_barcode,
            outcome="reject",
        )
        db.commit()
        raise ValueError(f"错料：应为 {expected}，实扫 {actual}")
    remain = float(lot.qty_remain or 0)
    if qty > remain + 1e-9:
        raise ValueError(f"数量超批次剩余 {remain}")
    line.qty_picked = float(line.qty_picked or 0) + float(qty)
    need = float(line.qty_required or 0)
    if line.qty_picked + 1e-9 >= need > 0:
        line.status = "done"
    elif line.qty_picked > 0:
        line.status = "partial"
    lot.qty_remain = remain - float(qty)
    if lot.qty_remain <= 1e-9:
        lot.qty_remain = 0
        lot.status = "empty"
    lot.updated_at = datetime.utcnow()
    if (doc.status or "") == "open":
        doc.status = "picking"
    append_scan_event(
        db,
        scene="pick",
        barcode=lot.lot_barcode,
        barcode_type="lot",
        title=f"拣料 {actual} ×{qty}",
        operator=operator,
        wo_no=doc.wo_no,
        work_order_id=doc.work_order_id,
        lot_barcode=lot.lot_barcode,
    )
    db.commit()
    return {"ok": True, "match_ok": True, "message": f"已拣 {actual} ×{qty}"}


def complete_pick(db: Session, pick_id: int, *, operator: str = "") -> dict[str, Any]:
    from models import ProdMaterialDoc
    from production_service import receive_material_doc

    mat = db.query(ProdMaterialDoc).filter(ProdMaterialDoc.id == int(pick_id)).first()
    if mat:
        receive_material_doc(db, mat.id, user=operator or "", from_scan=True)
        from production_service import get_material_doc, material_doc_to_dict

        row, lines = get_material_doc(db, mat.id)
        data = material_doc_to_dict(row, lines)
        append_scan_event(
            db,
            scene="pick_complete",
            barcode=f"WO:{row.mo_no}",
            barcode_type="wo",
            title=f"扫码调拨发料完成 {row.doc_no} → {data.get('line_wh_name') or ''}",
            operator=operator,
            wo_no=row.mo_no,
            work_order_id=row.mo_id,
        )
        db.commit()
        name = data.get("line_wh_name") or "线边仓"
        return {
            "ok": True,
            "message": f"已调入{name}",
            "line_wh_name": name,
            "status": row.status,
        }
    doc = db.query(ScanPickDoc).filter(ScanPickDoc.id == int(pick_id)).first()
    if not doc:
        raise ValueError("备料单不存在")
    lines = db.query(ScanPickLine).filter(ScanPickLine.pick_doc_id == doc.id).all()
    bad = [x for x in lines if float(x.qty_picked or 0) + 1e-9 < float(x.qty_required or 0)]
    if bad:
        raise ValueError("仍有行未拣满")
    doc.status = "closed"
    doc.closed_at = now_shanghai()
    append_scan_event(
        db,
        scene="pick_complete",
        barcode=f"WO:{doc.wo_no}",
        barcode_type="wo",
        title=f"备料完成 {doc.doc_no}",
        operator=operator,
        wo_no=doc.wo_no,
        work_order_id=doc.work_order_id,
    )
    db.commit()
    return {"ok": True, "message": "备料完成"}


def issue_lot(
    db: Session,
    *,
    wo_barcode: str,
    lot_barcode: str,
    qty: float,
    operator: str = "",
) -> dict[str, Any]:
    mo = find_work_order(db, wo_barcode=wo_barcode)
    lot = find_lot(db, lot_barcode)
    if not lot:
        raise ValueError("批次不存在")
    remain = float(lot.qty_remain or 0)
    if qty > remain + 1e-9:
        raise ValueError(f"数量超剩余 {remain}")
    lot.qty_remain = remain - float(qty)
    if lot.qty_remain <= 1e-9:
        lot.qty_remain = 0
        lot.status = "empty"
    lot.updated_at = datetime.utcnow()
    wo_no = mo.mo_no if mo else (wo_barcode or "").upper().removeprefix("WO:")
    append_scan_event(
        db,
        scene="issue",
        barcode=lot.lot_barcode,
        barcode_type="lot",
        title=f"领料 ×{qty}",
        operator=operator,
        wo_no=wo_no,
        work_order_id=mo.id if mo else None,
        lot_barcode=lot.lot_barcode,
    )
    db.commit()
    return {"ok": True, "message": "领料成功"}


def return_lot(
    db: Session,
    *,
    wo_barcode: str,
    lot_barcode: str,
    qty: float,
    reason: str = "",
    operator: str = "",
) -> dict[str, Any]:
    mo = find_work_order(db, wo_barcode=wo_barcode)
    lot = find_lot(db, lot_barcode)
    if not lot:
        raise ValueError("批次不存在")
    lot.qty_remain = float(lot.qty_remain or 0) + float(qty)
    if (lot.status or "") in ("empty", "consumed"):
        lot.status = "open"
    lot.updated_at = datetime.utcnow()
    wo_no = mo.mo_no if mo else (wo_barcode or "").upper().removeprefix("WO:")
    append_scan_event(
        db,
        scene="return",
        barcode=lot.lot_barcode,
        barcode_type="lot",
        title=f"退料 ×{qty} {reason}".strip(),
        operator=operator,
        wo_no=wo_no,
        work_order_id=mo.id if mo else None,
        lot_barcode=lot.lot_barcode,
    )
    db.commit()
    return {"ok": True, "message": "退料成功"}


def bind_wo_barcode(db: Session, wo_id: int) -> dict[str, Any]:
    mo = db.query(ProductionOrder).filter(ProductionOrder.id == int(wo_id)).first()
    if not mo:
        raise ValueError("加工单不存在")
    barcode = ensure_wo_barcode(db, mo)
    db.commit()
    return {"wo_id": mo.id, "wo_no": mo.mo_no, "wo_barcode": barcode}


def station_action(
    db: Session,
    *,
    action: str,
    wo_barcode: str,
    station_code: str,
    operator: str = "",
    device_id: str = "",
    qty_good: float = 0,
    qty_defect: float = 0,
) -> dict[str, Any]:
    mo = find_work_order(db, wo_barcode=wo_barcode)
    wo_no = mo.mo_no if mo else (wo_barcode or "").upper().removeprefix("WO:")
    scene = "station_start" if action == "start" else "station_finish"
    if action == "start":
        title = f"{station_code} 开工"
        msg = f"{station_code} 已开工"
    else:
        title = f"{station_code} 完工 良{qty_good}/不良{qty_defect}"
        msg = f"{station_code} 已报工"
    append_scan_event(
        db,
        scene=scene,
        barcode=wo_barcode,
        barcode_type="wo",
        title=title,
        operator=operator,
        wo_no=wo_no,
        work_order_id=mo.id if mo else None,
        station_code=station_code,
        device_id=device_id,
        payload={"qty_good": qty_good, "qty_defect": qty_defect},
    )
    if mo and action == "start" and (mo.status or "") in ("draft", "released", "issuing"):
        mo.status = "in_process"
        mo.updated_at = datetime.utcnow()
    db.commit()
    return {"ok": True, "message": msg}


def _route_for_mo(mo: Optional[ProductionOrder]) -> list[str]:
    from plant_station import to_plant_station

    if not mo or not (mo.route_steps or "").strip():
        return list(DEFAULT_ROUTE)
    try:
        data = json.loads(mo.route_steps)
        steps = data.get("steps") if isinstance(data, dict) else data
        codes: list[str] = []
        seen: set[str] = set()
        for s in steps or []:
            raw = ""
            if isinstance(s, dict):
                if s.get("enabled") is False:
                    continue
                raw = (s.get("route_no") or s.get("code") or s.get("station_code") or "").strip()
            elif isinstance(s, str):
                raw = s.strip()
            if not raw:
                continue
            code = to_plant_station(raw) or raw
            if code in seen:
                continue
            seen.add(code)
            codes.append(code)
        return codes or list(DEFAULT_ROUTE)
    except Exception:
        return list(DEFAULT_ROUTE)


def generate_sns(
    db: Session,
    *,
    wo_id: int,
    count: int,
    prefix: str = "",
    operator: str = "",
) -> dict[str, Any]:
    mo = db.query(ProductionOrder).filter(ProductionOrder.id == int(wo_id)).first()
    if not mo:
        raise ValueError("加工单不存在")
    ensure_wo_barcode(db, mo)
    existing = db.query(PcbaSn).filter(PcbaSn.work_order_id == mo.id).count()
    items = []
    for i in range(1, int(count) + 1):
        seq = existing + i
        body = f"{mo.mo_no}-{seq:05d}"
        if prefix:
            p = prefix.strip()
            sn_val = p.removeprefix("SN:") + body if p.endswith("-") or p.endswith(":") else f"{p.removeprefix('SN:')}{body}"
        else:
            sn_val = body
        sn_val = sn_val.strip()
        barcode = sn_val if sn_val.upper().startswith("SN:") else f"SN:{sn_val}"
        plain = barcode.removeprefix("SN:").removeprefix("sn:")
        if db.query(PcbaSn).filter(PcbaSn.sn == plain).first():
            continue
        row = PcbaSn(
            sn=plain,
            sn_barcode=barcode,
            work_order_id=mo.id,
            wo_no=mo.mo_no,
            product_code=mo.material_code or "",
            product_name=mo.material_name or "",
            status="created",
            passed_stations="[]",
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        db.add(row)
        db.flush()
        items.append({"sn": plain, "sn_barcode": barcode})
        append_scan_event(
            db,
            scene="sn_create",
            barcode=barcode,
            barcode_type="sn",
            title=f"生成SN {barcode}",
            operator=operator,
            wo_no=mo.mo_no,
            work_order_id=mo.id,
            sn=plain,
        )
    db.commit()
    return {"wo_id": wo_id, "created": len(items), "items": items}


def sn_pass(
    db: Session,
    *,
    sn_barcode: str,
    station_code: str,
    result: str = "pass",
    qty_defect: float = 0,
    operator: str = "",
    device_id: str = "",
) -> dict[str, Any]:
    raw = (sn_barcode or "").strip()
    row = find_sn(db, raw)
    if not row:
        plain = raw.upper().removeprefix("SN:")
        barcode = raw if raw.upper().startswith("SN") else f"SN:{plain}"
        row = PcbaSn(
            sn=plain,
            sn_barcode=barcode,
            status="wip",
            passed_stations="[]",
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        db.add(row)
        db.flush()
    mo = (
        db.query(ProductionOrder).filter(ProductionOrder.id == row.work_order_id).first()
        if row.work_order_id
        else None
    )
    route = _route_for_mo(mo)
    try:
        passed = list(json.loads(row.passed_stations or "[]"))
    except Exception:
        passed = []
    next_station = next((s for s in route if s not in passed), None)
    if station_code not in route:
        raise ValueError(f"工位 {station_code} 不在本单路线")
    if next_station and station_code != next_station and station_code not in passed:
        raise ValueError(f"跳站：当前应过 {next_station}")
    result_norm = (result or "pass").strip().lower()
    if result_norm == "pass" and station_code not in passed:
        passed.append(station_code)
    row.passed_stations = json.dumps(passed, ensure_ascii=False)
    row.current_station = station_code
    row.last_result = result_norm.upper()
    if result_norm == "fail":
        row.status = "fail"
    elif len(passed) >= len(route):
        row.status = "pass"
    else:
        row.status = "wip"
    row.updated_at = datetime.utcnow()
    log = SnProcessLog(
        sn_id=row.id,
        sn=row.sn,
        work_order_id=row.work_order_id,
        wo_no=row.wo_no or "",
        station_code=station_code,
        station_name=station_code,
        result=result_norm.upper(),
        operator=operator or "",
        device_id=device_id or "",
        remark=f"qty_defect={qty_defect}" if qty_defect else "",
        scanned_at=now_shanghai(),
    )
    db.add(log)
    nxt = next((s for s in route if s not in passed), None)
    append_scan_event(
        db,
        scene="station_pass",
        barcode=row.sn_barcode,
        barcode_type="sn",
        title=f"{station_code} {result_norm.upper()}",
        operator=operator,
        wo_no=row.wo_no or "",
        work_order_id=row.work_order_id,
        station_code=station_code,
        sn=row.sn,
        device_id=device_id,
    )
    db.commit()
    return {
        "ok": True,
        "message": f"{station_code} {result_norm}",
        "next_station": nxt or "",
        "status": row.status,
    }


def sn_bom_info(db: Session, sn_barcode: str) -> dict[str, Any]:
    row = find_sn(db, sn_barcode)
    mo = None
    if row and row.work_order_id:
        mo = db.query(ProductionOrder).filter(ProductionOrder.id == row.work_order_id).first()
    route = _route_for_mo(mo)
    bom_lines: list[dict[str, Any]] = []
    if mo:
        try:
            from production_service import _bom_issue_lines

            for x in _bom_issue_lines(db, mo):
                bom_lines.append(
                    {
                        "material_code": x.get("material_code") or "",
                        "qty": float(x.get("qty") or 0),
                    }
                )
        except Exception:
            if mo.material_code:
                bom_lines = [{"material_code": mo.material_code, "qty": float(mo.qty or 1)}]
    if not bom_lines:
        bom_lines = [
            {"material_code": "DEMO-R0402", "qty": 10},
            {"material_code": "DEMO-C0603", "qty": 4},
        ]
    return {
        "sn": (row.sn if row else (sn_barcode or "").upper().removeprefix("SN:")),
        "wo_no": (row.wo_no if row else "") or (mo.mo_no if mo else ""),
        "product_model": (mo.material_code if mo else "") or "",
        "route": route,
        "bom_lines": bom_lines,
    }
