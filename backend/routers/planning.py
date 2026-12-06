"""计划中枢 API：MRP / 三类计划 / 预告 / 库存预警 / PMC"""
from __future__ import annotations

from typing import Optional

from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from models import CustomerForecastLine, PurchaseForecastLine
from planning_service import (
    create_customer_forecast,
    create_production_from_pre,
    create_production_from_so,
    create_purchase_forecast,
    preview_production_from_so,
    customer_forecast_to_dict,
    enrich_production_plans_with_sales,
    generate_mrp,
    get_outsource_plan,
    get_production_plan,
    get_purchase_plan,
    heal_empty_production_plans,
    list_customer_forecasts,
    list_mc_kitting_preview,
    list_mrp_runs,
    list_outsource_plans,
    list_production_plans,
    list_purchase_forecasts,
    list_purchase_plans,
    mrp_run_to_dict,
    outsource_plan_to_dict,
    pmc_board,
    pmc_urge,
    preview_mrp,
    production_plan_to_dict,
    purchase_forecast_to_dict,
    purchase_plan_to_dict,
    delete_purchase_plan,
    run_mc_kitting,
    set_customer_forecast_status,
    set_outsource_plan_status,
    set_production_plan_status,
    set_purchase_forecast_status,
    set_purchase_plan_status,
    stock_warnings,
)
from page_action_registry import KIT_WRITE_PAGES
from system_auth import AuthPrincipal, deny_unless_action, deny_unless_any_page, require_system_auth

router = APIRouter(
    prefix="/api/planning",
    tags=["planning"],
    dependencies=[Depends(require_system_auth)],
)

PLAN_ROLES = frozenset({"admin", "pmc", "planner", "sales", "purchasing", "production"})
# BOM 挂在 /api/planning/boms，但菜单在工程「BOM 导入/清单」；工程角色无计划页时仍应可导入
BOM_ROLES = frozenset({"admin", "pmc", "planner", "engineering", "eng_importer", "sales", "purchasing"})
BOM_PAGES = (
    "info-bom",
    "info-bom-import",
    "prd-plan",
    "prd-kit",
    "prd-purchase-plan",
    "plan-home",
)


def require_plan(principal: AuthPrincipal = Depends(require_system_auth)) -> AuthPrincipal:
    name = (principal.username or "").strip().lower()
    if (
        principal.role in PLAN_ROLES
        or name in {"wgq", "dx001"}
        or principal.has_page("prd-plan", "prd-kit", "prd-purchase-plan", "plan-home")
    ):
        return principal
    raise HTTPException(status_code=403, detail="无计划模块权限")


def require_bom(principal: AuthPrincipal = Depends(require_system_auth)) -> AuthPrincipal:
    """BOM 读写：计划角色，或工程/BOM 菜单页（避免工程导入被计划闸误拦）。"""
    name = (principal.username or "").strip().lower()
    if (
        principal.role in BOM_ROLES
        or principal.role in PLAN_ROLES
        or name in {"wgq", "dx001"}
        or principal.has_page(*BOM_PAGES)
    ):
        return principal
    raise HTTPException(status_code=403, detail="无 BOM 权限")


class MrpIn(BaseModel):
    so_ids: list[int] = Field(default_factory=list)
    stock_ids: list[int] = Field(default_factory=list)
    include_forecasts: bool = False
    advance_status: bool = True


class StatusIn(BaseModel):
    status: str


class ForecastLineIn(BaseModel):
    material_code: str = ""
    material_name: str = ""
    qty: float = 0
    unit: str = "PCS"
    due_date: str = ""
    bom_model_id: Optional[int] = None
    remark: str = ""


class CustomerForecastIn(BaseModel):
    customer_id: Optional[int] = None
    customer_name: str = ""
    remark: str = ""
    lines: list[ForecastLineIn] = Field(default_factory=list)


class PurchaseForecastIn(BaseModel):
    supplier_name: str = ""
    remark: str = ""
    lines: list[ForecastLineIn] = Field(default_factory=list)


