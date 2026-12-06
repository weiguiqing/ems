"""批量来料入账 / 按订单批量发料（统一走 apply_movement，同步库存与流水）。"""
from __future__ import annotations

from collections import defaultdict
from typing import Optional

from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from config import load_config
from engineering_service import normalize_code, order_kitting
from models import ErpStockProduct, StockInRecord, WarehouseMaterial, WarehouseMovement
from packing_service import get_order_or_404
from warehouse_movements import MOVEMENT_ISSUE, MOVEMENT_OVERISSUE
from warehouse_operation import apply_movement
from warehouse_service import _next_no, get_material


def ensure_stock_product(
    db: Session,
    *,
    material_code: str,
    material_name: str = "",
    spec: str = "",
    unit: str = "PCS",
    supply_mode: str = "purchase",
    remark: str = "入库自动建档",
) -> ErpStockProduct:
    """货品库存列表读 erp_stock_products；入库建仓时同步补主档，否则客户料看不见。"""
    code = (material_code or "").strip()
    if not code:
        raise ValueError("物料编码不能为空")
    from material_display import is_placeholder_material_name, sanitize_material_name_for_store

    name = sanitize_material_name_for_store(
        code=code, name=material_name or "", spec=spec or ""
    )
    row = db.query(ErpStockProduct).filter(ErpStockProduct.material_code == code).first()
    if row:
        cur = (row.material_name or "").strip()
        if name and (not cur or is_placeholder_material_name(cur, code)):
            row.material_name = name
        if spec and not (row.spec or "").strip():
            row.spec = spec.strip()
        return row
    row = ErpStockProduct(
        material_code=code,
        material_name=name or code,
        spec=(spec or "").strip(),
        unit=(unit or "PCS").strip() or "PCS",
        category="",
        can_stock=True,
        safety_qty=0,
        supply_mode=(supply_mode or "purchase").strip() or "purchase",
        make_mode="make",
        remark=remark or "入库自动建档",
        is_active=True,
    )
    db.add(row)
    db.flush()
    return row


def _customer_display_name(db: Session, customer_id: str) -> str:
    from planning_service import resolve_stock_owner_code

    cid = resolve_stock_owner_code(customer_id) or (customer_id or "").strip()
    if not cid:
        return ""
    row = (
        db.query(WarehouseMaterial.customer_name)
        .filter(WarehouseMaterial.customer_id == cid)
        .filter(WarehouseMaterial.customer_name.isnot(None))
        .filter(WarehouseMaterial.customer_name != "")
        .first()
    )
    if row and row[0]:
        return str(row[0])
    for customer in load_config().get("customers", []) or []:
        if customer.get("id") == cid:
            return str(customer.get("name") or cid)
    return cid


def _resolve_material(db: Session, customer_id: str, material_code: str) -> WarehouseMaterial:
    from planning_service import resolve_stock_owner_code, stock_owner_aliases

    code = (material_code or "").strip()
    if not code:
        raise HTTPException(status_code=400, detail="物料编码不能为空")
    cid = resolve_stock_owner_code(customer_id)
    if not cid:
        raise HTTPException(status_code=400, detail="请选择客户")
    owners = stock_owner_aliases(cid) or [cid]
    row = (
        db.query(WarehouseMaterial)
        .filter(
            WarehouseMaterial.customer_id.in_(owners),
            WarehouseMaterial.material_code == code,
        )
        .first()
    )
    if not row:
        norm = normalize_code(code)
        for mat in db.query(WarehouseMaterial).filter(WarehouseMaterial.customer_id.in_(owners)).all():
            if normalize_code(mat.material_code) == norm:
                return mat
        raise HTTPException(status_code=400, detail=f"物料不存在：{code}")
    return row


