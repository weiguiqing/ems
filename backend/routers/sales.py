"""销售 / 打样 / 备货 API（阶段2）"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from excel_export import SO_STATUS_LABELS, build_sales_orders_xlsx, sales_export_content_disposition
from sales_service import (
    bind_sales_line_bom,
    bind_sample_bom,
    count_sales_orders,
    create_sales_order,
    create_sales_order_from_srm,
    create_stock_order,
    delete_sales_order,
    ensure_so_customer_code,
    find_so_line_history_hint,
    get_sales_order,
    get_sample_order,
    get_stock_order,
    list_sales_orders,
    list_sales_orders_page,
    list_sample_orders,
    list_stock_orders,
    apply_so_status_name,
    reclassify_sales_orders_by_lines,
    sample_order_to_dict,
    sample_to_sales_order,
    sales_line_to_dict,
    sales_order_to_dict,
    set_sales_order_status,
    set_sample_order_status,
    set_stock_order_status,
    stock_order_to_dict,
    finance_reject_so,
    submit_so_for_finance,
    update_sales_order,
    update_so_remark,
    update_sample_order,
    update_stock_order,
)
from flow_chain_service import get_flow_chain, push_flow_step
from planning_service import compute_so_kitting
from doc_number import get_doc_number_rule, peek_doc_number, rule_to_dict, update_doc_number_rule
from system_auth import AuthPrincipal, require_system_auth

router = APIRouter(
    prefix="/api/sales",
    tags=["sales"],
    dependencies=[Depends(require_system_auth)],
)

SALES_ROLES = frozenset({"admin", "sales", "pmc", "planner", "warehouse"})
# 角色管理里勾了业务「PCBA订单」等页的查看/导出时，后端也要认（工程等跨岗查询）
SALES_PAGES = (
    "sales-order-board",
    "sales-order-finished",
    "sales-order-repair",
    "sales-order-self",
)
FLOW_ROLES = frozenset(
    {
        "admin",
        "sales",
        "pmc",
        "planner",
        "warehouse",
        "engineering",
        "eng_importer",
        "eng_auditor",
        "purchasing",
        "production",
        "quality",
        "finance",
    }
)


def _sales_bypass(principal: AuthPrincipal) -> bool:
    name = (principal.username or "").strip().lower()
    return principal.role in SALES_ROLES or name in {"wgq", "dx001"}


def _sales_has(principal: AuthPrincipal, *actions: str) -> bool:
    """页面矩阵：任一业务订单页具备指定动作即通过。"""
    if _sales_bypass(principal):
        return True
    if not actions:
        return principal.has_page(*SALES_PAGES)
    return any(principal.has_action(p, *actions) for p in SALES_PAGES)


def require_sales(principal: AuthPrincipal = Depends(require_system_auth)) -> AuthPrincipal:
    # 查询：销售角色白名单，或角色管理勾了业务订单「查看」
    if _sales_has(principal, "view"):
        return principal
    raise HTTPException(status_code=403, detail="无销售模块权限")


def require_sales_export(principal: AuthPrincipal = Depends(require_system_auth)) -> AuthPrincipal:
    # 销售角色保持原导出；跨岗须勾「导出」
    if _sales_bypass(principal) or any(principal.has_action(p, "export") for p in SALES_PAGES):
        return principal
    raise HTTPException(status_code=403, detail="无销售模块导出权限")


def require_sales_write(principal: AuthPrincipal = Depends(require_system_auth)) -> AuthPrincipal:
    """兼容旧依赖：销售角色，或页面勾了 add/edit/delete 任一。"""
    if _sales_bypass(principal):
        return principal
    if any(principal.has_action(p, "add", "edit", "delete") for p in SALES_PAGES):
        return principal
    raise HTTPException(status_code=403, detail="无销售模块编辑权限")


def _require_sales_actions(*actions: str):
    """按 MRS 动作鉴权（跨 PCBA/成品/返修/自购料任一页具备即可；销售角色白名单仍放行）。"""

    def _dep(principal: AuthPrincipal = Depends(require_system_auth)) -> AuthPrincipal:
        if _sales_bypass(principal):
            return principal
        if actions and any(principal.has_action(p, *actions) for p in SALES_PAGES):
            return principal
        label = "/".join(actions) if actions else "操作"
        raise HTTPException(status_code=403, detail=f"无销售模块{label}权限")

    return _dep


require_sales_add = _require_sales_actions("add")
require_sales_edit = _require_sales_actions("edit")
require_sales_delete = _require_sales_actions("delete")
require_sales_unaudit = _require_sales_actions("unaudit", "edit")


def require_flow(principal: AuthPrincipal = Depends(require_system_auth)) -> AuthPrincipal:
    name = (principal.username or "").strip().lower()
    if principal.role in FLOW_ROLES or name in {"wgq", "dx001"}:
        return principal
    # 有业务订单查看权也可拉流程链（工程核对等）
    if _sales_has(principal, "view"):
        return principal
    raise HTTPException(status_code=403, detail="无流程模块权限")


class SoLineIn(BaseModel):
    material_code: str = ""
    material_name: str = ""
    spec: str = ""
    goods_category: str = ""
    qty: float = 0
    unit: str = "PCS"
    unit_price: float = 0
    engineering_fee: float = 0
    due_date: str = ""
    shipped_qty: float = 0
    shipped_total: float = 0
    return_qty: float = 0
    tax_rate: float = 0
    bom_model_id: Optional[int] = None
    bom_no: str = ""
    # 商务按型号勾选的大工序码，如 ["SMT","DIP","ICT","ASSY","PACK"]
    major_processes: list[str] = Field(default_factory=list)
    remark: str = ""
    sort_order: Optional[int] = None


class SalesOrderIn(BaseModel):
    so_no: str = ""
    customer_id: Optional[int] = None
    customer_name: str = ""
    customer_code: str = ""
    external_po_no: str = ""
    delivery_date: str = ""
    salesperson: str = ""
    tax_method: str = ""
    tax_rate: float = 0
    require_bom: bool = True
    material_source: str = ""
    stencil_source: str = ""
    wave_fixture_source: str = ""
    test_fixture_source: str = ""
    order_kind: str = "sales"
    order_category: str = ""
    remark: str = ""
    # 下单选定：必须过站的 MRS Wxx + 无站标记 aging/bga
    process_steps: Optional[dict] = None
    lines: list[SoLineIn] = Field(default_factory=list)


class StatusIn(BaseModel):
    status: str


class SoRemarkIn(BaseModel):
    remark: str = ""


class SoExportIn(BaseModel):
    """勾选导出：优先按行 id；无行 id 时按订单 id 导出其全部明细。"""

    line_ids: list[int] = Field(default_factory=list)
    so_ids: list[int] = Field(default_factory=list)


class SoBatchDeleteIn(BaseModel):
    so_ids: list[int] = Field(default_factory=list)


class BindBomIn(BaseModel):
    bom_model_id: Optional[int] = None


class FromSrmIn(BaseModel):
    line_key: str = ""
    purchase_no: str = ""
    order_category: str = ""


class OrderCodeIn(BaseModel):
    prefix: str = Field(..., min_length=1, max_length=16)
    name: str = "销售订单"
    date_fmt: str = "%Y%m%d"
    seq_width: int = Field(4, ge=3, le=8)


SALES_ORDER_DOC_TYPE = "sales_order"


@router.get("/order-code")
def get_sales_order_code(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_sales)):
    try:
        row = get_doc_number_rule(db, SALES_ORDER_DOC_TYPE)
        db.commit()
        data = rule_to_dict(row)
        data["preview_no"] = peek_doc_number(db, SALES_ORDER_DOC_TYPE)
        return data
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.put("/order-code")
def update_sales_order_code(
    body: OrderCodeIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_sales_write),
):
    try:
        row = update_doc_number_rule(
            db,
            SALES_ORDER_DOC_TYPE,
            prefix=body.prefix,
            name=body.name,
            date_fmt=body.date_fmt,
            seq_width=body.seq_width,
        )
        db.commit()
        db.refresh(row)
        data = rule_to_dict(row)
        data["preview_no"] = peek_doc_number(db, SALES_ORDER_DOC_TYPE)
        return data
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/order-code/preview")
def preview_sales_order_code(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_sales)):
    try:
        no = peek_doc_number(db, SALES_ORDER_DOC_TYPE)
        db.commit()
        return {"doc_type": SALES_ORDER_DOC_TYPE, "doc_no": no}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


class SampleOrderPatch(BaseModel):
    customer_id: Optional[int] = None
    customer_name: Optional[str] = None
    product_code: Optional[str] = None
    product_name: Optional[str] = None
    qty: Optional[float] = None
    unit: Optional[str] = None
    unit_price: Optional[float] = None
    due_date: Optional[str] = None
    sample_attr: Optional[str] = None
    bom_model_id: Optional[int] = None
    remark: Optional[str] = None


class StockLineIn(BaseModel):
    material_code: str = ""
    material_name: str = ""
    qty: float = 0
    unit: str = "PCS"
    due_date: str = ""
    bom_model_id: Optional[int] = None
    remark: str = ""
    sort_order: Optional[int] = None


class StockOrderIn(BaseModel):
    stock_kind: str = "internal"
    customer_id: Optional[int] = None
    customer_name: str = ""
    warehouse_code: str = "GOOD"
    remark: str = ""
    lines: list[StockLineIn] = Field(default_factory=list)


def _dump(model: BaseModel) -> dict[str, Any]:
    if hasattr(model, "model_dump"):
        return model.model_dump(exclude_unset=True)
    return model.dict(exclude_unset=True)  # type: ignore[attr-defined]


# —— 销售订单 ——


@router.get("/process-options")
def api_process_options(_: AuthPrincipal = Depends(require_sales)):
    """新建销售单：过站工序列表。"""
    from so_eng_process_service import order_process_options

    return order_process_options()


@router.get("/major-process-options")
def api_major_process_options(_: AuthPrincipal = Depends(require_sales)):
    """商务录单：大工序列表（按型号勾选）。"""
    from so_eng_process_service import major_process_options

    return {"items": major_process_options()}


@router.get("/sales-orders")
def api_list_so(
    q: str = Query(""),
    status: str = Query(""),
    order_category: str = Query(""),
    date_from: str = Query(""),
    date_to: str = Query(""),
    date_field: str = Query("delivery", pattern="^(delivery|doc)$", description="delivery交期/doc单据日期"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_sales),
):
    offset = (page - 1) * page_size
    items, total = list_sales_orders_page(
        db,
        q=q,
        status=status,
        order_category=order_category,
        date_from=date_from,
        date_to=date_to,
        date_field=date_field,
        limit=page_size,
        offset=offset,
    )
    # fill_missing_line_bom_nos 可能写回 bom_no，读列表时一并落库
    try:
        db.commit()
    except Exception:
        db.rollback()
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.post("/sales-orders/reclassify-categories")
def api_reclassify_so_categories(
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_sales),
):
    """按行货品类别重分 PCBA/成品/返修/自购，纠正成品页混入 PCBA 单。"""
    if (principal.role or "").strip().lower() not in {"admin", "sales"} and (
        principal.username or ""
    ).strip().lower() not in {"wgq", "dx001"}:
        raise HTTPException(status_code=403, detail="仅管理员或销售可重分订单类型")
    counts = reclassify_sales_orders_by_lines(db)
    db.commit()
    return {"ok": True, **counts}


@router.post("/sales-orders/export")
def api_export_so(
    body: SoExportIn,
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_sales_export),
):
    from models import ErpSalesOrder, ErpSalesOrderLine

    line_ids = [int(x) for x in (body.line_ids or []) if x]
    so_ids = [int(x) for x in (body.so_ids or []) if x]
    if not line_ids and not so_ids:
        raise HTTPException(status_code=400, detail="请先勾选要导出的订单")

    export_rows: list[dict] = []
    if line_ids:
        lines = (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.id.in_(line_ids))
            .order_by(ErpSalesOrderLine.so_id, ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
            .all()
        )
        so_map: dict[int, ErpSalesOrder] = {}
        for ln in lines:
            so = so_map.get(ln.so_id)
            if so is None:
                so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == ln.so_id).first()
                if so:
                    so_map[ln.so_id] = so
            if not so:
                continue
            qty = float(ln.qty or 0)
            shipped = float(getattr(ln, "shipped_qty", 0) or 0)
            export_rows.append(
                {
                    "so_no": so.so_no or "",
                    "customer_name": so.customer_name or "",
                    "customer_code": getattr(so, "customer_code", "") or "",
                    "delivery_date": getattr(so, "delivery_date", "") or "",
                    "tax_method": getattr(so, "tax_method", "") or "",
                    "tax_rate": float(getattr(ln, "tax_rate", None) or getattr(so, "tax_rate", 0) or 0),
                    "require_bom": bool(getattr(so, "require_bom", False)),
                    "goods_category": getattr(ln, "goods_category", "") or "",
                    "material_code": ln.material_code or "",
                    "material_name": ln.material_name or "",
                    "spec": ln.spec or "",
                    "unit": ln.unit or "",
                    "qty": qty,
                    "shipped_qty": shipped,
                    "unshipped_qty": round(max(0.0, qty - shipped), 4),
                    "shipped_total": float(getattr(ln, "shipped_total", 0) or 0),
                    "return_qty": float(getattr(ln, "return_qty", 0) or 0),
                    "unit_price": float(ln.unit_price or 0),
                    "engineering_fee": float(getattr(ln, "engineering_fee", 0) or 0),
                    "bom_no": getattr(ln, "bom_no", "") or "",
                    "remark": so.remark or "",
                    "status_label": SO_STATUS_LABELS.get(so.status, so.status or ""),
                }
            )
    else:
        for sid in so_ids:
            try:
                so, lines = get_sales_order(db, sid)
            except ValueError:
                continue
            for ln in lines:
                qty = float(ln.qty or 0)
                shipped = float(getattr(ln, "shipped_qty", 0) or 0)
                export_rows.append(
                    {
                        "so_no": so.so_no or "",
                        "customer_name": so.customer_name or "",
                        "customer_code": getattr(so, "customer_code", "") or "",
                        "delivery_date": getattr(so, "delivery_date", "") or "",
                        "tax_method": getattr(so, "tax_method", "") or "",
                        "tax_rate": float(getattr(ln, "tax_rate", None) or getattr(so, "tax_rate", 0) or 0),
                        "require_bom": bool(getattr(so, "require_bom", False)),
                        "goods_category": getattr(ln, "goods_category", "") or "",
                        "material_code": ln.material_code or "",
                        "material_name": ln.material_name or "",
                        "spec": ln.spec or "",
                        "unit": ln.unit or "",
                        "qty": qty,
                        "shipped_qty": shipped,
                        "unshipped_qty": round(max(0.0, qty - shipped), 4),
                        "shipped_total": float(getattr(ln, "shipped_total", 0) or 0),
                        "return_qty": float(getattr(ln, "return_qty", 0) or 0),
                        "unit_price": float(ln.unit_price or 0),
                        "engineering_fee": float(getattr(ln, "engineering_fee", 0) or 0),
                        "bom_no": getattr(ln, "bom_no", "") or "",
                        "remark": so.remark or "",
                        "status_label": SO_STATUS_LABELS.get(so.status, so.status or ""),
                    }
                )

    if not export_rows:
        raise HTTPException(status_code=400, detail="未找到可导出的订单行")

    content = build_sales_orders_xlsx(export_rows)
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": sales_export_content_disposition()},
    )


@router.post("/sales-orders")
def api_create_so(
    body: SalesOrderIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_sales_add)
):
    try:
        so = create_sales_order(db, body.model_dump() if hasattr(body, "model_dump") else body.dict(), user=principal.username)
        db.commit()
        so, lines = get_sales_order(db, so.id)
        return sales_order_to_dict(so, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/sales-orders/line-history-hint")
def api_so_line_history_hint(
    material_code: str = Query(..., min_length=1),
    customer_code: str = Query(""),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_sales),
):
    """录单：按货品编号从历史订单带出单价、大工序（同客户优先）。"""
    return find_so_line_history_hint(
        db,
        material_code=material_code,
        customer_code=customer_code,
    )


@router.post("/sales-orders/parse-po")
async def api_parse_sales_po(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_sales_add),
):
    """识别委托加工合同 PDF/图片并返回预填字段（不落库）。"""
    from sales_po_parse import parse_sales_po_file

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="空文件")
    try:
        return parse_sales_po_file(db, file.filename or "upload.bin", content)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"识别失败：{e}") from e


@router.get("/sales-orders/{so_id}")
def api_get_so(so_id: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_sales)):
    try:
        so, lines = get_sales_order(db, so_id)
        ensure_so_customer_code(db, so)
        db.commit()
        return sales_order_to_dict(so, lines)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.put("/sales-orders/{so_id}")
def api_update_so(
    so_id: int, body: SalesOrderIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_sales_edit)
):
    try:
        data = body.model_dump() if hasattr(body, "model_dump") else body.dict()
        update_sales_order(db, so_id, data, user=principal.username)
        db.commit()
        so, lines = get_sales_order(db, so_id)
        return sales_order_to_dict(so, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.delete("/sales-orders/{so_id}")
def api_delete_so(so_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_sales_delete)):
    try:
        who = (principal.display_name or principal.username or "").strip()
        result = delete_sales_order(db, so_id, user=who)
        db.commit()
        return result
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/sales-orders/batch-delete")
def api_batch_delete_so(
    body: SoBatchDeleteIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_sales_delete),
):
    """勾选彻底删除：订单及系统内关联下游一并清除。"""
    try:
        who = (principal.display_name or principal.username or "").strip()
        # 逐单独立提交，避免一笔失败拖垮整批
        seen: set[int] = set()
        ids: list[int] = []
        for raw in body.so_ids or []:
            try:
                sid = int(raw)
            except (TypeError, ValueError):
                continue
            if sid <= 0 or sid in seen:
                continue
            seen.add(sid)
            ids.append(sid)
        if not ids:
            raise ValueError("请勾选要删除的订单")
        deleted: list[dict] = []
        failed: list[dict] = []
        for sid in ids:
            try:
                r = delete_sales_order(db, sid, user=who)
                db.commit()
                deleted.append(r)
            except ValueError as e:
                db.rollback()
                failed.append({"so_id": sid, "error": str(e)})
            except Exception as e:
                db.rollback()
                failed.append({"so_id": sid, "error": str(e)[:200]})
        msg = f"已彻底删除 {len(deleted)} 单"
        if failed:
            msg += f"，失败 {len(failed)} 单"
        return {
            "ok": len(failed) == 0,
            "deleted": deleted,
            "failed": failed,
            "deleted_count": len(deleted),
            "failed_count": len(failed),
            "message": msg,
        }
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/sales-orders/{so_id}/submit-finance")
def api_so_submit_finance(
    so_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_sales_write)
):
    """草稿 → 待财务审核。"""
    try:
        who = (principal.display_name or principal.username or "").strip()
        submit_so_for_finance(db, so_id, user=who)
        db.commit()
        so, lines = get_sales_order(db, so_id)
        return sales_order_to_dict(so, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


class SoWithdrawFinanceIn(BaseModel):
    remark: str = ""


@router.post("/sales-orders/{so_id}/withdraw-finance")
def api_so_withdraw_finance(
    so_id: int,
    body: SoWithdrawFinanceIn = SoWithdrawFinanceIn(),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_sales_write),
):
    """业务撤回提审：待财务审核 → 草稿，可改后再提交。"""
    try:
        who = (principal.display_name or principal.username or "").strip()
        note = (body.remark or "").strip() or "业务撤回提审"
        finance_reject_so(db, so_id, user=who, remark=note)
        db.commit()
        so, lines = get_sales_order(db, so_id)
        return sales_order_to_dict(so, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.patch("/sales-orders/{so_id}/remark")
def api_so_remark(
    so_id: int,
    body: SoRemarkIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_sales_write),
):
    """录单确认节点改备注（不要求整单仍为草稿）。"""
    try:
        who = (principal.display_name or principal.username or "").strip()
        update_so_remark(db, so_id, body.remark or "", user=who)
        db.commit()
        so, lines = get_sales_order(db, so_id)
        return sales_order_to_dict(so, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/sales-orders/{so_id}/status")
def api_so_status(
    so_id: int, body: StatusIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_sales)
):
    target = (body.status or "").strip()
    if target == "confirmed" and not principal.can_eng_confirm_order:
        raise HTTPException(status_code=403, detail="订单须由工程在「工程 → 订单核对」核对 BOM、资料和过站工序后确认")
    if target == "pending_eng" and not principal.is_finance and not principal.can_eng_confirm_order:
        raise HTTPException(status_code=403, detail="财务审核请走「财务 → 订单确认」")
    try:
        set_sales_order_status(db, so_id, body.status, user=principal.username)
        db.commit()
        so, lines = get_sales_order(db, so_id)
        return sales_order_to_dict(so, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/sales-orders/{so_id}/approve")
def api_so_approve(so_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_sales)):
    """待工程核对→已确认：仅工程岗位；业务请走「工程 → 订单核对」。"""
    if not principal.can_eng_confirm_order:
        raise HTTPException(status_code=403, detail="订单须由工程在「工程 → 订单核对」核对 BOM、资料和过站工序后确认")
    try:
        set_sales_order_status(db, so_id, "confirmed", user=principal.username)
        db.commit()
        so, lines = get_sales_order(db, so_id)
        return sales_order_to_dict(so, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/sales-orders/{so_id}/reverse")
def api_so_reverse(so_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_sales_unaudit)):
    """反审销售订单（已确认/计划中→草稿）。"""
    try:
        set_sales_order_status(db, so_id, "draft", user=principal.username)
        db.commit()
        so, lines = get_sales_order(db, so_id)
        return sales_order_to_dict(so, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/sales-orders/{so_id}/lines/{line_id}/bind-bom")
def api_bind_so_bom(
    so_id: int,
    line_id: int,
    body: BindBomIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_sales),
):
    try:
        ln = bind_sales_line_bom(db, so_id, line_id, body.bom_model_id)
        db.commit()
        return sales_line_to_dict(ln)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/sales-orders/{so_id}/flow-chain")
def api_flow_chain(so_id: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_flow)):
    try:
        # 打开流程只读，不 commit，避免与列表/智能提醒抢 SQLite 写锁
        return get_flow_chain(db, so_id, mutate=False)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/sales-orders/{so_id}/kitting")
def api_so_kitting(so_id: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_flow)):
    try:
        get_sales_order(db, so_id)
        return compute_so_kitting(db, so_id, include_lines=True)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


class PushIn(BaseModel):
    plan_id: Optional[int] = None
    issue_id: Optional[int] = None
    delivery_id: Optional[int] = None
    supplier_name: str = ""
    process_steps: Optional[dict] = None


@router.post("/sales-orders/{so_id}/push/{step}")
def api_flow_push(
    so_id: int,
    step: str,
    body: PushIn = PushIn(),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_flow),
):
    try:
        out = push_flow_step(
            db,
            so_id,
            step,
            user=(principal.display_name or principal.username or "").strip(),
            plan_id=body.plan_id,
            issue_id=body.issue_id,
            delivery_id=body.delivery_id,
            supplier_name=body.supplier_name or "",
            process_steps=body.process_steps,
        )
        db.commit()
        return out
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


class SoLineProcessIn(BaseModel):
    """订单进度/流程：按销售明细行改工序（只改提交的行）。"""

    line_process_steps: dict[str, dict] = Field(default_factory=dict)


@router.post("/sales-orders/{so_id}/line-processes")
def api_so_line_processes(
    so_id: int,
    body: SoLineProcessIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_flow),
):
    """按料号改工序；执行中不改整单扫码路线。"""
    from so_eng_process_service import update_so_line_processes

    user = (principal.display_name or principal.username or "").strip()
    try:
        data = update_so_line_processes(db, so_id, body.line_process_steps or {}, user=user)
        db.commit()
        return data
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/sales-orders/from-srm")
def api_from_srm(
    body: FromSrmIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_sales_add)
):
    try:
        so = create_sales_order_from_srm(
            db,
            line_key=body.line_key,
            purchase_no=body.purchase_no,
            order_category=body.order_category,
            user=principal.username,
        )
        db.commit()
        so, lines = get_sales_order(db, so.id)
        return sales_order_to_dict(so, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


# —— 打样订单 ——


@router.get("/sample-orders")
def api_list_sample(
    q: str = Query(""),
    status: str = Query(""),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_sales),
):
    return {"items": [sample_order_to_dict(r) for r in list_sample_orders(db, q=q, status=status)]}


@router.get("/sample-orders/{sid}")
def api_get_sample(sid: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_sales)):
    try:
        return sample_order_to_dict(get_sample_order(db, sid))
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.put("/sample-orders/{sid}")
def api_update_sample(
    sid: int, body: SampleOrderPatch, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_sales_write)
):
    try:
        row = update_sample_order(db, sid, _dump(body), user=principal.username)
        db.commit()
        return sample_order_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/sample-orders/{sid}/status")
def api_sample_status(
    sid: int, body: StatusIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_sales_write)
):
    try:
        row = set_sample_order_status(db, sid, body.status, user=principal.username)
        db.commit()
        return sample_order_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/sample-orders/{sid}/bind-bom")
def api_sample_bind(
    sid: int, body: BindBomIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_sales_write)
):
    try:
        row = bind_sample_bom(db, sid, body.bom_model_id)
        db.commit()
        return sample_order_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/sample-orders/{sid}/to-sales-order")
def api_sample_to_so(
    sid: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_sales_write)
):
    try:
        so = sample_to_sales_order(db, sid, user=principal.username)
        db.commit()
        so, lines = get_sales_order(db, so.id)
        return sales_order_to_dict(so, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


# —— 备货单 ——


@router.get("/stock-orders")
def api_list_stock(
    q: str = Query(""),
    status: str = Query(""),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_sales),
):
    items = []
    for r in list_stock_orders(db, q=q, status=status):
        _, lines = get_stock_order(db, r.id)
        items.append(stock_order_to_dict(r, lines))
    return {"items": items}


@router.post("/stock-orders")
def api_create_stock(
    body: StockOrderIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_sales_write)
):
    try:
        data = body.model_dump() if hasattr(body, "model_dump") else body.dict()
        row = create_stock_order(db, data, user=principal.username)
        db.commit()
        row, lines = get_stock_order(db, row.id)
        return stock_order_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/stock-orders/{sid}")
def api_get_stock(sid: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_sales)):
    try:
        row, lines = get_stock_order(db, sid)
        return stock_order_to_dict(row, lines)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.put("/stock-orders/{sid}")
def api_update_stock(
    sid: int, body: StockOrderIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_sales_write)
):
    try:
        data = body.model_dump() if hasattr(body, "model_dump") else body.dict()
        update_stock_order(db, sid, data, user=principal.username)
        db.commit()
        row, lines = get_stock_order(db, sid)
        return stock_order_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/stock-orders/{sid}/status")
def api_stock_status(
    sid: int, body: StatusIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_sales_write)
):
    try:
        set_stock_order_status(db, sid, body.status, user=principal.username)
        db.commit()
        row, lines = get_stock_order(db, sid)
        return stock_order_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e
