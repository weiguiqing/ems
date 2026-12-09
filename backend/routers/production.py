"""生产执行链 API"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from process_station_service import (
    board_rows,
    create_station_record,
    list_station_board,
    list_station_records,
    record_to_dict,
    station_options,
    trace_order,
)
from production_service import (
    approve_fg,
    approve_material_doc,
    barcode_to_dict,
    confirm_material_doc,
    dept_receive_material_doc,
    dept_unreceive_material_doc,
    post_material_doc,
    preview_one_click_transfer,
    receive_material_doc,
    create_fg_from_qa,
    create_material_doc,
    create_mo,
    create_mo_from_plan,
    create_qa_from_mo,
    fg_to_dict,
    get_fg,
    get_material_doc,
    get_mo,
    get_qa,
    judge_qa,
    preview_mo_from_plan,
    list_barcodes,
    list_fg,
    list_fg_ready,
    create_fg_from_scan,
    list_material_docs,
    ensure_open_issue_plans,
    list_mos,
    list_qas,
    material_doc_to_dict,
    fill_issue_line_profiles,
    attach_next_station,
    attach_mo_components,
    mo_pick_preview,
    mo_to_dict,
    mo_work_line_board,
    pmc_mo_board,
    post_fg,
    qa_to_dict,
    register_barcode,
    reverse_fg,
    reverse_material_doc,
    set_mo_status,
    void_material_doc,
)
from dispatch_service import (
    confirm_dispatch,
    create_dispatch_from_plan,
    dispatch_to_dict,
    get_dispatch,
    list_dispatches,
)
from system_auth import AuthPrincipal, deny_unless_action, require_system_auth

router = APIRouter(
    prefix="/api/production",
    tags=["production"],
    dependencies=[Depends(require_system_auth)],
)

PROD_ROLES = frozenset({"admin", "production", "pmc", "planner", "quality", "warehouse"})
PROD_PAGES = frozenset(
    {
        "prd-pick",
        "prd-process",
        "prd-order-track",
        "prd-floor",
        "prd-battlefield",
        "prd-in",
        "prd-plan",
        "prd-smt-board",
        "so-flow",
        "production-daily",
        "pda",
    }
)


def require_prod(principal: AuthPrincipal = Depends(require_system_auth)) -> AuthPrincipal:
    name = (principal.username or "").strip().lower()
    if principal.role in PROD_ROLES or name in {"wgq", "dx001"} or principal.has_page(*PROD_PAGES):
        return principal
    raise HTTPException(status_code=403, detail="无生产模块权限")


class MoIn(BaseModel):
    material_code: str = ""
    material_name: str = ""
    qty: float = 0
    unit: str = "PCS"
    due_date: str = ""
    bom_model_id: Optional[int] = None
    source_so_id: Optional[int] = None
    source_so_no: str = ""
    stock_owner: str = "internal"
    remark: str = ""


class StatusIn(BaseModel):
    status: str


class FromPlanLineIn(BaseModel):
    plan_line_id: int
    qty: float = 0
    work_line: str = ""
    work_line_smt: str = ""
    work_line_dip: str = ""
    work_team: str = ""


class FromPlanIn(BaseModel):
    line_id: Optional[int] = None
    work_line: str = ""
    work_line_smt: str = ""
    work_line_dip: str = ""
    work_team: str = ""
    lines: list[FromPlanLineIn] = Field(default_factory=list)

class BarcodeIn(BaseModel):
    barcode: str
    remark: str = ""


class MaterialLineIn(BaseModel):
    material_code: str = ""
    material_name: str = ""
    qty: float = 0
    unit: str = "PCS"
    remark: str = ""


class MaterialDocIn(BaseModel):
    mo_id: int
    kind: str = "issue"
    from_bom: bool = False
    mount_group: str = ""
    remark: str = ""
    lines: list[MaterialLineIn] = Field(default_factory=list)


class ReceiveLineIn(BaseModel):
    id: int
    received_qty: float = 0


class ReceiveMatIn(BaseModel):
    lines: list[ReceiveLineIn] = Field(default_factory=list)


class QaFromMoIn(BaseModel):
    """本批送检数量；不传则按加工单全量。"""
    qty: Optional[float] = None


class JudgeQaIn(BaseModel):
    pass_qty: float = 0
    fail_qty: float = 0
    remark: str = ""


class FgFromQaIn(BaseModel):
    direct_outbound: bool = False


class DispatchFromPlanIn(BaseModel):
    plan_id: Optional[int] = None
    plan_no: str = ""
    work_line: str = ""
    work_team: str = "甲班"
    remark: str = ""


def _dump(m: BaseModel) -> dict[str, Any]:
    return m.model_dump() if hasattr(m, "model_dump") else m.dict()  # type: ignore[attr-defined]


# —— 生产派工 ——


@router.get("/dispatches")
def api_list_dispatch(
    q: str = Query(""),
    so_no: str = Query(""),
    plan_no: str = Query(""),
    status: str = Query(""),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_prod),
):
    items = []
    for r in list_dispatches(db, q=q, so_no=so_no, plan_no=plan_no, status=status):
        _, lines = get_dispatch(db, r.id)
        items.append(dispatch_to_dict(r, lines))
    return {"items": items}


@router.post("/dispatches/from-plan")
def api_dispatch_from_plan(
    body: DispatchFromPlanIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_prod),
):
    deny_unless_action(principal, "prd-process", "add")
    from models import ProductionPlan

    try:
        pid = body.plan_id
        if not pid and body.plan_no.strip():
            plan = db.query(ProductionPlan).filter(ProductionPlan.plan_no == body.plan_no.strip()).first()
            if not plan:
                raise ValueError(f"生产计划不存在: {body.plan_no}")
            pid = plan.id
        if not pid:
            raise ValueError("请指定 plan_id 或 plan_no")
        row = create_dispatch_from_plan(
            db,
            int(pid),
            work_line=body.work_line,
            work_team=body.work_team,
            user=principal.username,
            remark=body.remark,
        )
        db.commit()
        row, lines = get_dispatch(db, row.id)
        return dispatch_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/dispatches/{did}")
def api_get_dispatch(did: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_prod)):
    try:
        row, lines = get_dispatch(db, did)
        return dispatch_to_dict(row, lines)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/dispatches/{did}/confirm")
def api_confirm_dispatch(
    did: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_prod)
):
    deny_unless_action(principal, "prd-process", "audit", "edit")
    try:
        confirm_dispatch(db, did, user=principal.username)
        db.commit()
        row, lines = get_dispatch(db, did)
        return dispatch_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/orders/work-line-board")
def api_mo_work_line_board(
    q: str = Query(""),
    status: str = Query(""),
    so_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_prod),
):
    """加工单按线体数量汇总（MRS SMT/DIP + 未排线）。"""
    return mo_work_line_board(db, so_id=so_id, status=status, q=q)


class WorkLineDeleteIn(BaseModel):
    line_no: str = ""


class WorkLineUpdateIn(BaseModel):
    line_no: str = ""
    line_name: str = ""
    type: str = ""
    new_line_no: str = ""


def _mo_uses_work_line(db: Session, line_no: str) -> bool:
    from models import ProductionOrder
    from sqlalchemy import or_

    key = (line_no or "").strip()
    if not key:
        return False
    return (
        db.query(ProductionOrder.id)
        .filter(
            ProductionOrder.status != "void",
            or_(
                ProductionOrder.work_line_smt == key,
                ProductionOrder.work_line_dip == key,
                ProductionOrder.work_line == key,
            ),
        )
        .first()
        is not None
    )


@router.post("/orders/work-lines/update")
def api_update_work_line(
    body: WorkLineUpdateIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_prod),
):
    """修改线体基本信息（名称/类型；无加工单时可改编号）。"""
    deny_unless_action(principal, "prd-process", "edit")
    from mrs_master_service import update_prod_line

    key = (body.line_no or "").strip()
    if not key or key == "unassigned":
        raise HTTPException(status_code=400, detail="该行不可修改")
    new_no = (body.new_line_no or "").strip()
    if new_no and new_no != key and _mo_uses_work_line(db, key):
        raise HTTPException(status_code=400, detail="该线体仍有加工单，不可改编号；可改名称/类型")
    try:
        row = update_prod_line(
            key,
            line_name=body.line_name,
            type_code=body.type,
            new_line_no=new_no or None,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    # 若改了编号且无在用单：历史 void 单上的旧编号不强制迁移
    return {"ok": True, "item": row}


@router.post("/orders/work-lines/delete")
def api_delete_work_line(
    body: WorkLineDeleteIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_prod),
):
    """删除（停用）线体：有未作废加工单时禁止；未排线不可删。"""
    deny_unless_action(principal, "prd-process", "delete")
    from mrs_master_service import soft_delete_prod_line

    key = (body.line_no or "").strip()
    if not key or key == "unassigned":
        raise HTTPException(status_code=400, detail="该行不可删除")
    if _mo_uses_work_line(db, key):
        raise HTTPException(status_code=400, detail="该线体仍有加工单，请先作废或改排后再删除")
    try:
        row = soft_delete_prod_line(key)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"ok": True, "item": row}


@router.get("/orders")
def api_list_mo(
    q: str = Query(""),
    status: str = Query(""),
    so_id: Optional[int] = Query(None),
    work_line: str = Query("", description="线体编号；unassigned=未排 SMT/DIP"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    limit: int = Query(0, ge=0, le=100, description="兼容旧参：>0 时等同 page_size，且只取第 1 页"),
    include_components: bool = Query(True, description="是否附带 BOM 领料明细"),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_prod),
):
    size = limit if limit > 0 else page_size
    page_n = 1 if limit > 0 else page
    rows, total = list_mos(
        db, q=q, status=status, so_id=so_id, work_line=work_line, page=page_n, page_size=size
    )
    items = [mo_to_dict(r) for r in rows]
    if include_components:
        attach_mo_components(db, items)
    return {
        "items": items,
        "total": total,
        "page": page_n,
        "page_size": size,
        "work_line": work_line or "",
    }


@router.post("/orders")
def api_create_mo(body: MoIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_prod)):
    deny_unless_action(principal, "prd-process", "add")
    try:
        row = create_mo(db, _dump(body), user=principal.username)
        db.commit()
        return mo_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/orders/{mo_id}")
def api_get_mo(mo_id: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_prod)):
    try:
        return mo_to_dict(get_mo(db, mo_id))
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/orders/{mo_id}/fusion")
def api_mo_fusion(mo_id: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_prod)):
    """二合一：料（锁/领）+ 板（过站）+ 库（入库）一条链。"""
    try:
        from mo_fusion_service import fusion_for_mo

        return fusion_for_mo(db, mo_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/orders/{mo_id}/pick-preview")
def api_mo_pick_preview(mo_id: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_prod)):
    """BOM 领料弹窗明细：应领/已领/未领/库存/建议领料。"""
    try:
        return mo_pick_preview(db, mo_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/orders/{mo_id}/status")
def api_mo_status(
    mo_id: int, body: StatusIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_prod)
):
    deny_unless_action(principal, "prd-process", "edit", "audit", "unaudit")
    try:
        row = set_mo_status(db, mo_id, body.status, user=principal.username)
        db.commit()
        return mo_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/orders/from-plan/{plan_id}/preview")
def api_from_plan_preview(
    plan_id: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_prod)
):
    try:
        return preview_mo_from_plan(db, plan_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/orders/from-plan/{plan_id}")
def api_from_plan(
    plan_id: int, body: FromPlanIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_prod)
):
    deny_unless_action(principal, "prd-process", "add")
    try:
        line_payload = None
        if body.lines:
            line_payload = [x.model_dump() if hasattr(x, "model_dump") else x.dict() for x in body.lines]
        rows = create_mo_from_plan(
            db,
            plan_id,
            line_id=body.line_id,
            lines=line_payload,
            work_line=body.work_line or "",
            work_line_smt=body.work_line_smt or "",
            work_line_dip=body.work_line_dip or "",
            work_team=body.work_team or "",
            user=principal.username,
        )
        issue_docs = []
        for r in rows:
            for d in getattr(r, "_synced_issue_docs", None) or []:
                issue_docs.append(material_doc_to_dict(d))
        db.commit()
        return {"items": [mo_to_dict(r) for r in rows], "issue_docs": issue_docs}
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e

@router.post("/orders/{mo_id}/barcodes")
def api_barcode(
    mo_id: int, body: BarcodeIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_prod)
):
    deny_unless_action(principal, "prd-process", "edit", "add")
    try:
        row = register_barcode(db, mo_id, body.barcode, user=principal.username, remark=body.remark)
        db.commit()
        return barcode_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/orders/{mo_id}/barcodes")
def api_list_bc(mo_id: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_prod)):
    return {"items": [barcode_to_dict(r) for r in list_barcodes(db, mo_id)]}


@router.get("/orders/{mo_id}/rule-codes")
def api_mo_rule_codes(
    mo_id: int,
    q: str = Query(""),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_prod),
):
    from process_scan_service import expand_mo_rule_codes

    try:
        data = expand_mo_rule_codes(db, mo_id, q=q)
        db.commit()
        return data
    except ValueError as e:
        db.rollback()
        msg = str(e)
        code = 404 if "不存在" in msg else 400
        raise HTTPException(status_code=code, detail=msg) from e
    except Exception:
        db.rollback()
        raise


@router.post("/materials")
def api_create_mat(
    body: MaterialDocIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_prod)
):
    deny_unless_action(principal, "prd-pick", "add")
    try:
        row = create_material_doc(
            db,
            mo_id=body.mo_id,
            kind=body.kind,
            lines=[_dump(x) for x in body.lines] if body.lines else None,
            from_bom=body.from_bom,
            mount_group=body.mount_group or "",
            user=principal.username,
            remark=body.remark,
        )
        db.commit()
        row, lines = get_material_doc(db, row.id)
        return material_doc_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/materials")
def api_list_mat(
    kind: str = Query(""),
    mo_id: Optional[int] = None,
    ensure: bool = Query(False, description="true=补齐缺失发料草稿；默认只读列表"),
    ensure_full: bool = Query(False, description="true=全量裁行/分批重算（慢）；默认 light"),
    with_lines: bool = Query(False, description="true=附带行明细；默认只行数/料号摘要"),
    include_confirmed: Optional[bool] = Query(None),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_prod),
):
    """发料计划列表。

    默认轻载：不跑全库补单、不逐张拉明细（避免首屏转圈）。
    点「刷新」传 ensure=1 才补齐缺失 SMT/DIP 草稿（light）；明细在打开单据时再拉。
    """
    if ensure:
        try:
            ensure_open_issue_plans(
                db,
                user=principal.username,
                mode="full" if ensure_full else "light",
            )
            db.commit()
        except Exception:
            db.rollback()

    from collections import defaultdict

    from models import ProdMaterialLine
    from sqlalchemy import func

    rows = list_material_docs(
        db,
        kind=kind,
        mo_id=mo_id,
        include_confirmed=include_confirmed,
    )
    doc_ids = [int(r.id) for r in rows]
    line_counts: dict[int, int] = {}
    codes_by_doc: dict[int, list[str]] = defaultdict(list)
    lines_by_doc: dict[int, list] = defaultdict(list)

    if doc_ids:
        for doc_id, cnt in (
            db.query(ProdMaterialLine.doc_id, func.count(ProdMaterialLine.id))
            .filter(ProdMaterialLine.doc_id.in_(doc_ids))
            .group_by(ProdMaterialLine.doc_id)
            .all()
        ):
            line_counts[int(doc_id)] = int(cnt or 0)

        if with_lines:
            for ln in (
                db.query(ProdMaterialLine)
                .filter(ProdMaterialLine.doc_id.in_(doc_ids))
                .order_by(ProdMaterialLine.id.asc())
                .all()
            ):
                lines_by_doc[int(ln.doc_id)].append(ln)
        else:
            # 搜索用料号摘要（不全量展开明细）
            for doc_id, code in (
                db.query(ProdMaterialLine.doc_id, ProdMaterialLine.material_code)
                .filter(ProdMaterialLine.doc_id.in_(doc_ids))
                .all()
            ):
                c = (code or "").strip()
                if not c:
                    continue
                bucket = codes_by_doc[int(doc_id)]
                if c not in bucket and len(bucket) < 80:
                    bucket.append(c)

    items: list[dict[str, Any]] = []
    for r in rows:
        rid = int(r.id)
        if with_lines:
            d = material_doc_to_dict(r, lines_by_doc.get(rid, []), resolve_mo=False)
        else:
            d = material_doc_to_dict(r, None, resolve_mo=False)
            d["lines"] = []
            d["material_codes"] = codes_by_doc.get(rid, [])
        d["line_count"] = line_counts.get(rid, len(d.get("lines") or []))
        # 列表不跑 progress_for_mo（含已入线边时上百工单会卡死超时）；打开单张再算下一工序
        d["next_path"] = ""
        d["next_label"] = ""
        items.append(d)

    fill_issue_line_profiles(db, items)
    try:
        from pmc_beat_service import attach_pmc_beat, sort_items_by_pmc_beat

        attach_pmc_beat(db, items)
        items = sort_items_by_pmc_beat(items)
    except Exception:
        pass
    return {"items": items}


@router.post("/materials/{doc_id}/confirm")
def api_confirm_mat(
    doc_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_prod)
):
    try:
        confirm_material_doc(db, doc_id, user=principal.username)
        db.commit()
        row, lines = get_material_doc(db, doc_id)
        data = material_doc_to_dict(row, lines)
        attach_next_station(db, [data])
        return data
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/materials/{doc_id}/approve")
def api_approve_mat(doc_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_prod)):
    deny_unless_action(principal, "prd-pick", "audit")
    try:
        approve_material_doc(db, doc_id, user=principal.username)
        db.commit()
        row, lines = get_material_doc(db, doc_id)
        data = material_doc_to_dict(row, lines)
        attach_next_station(db, [data])
        return data
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/materials/{doc_id}/reverse")
def api_reverse_mat(doc_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_prod)):
    deny_unless_action(principal, "prd-pick", "unaudit")
    try:
        reverse_material_doc(db, doc_id, user=principal.username)
        db.commit()
        row, lines = get_material_doc(db, doc_id)
        data = material_doc_to_dict(row, lines)
        attach_next_station(db, [data])
        return data
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/materials/{doc_id}/void")
def api_void_mat(doc_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_prod)):
    """作废发料单（删除）。草稿/已审/已发出可删；已入线边须先反审。"""
    deny_unless_action(principal, "prd-pick", "delete")
    try:
        void_material_doc(db, doc_id, user=principal.username)
        db.commit()
        row, lines = get_material_doc(db, doc_id)
        data = material_doc_to_dict(row, lines)
        attach_next_station(db, [data])
        return data
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/materials/{doc_id}/dept-receive")
def api_dept_receive_mat(
    doc_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_prod)
):
    """SMT/DIP/组装从线边仓领出并扣减结存。"""
    if not (
        principal.has_action("prd-line-receive", "edit")
        or principal.has_action("prd-process", "edit")
        or principal.role in ("admin", "pmc", "production", "floor")
    ):
        raise HTTPException(status_code=403, detail="无线边领料权限")
    try:
        dept_receive_material_doc(db, doc_id, user=principal.username)
        db.commit()
        row, lines = get_material_doc(db, doc_id)
        data = material_doc_to_dict(row, lines)
        fill_issue_line_profiles(db, [data])
        attach_next_station(db, [data])
        return data
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/materials/{doc_id}/dept-unreceive")
def api_dept_unreceive_mat(
    doc_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_prod)
):
    """撤销线边领出（回补线边结存）。"""
    if not (
        principal.has_action("prd-line-receive", "edit")
        or principal.has_action("prd-process", "edit")
        or principal.role in ("admin", "pmc", "production", "floor")
    ):
        raise HTTPException(status_code=403, detail="无撤销线边领料权限")
    try:
        dept_unreceive_material_doc(db, doc_id, user=principal.username)
        db.commit()
        row, lines = get_material_doc(db, doc_id)
        data = material_doc_to_dict(row, lines)
        fill_issue_line_profiles(db, [data])
        attach_next_station(db, [data])
        return data
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/materials/{doc_id}/receive")
def api_receive_mat(
    doc_id: int,
    body: ReceiveMatIn | None = None,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_prod),
):
    if not (
        principal.has_action("prd-pick", "edit")
        or principal.role in ("admin", "pmc", "production", "floor", "warehouse")
    ):
        raise HTTPException(status_code=403, detail="无产线点收权限")
    try:
        payload = [x.model_dump() if hasattr(x, "model_dump") else x.dict() for x in (body.lines if body else [])]
        receive_material_doc(db, doc_id, user=principal.username, line_qtys=payload)
        db.commit()
        row, lines = get_material_doc(db, doc_id)
        data = material_doc_to_dict(row, lines)
        attach_next_station(db, [data])
        return data
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/materials/{doc_id}/post")
def api_post_mat(doc_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_prod)):
    deny_unless_action(principal, "prd-pick", "audit")
    try:
        post_material_doc(db, doc_id, user=principal.username)
        db.commit()
        row, lines = get_material_doc(db, doc_id)
        data = material_doc_to_dict(row, lines)
        attach_next_station(db, [data])
        return data
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/materials/{doc_id}/one-click-preview")
def api_one_click_preview(
    doc_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_prod),
):
    """一键调拨预览：按主仓可发量建议实发。"""
    if not (
        principal.has_action("prd-pick", "edit")
        or principal.has_action("prd-pick", "ops")
        or principal.role in ("admin", "pmc", "production", "floor", "warehouse")
    ):
        raise HTTPException(status_code=403, detail="无发料调拨权限")
    try:
        return preview_one_click_transfer(db, doc_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/materials/{doc_id}")
def api_get_mat(doc_id: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_prod)):
    try:
        row, lines = get_material_doc(db, doc_id)
        data = material_doc_to_dict(row, lines)
        fill_issue_line_profiles(db, [data])
        attach_next_station(db, [data])
        return data
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/qa/from-mo/{mo_id}")
def api_create_qa(
    mo_id: int,
    body: QaFromMoIn | None = None,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_prod),
):
    try:
        qty = body.qty if body is not None else None
        row = create_qa_from_mo(db, mo_id, user=principal.username, qty=qty)
        db.commit()
        return qa_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/qa")
def api_list_qa(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_prod)):
    return {"items": [qa_to_dict(r) for r in list_qas(db)]}


@router.post("/qa/{qa_id}/judge")
def api_judge_qa(
    qa_id: int, body: JudgeQaIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_prod)
):
    try:
        row = judge_qa(
            db,
            qa_id,
            pass_qty=body.pass_qty,
            fail_qty=body.fail_qty,
            user=principal.username,
            remark=body.remark or "",
        )
        db.commit()
        return qa_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/fg-receipts/from-qa/{qa_id}")
def api_fg_from_qa(
    qa_id: int, body: FgFromQaIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_prod)
):
    try:
        row = create_fg_from_qa(db, qa_id, user=principal.username, direct_outbound=body.direct_outbound)
        db.commit()
        return fg_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/fg-receipts/ready")
def api_fg_ready(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_prod)):
    return {"items": list_fg_ready(db)}


@router.post("/fg-receipts/from-scan/{mo_id}")
def api_fg_from_scan(
    mo_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_prod)
):
    try:
        row = create_fg_from_scan(db, mo_id, user=principal.username)
        db.commit()
        return fg_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/fg-receipts")
def api_list_fg(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_prod)):
    return {"items": [fg_to_dict(r) for r in list_fg(db)]}


@router.get("/fg-receipts/{rid}")
def api_get_fg(rid: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_prod)):
    try:
        return fg_to_dict(get_fg(db, rid))
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/fg-receipts/{rid}/post")
def api_post_fg(rid: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_prod)):
    try:
        row = post_fg(db, rid, user=principal.username)
        db.commit()
        return fg_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/fg-receipts/{rid}/approve")
def api_approve_fg(rid: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_prod)):
    try:
        row = approve_fg(db, rid, user=principal.username)
        db.commit()
        return fg_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/fg-receipts/{rid}/reverse")
def api_reverse_fg(rid: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_prod)):
    try:
        row = reverse_fg(db, rid, user=principal.username)
        db.commit()
        return fg_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/pmc-board")
def api_pmc(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_prod)):
    return {"items": pmc_mo_board(db)}


@router.get("/smt-board")
def api_smt_board(
    date: str = Query("", description="YYYY-MM-DD，默认今天"),
    shift: str = Query("all", description="all|day|night"),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_prod),
):
    """SMT 车间看板：六线产量 / 良率 / 在制工单。"""
    from datetime import date as date_cls

    from smt_board_service import build_smt_board

    day = None
    raw = (date or "").strip()
    if raw:
        try:
            day = date_cls.fromisoformat(raw[:10])
        except ValueError as e:
            raise HTTPException(status_code=400, detail="日期格式应为 YYYY-MM-DD") from e
    return build_smt_board(db, day=day, shift=shift)


class StationIn(BaseModel):
    mo_no: str
    station: str
    result: str
    qty: float
    fail_qty: float = 0
    lot_no: str = ""
    fixture_no: str = ""
    operator: str = ""
    remark: str = ""


@router.get("/stations/options")
def api_station_options(_: AuthPrincipal = Depends(require_prod)):
    return {"items": station_options()}


@router.get("/stations/board")
def api_station_board(
    q: str = "",
    station: str = "",
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_prod),
):
    return {"items": list_station_board(db, q=q, station=station)}


@router.get("/stations")
def api_list_stations(
    q: str = "",
    station: str = "",
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_prod),
):
    rows = list_station_records(db, q=q, station=station)
    return {"items": [record_to_dict(r) for r in rows]}


@router.post("/stations")
def api_create_station(
    body: StationIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_prod),
):
    try:
        row = create_station_record(
            db,
            mo_no=body.mo_no,
            station=body.station,
            result=body.result,
            qty=body.qty,
            fail_qty=body.fail_qty,
            lot_no=body.lot_no,
            fixture_no=body.fixture_no,
            operator=body.operator,
            remark=body.remark,
            user=principal.display_name or principal.username,
        )
        db.commit()
        return record_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/stations/trace")
def api_trace_stations(
    q: str = "",
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_prod),
):
    try:
        return trace_order(db, q)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


# —— 生产战场棋盘 ——


class BattlefieldRosterIn(BaseModel):
    work_date: str = ""
    shift: str = "day"
    line_no: str
    headcount_plan: int = 0
    leader_employee_id: Optional[int] = None
    member_ids: Optional[list[int]] = None
    remark: str = ""


class BattlefieldSeedIn(BaseModel):
    work_date: str = ""
    shift: str = "day"
    line_no: str = ""


class BattlefieldStopIn(BaseModel):
    work_date: str = ""
    shift: str = "day"
    line_no: str
    reason: str
    so_no: str = ""
    mo_no: str = ""
    remark: str = ""


@router.get("/battlefield")
def api_battlefield(
    work_date: str = Query(""),
    shift: str = Query("day"),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_prod),
):
    from battlefield_service import get_battlefield

    return get_battlefield(db, work_date=work_date, shift=shift)


@router.put("/battlefield/roster")
def api_battlefield_roster(
    body: BattlefieldRosterIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_prod),
):
    deny_unless_action(principal, "prd-floor", "edit")
    from battlefield_service import save_roster

    try:
        return save_roster(
            db,
            work_date=body.work_date,
            shift=body.shift,
            line_no=body.line_no,
            headcount_plan=body.headcount_plan,
            leader_employee_id=body.leader_employee_id,
            member_ids=body.member_ids,
            remark=body.remark,
            user=principal.display_name or principal.username,
        )
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/battlefield/roster/seed")
def api_battlefield_roster_seed(
    body: BattlefieldSeedIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_prod),
):
    deny_unless_action(principal, "prd-floor", "edit")
    from battlefield_service import seed_roster_from_hr

    try:
        seed_roster_from_hr(
            db,
            work_date=body.work_date,
            shift=body.shift,
            line_no=body.line_no,
            user=principal.display_name or principal.username,
        )
        from battlefield_service import get_battlefield

        return get_battlefield(db, work_date=body.work_date, shift=body.shift)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/battlefield/stops")
def api_battlefield_open_stop(
    body: BattlefieldStopIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_prod),
):
    deny_unless_action(principal, "prd-floor", "edit")
    from battlefield_service import open_stop

    try:
        return open_stop(
            db,
            work_date=body.work_date,
            shift=body.shift,
            line_no=body.line_no,
            reason=body.reason,
            so_no=body.so_no,
            mo_no=body.mo_no,
            remark=body.remark,
            user=principal.display_name or principal.username,
        )
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/battlefield/stops/{stop_id}/release")
def api_battlefield_release_stop(
    stop_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_prod),
):
    deny_unless_action(principal, "prd-floor", "edit")
    from battlefield_service import release_stop

    try:
        return release_stop(db, stop_id=stop_id, user=principal.display_name or principal.username)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e