def _resolve_or_create_material(
    db: Session,
    customer_id: str,
    material_code: str,
    *,
    material_name: str = "",
    spec: str = "",
    unit: str = "PCS",
) -> tuple[WarehouseMaterial, bool]:
    """查找物料；不存在则自动建档（qty=0）。返回 (物料, 是否新建)。货主落客户码。"""
    from planning_service import resolve_stock_owner_code

    code = (material_code or "").strip()
    if not code:
        raise HTTPException(status_code=400, detail="物料编码不能为空")
    cid = resolve_stock_owner_code(customer_id)
    if not cid:
        raise HTTPException(status_code=400, detail="请选择客户")

    from material_display import is_placeholder_material_name, sanitize_material_name_for_store

    name = (material_name or "").strip()
    spec_val = (spec or "").strip()
    unit_val = (unit or "").strip() or "PCS"
    name = sanitize_material_name_for_store(code=code, name=name, spec=spec_val)

    try:
        mat = _resolve_material(db, cid, code)
        # 已有料号：空名称/规格时用表格补全；货主统一到客户码
        if (mat.customer_id or "").strip() != cid:
            mat.customer_id = cid
            mat.customer_name = _customer_display_name(db, cid) or cid
        cur_name = (mat.material_name or "").strip()
        if name and (not cur_name or is_placeholder_material_name(cur_name, code)):
            mat.material_name = name
        if spec_val and not (mat.spec or "").strip():
            mat.spec = spec_val
        ensure_stock_product(
            db,
            material_code=code,
            material_name=name or (mat.material_name or ""),
            spec=spec_val or (mat.spec or ""),
            unit=unit_val or (mat.unit or "PCS"),
            supply_mode="customer" if cid not in ("internal", "kgw") else "purchase",
        )
        return mat, False
    except HTTPException as exc:
        if "物料不存在" not in str(exc.detail):
            raise

    mat = WarehouseMaterial(
        customer_id=cid,
        customer_name=_customer_display_name(db, cid) or cid,
        material_code=code,
        material_name=name or None,
        spec=spec_val or None,
        unit=unit_val,
        qty=0,
        locked_qty=0,
        remark="来料自动建档",
    )
    db.add(mat)
    db.flush()
    ensure_stock_product(
        db,
        material_code=code,
        material_name=name,
        spec=spec_val,
        unit=unit_val,
        supply_mode="customer" if cid not in ("internal", "kgw") else "purchase",
    )
    return mat, True


def _issued_qty_map(db: Session, order_no: str, product_model: str = "") -> dict[str, float]:
    q = db.query(WarehouseMovement).filter(
        WarehouseMovement.order_no == order_no.strip(),
        WarehouseMovement.movement_type.in_([MOVEMENT_ISSUE, MOVEMENT_OVERISSUE]),
    )
    rows = q.all()
    result: dict[str, float] = defaultdict(float)
    pm = (product_model or "").strip()
    for row in rows:
        if pm and row.product_model and row.product_model.strip() != pm:
            continue
        result[normalize_code(row.material_code)] += float(row.qty or 0)
    return result


def _line_issue_status(required: float, issued: float, available: float, has_material: bool) -> str:
    if not has_material:
        return "unregistered"
    remain = max(required - issued, 0)
    if remain <= 0:
        return "done"
    if available <= 0:
        return "no_stock"
    if available < remain:
        return "shortage"
    return "ready"


def get_order_issue_preview(db: Session, line_key: str) -> dict:
    try:
        order = get_order_or_404(db, line_key)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    kit = order_kitting(db, line_key)
    order_no = order.purchase_no or ""
    product_model = order.product_goods_no or ""
    issued_map = _issued_qty_map(db, order_no, product_model)

    stock_map: dict[str, WarehouseMaterial] = {}
    for mat in db.query(WarehouseMaterial).filter(WarehouseMaterial.customer_id == order.customer_id).all():
        stock_map[normalize_code(mat.material_code)] = mat

    lines = []
    for item in kit.get("lines") or []:
        code = item.get("material_code") or ""
        norm = normalize_code(code)
        mat = stock_map.get(norm)
        required = float(item.get("required_qty") or 0)
        issued = float(issued_map.get(norm, 0))
        remain = max(required - issued, 0)
        available = float(item.get("own_available_qty") or item.get("available_qty") or 0)
        if mat:
            available = max(float(mat.qty) - float(mat.locked_qty), 0)
        suggested = min(remain, available) if remain > 0 else 0
        status = _line_issue_status(required, issued, available, mat is not None)
        lines.append(
            {
                "material_id": mat.id if mat else None,
                "material_code": code,
                "material_name": item.get("material_name"),
                "spec": item.get("spec"),
                "required_qty": required,
                "issued_qty": issued,
                "remain_qty": remain,
                "available_qty": available,
                "shortage_qty": max(remain - available, 0) if remain > 0 else 0,
                "suggested_qty": suggested,
                "status": status,
                "process": (item.get("mount_type") or "").lower() or None,
                "mount_type": item.get("mount_type"),
            }
        )

    return {
        "line_key": line_key,
        "purchase_no": order_no,
        "product_goods_no": product_model,
        "product_goods_name": order.product_goods_name or "",
        "order_qty": float(order.batch_pur_qty or kit.get("order_qty") or 0),
        "customer_id": order.customer_id,
        "customer_name": order.customer_name or kit.get("customer_name") or "",
        "bom_model_id": kit.get("bom_model_id"),
        "material_status": kit.get("material_status"),
        "message": kit.get("message"),
        "lines": lines,
    }


