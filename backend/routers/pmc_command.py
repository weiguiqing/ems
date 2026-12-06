"""PMC 生产指挥台 API。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from mrs_master_service import assy_line_options, dip_line_options, smt_line_options
from pmc_auto_service import (
    PRIORITY_LABELS,
    get_auto_settings,
    list_auto_events,
    resolve_exception,
    run_auto_tick,
    save_auto_settings,
)
from pmc_command_service import (
    STAGE_LABELS,
    TASK_STATUS_LABELS,
    _kit_to_material_status,
    _task_to_dict,
    assign_smt_and_dip,
    assign_to_line,
    bump_task_front,
    dashboard_kpi,
    list_board,
    list_pool,
    lock_so_line,
    move_task_order,
    release_task,
    reorder_line_tasks,
    set_task_day_qty,
    suggest_std_uph_for_material,
    unassign_task,
    unlock_so_line,
    update_task,
)
from models import PmcScheduleTask
from page_action_registry import PMC_ASSIGN_PAGES, PMC_SCHEDULE_PAGES
from system_auth import AuthPrincipal, deny_unless_action, deny_unless_any_page, require_system_auth

router = APIRouter(prefix="/api/pmc-command", tags=["pmc-command"], dependencies=[Depends(require_system_auth)])


def _require_planner(principal: AuthPrincipal) -> None:
    if principal.role in ("admin", "planner", "pmc"):
        return
    if principal.has_page("plan-pmc-schedule", "plan-pmc-pool", "prd-plan"):
        return
    raise HTTPException(status_code=403, detail="无 PMC 指挥台权限")


def _require_schedule_action(principal: AuthPrincipal, *actions: str) -> None:
    _require_planner(principal)
    if principal.role in ("admin", "planner", "pmc") and not (principal.actions or {}):
        return
    deny_unless_any_page(principal, PMC_SCHEDULE_PAGES, *actions)


def _require_assign_action(principal: AuthPrincipal, *actions: str) -> None:
    _require_planner(principal)
    if principal.role in ("admin", "planner", "pmc") and not (principal.actions or {}):
        return
    deny_unless_any_page(principal, PMC_ASSIGN_PAGES, *actions)


# 待排池「彻底删除」白名单（危险操作：仅指定账号 + 全局管理员）
PMC_POOL_DELETE_USERNAMES = frozenset({"12286"})


def _can_pool_delete(principal: AuthPrincipal) -> bool:
    from system_auth import is_global_admin_username

    if principal.is_admin or is_global_admin_username(principal.username or ""):
        return True
    name = (principal.username or "").strip().lower()
    return name in {x.lower() for x in PMC_POOL_DELETE_USERNAMES}


def _require_pool_delete(principal: AuthPrincipal) -> None:
    if _can_pool_delete(principal):
        return
    raise HTTPException(status_code=403, detail="无待排池删除权限")


def _op(principal: AuthPrincipal) -> str:
    return principal.display_name or principal.username or ""


class AssignIn(BaseModel):
    so_line_id: int
    # 同时挂 SMT+DIP+组装（优先）
    smt_line_no: str = ""
    dip_line_no: str = ""
    assy_line_no: str = ""
    smt_line_name: str = ""
    dip_line_name: str = ""
    assy_line_name: str = ""
    smt_std_uph: float | None = None
    smt_std_uph_t: float | None = None
    smt_std_uph_b: float | None = None
    dip_std_uph: float | None = None
    assy_std_uph: float | None = None
    smt_day_qty: float | None = None
    dip_day_qty: float | None = None
    assy_day_qty: float | None = None
    # 兼容旧单段挂线
    stage: str = ""
    line_no: str = ""
    line_name: str = ""
    pick_date: str = ""
    std_uph: float | None = None
    day: str = ""
    day_qty: float | None = None


class TaskPatchIn(BaseModel):
    line_no: str | None = None
    line_name: str | None = None
    # 成对改线（SMT 看板也可改 DIP，反之亦然）
    smt_line_no: str | None = None
    smt_line_name: str | None = None
    dip_line_no: str | None = None
    dip_line_name: str | None = None
    pick_date: str | None = None
    due_date: str | None = None
    dispatch_ok: str | None = None
    process_text: str | None = None
    remark: str | None = None
    material_status: str | None = None
    status: str | None = None
    std_uph: float | None = None
    std_uph_t: float | None = None
    std_uph_b: float | None = None
    order_qty: float | None = None
    day_qty: dict[str, float] | None = None
    sort_order: int | None = None


class DayQtyIn(BaseModel):
    day: str = Field(..., min_length=10, max_length=10)
    qty: float = 0


class LockLineIn(BaseModel):
    so_id: int
    so_line_id: int


class AutoSettingsIn(BaseModel):
    enabled: bool | None = None
    allow_shortage_release: bool | None = None
    priority: str | None = None
    tick_minutes: int | None = None
    max_per_tick: int | None = None
    stages: list[str] | None = None
    resort_lines: bool | None = None


class ResolveExceptionIn(BaseModel):
    note: str = ""


class PoolDeleteIn(BaseModel):
    """待排池彻底删除：按销售订单 id（非整单行）。"""

    so_ids: list[int] = Field(default_factory=list)


def _sync_task_kit_status(db: Session, so_line_id: int, kit_st: str) -> None:
    """锁料后把同机型行的排程任务齐料状态对齐。"""
    st = _kit_to_material_status(kit_st)
    if st == "unknown":
        return
    rows = (
        db.query(PmcScheduleTask)
        .filter(PmcScheduleTask.so_line_id == int(so_line_id))
        .all()
    )
    for row in rows:
        row.material_status = st


@router.get("/meta")
def meta(principal: AuthPrincipal = Depends(require_system_auth)):
    return {
        "status_labels": TASK_STATUS_LABELS,
        "stage_labels": STAGE_LABELS,
        "smt_lines": smt_line_options(),
        "dip_lines": dip_line_options(),
        "assy_lines": assy_line_options(),
        "can_pool_delete": _can_pool_delete(principal),
    }


@router.get("/kpi")
def kpi(day: str = "", db: Session = Depends(get_db)):
    return dashboard_kpi(db, day=day)


@router.get("/beat")
def beat_queue(
    day: str = "",
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """指挥台节拍队列：仓库发料/物料进度、生产任务共用的唯一优先级源。"""
    from pmc_beat_service import build_pmc_beat_index

    idx = build_pmc_beat_index(db, day=day)
    return {
        "day": idx["day"],
        "total": len(idx["items"]),
        "items": [
            {
                "beat_rank": x["beat_rank"],
                "beat_label": x["beat_label"],
                "planned": x["planned"],
                "plan_today": x["plan_today"],
                "day_qty_sum": x["day_qty_sum"],
                "stage": x["stage"],
                "line_no": x["line_no"],
                "line_name": x["line_name"],
                "sort_order": x["sort_order"],
                "mo_id": x["mo_id"] or None,
                "mo_no": x["mo_no"],
                "so_id": x["so_id"] or None,
                "so_no": x["so_no"],
                "external_po_no": x["external_po_no"],
                "material_code": x["material_code"],
            }
            for x in idx["items"]
        ],
    }


@router.get("/beat/alerts")
def beat_alerts(
    day: str = "",
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """今日优先且仍待发/待调拨的汇总（只读，不自动过账）。"""
    from pmc_beat_alert_service import summarize_today_beat_open_work

    return summarize_today_beat_open_work(db, day=day)


@router.post("/beat/notify")
def beat_notify(
    day: str = "",
    force: bool = False,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """把今日优先待发推到仓库/PMC 顶栏待办（软提醒，不自动过账）。"""
    _require_planner(principal)
    from pmc_beat_alert_service import push_today_beat_warehouse_alerts

    try:
        result = push_today_beat_warehouse_alerts(
            db, day=day, operator=_op(principal), force=force
        )
        db.commit()
        return result
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/pool")
def pool(
    q: str = "",
    limit: int = Query(500, ge=1, le=2000),
    db: Session = Depends(get_db),
):
    return {"items": list_pool(db, q=q, limit=limit)}


@router.post("/pool/delete")
def pool_delete(
    body: PoolDeleteIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """PMC 待排池彻底删除：销售订单 + 全链路业务/计划/过板/锁料等一并清除，不可恢复。"""
    _require_pool_delete(principal)
    deny_unless_action(principal, "plan-pmc-pool", "delete")
    from sales_service import delete_sales_order

    who = _op(principal)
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
        raise HTTPException(status_code=400, detail="请勾选要删除的订单")

    deleted: list[dict] = []
    failed: list[dict] = []
    for sid in ids:
        try:
            r = delete_sales_order(db, sid, user=who)
            db.commit()
            deleted.append({"so_id": sid, **r})
        except Exception as exc:
            db.rollback()
            failed.append({"so_id": sid, "error": str(exc)})
    return {
        "deleted_count": len(deleted),
        "failed_count": len(failed),
        "deleted": deleted,
        "failed": failed,
        "message": f"已彻底删除 {len(deleted)} 单"
        + (f"，失败 {len(failed)} 单" if failed else ""),
    }


@router.get("/suggest-uph")
def suggest_uph(
    material_code: str = Query(..., min_length=1),
    customer_code: str = "",
    db: Session = Depends(get_db),
):
    """待排池挂线：按同料号历史标产自动带出。"""
    return suggest_std_uph_for_material(
        db, material_code=material_code, customer_code=customer_code
    )


@router.get("/board")
def board(
    stage: str = "smt",
    day: str = "",
    q: str = "",
    release: str = "",
    db: Session = Depends(get_db),
):
    return list_board(db, stage=stage, day=day, q=q, release=release)


@router.post("/assign")
def assign(
    body: AssignIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_assign_action(principal, "edit", "add")
    try:
        smt_no = (body.smt_line_no or "").strip()
        dip_no = (body.dip_line_no or "").strip()
        assy_no = (body.assy_line_no or "").strip()
        if smt_no or dip_no or assy_no:
            pair = assign_smt_and_dip(
                db,
                so_line_id=body.so_line_id,
                smt_line_no=smt_no,
                dip_line_no=dip_no,
                assy_line_no=assy_no,
                smt_line_name=body.smt_line_name,
                dip_line_name=body.dip_line_name,
                assy_line_name=body.assy_line_name,
                pick_date=body.pick_date,
                smt_std_uph=body.smt_std_uph if body.smt_std_uph is not None else body.std_uph,
                smt_std_uph_t=body.smt_std_uph_t,
                smt_std_uph_b=body.smt_std_uph_b,
                dip_std_uph=body.dip_std_uph if body.dip_std_uph is not None else body.std_uph,
                assy_std_uph=body.assy_std_uph if body.assy_std_uph is not None else body.std_uph,
                day=body.day,
                smt_day_qty=body.smt_day_qty if body.smt_day_qty is not None else body.day_qty,
                dip_day_qty=body.dip_day_qty if body.dip_day_qty is not None else body.day_qty,
                assy_day_qty=body.assy_day_qty if body.assy_day_qty is not None else body.day_qty,
                operator=_op(principal),
            )
            db.commit()
            for row in pair.values():
                db.refresh(row)
            return {
                "mode": "pair",
                "smt": _task_to_dict(pair["smt"]) if "smt" in pair else None,
                "dip": _task_to_dict(pair["dip"]) if "dip" in pair else None,
                "assy": _task_to_dict(pair["assy"]) if "assy" in pair else None,
            }
        row = assign_to_line(
            db,
            so_line_id=body.so_line_id,
            stage=body.stage or "smt",
            line_no=body.line_no,
            line_name=body.line_name,
            pick_date=body.pick_date,
            std_uph=body.std_uph,
            day=body.day,
            day_qty=body.day_qty,
            operator=_op(principal),
        )
        db.commit()
        db.refresh(row)
        return _task_to_dict(row)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/tasks/{task_id}")
def patch_task(
    task_id: int,
    body: TaskPatchIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_planner(principal)
    deny_unless_action(principal, "plan-pmc-schedule", "edit")
    try:
        row = update_task(db, task_id, body.model_dump(exclude_unset=True), _op(principal))
        db.commit()
        db.refresh(row)
        return _task_to_dict(row)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _quiet_beat_notify(db: Session, operator: str) -> None:
    """改日计划/加急后软推仓库待办；失败不影响主流程。"""
    try:
        from pmc_beat_alert_service import push_today_beat_warehouse_alerts

        push_today_beat_warehouse_alerts(db, operator=operator)
        db.commit()
    except Exception:
        db.rollback()


@router.put("/tasks/{task_id}/day-qty")
def patch_day_qty(
    task_id: int,
    body: DayQtyIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_planner(principal)
    deny_unless_action(principal, "plan-pmc-schedule", "edit")
    try:
        row = set_task_day_qty(db, task_id, body.day, body.qty, _op(principal))
        db.commit()
        db.refresh(row)
        # 今日格有量时提醒仓库按节拍备发（不自动过账）
        from datetime import datetime as _dt

        today = _dt.utcnow().strftime("%Y-%m-%d")
        if (body.day or "")[:10] == today and float(body.qty or 0) > 0:
            _quiet_beat_notify(db, _op(principal))
        return _task_to_dict(row)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class MoveOrderIn(BaseModel):
    direction: str = Field(..., description="up / down")


class ReorderTasksIn(BaseModel):
    ids: list[int] = Field(..., min_length=2, description="同线体任务 id，按新顺序排列")


@router.post("/tasks/reorder")
def do_reorder_tasks(
    body: ReorderTasksIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """同线体拖拽排序：一次提交新顺序。"""
    _require_planner(principal)
    deny_unless_action(principal, "plan-pmc-schedule", "edit")
    try:
        rows = reorder_line_tasks(db, body.ids, _op(principal))
        db.commit()
        return {"ok": True, "count": len(rows), "ids": [int(r.id) for r in rows]}
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/tasks/{task_id}/bump-front")
def do_bump_front(
    task_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """加急置顶：同线体排到最前。"""
    _require_planner(principal)
    deny_unless_action(principal, "plan-pmc-schedule", "edit")
    try:
        row = bump_task_front(db, task_id, _op(principal))
        db.commit()
        db.refresh(row)
        _quiet_beat_notify(db, _op(principal))
        return _task_to_dict(row)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/tasks/{task_id}/move-order")
def do_move_order(
    task_id: int,
    body: MoveOrderIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """同线体上移/下移一位（兼容旧入口；看板已改拖拽）。"""
    _require_planner(principal)
    deny_unless_action(principal, "plan-pmc-schedule", "edit")
    try:
        row = move_task_order(db, task_id, body.direction, _op(principal))
        db.commit()
        db.refresh(row)
        return _task_to_dict(row)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/tasks/{task_id}/release")
def do_release(
    task_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """下达：自动运算锁料；齐套建加工单+发料草稿，欠料只进 MC 工作台。"""
    _require_schedule_action(principal, "audit")
    try:
        result = release_task(db, task_id, _op(principal))
        db.commit()
        return result
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/lock")
def do_lock(
    body: LockLineIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """待排池/看板：按销售订单行软锁占库。"""
    _require_assign_action(principal, "edit")
    try:
        result = lock_so_line(
            db,
            so_id=body.so_id,
            so_line_id=body.so_line_id,
            operator=_op(principal),
        )
        _sync_task_kit_status(db, body.so_line_id, str(result.get("mc_kit_status") or ""))
        db.commit()
        return result
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/unlock")
def do_unlock(
    body: LockLineIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """按销售订单行解锁占库。"""
    _require_assign_action(principal, "unaudit", "edit")
    try:
        result = unlock_so_line(
            db,
            so_id=body.so_id,
            so_line_id=body.so_line_id,
            operator=_op(principal),
        )
        db.commit()
        return result
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/tasks/{task_id}/unassign")
def do_unassign(
    task_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_planner(principal)
    deny_unless_action(principal, "plan-pmc-schedule", "edit", "delete")
    try:
        row = unassign_task(db, task_id, _op(principal))
        db.commit()
        db.refresh(row)
        return _task_to_dict(row)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/auto")
def auto_get(db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_system_auth)):
    _require_planner(principal)
    settings = get_auto_settings(db)
    open_exc = list_auto_events(db, status="open_exception", limit=50)
    return {
        "settings": settings,
        "priority_options": [{"value": k, "label": v} for k, v in PRIORITY_LABELS.items()],
        "open_exception_count": len(open_exc.get("items") or []),
    }


@router.put("/auto")
def auto_put(
    body: AutoSettingsIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_planner(principal)
    patch = body.model_dump(exclude_none=True)
    settings = save_auto_settings(db, patch, user=_op(principal))
    db.commit()
    # 若本进程跑着 sync scheduler，热更新间隔
    try:
        from sync_scheduler import reload_scheduler, sync_allowed_in_this_process

        if sync_allowed_in_this_process():
            reload_scheduler()
    except Exception:
        pass
    return {"settings": settings}


@router.post("/auto/run")
def auto_run(
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """手动跑一轮（不依赖开关）。"""
    _require_planner(principal)
    try:
        result = run_auto_tick(db, force=True, operator=_op(principal) or "手动触发")
        return result
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/auto/events")
def auto_events(
    status: str = "",
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_planner(principal)
    return list_auto_events(db, status=status, limit=limit)


@router.post("/auto/exceptions/{event_id}/resolve")
def auto_resolve(
    event_id: int,
    body: ResolveExceptionIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_planner(principal)
    try:
        row = resolve_exception(db, event_id, operator=_op(principal), note=body.note or "")
        db.commit()
        return row
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