class McKittingIn(BaseModel):
    so_ids: list[int] = Field(default_factory=list)
    # 销售订单行 id：有值则只算勾选/本行机型，不整单展开
    so_line_ids: list[int] = Field(default_factory=list)
    q: str = ""


class McKittingLockIn(BaseModel):
    so_id: int
    # 锁帐前抽屉里的运算结果（落库快照；已锁后按此展示，不实时重算）
    kit_snapshot: Optional[dict] = None
    # 成品行占库先后 + 本次锁料范围（销售单行 id；有值只锁这些机型）
    line_priority: list[int] = Field(default_factory=list)
    # 解锁时可选：只释放覆盖这些机型行的锁单
    so_line_ids: list[int] = Field(default_factory=list)


@router.get("/mc-kitting/preview")
def api_mc_kitting_preview(
    q: str = "",
    so_id: Optional[int] = None,
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_plan),
):
    """轻量列表：不展开 BOM。打开齐套页应调此接口。"""
    try:
        ids = [so_id] if so_id else None
        return list_mc_kitting_preview(db, so_ids=ids, q=q or "")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/mc-kitting/run")
def api_mc_kitting_run(body: McKittingIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_plan)):
    deny_unless_any_page(principal, KIT_WRITE_PAGES, "edit", "add")
    try:
        return run_mc_kitting(
            db,
            so_ids=body.so_ids or None,
            so_line_ids=body.so_line_ids or None,
            q=body.q or "",
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/mc-kitting/run")
def api_mc_kitting_run_get(
    q: str = "",
    so_id: Optional[int] = None,
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_plan),
):
    """GET 仅轻量预览（兼容旧调用）；全量运算请 POST /mc-kitting/run。"""
    try:
        ids = [so_id] if so_id else None
        return list_mc_kitting_preview(db, so_ids=ids, q=q or "")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/mc-kitting/lock")
def api_mc_kitting_lock(
    body: McKittingLockIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_plan),
):
    """齐套运算后：锁帐占库（locked_qty），领料时再出库。

    本批机型若已锁且齐套：同事务自动生成对应排产计划草稿。
    """
    deny_unless_any_page(principal, KIT_WRITE_PAGES, "edit", "audit")
    from mc_kitting_lock import lock_and_deduct_so_materials

    op = principal.display_name or principal.username or ""
    try:
        result = lock_and_deduct_so_materials(
            db,
            int(body.so_id),
            op,
            kit_snapshot=body.kit_snapshot,
            line_priority=list(body.line_priority or []),
            so_line_ids=list(body.so_line_ids or []),
        )
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    db.commit()
    return result


@router.get("/mc-kitting/locked/{so_id}")
def api_mc_kitting_locked_view(
    so_id: int,
    so_line_ids: str = "",
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_plan),
):
    """已锁帐订单：返回锁帐前齐套快照（无快照则仅状态）。未锁返回 null。

    so_line_ids：逗号分隔销售订单行 id，有值则只看这些机型行的锁单。
    """
    from mc_kitting_lock import locked_kit_view

    line_ids: list[int] = []
    for part in (so_line_ids or "").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            lid = int(part)
        except Exception:
            continue
        if lid > 0:
            line_ids.append(lid)
    return locked_kit_view(db, int(so_id), so_line_ids=line_ids or None)


@router.post("/mc-kitting/unlock")
def api_mc_kitting_unlock(
    body: McKittingLockIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_plan),
):
    """解锁：释放锁帐占用；旧扣账单则退料还账。可按 so_line_ids 只解机型行。"""
    deny_unless_any_page(principal, KIT_WRITE_PAGES, "unaudit", "edit")
    from mc_kitting_lock import unlock_and_restore_so_materials

    try:
        result = unlock_and_restore_so_materials(
            db,
            int(body.so_id),
            principal.display_name or principal.username or "",
            so_line_ids=list(body.so_line_ids or body.line_priority or []),
        )
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    db.commit()
    return result