def fill_goods_profiles(db: Session, items: list[dict]) -> None:
    """品名、规格为空时：库存产品档案 → BOM 行。"""
    from warehouse_inbound_scan import _bom_profile_for_code

    need = [
        item
        for item in items
        if (item.get("material_code") or "").strip()
        and (not (item.get("material_name") or "").strip() or not (item.get("spec") or "").strip())
    ]
    if not need:
        return
    lowers = {(item.get("material_code") or "").strip().lower() for item in need}
    lowers.discard("")
    if not lowers:
        return
    rows = (
        db.query(ErpStockProduct)
        .filter(func.lower(ErpStockProduct.material_code).in_(list(lowers)))
        .all()
    )
    by_code = {normalize_code(r.material_code): r for r in rows}
    for item in need:
        code = (item.get("material_code") or "").strip()
        hit = by_code.get(normalize_code(code))
        if hit:
            if not (item.get("material_name") or "").strip():
                item["material_name"] = hit.material_name or ""
            if not (item.get("spec") or "").strip():
                item["spec"] = hit.spec or ""
        if (item.get("material_name") or "").strip() and (item.get("spec") or "").strip():
            continue
        bom = _bom_profile_for_code(db, code)
        if not (item.get("material_name") or "").strip():
            item["material_name"] = bom.get("material_name") or ""
        if not (item.get("spec") or "").strip():
            item["spec"] = bom.get("spec") or ""


def _merge_inbound_items(items: list[dict], batch_remark: str = "") -> tuple[list[dict], list[dict]]:
    """同料号且同条码号多行合并为一条：数量相加。返回 (合并后行, 校验错误)。"""
    errors: list[dict] = []
    merged: dict[str, dict] = {}
    order_keys: list[str] = []
    for idx, item in enumerate(items, start=1):
        code = (item.get("material_code") or "").strip()
        qty = float(item.get("qty") or 0)
        if not code:
            errors.append({"row": idx, "material_code": code, "error": "物料编码不能为空"})
            continue
        if qty <= 0:
            errors.append({"row": idx, "material_code": code, "error": "数量须大于 0"})
            continue
        pack = (item.get("min_pack_no") or "").strip()
        key = f"{normalize_code(code)}\0{pack}"
        line_remark = (item.get("remark") or batch_remark or "").strip()
        name = (item.get("material_name") or "").strip()
        spec = (item.get("spec") or "").strip()
        inbound_no = (item.get("inbound_no") or "").strip()
        if key not in merged:
            order_keys.append(key)
            merged[key] = {
                "row": idx,
                "material_code": code,
                "qty": qty,
                "remark": line_remark,
                "material_name": name,
                "spec": spec,
                "inbound_no": inbound_no,
                "min_pack_no": pack,
            }
        else:
            row = merged[key]
            row["qty"] = float(row["qty"]) + qty
            if name and not row["material_name"]:
                row["material_name"] = name
            if spec and not row["spec"]:
                row["spec"] = spec
            if line_remark and not row["remark"]:
                row["remark"] = line_remark
            if inbound_no and not row["inbound_no"]:
                row["inbound_no"] = inbound_no
    return [merged[k] for k in order_keys], errors


_MANUAL_CS_OWNERS = frozenset({"客供", "customer", "customer_supply", "cust", "cus"})


