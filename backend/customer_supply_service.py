"""订单物料核实：对照客户货主已有库存是否齐料；齐料闭环后走齐套/领料。

物料往往早已通过「物料入库」入仓，本模块不再二次加库存。
自购/采购入库仍须 IQC 判定，不走本模块。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from doc_number import next_doc_number
from models import (
    BomLine,
    CustomerSupplyLine,
    CustomerSupplyOrder,
    CustomerSupplyReturn,
    ErpSalesOrder,
    ErpSalesOrderLine,
    PurchasePlan,
    PurchasePlanLine,
    WarehouseMaterial,
)
from warehouse_service import record_inbound  # 仅异常补录时保留；核实主路径不加库存


def _now() -> datetime:
    return datetime.utcnow()


def _touch(row: Any) -> None:
    if hasattr(row, "updated_at"):
        row.updated_at = _now()


def _owner_stock_qty(db: Session, *, owners: list[str], material_code: str) -> float:
    code = (material_code or "").strip()
    if not code or not owners:
        return 0.0
    rows = (
        db.query(WarehouseMaterial)
        .filter(WarehouseMaterial.customer_id.in_(owners), WarehouseMaterial.material_code == code)
        .all()
    )
    return round(sum(float(r.qty or 0) for r in rows), 4)


CUSTOMER_SUPPLY_SOURCES = frozenset({"客供", "customer", "customer_supply", "cust"})
PARTIAL_PURCHASE_SOURCES = frozenset({"部分采购", "partial", "mixed", "部分"})


def is_customer_supply_source(material_source: str | None) -> bool:
    return (material_source or "").strip() in CUSTOMER_SUPPLY_SOURCES


def is_partial_purchase_source(material_source: str | None) -> bool:
    return (material_source or "").strip() in PARTIAL_PURCHASE_SOURCES


def needs_customer_supply_gate(material_source: str | None) -> bool:
    """纯客供或部分采购：领料前须订单物料核实闭环。"""
    return is_customer_supply_source(material_source) or is_partial_purchase_source(material_source)


def list_open_customer_supply(db: Session, so_id: int) -> list[CustomerSupplyOrder]:
    rows = (
        db.query(CustomerSupplyOrder)
        .filter(CustomerSupplyOrder.so_id == int(so_id), CustomerSupplyOrder.status != "void")
        .order_by(CustomerSupplyOrder.id.desc())
        .all()
    )
    return [r for r in rows if (r.status or "") != "closed"]


def assert_customer_supply_ready_for_pick(db: Session, *, so_id: int | None, already_issued: float = 0) -> None:
    """客供不再卡「订单物料核实」。齐料看客户货主库存；缺料在领料扣账时报库存不足。"""
    return


def lock_inbound_owner_for_so(db: Session, *, customer_id: str, so_id: int | None = None) -> str:
    """带 so_id 的入库：客供单强制货主=订单客户码，防止再选成 A061 等。"""
    from planning_service import resolve_stock_owner_code

    owner = resolve_stock_owner_code(customer_id) or (customer_id or "").strip()
    if not so_id:
        return owner
    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == int(so_id)).first()
    if not so or not is_customer_supply_source(getattr(so, "material_source", None)):
        return owner
    code = resolve_stock_owner_code(so.customer_code or "") or (so.customer_code or "").strip()
    if not code:
        raise ValueError("客供订单缺少客户编码，无法入库；请先在销售单维护客户码")
    if owner and owner.upper() != code.upper():
        raise ValueError(
            f"客供订单货主必须是 {code}（订单客户），不能选 {owner}。"
            f"订单物料核实与物料入库都入该客户货主，二者不冲突，只是货主不能选错。"
        )
    return code


def _get_or_create_customer_material(
    db: Session,
    *,
    customer_code: str,
    customer_name: str,
    material_code: str,
    material_name: str = "",
) -> WarehouseMaterial:
    owner = (customer_code or "").strip()
    if not owner or owner.lower() in ("customer", "cust", "未知"):
        raise ValueError("客供入库货主必须是客户编码，不可为空或占位符")
    code = (material_code or "").strip()
    if not code:
        raise ValueError("料号不能为空")
    row = (
        db.query(WarehouseMaterial)
        .filter(WarehouseMaterial.customer_id == owner, WarehouseMaterial.material_code == code)
        .first()
    )
    if row:
        if material_name and not row.material_name:
            row.material_name = material_name
        if customer_name and (not row.customer_name or row.customer_name == owner):
            row.customer_name = customer_name
        return row
    row = WarehouseMaterial(
        customer_id=owner,
        customer_name=customer_name or owner,
        material_code=code,
        material_name=material_name or code,
        qty=0,
        locked_qty=0,
        remark="客供仓(CUS)入账",
    )
    db.add(row)
    db.flush()
    return row


def supply_to_dict(row: CustomerSupplyOrder, lines: list[CustomerSupplyLine] | None = None) -> dict:
    d = {
        "id": row.id,
        "cs_no": row.cs_no,
        "so_id": row.so_id,
        "so_no": row.so_no or "",
        "customer_code": row.customer_code,
        "customer_name": row.customer_name,
        "status": row.status,
        "remark": row.remark or "",
        "created_by": row.created_by or "",
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }
    if lines is not None:
        d["lines"] = [
            {
                "id": ln.id,
                "material_code": ln.material_code,
                "material_name": ln.material_name,
                "spec": ln.spec or "",
                "unit": ln.unit or "PCS",
                "qty": float(ln.qty or 0),
                "pass_qty": float(ln.pass_qty or 0),
                "fail_qty": float(ln.fail_qty or 0),
                "posted_qty": float(ln.posted_qty or 0),
                "returned_qty": float(ln.returned_qty or 0),
                "remark": ln.remark or "",
            }
            for ln in lines
        ]
    return d


def get_supply(db: Session, sid: int) -> tuple[CustomerSupplyOrder, list[CustomerSupplyLine]]:
    row = db.query(CustomerSupplyOrder).filter(CustomerSupplyOrder.id == sid).first()
    if not row:
        raise ValueError("订单物料核实单不存在")
    lines = (
        db.query(CustomerSupplyLine)
        .filter(CustomerSupplyLine.supply_id == sid)
        .order_by(CustomerSupplyLine.sort_order, CustomerSupplyLine.id)
        .all()
    )
    return row, lines


def delete_supplies_for_so(db: Session, so_id: int) -> int:
    """销售单物理删除时，清掉挂在该 so_id 上的核实单（避免 SQLite 主键复用后串单）。"""
    rows = db.query(CustomerSupplyOrder).filter(CustomerSupplyOrder.so_id == int(so_id)).all()
    n = 0
    for row in rows:
        db.query(CustomerSupplyReturn).filter(CustomerSupplyReturn.supply_id == row.id).delete()
        db.query(CustomerSupplyLine).filter(CustomerSupplyLine.supply_id == row.id).delete()
        db.delete(row)
        n += 1
    if n:
        db.flush()
    return n


def list_supplies(db: Session, *, q: str = "", so_id: Optional[int] = None, limit: int = 100) -> list[CustomerSupplyOrder]:
    query = db.query(CustomerSupplyOrder)
    if so_id:
        query = query.filter(CustomerSupplyOrder.so_id == so_id)
    qq = (q or "").strip()
    if qq:
        like = f"%{qq}%"
        query = query.filter(
            or_(
                CustomerSupplyOrder.cs_no.ilike(like),
                CustomerSupplyOrder.so_no.ilike(like),
                CustomerSupplyOrder.customer_name.ilike(like),
            )
        )
    return query.order_by(CustomerSupplyOrder.id.desc()).limit(limit).all()


def preview_from_so(db: Session, *, so_id: int | None = None, so_no: str = "") -> dict[str, Any]:
    """按销售单预览客供发料行：优先采购计划中 supply_source=customer_supply 的行。"""
    so: ErpSalesOrder | None = None
    if so_id:
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == int(so_id)).first()
    elif (so_no or "").strip():
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == so_no.strip()).first()
    if not so:
        raise ValueError("销售订单不存在")

    open_cs = (
        db.query(CustomerSupplyOrder)
        .filter(
            CustomerSupplyOrder.so_id == so.id,
            CustomerSupplyOrder.status.notin_(("void", "closed")),
        )
        .order_by(CustomerSupplyOrder.id.desc())
        .first()
    )

    active_plan_ids = {
        p.id
        for p in db.query(PurchasePlan)
        .filter(PurchasePlan.status.in_(("draft", "confirmed", "released")))
        .all()
    }
    pur_lines = (
        db.query(PurchasePlanLine)
        .filter(
            PurchasePlanLine.source_so_id == so.id,
            PurchasePlanLine.supply_source.in_(("customer_supply", "customer", "客供")),
        )
        .order_by(PurchasePlanLine.plan_id, PurchasePlanLine.sort_order, PurchasePlanLine.id)
        .all()
    )
    if active_plan_ids:
        pur_lines = [ln for ln in pur_lines if ln.plan_id in active_plan_ids]

    # 合并同料号数量
    by_code: dict[str, dict[str, Any]] = {}
    for ln in pur_lines:
        code = (ln.material_code or "").strip()
        if not code:
            continue
        qty = round(float(ln.qty or 0), 4)
        if qty <= 0:
            continue
        key = code.upper()
        if key not in by_code:
            by_code[key] = {
                "material_code": code,
                "material_name": (ln.material_name or "").strip() or code,
                "unit": (ln.unit or "PCS").strip() or "PCS",
                "qty": qty,
            }
        else:
            by_code[key]["qty"] = round(float(by_code[key]["qty"]) + qty, 4)

    items = list(by_code.values())
    source = "purchase_plan"
    mat_src = (getattr(so, "material_source", None) or "").strip().lower()
    so_is_cs = mat_src in ("客供", "customer", "customer_supply", "cust")
    if not items:
        bom_items = _cs_items_from_bom(db, so, force_customer=so_is_cs)
        if bom_items:
            items = bom_items
            source = "bom"
    return {
        "so_id": so.id,
        "so_no": so.so_no or "",
        "customer_code": (getattr(so, "customer_code", None) or "").strip(),
        "customer_name": (so.customer_name or "").strip(),
        "material_source": (getattr(so, "material_source", None) or "").strip(),
        "existing_cs_id": open_cs.id if open_cs else None,
        "existing_cs_no": open_cs.cs_no if open_cs else "",
        "existing_cs_status": open_cs.status if open_cs else "",
        "items": items,
        "source": source,
        "hint": (
            "按采购计划客供行预填；可改数量后再建发料单。"
            if source == "purchase_plan" and items
            else "按 BOM 客供料预填（纯客供 MRP 无采购计划）；可改数量后再建发料单。"
            if source == "bom" and items
            else "本单无客供预填行，请手工填写发料明细。"
        ),
    }


def _cs_items_from_bom(db: Session, so: ErpSalesOrder, *, force_customer: bool = False) -> list[dict[str, Any]]:
    """从订单成品 BOM 展开客供料（required = qty_per × 订单数）。"""
    from planning_service import SUPPLY_CUSTOMER, _material_modes

    so_lines = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id == so.id)
        .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
        .all()
    )
    by_code: dict[str, dict[str, Any]] = {}
    for sl in so_lines:
        order_qty = round(float(sl.qty or 0), 4)
        bom_id = sl.bom_model_id
        if order_qty <= 0 or not bom_id:
            continue
        lines = (
            db.query(BomLine)
            .filter(BomLine.bom_model_id == int(bom_id), BomLine.is_active.is_(True))
            .order_by(BomLine.sort_order, BomLine.id)
            .all()
        )
        for ln in lines:
            code = (ln.material_code or "").strip()
            if not code:
                continue
            supply_mode, _ = _material_modes(db, code)
            if force_customer:
                supply_mode = SUPPLY_CUSTOMER
            if supply_mode != SUPPLY_CUSTOMER:
                continue
            qty = round(float(ln.qty_per or 0) * order_qty, 4)
            if qty <= 0:
                continue
            key = code.upper()
            if key not in by_code:
                by_code[key] = {
                    "material_code": code,
                    "material_name": (ln.material_name or "").strip() or code,
                    "unit": (ln.unit or "PCS").strip() or "PCS",
                    "qty": qty,
                }
            else:
                by_code[key]["qty"] = round(float(by_code[key]["qty"]) + qty, 4)
    return list(by_code.values())


def create_from_so(
    db: Session,
    *,
    so_id: int | None = None,
    so_no: str = "",
    user: str = "",
    remark: str = "",
    force_new: bool = False,
) -> CustomerSupplyOrder:
    """按销售单一键建订单物料核实（已有未关闭单则返回已有，除非 force_new）。"""
    prev = preview_from_so(db, so_id=so_id, so_no=so_no)
    if prev.get("existing_cs_id") and not force_new:
        row, _ = get_supply(db, int(prev["existing_cs_id"]))
        return row
    if not prev.get("items"):
        raise ValueError(prev.get("hint") or "无可预填客供行，请手工新建")
    cust = (prev.get("customer_code") or "").strip()
    if not cust:
        raise ValueError("订单无客户编码，无法自动建客供发料（货主必填）")
    return create_supply(
        db,
        {
            "so_id": prev["so_id"],
            "so_no": prev.get("so_no") or "",
            "customer_code": cust,
            "customer_name": prev.get("customer_name") or cust,
            "remark": (remark or "").strip() or f"销售单 {prev.get('so_no')} 一键客供发料",
            "lines": prev["items"],
        },
        user=user,
    )


def create_supply(db: Session, data: dict, *, user: str) -> CustomerSupplyOrder:
    lines = data.get("lines") or []
    if not lines:
        raise ValueError("订单物料核实至少一行")
    customer_code = (data.get("customer_code") or "").strip()
    if not customer_code or customer_code.lower() in ("customer", "cust", "未知"):
        raise ValueError("客供入库必须填写真实客户编码（货主），不可为空")
    customer_name = (data.get("customer_name") or "").strip() or customer_code
    # 若绑了销售单，客户码与订单不一致时以表单为准并提示写备注
    row = CustomerSupplyOrder(
        cs_no=next_doc_number(db, "customer_supply"),
        so_id=data.get("so_id"),
        so_no=(data.get("so_no") or "").strip(),
        customer_code=customer_code,
        customer_name=customer_name,
        status="draft",
        remark=(data.get("remark") or "").strip() or "入客供仓(CUS)，货主=客户编码",
        created_by=user,
    )
    db.add(row)
    db.flush()
    for i, raw in enumerate(lines):
        qty = float(raw.get("qty") or 0)
        if qty <= 0:
            raise ValueError("发料数量必须大于0")
        code = (raw.get("material_code") or "").strip()
        if not code:
            raise ValueError("料号不能为空")
        db.add(
            CustomerSupplyLine(
                supply_id=row.id,
                sort_order=i,
                material_code=code,
                material_name=(raw.get("material_name") or "").strip() or code,
                spec=(raw.get("spec") or "").strip(),
                unit=(raw.get("unit") or "PCS").strip() or "PCS",
                qty=qty,
                remark=(raw.get("remark") or "").strip(),
            )
        )
    db.flush()
    return row


def set_supply_status(db: Session, sid: int, status: str) -> CustomerSupplyOrder:
    row, lines = get_supply(db, sid)
    target = (status or "").strip()
    allowed = {
        "draft": frozenset({"confirmed", "void"}),
        "confirmed": frozenset({"void"}),
        "judged": frozenset({"void"}),
        "closed": frozenset(),
        "void": frozenset(),
    }
    if target not in allowed.get(row.status, frozenset()):
        raise ValueError(f"订单物料核实状态不可从 {row.status} → {target}")
    # 确认即视为整单可入库（客供免 IQC）：默认全部按发料数入账
    if target == "confirmed" and row.status == "draft":
        for ln in lines:
            if float(ln.pass_qty or 0) <= 0 and float(ln.fail_qty or 0) <= 0:
                ln.pass_qty = float(ln.qty or 0)
                ln.fail_qty = 0.0
    row.status = target
    _touch(row)
    db.flush()
    return row


def judge_supply(db: Session, sid: int, line_judges: list[dict], *, user: str) -> CustomerSupplyOrder:
    """可选：登记不合格数量（客供默认免判定；仅需退客户时用）。"""
    row, lines = get_supply(db, sid)
    if row.status not in ("confirmed", "judged"):
        raise ValueError("仅已确认的订单物料核实可登记数量")
    by_id = {ln.id: ln for ln in lines}
    if not line_judges:
        raise ValueError("请提交行数量")
    for raw in line_judges:
        ln = by_id.get(int(raw.get("line_id") or 0))
        if not ln:
            raise ValueError("行不存在")
        pass_qty = float(raw.get("pass_qty") or 0)
        fail_qty = float(raw.get("fail_qty") or 0)
        if pass_qty < 0 or fail_qty < 0:
            raise ValueError("数量不能为负")
        if pass_qty + fail_qty - float(ln.qty or 0) > 1e-6:
            raise ValueError(f"{ln.material_code} 入库+退客户不能超过发料数量")
        ln.pass_qty = pass_qty
        ln.fail_qty = fail_qty
    row.status = "judged"
    _touch(row)
    db.flush()
    return row


def post_supply_pass(db: Session, sid: int, *, user: str) -> dict:
    """订单物料核实：按明细需求量核对客户货主现有库存；齐料则闭环，不二次加库存。

    未齐料时抛错并列出缺口，引导先走「物料入库」。
    """
    from planning_service import resolve_stock_owner_code, stock_owner_aliases

    row, lines = get_supply(db, sid)
    if row.status not in ("confirmed", "judged", "closed"):
        raise ValueError("请先确认订单物料核实单后再核实齐料")
    if row.status == "confirmed":
        for ln in lines:
            if float(ln.pass_qty or 0) <= 0 and float(ln.fail_qty or 0) <= 0:
                ln.pass_qty = float(ln.qty or 0)
                ln.fail_qty = 0.0
    owner = (row.customer_code or "").strip()
    if not owner or owner.lower() in ("customer", "cust", "未知"):
        raise ValueError("核实前必须维护真实客户编码（货主）")
    owners = stock_owner_aliases(resolve_stock_owner_code(owner) or owner) or [owner]

    shortages: list[dict[str, Any]] = []
    verified: list[dict[str, Any]] = []
    for ln in lines:
        need = round(float(ln.pass_qty or 0) or float(ln.qty or 0), 4)
        if need <= 0:
            continue
        avail = _owner_stock_qty(db, owners=owners, material_code=ln.material_code)
        gap = round(need - avail, 4)
        if gap > 1e-9:
            shortages.append(
                {
                    "material_code": ln.material_code,
                    "material_name": ln.material_name or "",
                    "need_qty": need,
                    "stock_qty": avail,
                    "shortage_qty": gap,
                }
            )
        else:
            verified.append(
                {
                    "material_code": ln.material_code,
                    "need_qty": need,
                    "stock_qty": avail,
                    "stock_owner": owner,
                }
            )

    if shortages:
        tip = "；".join(
            f"{s['material_code']} 需{s['need_qty']} 有{s['stock_qty']} 缺{s['shortage_qty']}"
            for s in shortages[:8]
        )
        more = f" 等{len(shortages)}项" if len(shortages) > 8 else ""
        raise ValueError(
            f"订单物料未齐料（货主 {owner}）：{tip}{more}。"
            "请先在「物料入库」把客供料入到该客户货主，再回来核实。"
        )

    # 齐料：只做核实闭环，不再加库存（避免早入库后又加一遍）
    for ln in lines:
        need = round(float(ln.pass_qty or 0) or float(ln.qty or 0), 4)
        if need > float(ln.posted_qty or 0):
            ln.posted_qty = need
    if all(float(ln.pass_qty or ln.qty or 0) <= float(ln.posted_qty or 0) + 1e-9 for ln in lines) and all(
        float(ln.fail_qty or 0) <= float(ln.returned_qty or 0) + 1e-9 for ln in lines
    ):
        row.status = "closed"
    _touch(row)
    db.flush()
    return {
        "cs_no": row.cs_no,
        "status": row.status,
        "verified": verified,
        "posted": [],
        "warehouse_code": "CUS",
        "mode": "verify_kitting",
        "message": "齐料核实通过，未二次加库存",
    }


def reverse_supply_pass(db: Session, sid: int, *, user: str = "") -> CustomerSupplyOrder:
    """反审齐料核实：清 posted_qty，单据从 closed 回到 judged/confirmed。"""
    row, lines = get_supply(db, sid)
    if row.status not in ("closed", "judged", "confirmed"):
        raise ValueError(f"状态 {row.status} 不可反审齐料核实")
    has_posted = any(float(ln.posted_qty or 0) > 1e-9 for ln in lines)
    if not has_posted and row.status != "closed":
        raise ValueError("尚未齐料核实，无需反审")
    for ln in lines:
        ln.posted_qty = 0.0
    # 有不合格登记则回 judged，否则回 confirmed
    any_fail = any(float(ln.fail_qty or 0) > 1e-9 for ln in lines)
    row.status = "judged" if any_fail or row.status == "judged" else "confirmed"
    _touch(row)
    db.flush()
    return row


def confirm_supply_return(db: Session, sid: int, *, user: str, remark: str = "") -> CustomerSupplyReturn:
    """不合格退客户（不入 GOOD 库存）。须先登记 fail_qty（可选登记入口）。"""
    row, lines = get_supply(db, sid)
    if row.status not in ("confirmed", "judged", "closed"):
        raise ValueError("请先确认订单物料核实")
    to_return = []
    total = 0.0
    for ln in lines:
        can = round(float(ln.fail_qty or 0) - float(ln.returned_qty or 0), 4)
        if can <= 0:
            continue
        ln.returned_qty = float(ln.returned_qty or 0) + can
        total += can
        to_return.append(ln)
    if not to_return:
        raise ValueError("没有可退客户的数量（请先在「登记不合格」中填写退客户数）")
    ret = CustomerSupplyReturn(
        return_no=next_doc_number(db, "customer_supply_return"),
        supply_id=row.id,
        cs_no=row.cs_no,
        customer_code=row.customer_code,
        customer_name=row.customer_name,
        status="confirmed",
        total_qty=total,
        remark=(remark or f"订单物料核实退客户 {row.cs_no}").strip(),
        created_by=user,
    )
    db.add(ret)
    if all(float(ln.pass_qty or 0) <= float(ln.posted_qty or 0) + 1e-9 for ln in lines) and all(
        float(ln.fail_qty or 0) <= float(ln.returned_qty or 0) + 1e-9 for ln in lines
    ):
        row.status = "closed"
    _touch(row)
    db.flush()
    return ret


def reverse_supply_return(db: Session, rid: int, *, user: str = "") -> CustomerSupplyReturn:
    """反审客供退客户：回退 returned_qty，退货单作废；主单若因退货关闭则重开。"""
    ret = db.query(CustomerSupplyReturn).filter(CustomerSupplyReturn.id == rid).first()
    if not ret:
        raise ValueError("客供退货单不存在")
    if ret.status != "confirmed":
        raise ValueError(f"退货单状态 {ret.status} 不可反审")
    row, lines = get_supply(db, int(ret.supply_id))
    # 按本次退货总量从行上倒扣（与确认时「一次退清剩余 fail」对称）
    remain = float(ret.total_qty or 0)
    for ln in lines:
        if remain <= 1e-9:
            break
        cur = float(ln.returned_qty or 0)
        if cur <= 1e-9:
            continue
        take = min(cur, remain)
        ln.returned_qty = round(cur - take, 4)
        remain = round(remain - take, 4)
    ret.status = "void"
    ret.remark = ((ret.remark or "") + f" · 反审 {user}").strip(" ·")
    if row.status == "closed":
        any_fail = any(float(ln.fail_qty or 0) > 1e-9 for ln in lines)
        row.status = "judged" if any_fail else "confirmed"
    _touch(row)
    db.flush()
    return ret