@router.post("/mrp/preview")
def api_mrp_preview(body: MrpIn, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_plan)):
    if not (body.so_ids or body.stock_ids):
        raise HTTPException(status_code=400, detail="请至少选择一张销售订单或备货单后再跑 MRP")
    try:
        return preview_mrp(
            db,
            so_ids=body.so_ids or None,
            stock_ids=body.stock_ids or None,
            include_forecasts=body.include_forecasts,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/mrp/generate")
def api_mrp_generate(
    body: MrpIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_plan)
):
    deny_unless_action(principal, "prd-purchase-plan", "add", "edit")
    if not (body.so_ids or body.stock_ids):
        raise HTTPException(status_code=400, detail="请至少选择一张销售订单或备货单后再跑 MRP")
    try:
        result = generate_mrp(
            db,
            so_ids=body.so_ids or None,
            stock_ids=body.stock_ids or None,
            include_forecasts=body.include_forecasts,
            advance_status=body.advance_status,
            user=principal.username,
        )
        db.commit()
        return result
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/mrp/runs")
def api_mrp_runs(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_plan)):
    return {"items": [mrp_run_to_dict(r) for r in list_mrp_runs(db)]}


@router.get("/stock-warnings")
def api_stock_warnings(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_plan)):
    return {"items": stock_warnings(db)}


@router.get("/pmc-board")
def api_pmc_board(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_plan)):
    return {"items": pmc_board(db)}


class UrgeIn(BaseModel):
    note: str = ""


@router.post("/pmc-board/{so_id}/urge")
def api_pmc_urge(
    so_id: int,
    body: UrgeIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_plan),
):
    deny_unless_action(principal, "plan-pmc-pool", "edit")
    try:
        out = pmc_urge(db, so_id, user=principal.username or "", note=body.note or "")
        db.commit()
        return out
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


# —— 采购计划 ——


@router.get("/purchase-plans")
def api_list_pur(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_plan)):
    items = []
    for r in list_purchase_plans(db):
        _, lines = get_purchase_plan(db, r.id)
        items.append(purchase_plan_to_dict(r, lines))
    return {"items": items}


@router.get("/purchase-plans/{pid}")
def api_get_pur(pid: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_plan)):
    try:
        row, lines = get_purchase_plan(db, pid)
        return purchase_plan_to_dict(row, lines)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/purchase-plans/{pid}/status")
def api_pur_status(
    pid: int, body: StatusIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_plan)
):
    st = (body.status or "").strip().lower()
    if st in {"approved", "approve", "audited", "audit"}:
        deny_unless_action(principal, "prd-purchase-plan", "audit")
    elif st in {"draft", "reversed", "unaudit", "cancel", "cancelled", "void"}:
        deny_unless_action(principal, "prd-purchase-plan", "unaudit")
    else:
        deny_unless_action(principal, "prd-purchase-plan", "edit")
    try:
        set_purchase_plan_status(db, pid, body.status)
        db.commit()
        row, lines = get_purchase_plan(db, pid)
        return purchase_plan_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


class PurchaseLinePatchIn(BaseModel):
    id: int
    supply_source: Optional[str] = None
    promise_date: Optional[str] = None
    due_date: Optional[str] = None
    remark: Optional[str] = None


class PurchaseLinesIn(BaseModel):
    lines: list[PurchaseLinePatchIn] = Field(default_factory=list)


@router.put("/purchase-plans/{pid}/lines")
def api_pur_lines(
    pid: int, body: PurchaseLinesIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_plan)
):
    deny_unless_action(principal, "prd-purchase-plan", "edit")
    from planning_service import update_purchase_plan_lines

    try:
        update_purchase_plan_lines(db, pid, [x.model_dump(exclude_none=True) for x in body.lines])
        db.commit()
        row, lines = get_purchase_plan(db, pid)
        return purchase_plan_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


class FromPreIn(BaseModel):
    pre_plan_id: Optional[int] = None
    pre_plan_no: str = ""
    remark: str = ""


class FromSoLineIn(BaseModel):
    material_code: str = ""
    qty: Optional[float] = None


