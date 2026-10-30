"""替代料管制单：按销售订单号隔离；确认只改该销售订单专属 BOM。"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from engineering_service import normalize_code
from models import (
    BomLine,
    BomModel,
    ErpSalesOrder,
    ErpSalesOrderLine,
    ErpStockProduct,
    MaterialControl,
    MaterialControlChange,
    MaterialControlGroup,
    MaterialControlOrder,
    SrmOrder,
    WarehouseMaterial,
)

CONTROL_UPLOAD_DIR = Path(__file__).parent / "static" / "uploads" / "controls"


def _now() -> datetime:
    return datetime.utcnow()


def _order_dict(o: MaterialControlOrder) -> dict:
    return {
        "id": o.id,
        "group_id": o.group_id,
        "purchase_no": o.purchase_no,
        "line_key": o.line_key,
        "order_qty": float(o.order_qty or 0),
        "control_qty": float(o.control_qty or 0),
    }


def _change_dict(c: MaterialControlChange) -> dict:
    return {
        "id": c.id,
        "group_id": c.group_id,
        "control_qty": float(getattr(c, "control_qty", 0) or 0),
        "remove_code": c.remove_code,
        "remove_name": getattr(c, "remove_name", None) or "",
        "remove_qty": c.remove_qty,
        "remove_refdes": c.remove_refdes,
        "add_code": c.add_code,
        "add_name": getattr(c, "add_name", None) or "",
        "add_qty": c.add_qty,
        "add_refdes": c.add_refdes,
        "remark": c.remark,
    }


def _lookup_material_names(db: Session, codes: list[str]) -> dict[str, str]:
    """按料号查描述（货品档案优先，其次仓库物料）。"""
    want = sorted({(c or "").strip() for c in codes if (c or "").strip()})
    if not want:
        return {}
    out: dict[str, str] = {}
    for code, name, spec in (
        db.query(
            ErpStockProduct.material_code,
            ErpStockProduct.material_name,
            ErpStockProduct.spec,
        )
        .filter(ErpStockProduct.material_code.in_(want))
        .all()
    ):
        n = (name or "").strip()
        s = (spec or "").strip()
        if name and s and n != s:
            label = f"{n} / {s}"
        else:
            label = n or s
        if code and label and code not in out:
            out[code] = label
    missing = [c for c in want if c not in out]
    if missing:
        for code, name in (
            db.query(WarehouseMaterial.material_code, WarehouseMaterial.material_name)
            .filter(WarehouseMaterial.material_code.in_(missing))
            .all()
        ):
            n = (name or "").strip()
            if code and n and code not in out:
                out[code] = n
    return out


def lookup_material_label(db: Session, material_code: str, so_no: str = "") -> dict:
    """填编码后带出规格：货品/仓库档案优先（用户要的「物料规格」），订单 BOM 补用量。"""
    code = (material_code or "").strip()
    if not code:
        raise ValueError("请填写物料编码")
    names = _lookup_material_names(db, [code])
    name = names.get(code, "")
    qty = 0.0
    source = "master" if name else ""
    so = (so_no or "").strip()
    if so:
        try:
            bom_hit = lookup_so_component_qty(db, so, code)
            qty = float(bom_hit.get("qty") or 0)
            bom_name = (bom_hit.get("material_name") or "").strip()
            if not name and bom_name:
                name = bom_name
                source = "bom"
            code = (bom_hit.get("material_code") or code).strip() or code
        except ValueError:
            pass
    if not name:
        raise ValueError(f"未找到料号 {code} 的规格描述")
    return {
        "material_code": code,
        "material_name": name,
        "qty": qty,
        "source": source or "master",
    }


def _fill_change_names(db: Session, changes: list[dict]) -> None:
    codes = []
    for c in changes:
        if not (c.get("remove_name") or "").strip():
            codes.append(c.get("remove_code") or "")
        if not (c.get("add_name") or "").strip():
            codes.append(c.get("add_code") or "")
    names = _lookup_material_names(db, codes)
    for c in changes:
        if not (c.get("remove_name") or "").strip():
            c["remove_name"] = names.get((c.get("remove_code") or "").strip(), "")
        if not (c.get("add_name") or "").strip():
            c["add_name"] = names.get((c.get("add_code") or "").strip(), "")


def _so_lookup_keys(so: ErpSalesOrder) -> list[str]:
    """销售订单可用于进度/BOM 匹配的键：so_no、客户 PO。"""
    out: list[str] = []
    for v in (getattr(so, "so_no", None), getattr(so, "external_po_no", None)):
        s = (v or "").strip()
        if s and s not in out:
            out.append(s)
    return out


def get_sales_order_by_no(db: Session, so_no: str) -> ErpSalesOrder:
    sn = (so_no or "").strip()
    if not sn:
        raise ValueError("请填写销售订单号")
    row = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == sn).first()
    if not row:
        # 兼容：有人把客户 PO 当成销售单号填
        row = (
            db.query(ErpSalesOrder)
            .filter(ErpSalesOrder.external_po_no == sn)
            .order_by(ErpSalesOrder.id.desc())
            .first()
        )
    if not row:
        raise ValueError(f"销售订单不存在：{sn}")
    if (row.status or "") == "void":
        raise ValueError(f"销售订单已作废：{row.so_no}")
    return row


def lookup_so_component_qty(db: Session, so_no: str, material_code: str) -> dict:
    """按销售订单专属 BOM 查组件当前用量（变更用量时展示「原用量」）。"""
    so = get_sales_order_by_no(db, so_no)
    code = (material_code or "").strip()
    needle = normalize_code(code)
    if not needle:
        raise ValueError("请填写主物料编码")

    # 收集本单相关 BOM
    bom_ids: list[int] = []
    seen_bom: set[int] = set()
    lines = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id == so.id)
        .order_by(ErpSalesOrderLine.sort_order.asc(), ErpSalesOrderLine.id.asc())
        .all()
    )
    model_codes: list[str] = []
    for ln in lines:
        mc = (ln.material_code or "").strip()
        if mc:
            model_codes.append(mc)
        if ln.bom_model_id and int(ln.bom_model_id) not in seen_bom:
            seen_bom.add(int(ln.bom_model_id))
            bom_ids.append(int(ln.bom_model_id))
    if not bom_ids:
        for mc in model_codes or [""]:
            bom = _find_order_bom(db, mc, so) if mc else None
            if bom and int(bom.id) not in seen_bom:
                seen_bom.add(int(bom.id))
                bom_ids.append(int(bom.id))
    if not bom_ids:
        for pn in _so_lookup_keys(so):
            for bom in (
                db.query(BomModel)
                .filter(BomModel.is_active.is_(True), BomModel.purchase_no == pn)
                .all()
            ):
                if int(bom.id) not in seen_bom:
                    seen_bom.add(int(bom.id))
                    bom_ids.append(int(bom.id))

    hits: list[dict] = []
    for bid in bom_ids:
        bom = db.query(BomModel).filter(BomModel.id == bid, BomModel.is_active.is_(True)).first()
        if not bom:
            continue
        for bl in (
            db.query(BomLine)
            .filter(BomLine.bom_model_id == bom.id, BomLine.is_active.is_(True))
            .all()
        ):
            if normalize_code(bl.material_code) != needle:
                continue
            name = (bl.material_name or "").strip()
            spec = (bl.spec or "").strip()
            if name and spec and name != spec:
                label = f"{name} / {spec}"
            else:
                label = name or spec
            hits.append(
                {
                    "material_code": (bl.material_code or "").strip() or code,
                    "material_name": label,
                    "material_spec": spec,
                    "qty": float(bl.qty_per or 0),
                    "model_code": (bom.model_code or "").strip(),
                    # BomModel 无 bom_no 字段；对外仍返回 bom_no 兼容前端（订单号或机型码）
                    "bom_no": (bom.purchase_no or bom.model_code or "").strip(),
                    "bom_model_id": int(bom.id),
                }
            )
    if not hits:
        raise ValueError(f"销售订单 {so.so_no} 的 BOM 中未找到料号 {code}")
    # 多机型命中时取第一条，并带回全部命中便于前端提示
    first = hits[0]
    return {
        "so_no": so.so_no,
        "material_code": first["material_code"],
        "material_name": first["material_name"],
        "qty": first["qty"],
        "model_code": first["model_code"],
        "bom_no": first["bom_no"],
        "bom_model_id": first["bom_model_id"],
        "hits": hits,
        "hit_count": len(hits),
    }


def resolve_so_for_control(db: Session, so_no: str) -> dict:
    """建档时按销售订单号预填机型分组。"""
    so = get_sales_order_by_no(db, so_no)
    lines = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id == so.id)
        .order_by(ErpSalesOrderLine.sort_order.asc(), ErpSalesOrderLine.id.asc())
        .all()
    )
    groups = []
    seen: set[str] = set()
    for ln in lines:
        mc = (ln.material_code or "").strip()
        if not mc:
            continue
        key = normalize_code(mc)
        if key in seen:
            continue
        seen.add(key)
        groups.append(
            {
                "model_code": mc,
                "model_name": (ln.material_name or "").strip(),
                "qty": float(ln.qty or 0),
                "bom_model_id": ln.bom_model_id,
                "bom_no": (ln.bom_no or "").strip(),
                "orders": [
                    {
                        "purchase_no": so.so_no,
                        "order_qty": float(ln.qty or 0),
                        "control_qty": 0,
                    }
                ],
                "changes": [],
            }
        )
    return {
        "so_id": so.id,
        "so_no": so.so_no,
        "external_po_no": so.external_po_no or "",
        "customer_name": so.customer_name or "",
        "status": so.status or "",
        "order_category": so.order_category or "",
        "groups": groups,
    }


def control_to_dict(db: Session, row: MaterialControl) -> dict:
    groups = (
        db.query(MaterialControlGroup)
        .filter(MaterialControlGroup.control_id == row.id)
        .order_by(MaterialControlGroup.sort_order.asc(), MaterialControlGroup.id.asc())
        .all()
    )
    orders = (
        db.query(MaterialControlOrder)
        .filter(MaterialControlOrder.control_id == row.id)
        .order_by(MaterialControlOrder.id.asc())
        .all()
    )
    changes = (
        db.query(MaterialControlChange)
        .filter(MaterialControlChange.control_id == row.id)
        .order_by(MaterialControlChange.id.asc())
        .all()
    )
    group_payload = []
    for g in groups:
        chs = [_change_dict(c) for c in changes if c.group_id == g.id]
        _fill_change_names(db, chs)
        group_payload.append(
            {
                "id": g.id,
                "model_code": g.model_code,
                "model_name": getattr(g, "model_name", None) or "",
                "sort_order": g.sort_order,
                "orders": [_order_dict(o) for o in orders if o.group_id == g.id],
                "changes": chs,
            }
        )
    # 无分组的遗留子行挂到第一组或单独展示
    orphan_orders = [o for o in orders if not o.group_id]
    orphan_changes = [c for c in changes if not c.group_id]
    if orphan_orders or orphan_changes:
        ochs = [_change_dict(c) for c in orphan_changes]
        _fill_change_names(db, ochs)
        if group_payload:
            group_payload[0]["orders"].extend(_order_dict(o) for o in orphan_orders)
            group_payload[0]["changes"].extend(ochs)
        else:
            group_payload.append(
                {
                    "id": None,
                    "model_code": row.model_code or "",
                    "model_name": "",
                    "sort_order": 0,
                    "orders": [_order_dict(o) for o in orphan_orders],
                    "changes": ochs,
                }
            )
    # 主件描述兜底：销售订单行 / BOM
    need_model_names = [g for g in group_payload if not (g.get("model_name") or "").strip()]
    if need_model_names and (getattr(row, "so_id", None) or (getattr(row, "so_no", None) or "").strip()):
        so = None
        if getattr(row, "so_id", None):
            so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == int(row.so_id)).first()
        if not so and (getattr(row, "so_no", None) or "").strip():
            try:
                so = get_sales_order_by_no(db, row.so_no)
            except ValueError:
                so = None
        if so:
            for ln in (
                db.query(ErpSalesOrderLine)
                .filter(ErpSalesOrderLine.so_id == so.id)
                .all()
            ):
                key = normalize_code(ln.material_code)
                for g in need_model_names:
                    if normalize_code(g.get("model_code")) == key and (ln.material_name or "").strip():
                        g["model_name"] = (ln.material_name or "").strip()
    flat_orders = [_order_dict(o) for o in orders]
    flat_changes = []
    for g in group_payload:
        flat_changes.extend(g.get("changes") or [])
    # 平铺行：列表直接展示（替代 / 变更用量）
    line_rows = []
    for g in group_payload:
        for ch in g.get("changes") or []:
            add_code = (ch.get("add_code") or "").strip()
            remove_code = (ch.get("remove_code") or "").strip()
            is_qty = bool(remove_code) and not add_code
            new_qty = float(ch.get("add_qty") or 0) or float(ch.get("remove_qty") or 0) or 0
            line_rows.append(
                {
                    "control_id": row.id,
                    "control_no": row.control_no,
                    "so_no": getattr(row, "so_no", None) or "",
                    "status": row.status,
                    "model_code": g.get("model_code") or "",
                    "model_name": g.get("model_name") or "",
                    "remove_code": remove_code,
                    "remove_name": ch.get("remove_name") or "",
                    "add_code": add_code,
                    "add_name": ch.get("add_name") or "",
                    "is_qty_change": is_qty,
                    "old_qty": float(ch.get("remove_qty") or 0) if is_qty else None,
                    "new_qty": new_qty,
                    "control_qty": ch.get("control_qty") or 0,
                    "change_id": ch.get("id"),
                    "group_id": g.get("id"),
                }
            )
    return {
        "id": row.id,
        "control_no": row.control_no,
        "so_no": getattr(row, "so_no", None) or "",
        "so_id": getattr(row, "so_id", None),
        "model_code": row.model_code,
        "control_type": row.control_type,
        "reason": row.reason,
        "ecn_no": row.ecn_no,
        "attachment_path": row.attachment_path,
        "attachment_name": row.attachment_name,
        "status": row.status,
        "created_by": row.created_by,
        "confirmed_by": row.confirmed_by,
        "confirmed_at": row.confirmed_at.isoformat() if row.confirmed_at else None,
        "cancelled_by": row.cancelled_by,
        "cancelled_at": row.cancelled_at.isoformat() if row.cancelled_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "groups": group_payload,
        "orders": flat_orders,
        "changes": flat_changes,
        "line_rows": line_rows,
    }


def list_controls(db: Session, status: str = "", keyword: str = "") -> list[dict]:
    q = db.query(MaterialControl)
    if status:
        q = q.filter(MaterialControl.status == status)
    kw = (keyword or "").strip()
    if kw:
        like = f"%{kw}%"
        q = q.filter(
            (MaterialControl.control_no.like(like))
            | (MaterialControl.so_no.like(like))
            | (MaterialControl.model_code.like(like))
            | (MaterialControl.ecn_no.like(like))
        )
    rows = q.order_by(MaterialControl.id.desc()).limit(200).all()
    return [control_to_dict(db, r) for r in rows]


def get_control(db: Session, control_id: int) -> MaterialControl:
    row = db.query(MaterialControl).filter(MaterialControl.id == control_id).first()
    if not row:
        raise ValueError("管制单不存在")
    return row


def get_controls_for_purchase(
    db: Session, purchase_no: str, model_code: str = ""
) -> list[dict]:
    """按销售订单号（或历史 purchase_no）查替代料管制。"""
    pn = (purchase_no or "").strip()
    if not pn:
        return []

    mc_norm = normalize_code(model_code)
    ids: list[int] = []
    seen: set[int] = set()

    # 优先：头表 so_no
    for row in db.query(MaterialControl).filter(MaterialControl.so_no == pn).all():
        if row.id not in seen:
            seen.add(row.id)
            ids.append(row.id)

    q = (
        db.query(MaterialControlOrder.control_id, MaterialControlGroup.model_code, MaterialControl.model_code)
        .join(MaterialControl, MaterialControl.id == MaterialControlOrder.control_id)
        .outerjoin(
            MaterialControlGroup,
            MaterialControlGroup.id == MaterialControlOrder.group_id,
        )
        .filter(MaterialControlOrder.purchase_no == pn)
    )
    for cid, g_mc, c_mc in q.all():
        if mc_norm:
            hit = normalize_code(g_mc or c_mc)
            if hit != mc_norm:
                continue
        if cid not in seen:
            seen.add(cid)
            ids.append(cid)
    if not ids:
        return []
    rows = (
        db.query(MaterialControl)
        .filter(MaterialControl.id.in_(ids))
        .order_by(MaterialControl.id.desc())
        .all()
    )
    if mc_norm:
        filtered = []
        for r in rows:
            d = control_to_dict(db, r)
            groups = d.get("groups") or []
            if any(normalize_code(g.get("model_code")) == mc_norm for g in groups):
                filtered.append(d)
            elif normalize_code(d.get("model_code")) == mc_norm:
                filtered.append(d)
        return filtered
    return [control_to_dict(db, r) for r in rows]


def _normalize_groups_payload(data: dict) -> list[dict]:
    """统一 groups / 旧版 orders+changes+model_code 入参。"""
    groups = data.get("groups")
    if groups:
        out = []
        for g in groups:
            mc = str(g.get("model_code") or "").strip()
            orders = g.get("orders") or []
            changes = g.get("changes") or []
            if not mc:
                continue
            out.append(
                {
                    "model_code": mc,
                    "model_name": str(g.get("model_name") or "").strip(),
                    "orders": orders,
                    "changes": changes,
                }
            )
        return out
    # 兼容旧单机型
    model_code = str(data.get("model_code") or "").strip()
    orders = data.get("orders") or []
    changes = data.get("changes") or []
    if model_code or orders or changes:
        return [
            {
                "model_code": model_code,
                "model_name": str(data.get("model_name") or "").strip(),
                "orders": orders,
                "changes": changes,
            }
        ]
    return []


def _replace_groups(
    db: Session,
    control_id: int,
    groups: list[dict],
    *,
    so: ErpSalesOrder,
) -> str:
    """重写分组及子行；订单键固定为销售订单号 so_no。"""
    so_no = (so.so_no or "").strip()
    db.query(MaterialControlOrder).filter(MaterialControlOrder.control_id == control_id).delete(
        synchronize_session=False
    )
    db.query(MaterialControlChange).filter(MaterialControlChange.control_id == control_id).delete(
        synchronize_session=False
    )
    db.query(MaterialControlGroup).filter(MaterialControlGroup.control_id == control_id).delete(
        synchronize_session=False
    )
    # 进度行：用于 line_key / 数量兜底
    progress_rows = (
        db.query(SrmOrder)
        .filter(SrmOrder.purchase_no.in_(_so_lookup_keys(so)) if _so_lookup_keys(so) else False)
        .order_by(SrmOrder.id.desc())
        .all()
        if _so_lookup_keys(so)
        else []
    )
    progress_by_model: dict[str, SrmOrder] = {}
    for pr in progress_rows:
        key = normalize_code(pr.product_goods_no)
        if key and key not in progress_by_model:
            progress_by_model[key] = pr
    like = f"ems_so|{int(so.id)}|%"
    for pr in (
        db.query(SrmOrder)
        .filter(SrmOrder.line_key.like(like))
        .order_by(SrmOrder.id.desc())
        .all()
    ):
        key = normalize_code(pr.product_goods_no)
        if key and key not in progress_by_model:
            progress_by_model[key] = pr

    so_lines = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id == so.id)
        .order_by(ErpSalesOrderLine.sort_order.asc(), ErpSalesOrderLine.id.asc())
        .all()
    )
    qty_by_model: dict[str, float] = {}
    for ln in so_lines:
        key = normalize_code(ln.material_code)
        if key:
            qty_by_model[key] = qty_by_model.get(key, 0) + float(ln.qty or 0)

    # 销售订单行：主件描述兜底
    name_by_model: dict[str, str] = {}
    for ln in so_lines:
        key = normalize_code(ln.material_code)
        if key and (ln.material_name or "").strip() and key not in name_by_model:
            name_by_model[key] = (ln.material_name or "").strip()

    model_codes: list[str] = []
    for idx, g in enumerate(groups):
        mc = str(g.get("model_code") or "").strip()
        if not mc:
            raise ValueError("每个分组须填写主件编码")
        changes = g.get("changes") or []
        change_rows: list[dict] = []
        for c in changes:
            remove_code = str(c.get("remove_code") or "").strip()
            add_code = str(c.get("add_code") or "").strip()
            if not remove_code and not add_code:
                continue
            change_rows.append(c)
        if not change_rows:
            raise ValueError(f"主件 {mc} 请至少填写一条替代料（被替代料→替代料）")
        _fill_change_names(db, change_rows)

        mc_key = normalize_code(mc)
        model_name = str(g.get("model_name") or "").strip() or name_by_model.get(mc_key, "")
        grp = MaterialControlGroup(
            control_id=control_id,
            model_code=mc,
            model_name=model_name,
            sort_order=idx,
        )
        db.add(grp)
        db.flush()
        model_codes.append(mc)
        batch_total = sum(float(c.get("control_qty") or 0) for c in change_rows)

        # 旧入参可能带多张工单号；按销售订单隔离后一律落到本 so_no
        incoming = g.get("orders") or []
        order_qty = 0.0
        control_qty = 0.0
        for o in incoming:
            order_qty = max(order_qty, float(o.get("order_qty") or 0))
            control_qty = max(control_qty, float(o.get("control_qty") or 0))
        if order_qty <= 0:
            order_qty = float(qty_by_model.get(mc_key) or 0)
        pr = progress_by_model.get(mc_key)
        if order_qty <= 0 and pr is not None:
            order_qty = float(pr.batch_pur_qty or pr.output_qty or 0)
        if control_qty <= 0 and batch_total > 0:
            control_qty = batch_total

        db.add(
            MaterialControlOrder(
                control_id=control_id,
                group_id=grp.id,
                purchase_no=so_no,
                line_key=pr.line_key if pr else None,
                order_qty=order_qty,
                control_qty=control_qty,
            )
        )
        for c in change_rows:
            remove_code = str(c.get("remove_code") or "").strip()
            add_code = str(c.get("add_code") or "").strip()
            db.add(
                MaterialControlChange(
                    control_id=control_id,
                    group_id=grp.id,
                    control_qty=float(c.get("control_qty") or 0),
                    remove_code=remove_code,
                    remove_name=str(c.get("remove_name") or "").strip(),
                    remove_qty=float(c.get("remove_qty") or 0),
                    remove_refdes=(c.get("remove_refdes") or None),
                    add_code=add_code,
                    add_name=str(c.get("add_name") or "").strip(),
                    add_qty=float(c.get("add_qty") or 0),
                    add_refdes=(c.get("add_refdes") or None),
                    remark=(c.get("remark") or None),
                )
            )
    if not model_codes:
        raise ValueError("请至少填写一个机型分组")
    return "、".join(model_codes)


def _bind_so_on_row(row: MaterialControl, so: ErpSalesOrder) -> None:
    row.so_no = (so.so_no or "").strip()
    row.so_id = int(so.id)


def alloc_control_no(db: Session) -> str:
    """自动生成管制单号：GZ + yyyymmdd + 三位流水。"""
    prefix = f"GZ{_now().strftime('%Y%m%d')}"
    like = f"{prefix}%"
    rows = (
        db.query(MaterialControl.control_no)
        .filter(MaterialControl.control_no.like(like))
        .all()
    )
    max_seq = 0
    for (no,) in rows:
        s = (no or "").strip()
        if len(s) <= len(prefix):
            continue
        tail = s[len(prefix) :]
        if tail.isdigit():
            max_seq = max(max_seq, int(tail))
    return f"{prefix}{max_seq + 1:03d}"


def create_control(
    db: Session,
    data: dict,
    *,
    created_by: str = "",
) -> MaterialControl:
    control_no = str(data.get("control_no") or "").strip()
    if not control_no:
        control_no = alloc_control_no(db)
    exists = db.query(MaterialControl).filter(MaterialControl.control_no == control_no).first()
    if exists:
        # 并发或手工撞号时再分配一次
        control_no = alloc_control_no(db)
    so = get_sales_order_by_no(db, str(data.get("so_no") or "").strip())
    groups = _normalize_groups_payload(data)
    if not groups:
        raise ValueError("请至少填写一行主物料与替代物料")

    row = MaterialControl(
        control_no=control_no,
        so_no=so.so_no,
        so_id=int(so.id),
        model_code="",
        control_type=str(data.get("control_type") or "PCBA管制").strip() or "PCBA管制",
        reason=(data.get("reason") or None),
        ecn_no=(str(data.get("ecn_no") or "").strip() or None),
        status="draft",
        created_by=created_by or None,
        created_at=_now(),
        updated_at=_now(),
    )
    db.add(row)
    db.flush()
    row.model_code = _replace_groups(db, row.id, groups, so=so)
    db.flush()
    return row


def update_draft(
    db: Session,
    control_id: int,
    data: dict,
) -> MaterialControl:
    row = get_control(db, control_id)
    if row.status != "draft":
        raise ValueError("仅草稿状态可编辑")
    if "control_no" in data and data["control_no"] is not None:
        new_no = str(data["control_no"]).strip()
        if not new_no:
            raise ValueError("管制单号不能为空")
        clash = (
            db.query(MaterialControl)
            .filter(MaterialControl.control_no == new_no, MaterialControl.id != control_id)
            .first()
        )
        if clash:
            raise ValueError(f"管制单号已存在：{new_no}")
        row.control_no = new_no
    if "control_type" in data and data["control_type"] is not None:
        row.control_type = str(data["control_type"]).strip() or row.control_type
    if "reason" in data:
        row.reason = data["reason"] or None
    if "ecn_no" in data:
        row.ecn_no = str(data["ecn_no"] or "").strip() or None

    so_no_in = data.get("so_no")
    if so_no_in is not None and str(so_no_in).strip():
        so = get_sales_order_by_no(db, str(so_no_in).strip())
    elif (row.so_no or "").strip():
        so = get_sales_order_by_no(db, row.so_no)
    else:
        raise ValueError("请填写销售订单号")
    _bind_so_on_row(row, so)

    if "groups" in data or "orders" in data or "changes" in data or "model_code" in data or so_no_in is not None:
        groups = _normalize_groups_payload(data)
        if not groups:
            raise ValueError("请至少填写一个机型分组（含替代料明细）")
        row.model_code = _replace_groups(db, row.id, groups, so=so)
    row.updated_at = _now()
    db.flush()
    return row


def set_attachment(db: Session, control_id: int, rel_path: str, filename: str) -> MaterialControl:
    row = get_control(db, control_id)
    if row.status == "cancelled":
        raise ValueError("已取消的管制单不可上传附件")
    row.attachment_path = rel_path
    row.attachment_name = filename
    row.updated_at = _now()
    db.flush()
    return row


def _find_order_bom(
    db: Session,
    model_code: str,
    so: ErpSalesOrder,
) -> Optional[BomModel]:
    """只在本销售订单范围内找专属 BOM（行绑定优先，其次 purchase_no=so_no/客户PO）。"""
    needle = normalize_code(model_code)
    if not needle:
        return None
    lines = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id == so.id)
        .order_by(ErpSalesOrderLine.sort_order.asc(), ErpSalesOrderLine.id.asc())
        .all()
    )
    for ln in lines:
        if normalize_code(ln.material_code) != needle:
            continue
        if not ln.bom_model_id:
            continue
        bom = (
            db.query(BomModel)
            .filter(BomModel.id == int(ln.bom_model_id), BomModel.is_active.is_(True))
            .first()
        )
        if bom:
            return bom
    for pn in _so_lookup_keys(so):
        cands = (
            db.query(BomModel)
            .filter(BomModel.is_active.is_(True), BomModel.purchase_no == pn)
            .all()
        )
        for bom in cands:
            if normalize_code(bom.model_code) == needle:
                return bom
    return None


def _find_open_progress_for_so(db: Session, so: ErpSalesOrder) -> list[SrmOrder]:
    keys = _so_lookup_keys(so)
    seen: set[int] = set()
    out: list[SrmOrder] = []
    if keys:
        for row in (
            db.query(SrmOrder)
            .filter(SrmOrder.purchase_no.in_(keys), SrmOrder.is_completed.is_(False))
            .order_by(SrmOrder.id.desc())
            .all()
        ):
            if row.id not in seen:
                seen.add(row.id)
                out.append(row)
    like = f"ems_so|{int(so.id)}|%"
    for row in (
        db.query(SrmOrder)
        .filter(SrmOrder.line_key.like(like), SrmOrder.is_completed.is_(False))
        .order_by(SrmOrder.id.desc())
        .all()
    ):
        if row.id not in seen:
            seen.add(row.id)
            out.append(row)
    return out


def _apply_bom_change(db: Session, bom: BomModel, control: MaterialControl, change: MaterialControlChange) -> None:
    remove_code = normalize_code(change.remove_code)
    add_code = (change.add_code or "").strip()
    new_qty = float(change.add_qty or 0) or float(change.remove_qty or 0) or 0

    # 仅变更用量：主料编码 + 新用量（无替代料编码）→ 原行直接改 qty_per
    if remove_code and not add_code:
        if new_qty <= 0:
            raise ValueError(f"变更用量须填写新用量：{change.remove_code}")
        lines = (
            db.query(BomLine)
            .filter(BomLine.bom_model_id == bom.id, BomLine.is_active.is_(True))
            .all()
        )
        hit = False
        for line in lines:
            if normalize_code(line.material_code) != remove_code:
                continue
            line.control_id = control.id
            line.control_prev_qty = float(line.qty_per or 0)
            line.qty_per = new_qty
            rem = f"管制改量 {control.control_no}→{new_qty}"
            line.remark = f"{(line.remark or '').strip()} · {rem}".strip(" ·")
            hit = True
        if not hit:
            raise ValueError(
                f"订单 {bom.purchase_no} 的 BOM 中未找到料号 {change.remove_code}，无法变更用量"
            )
        return

    template_line: Optional[BomLine] = None
    if remove_code:
        lines = (
            db.query(BomLine)
            .filter(BomLine.bom_model_id == bom.id, BomLine.is_active.is_(True))
            .all()
        )
        hit = False
        for line in lines:
            if normalize_code(line.material_code) != remove_code:
                continue
            if template_line is None:
                template_line = line
            line.is_active = False
            line.control_id = control.id
            line.control_prev_qty = float(line.qty_per or 0)
            if change.remove_refdes and not line.position:
                line.position = change.remove_refdes
            rem = f"管制停用 {control.control_no}"
            line.remark = f"{(line.remark or '').strip()} · {rem}".strip(" ·")
            hit = True
        if not hit:
            raise ValueError(
                f"订单 {bom.purchase_no} 的 BOM 中未找到待删除料号 {change.remove_code}"
            )

    if add_code:
        max_sort = (
            db.query(BomLine)
            .filter(BomLine.bom_model_id == bom.id)
            .count()
        )
        # 备注常见格式：品名 / 规格
        remark = (change.remark or "").strip()
        add_name = None
        add_spec = remark or None
        if " / " in remark:
            left, right = remark.split(" / ", 1)
            add_name = left.strip() or None
            add_spec = right.strip() or None
        elif remark and not remark.startswith("管制"):
            add_name = remark
        if template_line is not None:
            add_name = add_name or template_line.material_name
            add_spec = add_spec or template_line.spec
        db.add(
            BomLine(
                bom_model_id=bom.id,
                material_code=add_code,
                material_name=add_name,
                spec=add_spec,
                unit=(template_line.unit if template_line and template_line.unit else "PCS"),
                qty_per=new_qty or 1,
                position=change.add_refdes or change.remove_refdes
                or (template_line.position if template_line else None),
                process=(template_line.process if template_line else None),
                remark=f"管制新增 {control.control_no}",
                sort_order=max_sort + 1,
                is_active=True,
                source="control",
                control_id=control.id,
            )
        )


def _refresh_order_controlled_flags(db: Session, purchase_nos: set[str]) -> None:
    """按「采购单号 + 机型」刷新 is_controlled，避免同 PO 下无关机型被整单打标。"""
    db.flush()
    for pn in purchase_nos:
        if not pn:
            continue
        rows = (
            db.query(
                MaterialControlGroup.model_code,
                MaterialControl.model_code,
            )
            .select_from(MaterialControlOrder)
            .join(MaterialControl, MaterialControl.id == MaterialControlOrder.control_id)
            .outerjoin(
                MaterialControlGroup,
                MaterialControlGroup.id == MaterialControlOrder.group_id,
            )
            .filter(
                MaterialControlOrder.purchase_no == pn,
                MaterialControl.status == "active",
            )
            .all()
        )
        active_models = {
            normalize_code(g_mc or c_mc)
            for g_mc, c_mc in rows
            if normalize_code(g_mc or c_mc)
        }
        for so in db.query(SrmOrder).filter(SrmOrder.purchase_no == pn).all():
            so.is_controlled = normalize_code(so.product_goods_no) in active_models


def _is_partial_batch_control(orders: list, changes: list) -> bool:
    """
    分批管制：工单总量大于本批管制套数（如 10000 里抽 3×500），
    或存在多条带不同管制数量的换料行 → 不能整单套全部换料。
    """
    order_qty = 0.0
    for o in orders:
        oq = float(getattr(o, "order_qty", 0) or 0)
        cq = float(getattr(o, "control_qty", 0) or 0)
        order_qty = max(order_qty, oq, cq)
    batch_qtys = [float(getattr(c, "control_qty", 0) or 0) for c in changes]
    batch_qtys = [q for q in batch_qtys if q > 0]
    if not batch_qtys:
        return False
    # 多批不同换料且都标了管制数量 → 分批
    if len(changes) > 1 and len(batch_qtys) >= 2:
        return True
    max_batch = max(batch_qtys)
    if order_qty > 0 and max_batch < order_qty * 0.98:
        return True
    # 多批合计明显小于工单总量
    if order_qty > 0 and sum(batch_qtys) < order_qty * 0.98 and len(batch_qtys) >= 1:
        # 单批且等于总量时不算；单批小于总量算分批
        if len(changes) == 1 and abs(batch_qtys[0] - order_qty) < 1:
            return False
        return True
    return False


def _partial_summary(orders: list, changes: list) -> str:
    oq = 0.0
    for o in orders:
        oq = max(oq, float(getattr(o, "order_qty", 0) or 0), float(getattr(o, "control_qty", 0) or 0))
    parts = []
    for c in changes:
        bq = float(getattr(c, "control_qty", 0) or 0)
        ref = (c.remove_refdes or c.add_refdes or "").strip() or "—"
        parts.append(f"{int(bq) if bq == int(bq) else bq}套({ref})")
    total_b = sum(float(getattr(c, "control_qty", 0) or 0) for c in changes)
    oq_s = int(oq) if oq == int(oq) else oq
    tb_s = int(total_b) if total_b == int(total_b) else total_b
    return f"工单总量 {oq_s}，分批管制 {' + '.join(parts)}，合计 {tb_s}（非整单换料）"


def _find_open_order(db: Session, purchase_no: str) -> Optional[SrmOrder]:
    """订单列表中的在制单（未结案）。"""
    pn = (purchase_no or "").strip()
    if not pn:
        return None
    return (
        db.query(SrmOrder)
        .filter(SrmOrder.purchase_no == pn, SrmOrder.is_completed.is_(False))
        .order_by(SrmOrder.id.desc())
        .first()
    )


def confirm_control(db: Session, control_id: int, *, confirmed_by: str = "") -> MaterialControl:
    """确认管制：只改本销售订单的专属 BOM，不串其它销售订单。"""
    row = get_control(db, control_id)
    if row.status != "draft":
        raise ValueError("仅草稿状态可确认生效")
    so_no = (row.so_no or "").strip()
    if not so_no:
        raise ValueError("管制单未绑定销售订单号，请重新编辑保存")
    so = get_sales_order_by_no(db, so_no)
    _bind_so_on_row(row, so)

    groups = (
        db.query(MaterialControlGroup)
        .filter(MaterialControlGroup.control_id == row.id)
        .order_by(MaterialControlGroup.sort_order.asc(), MaterialControlGroup.id.asc())
        .all()
    )
    if not groups:
        raise ValueError("管制单无机组分组，请重新编辑保存")

    progress_rows = _find_open_progress_for_so(db, so)
    progress_by_model: dict[str, SrmOrder] = {}
    for pr in progress_rows:
        key = normalize_code(pr.product_goods_no)
        if key and key not in progress_by_model:
            progress_by_model[key] = pr

    skipped_inactive: list[str] = []
    skipped_no_bom: list[str] = []
    applied: list[str] = []
    record_only: list[str] = []

    for grp in groups:
        orders = (
            db.query(MaterialControlOrder)
            .filter(
                MaterialControlOrder.control_id == row.id,
                MaterialControlOrder.group_id == grp.id,
            )
            .all()
        )
        changes = (
            db.query(MaterialControlChange)
            .filter(
                MaterialControlChange.control_id == row.id,
                MaterialControlChange.group_id == grp.id,
            )
            .all()
        )
        if not changes:
            continue
        if not orders:
            # 兜底：头表已有 so_no 时仍允许确认
            orders = [
                MaterialControlOrder(
                    control_id=row.id,
                    group_id=grp.id,
                    purchase_no=so.so_no,
                    order_qty=0,
                    control_qty=0,
                )
            ]

        partial = _is_partial_batch_control(orders, changes)
        mc_key = normalize_code(grp.model_code)
        pr = progress_by_model.get(mc_key)

        if partial:
            tip = _partial_summary(orders, changes)
            for o in orders:
                o.purchase_no = so.so_no
                if pr is not None:
                    if pr.batch_pur_qty and float(o.order_qty or 0) <= 0:
                        o.order_qty = float(pr.batch_pur_qty)
                    o.line_key = pr.line_key
                record_only.append(f"{so.so_no}←{grp.model_code}")
            if tip:
                row.reason = f"{(row.reason or '').strip()} · 【分批备案】{tip}".strip(" ·")
            continue

        bom = _find_order_bom(db, grp.model_code, so)
        if not bom or (bom.line_count or 0) <= 0:
            skipped_no_bom.append(f"{so.so_no}({grp.model_code})")
            continue
        for ch in changes:
            _apply_bom_change(db, bom, row, ch)
        bom.line_count = (
            db.query(BomLine)
            .filter(BomLine.bom_model_id == bom.id, BomLine.is_active.is_(True))
            .count()
        )
        bom.updated_at = _now()
        for o in orders:
            o.purchase_no = so.so_no
            if pr is not None:
                o.line_key = pr.line_key
                if not pr.bom_model_id:
                    pr.bom_model_id = bom.id
        applied.append(f"{so.so_no}←{grp.model_code}")

    if not applied and not record_only:
        if skipped_no_bom:
            raise ValueError(
                "本销售订单尚无专属 BOM，请先到工程绑定/导入后再确认："
                + "、".join(skipped_no_bom)
            )
        raise ValueError("没有可生效的替代料明细，请核对机型与换料行")

    row.status = "active"
    row.confirmed_by = confirmed_by or None
    row.confirmed_at = _now()
    row.updated_at = _now()
    notes = []
    if record_only:
        notes.append(
            "分批管制已备案（未改整单 BOM，因非整单换料）：" + "、".join(record_only)
        )
    if skipped_inactive:
        notes.append("已跳过非在制/不存在：" + "、".join(skipped_inactive))
    if skipped_no_bom:
        notes.append("本销售订单无专属BOM未改料表：" + "、".join(skipped_no_bom))
    if notes:
        tip = "；".join(notes)
        row.reason = f"{(row.reason or '').strip()} · {tip}".strip(" ·")
    db.flush()
    _refresh_order_controlled_flags(db, set(_so_lookup_keys(so)))
    db.flush()
    row._confirm_applied = applied + [f"{x}(分批备案)" for x in record_only]  # type: ignore[attr-defined]
    row._confirm_skipped_inactive = skipped_inactive  # type: ignore[attr-defined]
    row._confirm_skipped_no_bom = skipped_no_bom  # type: ignore[attr-defined]
    return row


def cancel_control(db: Session, control_id: int, *, cancelled_by: str = "") -> MaterialControl:
    row = get_control(db, control_id)
    if row.status == "cancelled":
        raise ValueError("管制单已取消")
    if row.status == "draft":
        orders = (
            db.query(MaterialControlOrder).filter(MaterialControlOrder.control_id == row.id).all()
        )
        purchase_nos = {o.purchase_no for o in orders}
        row.status = "cancelled"
        row.cancelled_by = cancelled_by or None
        row.cancelled_at = _now()
        row.updated_at = _now()
        db.flush()
        _refresh_order_controlled_flags(db, purchase_nos)
        db.flush()
        return row

    # active → 回滚 BOM
    orders = (
        db.query(MaterialControlOrder).filter(MaterialControlOrder.control_id == row.id).all()
    )
    purchase_nos = {o.purchase_no for o in orders}
    touched_boms: set[int] = set()
    # 删除本管制新增行（替代料新增）
    added = (
        db.query(BomLine)
        .filter(BomLine.control_id == row.id, BomLine.source == "control")
        .all()
    )
    for line in added:
        touched_boms.add(line.bom_model_id)
        db.delete(line)
    # 恢复停用行（替代料停用）
    disabled = (
        db.query(BomLine)
        .filter(
            BomLine.control_id == row.id,
            BomLine.is_active.is_(False),
        )
        .all()
    )
    for line in disabled:
        touched_boms.add(line.bom_model_id)
        line.is_active = True
        if line.control_prev_qty is not None:
            line.qty_per = float(line.control_prev_qty)
        line.control_prev_qty = None
        line.control_id = None
        # 去掉备注中的管制标记（简单处理）
        if line.remark and "管制停用" in line.remark:
            parts = [p.strip() for p in line.remark.split("·") if "管制停用" not in p]
            line.remark = " · ".join(parts) or None
    # 恢复「仅变更用量」行（仍在用，只改了 qty_per）
    qty_only = (
        db.query(BomLine)
        .filter(
            BomLine.control_id == row.id,
            BomLine.is_active.is_(True),
        )
        .all()
    )
    for line in qty_only:
        touched_boms.add(line.bom_model_id)
        if line.control_prev_qty is not None:
            line.qty_per = float(line.control_prev_qty)
        line.control_prev_qty = None
        line.control_id = None
        if line.remark and "管制改量" in line.remark:
            parts = [p.strip() for p in line.remark.split("·") if "管制改量" not in p]
            line.remark = " · ".join(parts) or None

    for bom_id in touched_boms:
        bom = db.query(BomModel).filter(BomModel.id == bom_id).first()
        if bom:
            bom.line_count = (
                db.query(BomLine)
                .filter(BomLine.bom_model_id == bom.id, BomLine.is_active.is_(True))
                .count()
            )
            bom.updated_at = _now()

    row.status = "cancelled"
    row.cancelled_by = cancelled_by or None
    row.cancelled_at = _now()
    row.updated_at = _now()
    db.flush()
    _refresh_order_controlled_flags(db, purchase_nos)
    db.flush()
    return row


def restore_to_draft(db: Session, control_id: int) -> MaterialControl:
    """已取消 → 草稿，可再修改后审核生效。BOM 在当初撤销时已回滚，此处只改状态。"""
    row = get_control(db, control_id)
    if row.status != "cancelled":
        raise ValueError("仅「已取消」的管制单可恢复为草稿")
    orders = (
        db.query(MaterialControlOrder).filter(MaterialControlOrder.control_id == row.id).all()
    )
    purchase_nos = {o.purchase_no for o in orders}
    row.status = "draft"
    row.cancelled_by = None
    row.cancelled_at = None
    row.confirmed_by = None
    row.confirmed_at = None
    row.updated_at = _now()
    db.flush()
    _refresh_order_controlled_flags(db, purchase_nos)
    db.flush()
    return row


def delete_control(db: Session, control_id: int) -> dict:
    """物理删除已取消的管制单及其子表。"""
    row = get_control(db, control_id)
    if row.status != "cancelled":
        raise ValueError("仅「已取消」的管制单可删除；请先撤销")
    orders = (
        db.query(MaterialControlOrder).filter(MaterialControlOrder.control_id == row.id).all()
    )
    purchase_nos = {o.purchase_no for o in orders}
    control_no = row.control_no
    # 子表
    db.query(BomLine).filter(BomLine.control_id == row.id, BomLine.source == "control").delete(
        synchronize_session=False
    )
    db.query(MaterialControlChange).filter(MaterialControlChange.control_id == row.id).delete(
        synchronize_session=False
    )
    db.query(MaterialControlOrder).filter(MaterialControlOrder.control_id == row.id).delete(
        synchronize_session=False
    )
    db.query(MaterialControlGroup).filter(MaterialControlGroup.control_id == row.id).delete(
        synchronize_session=False
    )
    db.delete(row)
    db.flush()
    _refresh_order_controlled_flags(db, purchase_nos)
    db.flush()
    return {"ok": True, "control_no": control_no, "purchase_nos": sorted(purchase_nos)}


def control_nos_by_purchase(db: Session, purchase_nos: list[str]) -> dict[str, list[str]]:
    """进行中(active)管制单号，按采购订单号分组（兼容旧调用；不区分机型）。"""
    summary = control_summary_by_purchase(db, purchase_nos)
    return {pn: info["active_nos"] for pn, info in summary.items() if info["active_nos"]}


def control_summary_by_purchase(db: Session, purchase_nos: list[str]) -> dict[str, dict]:
    """按采购订单号汇总关联管制：active_nos / draft_nos（不区分机型，兼容旧逻辑）。"""
    tree = control_summary_by_purchase_model(db, purchase_nos)
    out: dict[str, dict] = {}
    for pn, by_model in tree.items():
        bucket = out.setdefault(pn, {"active_nos": [], "draft_nos": []})
        for info in by_model.values():
            for key in ("active_nos", "draft_nos"):
                for cno in info.get(key) or []:
                    if cno not in bucket[key]:
                        bucket[key].append(cno)
    return out


def control_summary_by_purchase_model(
    db: Session, purchase_nos: list[str]
) -> dict[str, dict[str, dict]]:
    """
    按 采购订单号 → 机型料号(normalize) 汇总管制。
    返回 { purchase_no: { model_norm: { active_nos, draft_nos } } }
    """
    pns = [p for p in {(x or "").strip() for x in purchase_nos} if p]
    if not pns:
        return {}
    rows = (
        db.query(
            MaterialControlOrder.purchase_no,
            MaterialControl.control_no,
            MaterialControl.status,
            MaterialControlGroup.model_code,
            MaterialControl.model_code,
        )
        .join(MaterialControl, MaterialControl.id == MaterialControlOrder.control_id)
        .outerjoin(
            MaterialControlGroup,
            MaterialControlGroup.id == MaterialControlOrder.group_id,
        )
        .filter(
            MaterialControlOrder.purchase_no.in_(pns),
            MaterialControl.status.in_(("active", "draft")),
        )
        .all()
    )
    out: dict[str, dict[str, dict]] = {}
    for pn, cno, status, g_mc, c_mc in rows:
        model = normalize_code(g_mc or c_mc)
        if not model:
            continue
        by_model = out.setdefault(pn, {})
        bucket = by_model.setdefault(model, {"active_nos": [], "draft_nos": []})
        key = "active_nos" if status == "active" else "draft_nos"
        if cno not in bucket[key]:
            bucket[key].append(cno)
    return out


def purchase_nos_with_controls(db: Session, *, include_draft: bool = True) -> set[str]:
    """有关联管制单（生效/草稿）的采购订单号。"""
    statuses = ("active", "draft") if include_draft else ("active",)
    rows = (
        db.query(MaterialControlOrder.purchase_no)
        .join(MaterialControl, MaterialControl.id == MaterialControlOrder.control_id)
        .filter(MaterialControl.status.in_(statuses))
        .distinct()
        .all()
    )
    return {r[0] for r in rows if r[0]}


def _order_has_control_exists(db: Session, *, include_draft: bool = True):
    """SQL exists：本行采购单号+机型 命中管制分组。"""
    from sqlalchemy import or_

    statuses = ("active", "draft") if include_draft else ("active",)
    return (
        db.query(MaterialControlOrder.id)
        .join(MaterialControl, MaterialControl.id == MaterialControlOrder.control_id)
        .outerjoin(
            MaterialControlGroup,
            MaterialControlGroup.id == MaterialControlOrder.group_id,
        )
        .filter(
            MaterialControlOrder.purchase_no == SrmOrder.purchase_no,
            MaterialControl.status.in_(statuses),
            or_(
                MaterialControlGroup.model_code == SrmOrder.product_goods_no,
                MaterialControl.model_code == SrmOrder.product_goods_no,
            ),
        )
        .correlate(SrmOrder)
        .exists()
    )


# 新建弹窗内「导入表格」用：只填明细行，订单在界面上已选
LINES_EXCEL_HEADERS = [
    "主物料编码",
    "主物料规格描述",
    "主物料用量",
    "替代物料编码",
    "替代物料规格描述",
    "替代物料用量",
]
QTY_LINES_EXCEL_HEADERS = [
    "主物料编码",
    "规格描述",
    "原用量",
    "新用量",
]


def build_lines_template_xlsx(*, mode: str = "substitute") -> bytes:
    from io import BytesIO

    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    if (mode or "").strip().lower() in ("qty", "用量", "变更用量"):
        ws.title = "变更用量"
        ws.append(QTY_LINES_EXCEL_HEADERS)
        ws.append(["110-100050-00", "规格示例（可空，保存时按BOM带出）", 2, 3])
    else:
        ws.title = "替代明细"
        ws.append(LINES_EXCEL_HEADERS)
        ws.append(["110-100050-00", "原物料规格示例", 2, "110-100138-00", "替代物料规格示例", 2])
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def parse_lines_from_excel(data: bytes) -> dict:
    """解析新建弹窗导入的明细表，不落库。支持替代六列 / 变更用量两列。"""
    from io import BytesIO

    from openpyxl import load_workbook

    wb = load_workbook(BytesIO(data), data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        raise ValueError("Excel 为空")
    header = [_cell_str(c) for c in rows[0]]
    col = {name: i for i, name in enumerate(header)}

    def _col(*names: str) -> int | None:
        for n in names:
            if n in col:
                return col[n]
        return None

    i_main = _col("主物料编码", "删料号", "原料编码", "被替代料编码", "料号", "物料编码")
    i_main_name = _col(
        "主物料规格描述",
        "规格描述",
        "规格",
        "主物料描述",
        "主物料规格",
        "删料描述",
        "被替代料描述",
    )
    i_main_qty = _col("主物料用量", "删用量", "原料用量")
    i_sub = _col("替代物料编码", "加料号", "替代料编码")
    i_sub_name = _col("替代物料规格描述", "替代物料描述", "替代物料规格", "加料描述", "替代料描述")
    i_sub_qty = _col("替代物料用量", "加用量", "替代料用量")
    i_new_qty = _col("新用量", "变更用量")
    i_old_qty = _col("原用量", "旧用量", "当前用量")
    # 变更用量：主物料编码 + 新用量（原用量可选，界面会按 BOM 回填）
    qty_mode = i_main is not None and i_new_qty is not None and i_sub is None
    if i_main is None:
        raise ValueError("模板须含列：主物料编码")
    if not qty_mode and i_sub is None:
        raise ValueError(
            "替代模板须含列：主物料编码、替代物料编码；"
            "变更用量模板须含：主物料编码、新用量（原用量可选）"
        )

    lines: list[dict] = []
    for raw in rows[1:]:
        if not raw or all(c is None or str(c).strip() == "" for c in raw):
            continue

        def g(idx: int | None, default=""):
            if idx is None or idx >= len(raw):
                return default
            return raw[idx]

        main_code = _cell_str(g(i_main))
        if qty_mode:
            if not main_code:
                continue
            new_qty = _cell_float(g(i_new_qty)) or 0
            old_qty = _cell_float(g(i_old_qty)) or 0
            lines.append(
                {
                    "main_code": main_code,
                    "main_name": _cell_str(g(i_main_name)),
                    "main_qty": old_qty,
                    "sub_code": "",
                    "sub_name": "",
                    "sub_qty": new_qty,
                    "mode": "qty",
                }
            )
            continue

        sub_code = _cell_str(g(i_sub))
        if not main_code and not sub_code:
            continue
        lines.append(
            {
                "main_code": main_code,
                "main_name": _cell_str(g(i_main_name)),
                "main_qty": _cell_float(g(i_main_qty)) or 0,
                "sub_code": sub_code,
                "sub_name": _cell_str(g(i_sub_name)),
                "sub_qty": _cell_float(g(i_sub_qty)) or 0,
                "mode": "substitute",
            }
        )
    if not lines:
        raise ValueError("未解析到有效明细行")
    return {"count": len(lines), "lines": lines}


EXCEL_HEADERS = [
    "管制单号",
    "销售订单号",
    "机型",
    "类型",
    "原因",
    "ECN",
    "订单数量",
    "本批管制数量",
    "删料号",
    "删用量",
    "删位号",
    "加料号",
    "加用量",
    "加位号",
    "备注",
]


def build_control_template_xlsx() -> bytes:
    from io import BytesIO

    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "替代料管制导入"
    ws.append(EXCEL_HEADERS)
    # 整单管制示例（同一销售订单号）
    ws.append(
        [
            "GZ2026033001",
            "SO2026033001",
            "120-200235-09",
            "PCBA管制",
            "停产物料在途订单替代",
            "ECN2026032601",
            10000,
            10000,
            "110-100050-00",
            2,
            "U2,U3",
            "110-100138-00",
            2,
            "U2,U3",
            "",
        ]
    )
    # 分批管制示例：同一销售订单 10000，三批各 500
    ws.append(
        [
            "GZ2026070806",
            "SO20260626091",
            "120-300056-00",
            "PCBA管制",
            "替代料管制验证",
            "",
            10000,
            500,
            "110-200047-00",
            2,
            "U7,U31",
            "110-200094-00",
            2,
            "U7,U31",
            "从10000中抽500套",
        ]
    )
    ws.append(
        [
            "GZ2026070806",
            "SO20260626091",
            "120-300056-00",
            "PCBA管制",
            "替代料管制验证",
            "",
            10000,
            500,
            "110-200089-00",
            2,
            "U28,U29",
            "110-200236-00A",
            2,
            "U28,U29",
            "再抽500套",
        ]
    )
    ws.append(
        [
            "GZ2026070806",
            "SO20260626091",
            "120-300056-00",
            "PCBA管制",
            "替代料管制验证",
            "",
            10000,
            500,
            "110-100073-00",
            1,
            "U33",
            "110-200151-00A",
            1,
            "U33",
            "再抽500套",
        ]
    )
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _cell_str(v) -> str:
    if v is None:
        return ""
    return str(v).strip()


def _cell_float(v) -> float:
    if v is None or v == "":
        return 0.0
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def import_controls_from_excel(
    db: Session,
    data: bytes,
    *,
    created_by: str = "",
    source_name: str = "",
) -> dict:
    """按管制单号合并；同单不同机型拆成多分组。"""
    from io import BytesIO

    from openpyxl import load_workbook

    wb = load_workbook(BytesIO(data), data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        raise ValueError("Excel 为空")
    header = [_cell_str(c) for c in rows[0]]
    col = {name: i for i, name in enumerate(header)}
    has_so = "销售订单号" in col
    has_po = "采购订单号" in col
    missing = [h for h in ("管制单号", "机型") if h not in col]
    if not has_so and not has_po:
        missing.append("销售订单号")
    if missing:
        raise ValueError("模板缺少列：" + "、".join(missing))

    docs: dict[str, dict] = {}
    for raw in rows[1:]:
        if not raw or all(c is None or str(c).strip() == "" for c in raw):
            continue

        def g(name: str, default=""):
            idx = col.get(name)
            if idx is None or idx >= len(raw):
                return default
            return raw[idx]

        control_no = _cell_str(g("管制单号"))
        model_code = _cell_str(g("机型"))
        so_no = _cell_str(g("销售订单号")) or _cell_str(g("采购订单号"))
        if not control_no or not model_code or not so_no:
            continue
        doc = docs.setdefault(
            control_no,
            {
                "control_no": control_no,
                "so_no": so_no,
                "control_type": _cell_str(g("类型")) or "PCBA管制",
                "reason": _cell_str(g("原因")) or None,
                "ecn_no": _cell_str(g("ECN")) or None,
                "group_map": {},
            },
        )
        if doc["so_no"] != so_no:
            raise ValueError(
                f"管制单 {control_no} 出现多个销售订单号（{doc['so_no']} / {so_no}），"
                "替代料按销售订单隔离，一张管制单只能对应一个销售订单"
            )
        gbucket = doc["group_map"].setdefault(
            model_code,
            {"model_code": model_code, "orders": [], "changes": []},
        )
        # 兼容旧模板「管制数量」= 本批；新模板拆成订单数量 + 本批管制数量
        order_qty = _cell_float(g("订单数量"))
        if order_qty <= 0:
            order_qty = _cell_float(g("工单总量"))
        batch_qty = _cell_float(g("本批管制数量"))
        legacy_qty = _cell_float(g("管制数量"))
        if batch_qty <= 0 and legacy_qty > 0:
            batch_qty = legacy_qty
        if order_qty <= 0 and legacy_qty > 0:
            order_qty = legacy_qty
        gbucket["orders"].append(
            {
                "purchase_no": so_no,
                "order_qty": order_qty,
                "control_qty": batch_qty,
            }
        )
        remove_code = _cell_str(g("删料号"))
        add_code = _cell_str(g("加料号"))
        if remove_code or add_code:
            change = {
                "control_qty": batch_qty,
                "remove_code": remove_code,
                "remove_qty": _cell_float(g("删用量")),
                "remove_refdes": _cell_str(g("删位号")) or None,
                "add_code": add_code,
                "add_qty": _cell_float(g("加用量")),
                "add_refdes": _cell_str(g("加位号")) or None,
                "remark": _cell_str(g("备注")) or None,
            }
            if change not in gbucket["changes"]:
                gbucket["changes"].append(change)

    if not docs:
        raise ValueError("未解析到有效行（需含管制单号、机型、销售订单号）")

    created = []
    errors = []
    for control_no, doc in docs.items():
        groups = []
        for mc, gbucket in doc["group_map"].items():
            # 同销售订单合并：取最大订单数量，合计本批数量
            order_map: dict[str, dict] = {}
            for o in gbucket["orders"]:
                pn = o["purchase_no"]
                if pn not in order_map:
                    order_map[pn] = {
                        "purchase_no": pn,
                        "order_qty": float(o.get("order_qty") or 0),
                        "control_qty": float(o.get("control_qty") or 0),
                    }
                else:
                    order_map[pn]["order_qty"] = max(
                        order_map[pn]["order_qty"], float(o.get("order_qty") or 0)
                    )
                    order_map[pn]["control_qty"] += float(o.get("control_qty") or 0)
            uniq_orders = list(order_map.values())
            if not uniq_orders or not gbucket["changes"]:
                errors.append(f"{control_no}/{mc}: 缺少销售订单或换料")
                continue
            groups.append(
                {
                    "model_code": mc,
                    "orders": uniq_orders,
                    "changes": gbucket["changes"],
                }
            )
        if not groups:
            continue
        payload = {
            "control_no": control_no,
            "so_no": doc["so_no"],
            "control_type": doc["control_type"],
            "reason": doc["reason"],
            "ecn_no": doc["ecn_no"],
            "groups": groups,
        }
        try:
            row = create_control(db, payload, created_by=created_by)
            if source_name:
                note = f"Excel导入 {source_name}"
                row.reason = f"{(row.reason or '').strip()} · {note}".strip(" ·") if row.reason else note
            created.append(control_to_dict(db, row))
        except ValueError as exc:
            errors.append(f"{control_no}: {exc}")

    if not created and errors:
        raise ValueError("；".join(errors))
    return {
        "created_count": len(created),
        "error_count": len(errors),
        "created": created,
        "errors": errors,
    }