def batch_inbound(
    db: Session,
    customer_id: str,
    items: list[dict],
    operator: str,
    *,
    ref_no: str = "",
    remark: str = "",
    giver: str = "",
    receiver: str = "",
    so_id: int | None = None,
    entry: str = "",
) -> dict:
    from customer_supply_service import is_customer_supply_source, lock_inbound_owner_for_so
    from planning_service import resolve_stock_owner_code

    # 订单物料核实入口已改到物料入库。手工入库不能再选客供货主，避免绕过扫码锁定。
    if (entry or "").strip().lower() == "manual":
        raw_owner = (customer_id or "").strip()
        if raw_owner.lower() in _MANUAL_CS_OWNERS:
            raise HTTPException(status_code=400, detail="手工入库不能选择客供货主，请改用扫码入库")
        if so_id:
            from models import ErpSalesOrder

            so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == int(so_id)).first()
            if so and is_customer_supply_source(getattr(so, "material_source", None)):
                raise HTTPException(
                    status_code=400,
                    detail="客供订单不能走手工入库。请改用扫码入库，货主锁定为订单客户",
                )
    try:
        owner = lock_inbound_owner_for_so(db, customer_id=customer_id, so_id=so_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    owner = resolve_stock_owner_code(owner) or owner
    if not owner:
        raise HTTPException(status_code=400, detail="请选择客户")
    if not items:
        raise HTTPException(status_code=400, detail="请至少录入一行来料")
    batch_ref = (ref_no or "").strip()
    if not batch_ref:
        # 允许从表内「入库号」列取唯一单号
        from_lines = {(item.get("inbound_no") or "").strip() for item in items if (item.get("inbound_no") or "").strip()}
        if len(from_lines) == 1:
            batch_ref = next(iter(from_lines))
        elif len(from_lines) > 1:
            raise HTTPException(status_code=400, detail="表内入库号不一致，请统一或在表单填写单据号")
    if not batch_ref:
        raise HTTPException(status_code=400, detail="请填写单据号")
    if len(batch_ref) > 64:
        raise HTTPException(status_code=400, detail="单据号过长（最多 64 字）")
    exists = (
        db.query(StockInRecord.id)
        .filter(StockInRecord.receipt_no == batch_ref)
        .first()
    )
    if exists:
        raise HTTPException(status_code=400, detail=f"单据号已存在：{batch_ref}")
    movements = []
    created_codes: list[str] = []
    fill_goods_profiles(db, items)
    # 套料 Excel 常有同料号多行；若不合并，PG 上 dedupe_key 唯一约束会整批事务失败
    work_items, errors = _merge_inbound_items(items, remark)
    owner_name = _customer_display_name(db, owner) or owner
    for item in work_items:
        idx = int(item["row"])
        code = item["material_code"]
        qty = float(item["qty"])
        line_remark = (item.get("remark") or remark or "").strip()
        min_pack_no = (item.get("min_pack_no") or "").strip()
        try:
            # 行级 savepoint：单行失败不污染整批事务（PG 与 SQLite 均适用）
            with db.begin_nested():
                mat, created = _resolve_or_create_material(
                    db,
                    owner,
                    code,
                    material_name=(item.get("material_name") or "").strip(),
                    spec=(item.get("spec") or "").strip(),
                )
                if created:
                    created_codes.append(mat.material_code)
                db.add(
                    StockInRecord(
                        receipt_no=batch_ref,
                        material_id=mat.id,
                        customer_id=owner,
                        customer_name=owner_name,
                        material_code=mat.material_code,
                        material_name=mat.material_name,
                        qty=qty,
                        source="manual",
                        operator=operator,
                        giver=(giver or "").strip() or None,
                        receiver=(receiver or "").strip() or None,
                        min_pack_no=min_pack_no,
                        remark=line_remark or f"待审核 · {batch_ref}",
                        status="pending",
                    )
                )
                movements.append(mat.material_code)
        except HTTPException as exc:
            detail = exc.detail
            if not isinstance(detail, str):
                detail = str(detail)
            errors.append({"row": idx, "material_code": code, "error": detail})
        except Exception as exc:
            errors.append({"row": idx, "material_code": code, "error": str(exc)})
    if not movements:
        raise HTTPException(status_code=400, detail=errors[0]["error"] if errors else "来料失败")
    return {
        "ref_no": batch_ref,
        "success_count": len(movements),
        "movements": [],
        "errors": errors,
        "created_count": len(created_codes),
        "created_codes": created_codes,
        "status": "pending",
        "customer_id": owner,
        "customer_name": owner_name,
    }


def approve_inbound_receipts_batch(db: Session, receipt_nos: list[str], operator: str) -> dict:
    """批量审核多张入库单；逐单提交，单张失败不拖累其余。"""
    seen: set[str] = set()
    nos: list[str] = []
    for raw in receipt_nos or []:
        no = (raw or "").strip()
        if not no or no in seen:
            continue
        seen.add(no)
        nos.append(no)
    if not nos:
        raise HTTPException(status_code=400, detail="请勾选待审核的入库单")
    ok: list[dict] = []
    failed: list[dict] = []
    for no in nos:
        try:
            item = approve_inbound_receipt(db, no, operator)
            db.commit()
            ok.append(item)
        except Exception as exc:
            db.rollback()
            detail = getattr(exc, "detail", None)
            failed.append({"receipt_no": no, "error": str(detail or exc)})
    return {
        "success_count": len(ok),
        "fail_count": len(failed),
        "line_count": sum(int(x.get("line_count") or 0) for x in ok),
        "items": ok,
        "failed": failed,
    }


def approve_inbound_receipt(db: Session, receipt_no: str, operator: str) -> dict:
    """审核通过整张手工入库单：此时才加可用库存。"""
    from warehouse_service import _append_ledger

    no = (receipt_no or "").strip()
    if not no:
        raise HTTPException(status_code=400, detail="缺少单据号")
    rows = (
        db.query(StockInRecord)
        .filter(StockInRecord.receipt_no == no, StockInRecord.status == "pending")
        .order_by(StockInRecord.id)
        .all()
    )
    if not rows:
        raise HTTPException(status_code=400, detail="没有待审核的入库行")
    now = datetime.utcnow()
    for row in rows:
        qty = float(row.qty or 0)
        if qty <= 0:
            continue
        mat = get_material(db, row.material_id)
        mat.qty = round(float(mat.qty or 0) + qty, 4)
        mat.updated_at = now
        ensure_stock_product(
            db,
            material_code=row.material_code or mat.material_code or "",
            material_name=row.material_name or mat.material_name or "",
            spec=mat.spec or "",
            unit=mat.unit or "PCS",
            supply_mode="customer"
            if (row.customer_id or mat.customer_id or "") not in ("internal", "kgw", "")
            else "purchase",
        )
        _append_ledger(
            db,
            mat,
            "stock_in",
            qty,
            ref_no=row.receipt_no,
            operator=operator,
            remark=row.remark or "入库审核通过",
            giver=row.giver,
            receiver=row.receiver,
        )
        row.status = "approved"
        row.approved_by = operator
        row.approved_at = now
    db.flush()
    # 审核加库存与 MC 欠料刷新同一事务：失败则回滚，不留下「已入库但欠料未刷新」。
    try:
        from mc_workbench_service import refresh_mc_shortage_after_inbound

        codes = [str(r.material_code or "").strip() for r in rows if (r.material_code or "").strip()]
        refresh_mc_shortage_after_inbound(db, material_codes=codes, operator=operator or "入库审核")
    except Exception as exc:
        raise ValueError(f"欠料刷新失败，本次审核已回滚：{exc}") from exc
    return {"receipt_no": no, "line_count": len(rows), "status": "approved"}


def _inbound_rows(db: Session, receipt_no: str) -> list[StockInRecord]:
    no = (receipt_no or "").strip()
    if not no:
        raise HTTPException(status_code=400, detail="缺少单据号")
    return (
        db.query(StockInRecord)
        .filter(StockInRecord.receipt_no == no)
        .order_by(StockInRecord.id)
        .all()
    )


def _owner_label(db: Session, customer_id: str) -> str:
    from models import ErpCustomer

    cid = (customer_id or "").strip()
    name = _customer_display_name(db, cid)
    if name and name != cid:
        return name
    row = db.query(ErpCustomer).filter(ErpCustomer.code == cid, ErpCustomer.is_active.is_(True)).first()
    if row:
        return (row.short_name or row.name or cid).strip() or cid
    return name or cid


def reverse_inbound_receipt(db: Session, receipt_no: str, operator: str) -> dict:
    """反审核整张手工入库单：扣回尚未领走的库存，单据回到待审核，才能再改。

    采购/客供来源须走各自单据反审，禁止在此把应付/已收数量甩下。
    """
    from warehouse_service import _append_ledger

    rows = [r for r in _inbound_rows(db, receipt_no) if (r.status or "") == "approved"]
    if not rows:
        raise HTTPException(status_code=400, detail="没有已审核的入库行")
    bad = sorted(
        {
            (r.source or "").strip() or "unknown"
            for r in rows
            if (r.source or "").strip() not in ("", "manual")
        }
    )
    if bad:
        raise HTTPException(
            status_code=400,
            detail=f"来源为 { '、'.join(bad) } 的入库请到对应单据反审（采购入库/客供），不能在物料入库页直接反审核",
        )
    now = datetime.utcnow()
    for row in rows:
        qty = float(row.qty or 0)
        if qty <= 0:
            row.status = "pending"
            row.approved_by = None
            row.approved_at = None
            continue
        mat = get_material(db, row.material_id)
        available = max(float(mat.qty or 0) - float(mat.locked_qty or 0), 0)
        if qty > available + 1e-6:
            raise HTTPException(
                status_code=400,
                detail=f"{mat.material_code} 在货主 {mat.customer_name or mat.customer_id} 下可用库存不足，这批料可能已领走，不能反审核",
            )
        mat.qty = round(float(mat.qty or 0) - qty, 4)
        mat.updated_at = now
        _append_ledger(
            db,
            mat,
            "stock_in_reverse",
            -qty,
            ref_no=row.receipt_no,
            operator=operator,
            remark="入库反审核",
            giver=row.giver,
            receiver=row.receiver,
        )
        row.status = "pending"
        row.approved_by = None
        row.approved_at = None
    db.flush()
    try:
        from mc_workbench_service import refresh_mc_shortage_after_inbound

        codes = [str(r.material_code or "").strip() for r in rows if (r.material_code or "").strip()]
        refresh_mc_shortage_after_inbound(db, material_codes=codes, operator=operator or "入库反审")
    except Exception as exc:
        raise ValueError(f"欠料/齐套刷新失败，本次反审已回滚：{exc}") from exc
    return {"receipt_no": (receipt_no or "").strip(), "line_count": len(rows), "status": "pending"}


def _set_line_owner(db: Session, row: StockInRecord, cid: str, name: str, operator: str, now: datetime) -> int:
    from planning_service import resolve_stock_owner_code
    from warehouse_service import _append_ledger

    cid = resolve_stock_owner_code(cid) or (cid or "").strip()
    name = (name or "").strip() or cid
    if (row.customer_id or "").strip() == cid:
        row.customer_name = name
        return 0
    qty = float(row.qty or 0)
    approved = (row.status or "") == "approved"
    old = get_material(db, row.material_id) if row.material_id else None
    if approved and old and qty > 0:
        available = max(float(old.qty or 0) - float(old.locked_qty or 0), 0)
        if qty > available + 1e-6:
            raise HTTPException(
                status_code=400,
                detail=f"{old.material_code} 在原货主下可用库存不足，可能已领走，不能改货主",
            )
    new_mat, _created = _resolve_or_create_material(
        db,
        cid,
        row.material_code,
        material_name=(old.material_name if old else row.material_name) or "",
        spec=(old.spec if old else "") or "",
        unit=(old.unit if old else "") or "PCS",
    )
    if new_mat.customer_name != name:
        new_mat.customer_name = name
    moved = 0
    if approved and qty > 0 and old and old.id != new_mat.id:
        old.qty = round(float(old.qty or 0) - qty, 4)
        old.updated_at = now
        _append_ledger(
            db,
            old,
            "owner_out",
            -qty,
            ref_no=row.receipt_no,
            operator=operator,
            remark=f"改货主转出 → {name}",
        )
        new_mat.qty = round(float(new_mat.qty or 0) + qty, 4)
        new_mat.updated_at = now
        _append_ledger(
            db,
            new_mat,
            "owner_in",
            qty,
            ref_no=row.receipt_no,
            operator=operator,
            remark=f"改货主转入 ← {old.customer_name or old.customer_id}",
        )
        moved = 1
    row.material_id = new_mat.id
    row.customer_id = cid
    row.customer_name = name
    return moved


def _rows_by_ids(db: Session, record_ids: list[int]) -> list[StockInRecord]:
    ids = []
    for raw in record_ids or []:
        try:
            n = int(raw)
        except (TypeError, ValueError):
            continue
        if n > 0 and n not in ids:
            ids.append(n)
    if not ids:
        raise HTTPException(status_code=400, detail="请先勾选入库行")
    rows = db.query(StockInRecord).filter(StockInRecord.id.in_(ids)).all()
    found = {r.id for r in rows}
    missing = [i for i in ids if i not in found]
    if missing:
        raise HTTPException(status_code=400, detail="有入库行不存在或已删除")
    order = {i: n for n, i in enumerate(ids)}
    rows.sort(key=lambda r: order.get(r.id, 0))
    return rows


def _assert_pending_editable(rows: list[StockInRecord]) -> None:
    if any((r.status or "") == "approved" for r in rows):
        raise HTTPException(status_code=400, detail="已审核的单据不能修改，请先反审核")


def change_inbound_lines_owner(db: Session, record_ids: list[int], customer_id: str, operator: str) -> dict:
    """按勾选的行改货主。已审核的须先反审核。"""
    cid = (customer_id or "").strip()
    if not cid:
        raise HTTPException(status_code=400, detail="请选择货主")
    rows = _rows_by_ids(db, record_ids)
    _assert_pending_editable(rows)
    name = _owner_label(db, cid)
    now = datetime.utcnow()
    moved = 0
    for row in rows:
        moved += _set_line_owner(db, row, cid, name, operator, now)
    db.flush()
    return {
        "customer_id": cid,
        "customer_name": name,
        "line_count": len(rows),
        "moved": moved,
    }


def _reverse_line_stock(db: Session, row: StockInRecord, operator: str, remark: str) -> None:
    from warehouse_service import _append_ledger

    qty = float(row.qty or 0)
    if (row.status or "") != "approved" or qty <= 0:
        return
    mat = get_material(db, row.material_id)
    available = max(float(mat.qty or 0) - float(mat.locked_qty or 0), 0)
    if qty > available + 1e-6:
        raise HTTPException(
            status_code=400,
            detail=f"{mat.material_code} 在货主 {mat.customer_name or mat.customer_id} 下可用库存不足，这批料可能已领走，不能删除",
        )
    now = datetime.utcnow()
    mat.qty = round(float(mat.qty or 0) - qty, 4)
    mat.updated_at = now
    _append_ledger(
        db,
        mat,
        "stock_in_reverse",
        -qty,
        ref_no=row.receipt_no,
        operator=operator,
        remark=remark,
        giver=row.giver,
        receiver=row.receiver,
    )


def delete_inbound_lines(db: Session, record_ids: list[int], operator: str) -> dict:
    """删除入库行。已审核的单行不能删，须先反审核；整张单删除仍允许，并扣回库存。"""
    rows = _rows_by_ids(db, record_ids)
    selected = {r.id for r in rows}
    seen_no: set[str] = set()
    for row in rows:
        if (row.status or "") != "approved":
            continue
        no = row.receipt_no or ""
        if no in seen_no:
            continue
        seen_no.add(no)
        all_ids = {r.id for r in _inbound_rows(db, no)}
        if not all_ids.issubset(selected):
            raise HTTPException(status_code=400, detail="已审核的单据不能删行，请先反审核")
    for row in rows:
        _reverse_line_stock(db, row, operator, "删除入库行")
        db.delete(row)
    db.flush()
    return {"deleted": len(rows)}


def update_inbound_lines(db: Session, lines: list[dict], operator: str) -> dict:
    """改入库行的货主、料号、品名、数量。已审核的同步调整库存。"""
    from warehouse_service import _append_ledger

    if not lines:
        raise HTTPException(status_code=400, detail="没有要保存的行")
    ids = []
    payload: dict[int, dict] = {}
    for raw in lines:
        try:
            rid = int(raw.get("record_id") or 0)
        except (TypeError, ValueError):
            continue
        if rid <= 0:
            continue
        ids.append(rid)
        payload[rid] = raw
    rows = _rows_by_ids(db, ids)
    _assert_pending_editable(rows)
    now = datetime.utcnow()
    changed = 0
    for row in rows:
        raw = payload.get(row.id) or {}
        code = (raw.get("material_code") or "").strip()
        if not code:
            raise HTTPException(status_code=400, detail="料号不能为空")
        try:
            qty = float(raw.get("qty") or 0)
        except (TypeError, ValueError):
            qty = 0
        if qty <= 0:
            raise HTTPException(status_code=400, detail=f"{code} 入库数须大于 0")
        cid = (raw.get("customer_id") or row.customer_id or "").strip()
        if not cid:
            raise HTTPException(status_code=400, detail="请选择货主")
        mname = (raw.get("material_name") or "").strip() or (row.material_name or "")
        owner_name = _owner_label(db, cid)
        old_qty = float(row.qty or 0)
        approved = (row.status or "") == "approved"
        old = get_material(db, row.material_id) if row.material_id else None
        new_mat, _created = _resolve_or_create_material(
            db,
            cid,
            code,
            material_name=mname,
            spec=(old.spec if old else "") or "",
            unit=(old.unit if old else "") or "PCS",
        )
        if new_mat.customer_name != owner_name:
            new_mat.customer_name = owner_name
        same_mat = bool(old and old.id == new_mat.id)
        same_qty = abs(old_qty - qty) < 1e-6
        if approved and old and old_qty > 0:
            available = max(float(old.qty or 0) - float(old.locked_qty or 0), 0)
            if same_mat:
                delta = round(qty - old_qty, 4)
                if delta < -1e-6 and -delta > available + 1e-6:
                    raise HTTPException(
                        status_code=400,
                        detail=f"{old.material_code} 可用库存不足，可能已领走，不能改数量",
                    )
                if abs(delta) > 1e-6:
                    old.qty = round(float(old.qty or 0) + delta, 4)
                    old.updated_at = now
                    _append_ledger(
                        db,
                        old,
                        "stock_in_adjust",
                        delta,
                        ref_no=row.receipt_no,
                        operator=operator,
                        remark="修改入库数量",
                    )
            else:
                if old_qty > available + 1e-6:
                    raise HTTPException(
                        status_code=400,
                        detail=f"{old.material_code} 可用库存不足，可能已领走，不能改料号或货主",
                    )
                old.qty = round(float(old.qty or 0) - old_qty, 4)
                old.updated_at = now
                _append_ledger(
                    db,
                    old,
                    "owner_out",
                    -old_qty,
                    ref_no=row.receipt_no,
                    operator=operator,
                    remark=f"改入库转出 → {owner_name}/{new_mat.material_code}",
                )
                new_mat.qty = round(float(new_mat.qty or 0) + qty, 4)
                new_mat.updated_at = now
                _append_ledger(
                    db,
                    new_mat,
                    "owner_in",
                    qty,
                    ref_no=row.receipt_no,
                    operator=operator,
                    remark=f"改入库转入 ← {old.customer_name or old.customer_id}/{old.material_code}",
                )
        elif approved and qty > 0 and not same_mat:
            new_mat.qty = round(float(new_mat.qty or 0) + qty, 4)
            new_mat.updated_at = now
            _append_ledger(
                db,
                new_mat,
                "stock_in",
                qty,
                ref_no=row.receipt_no,
                operator=operator,
                remark="修改入库补记",
            )
        row.material_id = new_mat.id
        row.customer_id = cid
        row.customer_name = owner_name
        row.material_code = new_mat.material_code
        row.material_name = mname or new_mat.material_name or ""
        row.qty = qty
        if not (same_mat and same_qty and (row.material_name or "") == mname):
            changed += 1
    db.flush()
    return {"line_count": len(rows), "changed": changed}


def change_inbound_owner(db: Session, receipt_no: str, customer_id: str, operator: str) -> dict:
    """改整张入库单的货主。已审核的，把库存从原货主挪到新货主。"""
    rows = _inbound_rows(db, receipt_no)
    if not rows:
        raise HTTPException(status_code=400, detail="找不到这张入库单")
    result = change_inbound_lines_owner(db, [r.id for r in rows], customer_id, operator)
    result["receipt_no"] = (receipt_no or "").strip()
    return result


def batch_issue_order(
    db: Session,
    line_key: str,
    lines: list[dict],
    operator: str,
    *,
    ref_no: str = "",
    remark: str = "",
    skip_shortage: bool = True,
    giver: str = "",
    receiver: str = "",
) -> dict:
    if not lines:
        raise HTTPException(status_code=400, detail="请至少选择一行发料")
    try:
        order = get_order_or_404(db, line_key)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    preview = get_order_issue_preview(db, line_key)
    preview_map = {row["material_id"]: row for row in preview["lines"] if row.get("material_id")}

    order_no = order.purchase_no or ""
    product_model = order.product_goods_no or ""
    order_qty = float(order.batch_pur_qty or 0)
    batch_ref = (ref_no or "").strip() or _next_no(db, WarehouseMovement, "ref_no", "IS")

    movements = []
    skipped = []
    errors = []

    for idx, item in enumerate(lines, start=1):
        material_id = int(item.get("material_id") or 0)
        qty = float(item.get("qty") or 0)
        if qty <= 0:
            continue
        process = (item.get("process") or "").strip().lower() or None
        department = (item.get("department") or "").strip().lower() or None
        line_remark = (item.get("remark") or remark or "").strip()

        try:
            with db.begin_nested():
                mat = get_material(db, material_id)
                if mat.customer_id != order.customer_id:
                    raise HTTPException(status_code=400, detail=f"物料 {mat.material_code} 不属于该订单客户")

                available = max(float(mat.qty) - float(mat.locked_qty), 0)
                if skip_shortage and qty > available + 1e-6:
                    skipped.append(
                        {
                            "row": idx,
                            "material_code": mat.material_code,
                            "qty": qty,
                            "available_qty": available,
                            "reason": "库存不足",
                        }
                    )
                    continue

                prev = preview_map.get(material_id) or {}
                remain = float(prev.get("remain_qty") or 0)
                movement_type = MOVEMENT_OVERISSUE if remain > 0 and qty > remain + 1e-6 else MOVEMENT_ISSUE

                mv = apply_movement(
                    db,
                    material_id,
                    movement_type,
                    qty,
                    operator,
                    order_no=order_no,
                    product_model=product_model,
                    order_qty=order_qty,
                    process=process,
                    department=department or process,
                    ref_no=batch_ref,
                    remark=line_remark or f"批量发料 · {batch_ref}",
                    allow_negative=not skip_shortage,
                    giver=giver,
                    receiver=receiver,
                )
                movements.append(mv)
        except HTTPException as exc:
            detail = exc.detail
            if not isinstance(detail, str):
                detail = str(detail)
            errors.append({"row": idx, "material_id": material_id, "error": detail})
        except Exception as exc:
            errors.append({"row": idx, "material_id": material_id, "error": str(exc)})

    if not movements:
        detail = errors[0]["error"] if errors else (skipped[0]["reason"] if skipped else "发料失败")
        raise HTTPException(status_code=400, detail=detail)

    return {
        "ref_no": batch_ref,
        "success_count": len(movements),
        "movements": movements,
        "skipped": skipped,
        "errors": errors,
    }