class FromSoIn(BaseModel):
    so_id: Optional[int] = None
    so_no: str = ""
    remark: str = ""
    lines: list[FromSoLineIn] = Field(default_factory=list)


# —— 排产计划 ——


@router.get("/production-plans")
def api_list_prod(
    so_no: str = "",
    heal: bool = Query(False, description="true=清理空表头；默认跳过以加快首屏"),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_plan),
):
    # 销售单删后留下的无明细空表头 → 作废；默认不跑，点刷新可传 heal=1
    if heal:
        heal_empty_production_plans(db)
    from list_batch import batch_by_fk
    from models import ProductionPlanLine

    rows = list_production_plans(db, so_no=so_no)
    by = batch_by_fk(
        db,
        ProductionPlanLine,
        "plan_id",
        [int(r.id) for r in rows],
        order_cols=(ProductionPlanLine.sort_order, ProductionPlanLine.id),
    )
    items = [production_plan_to_dict(r, by.get(int(r.id), [])) for r in rows]
    out = enrich_production_plans_with_sales(db, items)
    if heal:
        try:
            db.commit()
        except Exception:
            db.rollback()
    return {"items": out}


@router.post("/production-plans/from-pre")
def api_prod_from_pre(
    body: FromPreIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_plan),
):
    deny_unless_action(principal, "prd-plan", "add")
    from models import PreProductionPlan

    try:
        pid = body.pre_plan_id
        if not pid and body.pre_plan_no.strip():
            pre = (
                db.query(PreProductionPlan)
                .filter(PreProductionPlan.plan_no == body.pre_plan_no.strip())
                .first()
            )
            if not pre:
                raise ValueError(f"预生产计划不存在: {body.pre_plan_no}")
            pid = pre.id
        if not pid:
            raise ValueError("请指定 pre_plan_id 或 pre_plan_no")
        row = create_production_from_pre(db, int(pid), user=principal.username, remark=body.remark)
        db.commit()
        row, lines = get_production_plan(db, row.id)
        return production_plan_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/production-plans/from-so/preview")
def api_prod_from_so_preview(
    so_id: Optional[int] = None,
    so_no: str = "",
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_plan),
):
    """分批再建计划：预览订单剩余可计划数量。"""
    try:
        return preview_production_from_so(db, so_id=so_id, so_no=so_no)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/production-plans/from-so")
def api_prod_from_so(
    body: FromSoIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_plan),
):
    """分批再建一张排产计划（人工指定本次数量，默认=剩余可计划）。"""
    deny_unless_action(principal, "prd-plan", "add")
    try:
        line_payload = None
        if body.lines:
            line_payload = [x.model_dump() if hasattr(x, "model_dump") else x.dict() for x in body.lines]
        row = create_production_from_so(
            db,
            so_id=body.so_id,
            so_no=body.so_no or "",
            lines=line_payload,
            user=principal.username,
            remark=body.remark or "",
        )
        db.commit()
        row, lines = get_production_plan(db, row.id)
        return production_plan_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/production-plans/{pid}")
def api_get_prod(pid: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_plan)):
    try:
        row, lines = get_production_plan(db, pid)
        item = production_plan_to_dict(row, lines)
        return enrich_production_plans_with_sales(db, [item])[0]
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/production-plans/{pid}/status")
def api_prod_status(
    pid: int, body: StatusIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_plan)
):
    st = (body.status or "").strip().lower()
    if st in {"confirmed", "approved", "audited"}:
        deny_unless_action(principal, "prd-plan", "audit")
    elif st in {"draft", "reversed"}:
        deny_unless_action(principal, "prd-plan", "unaudit")
    else:
        deny_unless_action(principal, "prd-plan", "edit")
    try:
        set_production_plan_status(db, pid, body.status)
        db.commit()
        row, lines = get_production_plan(db, pid)
        return production_plan_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


# —— 委外计划 ——


@router.get("/outsource-plans")
def api_list_outs(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_plan)):
    items = []
    for r in list_outsource_plans(db):
        _, lines = get_outsource_plan(db, r.id)
        items.append(outsource_plan_to_dict(r, lines))
    return {"items": items}


@router.get("/outsource-plans/{pid}")
def api_get_outs(pid: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_plan)):
    try:
        row, lines = get_outsource_plan(db, pid)
        return outsource_plan_to_dict(row, lines)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/outsource-plans/{pid}/status")
def api_outs_status(
    pid: int, body: StatusIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_plan)
):
    st = (body.status or "").strip().lower()
    if st in {"approved", "approve", "audited", "audit"}:
        deny_unless_action(principal, "plan-outsource", "audit")
    elif st in {"draft", "reversed", "unaudit", "cancel", "cancelled", "void"}:
        deny_unless_action(principal, "plan-outsource", "unaudit")
    else:
        deny_unless_action(principal, "plan-outsource", "edit")
    try:
        set_outsource_plan_status(db, pid, body.status)
        db.commit()
        row, lines = get_outsource_plan(db, pid)
        return outsource_plan_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


# —— 预告 ——


@router.get("/customer-forecasts")
def api_list_cf(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_plan)):
    items = []
    for r in list_customer_forecasts(db):
        lines = (
            db.query(CustomerForecastLine)
            .filter(CustomerForecastLine.forecast_id == r.id)
            .order_by(CustomerForecastLine.sort_order)
            .all()
        )
        items.append(customer_forecast_to_dict(r, lines))
    return {"items": items}


@router.post("/customer-forecasts")
def api_create_cf(
    body: CustomerForecastIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_plan)
):
    try:
        data = body.model_dump() if hasattr(body, "model_dump") else body.dict()
        row = create_customer_forecast(db, data, user=principal.username)
        db.commit()
        lines = db.query(CustomerForecastLine).filter(CustomerForecastLine.forecast_id == row.id).all()
        return customer_forecast_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/customer-forecasts/{fid}/status")
def api_cf_status(
    fid: int, body: StatusIn, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_plan)
):
    try:
        row = set_customer_forecast_status(db, fid, body.status)
        db.commit()
        lines = db.query(CustomerForecastLine).filter(CustomerForecastLine.forecast_id == row.id).all()
        return customer_forecast_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/purchase-forecasts")
def api_list_pf(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_plan)):
    items = []
    for r in list_purchase_forecasts(db):
        lines = (
            db.query(PurchaseForecastLine)
            .filter(PurchaseForecastLine.forecast_id == r.id)
            .order_by(PurchaseForecastLine.sort_order)
            .all()
        )
        items.append(purchase_forecast_to_dict(r, lines))
    return {"items": items}


@router.post("/purchase-forecasts")
def api_create_pf(
    body: PurchaseForecastIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_plan)
):
    try:
        data = body.model_dump() if hasattr(body, "model_dump") else body.dict()
        row = create_purchase_forecast(db, data, user=principal.username)
        db.commit()
        lines = db.query(PurchaseForecastLine).filter(PurchaseForecastLine.forecast_id == row.id).all()
        return purchase_forecast_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/purchase-forecasts/{fid}/status")
def api_pf_status(
    fid: int, body: StatusIn, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_plan)
):
    try:
        row = set_purchase_forecast_status(db, fid, body.status)
        db.commit()
        lines = db.query(PurchaseForecastLine).filter(PurchaseForecastLine.forecast_id == row.id).all()
        return purchase_forecast_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


# —— 工程 BOM（流程图：销售/MRP 用，不走旧 SRM 客户工作台）——

from bom_erp_service import (  # noqa: E402
    bom_to_dict,
    create_bom,
    deactivate_bom,
    delete_bom,
    enrich_bom_dicts,
    get_bom,
    import_bom_from_excel,
    list_boms,
    preview_bom_import,
    update_bom,
)


class BomLineIn(BaseModel):
    seq: str = ""
    material_code: str = ""
    material_name: str = ""
    spec: str = ""
    unit: str = "PCS"
    qty_per: float = 1
    position: str = ""
    process: str = ""
    remark: str = ""
    sort_order: int = 0


class BomIn(BaseModel):
    internal_code: str = "ERP"
    customer_id: str = "internal"
    customer_name: str = ""
    model_code: str = ""
    model_name: str = ""
    model_spec: str = ""
    purchase_no: str = ""
    folder_name: Optional[str] = None
    source_file: Optional[str] = None
    remark: str = ""
    is_active: Optional[bool] = None
    lines: list[BomLineIn] = Field(default_factory=list)


@router.get("/boms")
def api_list_boms(
    q: str = "",
    bom_kind: str = Query(""),
    active_only: bool = Query(True),
    limit: int = Query(300, ge=1, le=5000),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_bom),
):
    rows = list_boms(db, q=q, active_only=active_only, bom_kind=bom_kind, limit=limit)
    items = enrich_bom_dicts(db, [bom_to_dict(r) for r in rows])
    return {"total": len(items), "items": items}


@router.post("/boms/sync")
def api_sync_boms_from_kgw(
    with_details: bool = Query(True, description="是否拉 BOM 明细"),
    max_pages: int = Query(0, ge=0, description="0=全部页"),
    _: AuthPrincipal = Depends(require_bom),
):
    """手动从库管王同步 BOM：立即返回 job_id，后台跑完可轮询进度。"""
    from kgw_bom_sync_jobs import start_bom_sync_job

    job = start_bom_sync_job(with_details=bool(with_details), max_pages=int(max_pages or 0))
    return {
        "ok": True,
        "async": True,
        "job_id": job.get("job_id"),
        "status": job.get("status") or "running",
        "message": job.get("message") or "BOM 同步已启动",
        "boms": job.get("boms"),
        "backfill": job.get("backfill"),
    }


@router.get("/boms/sync/jobs/{job_id}")
def api_bom_sync_job_status(
    job_id: str,
    _: AuthPrincipal = Depends(require_bom),
):
    from kgw_bom_sync_jobs import get_job

    job = get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="同步任务不存在或已过期")
    return job


class BomGuessProcessLineIn(BaseModel):
    material_code: str = ""
    material_name: str = ""
    spec: str = ""
    position: str = ""
    process: str = ""


class BomGuessProcessIn(BaseModel):
    """按品名/规格推断工序；only_empty=true 时已有工序的行原样返回。"""
    only_empty: bool = True
    lines: list[BomGuessProcessLineIn] = Field(default_factory=list)


@router.post("/boms/guess-process")
def api_guess_bom_process(
    body: BomGuessProcessIn,
    _: AuthPrincipal = Depends(require_bom),
):
    """BOM 明细智能填工序：与发料/贴装分类同一套品名规格规则。"""
    from mount_type import classify_mount_type, infer_mount_from_refdes

    items: list[dict] = []
    for i, ln in enumerate(body.lines or []):
        cur = (ln.process or "").strip()
        if body.only_empty and cur:
            items.append({"index": i, "process": cur, "filled": False})
            continue
        guessed = classify_mount_type(
            process="",
            material_name=ln.material_name,
            spec=ln.spec,
        )
        if not guessed:
            guessed = infer_mount_from_refdes(ln.position) or ""
        if not guessed:
            guessed = "N/A"
        items.append({"index": i, "process": guessed, "filled": True})
    return {"total": len(items), "filled": sum(1 for x in items if x.get("filled")), "items": items}


@router.post("/boms/reclassify-kinds")
def api_reclassify_bom_kinds(
    force: bool = Query(False),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_bom),
):
    """按名称/版本/明细回填单板/组装分类。"""
    from bom_kind_infer import backfill_bom_kinds

    try:
        out = backfill_bom_kinds(db, force=force)
        db.commit()
        return out
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/boms/import-template")
def api_bom_import_template(kind: str = Query("board"), _: AuthPrincipal = Depends(require_bom)):
    from bom_smart_import import build_template

    k = "assembly" if (kind or "").strip() == "assembly" else "board"
    data = build_template(k)
    name = "组装BOM导入模板.xlsx" if k == "assembly" else "单板BOM导入模板.xlsx"
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"},
    )


@router.get("/boms/sales-orders")
def api_bom_link_sales_orders(
    q: str = Query(""),
    order_category: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_bom),
):
    """BOM 导入关联销售单：走 BOM 权限（工程可搜），不要求销售模块查看权。

    须声明在 /boms/{bom_id} 之前，否则 sales-orders 会被当成 bom_id 触发 422。
    有关键词且按类别搜不到时，放宽类别再搜一次，避免错分类单关联不上。
    """
    from sales_service import list_sales_orders_page, normalize_so_category

    offset = (page - 1) * page_size
    cat = normalize_so_category(order_category, default="") if (order_category or "").strip() else ""
    items, total = list_sales_orders_page(
        db,
        q=q or "",
        order_category=cat,
        limit=page_size,
        offset=offset,
    )
    if (q or "").strip() and total == 0 and cat:
        items, total = list_sales_orders_page(
            db,
            q=q or "",
            order_category="",
            limit=page_size,
            offset=offset,
        )
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.get("/boms/{bom_id}")
def api_get_bom(bom_id: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_bom)):
    try:
        bom, lines = get_bom(db, bom_id)
        return enrich_bom_dicts(db, [bom_to_dict(bom, lines)])[0]
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/boms")
def api_create_bom(body: BomIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_bom)):
    deny_unless_action(principal, "info-bom", "add")
    try:
        data = body.model_dump() if hasattr(body, "model_dump") else body.dict()
        bom = create_bom(db, data, user=principal.username or "")
        db.commit()
        bom, lines = get_bom(db, bom.id)
        return bom_to_dict(bom, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/boms/import-excel/preview")
async def api_preview_bom_excel(
    file: UploadFile = File(...),
    customer_name: str = Form(""),
    column_map: str = Form(""),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_bom),
):
    try:
        content = await file.read()
        return preview_bom_import(
            db,
            content,
            file.filename or "bom.xlsx",
            customer_name=customer_name or "",
            column_map=column_map or "",
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"识别失败: {e}") from e


@router.post("/boms/import-excel")
async def api_import_bom_excel(
    file: UploadFile = File(...),
    purchase_no: str = Form(""),
    model_code: str = Form(""),
    model_name: str = Form(""),
    customer_name: str = Form(""),
    so_id: Optional[int] = Form(None),
    bom_kind: str = Form(""),
    column_map: str = Form(""),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_bom),
):
    """新系统 BOM Excel 导入（不走旧工程客户工作台）。"""
    try:
        content = await file.read()
        result = import_bom_from_excel(
            db,
            content,
            file.filename or "bom.xlsx",
            purchase_no=purchase_no or "",
            model_code=model_code or "",
            model_name=model_name or "",
            customer_name=customer_name or "",
            so_id=so_id,
            bom_kind=bom_kind or "",
            column_map=column_map or "",
            user=principal.username or "",
        )
        db.commit()
        return result
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=f"导入失败: {e}") from e


@router.put("/boms/{bom_id}")
def api_update_bom(
    bom_id: int, body: BomIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_bom)
):
    deny_unless_action(principal, "info-bom", "edit")
    try:
        data = body.model_dump() if hasattr(body, "model_dump") else body.dict()
        update_bom(db, bom_id, data, user=principal.username or "")
        db.commit()
        bom, lines = get_bom(db, bom_id)
        return bom_to_dict(bom, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/boms/{bom_id}/deactivate")
def api_deactivate_bom(bom_id: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_bom)):
    try:
        bom = deactivate_bom(db, bom_id)
        db.commit()
        return bom_to_dict(bom)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.delete("/boms/{bom_id}")
def api_delete_bom(bom_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_bom)):
    deny_unless_action(principal, "info-bom", "delete")
    try:
        result = delete_bom(db, bom_id)
        db.commit()
        return result
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(e)) from e
