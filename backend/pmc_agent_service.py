"""PMC 智能体：销售订单确认后的感知与主导推进（P0/P1）。

设计：不替代仓管发料/品质判定；确认之后的计划主链由本层建议并可代执行。
"""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.orm import Session

from flow_chain_service import batch_flow_board_summaries, get_flow_chain, push_flow_step
from intelligence_service import evaluate_sales_orders_batch
from models import ErpSalesOrder, ErpSalesOrderLine
from sales_service import sales_order_to_dict

# 确认后由 PMC 主导的活跃状态（不含 draft）
PMC_ACTIVE_SO = frozenset({"confirmed", "planning", "executing", "partial_shipped"})

# 智能体可代执行的步骤（需人点「执行」确认；不含销售确认订单）
AGENT_EXECUTABLE = frozenset(
    {
        "mrp",
        "confirm_plans",
        "push_production",
        "push_purchase",
        "push_outsource",
        "push_execute",
    }
)

# 仅提示、需人工处理的步骤（连续推进停在这里）
AGENT_HINT_ONLY = frozenset(
    {
        "confirm_so",
        "confirm_eng_process",
        "hint_bind_bom",
        "hint_mo_pick",
        "hint_mo_fg",
        "issue_from_so",
        "post_issue",
        "delivery_from_issue",
        "confirm_delivery",
        "hint_finance_recon",
    }
)

MAX_RUN_STEPS = 6


def _level_from_actions(actions: list[dict], alerts: list[dict]) -> str:
    for a in alerts:
        if (a.get("level") or "") == "critical":
            return "critical"
    codes = {str(a.get("code") or "") for a in actions}
    if codes & {"hint_bind_bom"}:
        return "critical"
    if codes & AGENT_EXECUTABLE:
        return "warning"
    if alerts:
        return str(alerts[0].get("level") or "info")
    return "info"


def _primary_action(actions: list[dict]) -> Optional[dict]:
    for a in actions:
        code = str(a.get("code") or "")
        if code in AGENT_EXECUTABLE:
            return {
                "code": code,
                "label": a.get("label") or code,
                "executable": True,
                **{k: v for k, v in a.items() if k not in ("code", "label")},
            }
    if actions:
        a0 = actions[0]
        code = str(a0.get("code") or "")
        return {
            "code": code,
            "label": a0.get("label") or code,
            "executable": False,
            **{k: v for k, v in a0.items() if k not in ("code", "label")},
        }
    return None


def list_pmc_board(
    db: Session,
    *,
    q: str = "",
    status: str = "",
    limit: int = 40,
) -> dict[str, Any]:
    """PMC 智能体看板：仅已确认及之后的销售订单。"""
    query = db.query(ErpSalesOrder).filter(ErpSalesOrder.status.in_(list(PMC_ACTIVE_SO)))
    st = (status or "").strip()
    if st:
        if st not in PMC_ACTIVE_SO:
            return {
                "agent": "PMC智能体",
                "mode": "pmc_lead_after_confirm",
                "items": [],
                "total": 0,
                "counts": {"critical": 0, "warning": 0, "info": 0, "executable": 0},
                "hint": "仅展示已确认及之后的订单",
            }
        query = query.filter(ErpSalesOrder.status == st)
    qq = (q or "").strip()
    if qq:
        like = f"%{qq}%"
        query = query.filter(
            (ErpSalesOrder.so_no.ilike(like))
            | (ErpSalesOrder.customer_name.ilike(like))
            | (ErpSalesOrder.customer_code.ilike(like))
        )
    rows = query.order_by(ErpSalesOrder.id.desc()).limit(limit).all()
    items: list[dict[str, Any]] = []
    counts = {"critical": 0, "warning": 0, "info": 0, "executable": 0}

    so_ids = [int(s.id) for s in rows]
    summaries = batch_flow_board_summaries(db, so_ids)
    intel_by = evaluate_sales_orders_batch(db, so_ids)

    lines_by_so: dict[int, list[ErpSalesOrderLine]] = {}
    if so_ids:
        for ln in (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.so_id.in_(so_ids))
            .order_by(ErpSalesOrderLine.so_id, ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
            .all()
        ):
            lines_by_so.setdefault(int(ln.so_id), []).append(ln)

    for so in rows:
        sid = int(so.id)
        so_dict = sales_order_to_dict(so, lines_by_so.get(sid, []))
        intel = intel_by.get(str(sid)) or {}
        kit_summary = intel.get("summary") or {}
        chain = summaries.get(sid)
        if not chain:
            items.append(
                {
                    "so_id": so.id,
                    "so_no": so.so_no,
                    "customer_name": so.customer_name or "",
                    "customer_code": getattr(so, "customer_code", "") or "",
                    "status": so.status,
                    "status_name": getattr(so, "status_name", "") or so.status,
                    "due_date": getattr(so, "delivery_date", "") or "",
                    "level": "warning",
                    "pmc_hint": "流程摘要缺失",
                    "next_step_label": "—",
                    "primary_action": None,
                    "next_actions": [],
                    "alerts": [],
                    "agent_message": "该单流程数据异常，请打开订单流程人工处理",
                    "stop_kind": "human",
                    "so": so_dict,
                    "kit_summary": kit_summary,
                }
            )
            counts["warning"] += 1
            continue

        actions = list(chain.get("next_actions") or [])
        alerts = list(intel.get("alerts") or [])[:5]

        primary = _primary_action(actions)
        level = _level_from_actions(actions, alerts)
        counts[level] = counts.get(level, 0) + 1
        if primary and primary.get("executable"):
            counts["executable"] += 1

        if primary and primary.get("executable"):
            agent_message = f"可连续推进：{primary.get('label')}（跑到人工卡点为止）"
            stop_kind = "executable"
        elif primary:
            agent_message = f"已停在人工卡点：{primary.get('label')}"
            stop_kind = "human"
        else:
            agent_message = "暂无自动推进项"
            stop_kind = "idle"

        items.append(
            {
                "so_id": so.id,
                "so_no": chain.get("so_no") or so.so_no,
                "customer_name": chain.get("customer_name") or so.customer_name or "",
                "customer_code": getattr(so, "customer_code", "") or so_dict.get("customer_code") or "",
                "status": chain.get("status") or so.status,
                "status_name": chain.get("status_name") or getattr(so, "status_name", "") or "",
                "due_date": getattr(so, "delivery_date", "") or "",
                "qty": chain.get("qty"),
                "shipped_qty": chain.get("shipped_qty"),
                "level": level,
                "pmc_hint": chain.get("pmc_hint") or "",
                "next_step_label": chain.get("next_step_label") or "",
                "primary_action": primary,
                "next_actions": actions,
                "alerts": alerts,
                "agent_message": agent_message,
                "stop_kind": stop_kind,
                "so": so_dict,
                "kit_summary": kit_summary,
            }
        )

    return {
        "agent": "PMC智能体",
        "mode": "pmc_lead_after_confirm",
        "description": "销售订单确认后由本智能体连续推进计划主链，直到人工卡点",
        "items": items,
        "total": len(items),
        "counts": counts,
        "executable_steps": sorted(AGENT_EXECUTABLE),
    }


def agent_act(
    db: Session,
    so_id: int,
    *,
    user: str,
    step: str = "",
) -> dict[str, Any]:
    """执行 PMC 智能体建议的下一步（仅允许 AGENT_EXECUTABLE）。"""
    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
    if not so:
        raise ValueError("销售订单不存在")
    if (so.status or "") not in PMC_ACTIVE_SO:
        raise ValueError("仅已确认及之后的订单可由 PMC 智能体推进（草稿请先由销售确认）")

    chain = get_flow_chain(db, so_id)
    actions = list(chain.get("next_actions") or [])
    code = (step or "").strip()
    if not code:
        primary = _primary_action(actions)
        if not primary or not primary.get("executable"):
            raise ValueError("当前没有可由智能体自动执行的下一步，请打开订单流程人工处理")
        code = str(primary["code"])

    if code not in AGENT_EXECUTABLE:
        raise ValueError(f"步骤 {code} 不在 PMC 智能体可执行范围（仅计划主链：MRP/确认计划/下推）")

    allowed = {str(a.get("code") or "") for a in actions}
    if code not in allowed and code != "push_execute":
        # push_execute 可能是汇总动作
        if code not in allowed:
            raise ValueError(f"当前流程不允许执行 {code}，建议：{chain.get('next_step_label') or '查看订单流程'}")

    result = push_flow_step(db, so_id, code, user=user or "pmc-agent")
    db.commit()
    after = get_flow_chain(db, so_id)
    return {
        "agent": "PMC智能体",
        "so_id": so_id,
        "so_no": after.get("so_no"),
        "executed_step": code,
        "result": result,
        "next_step_label": after.get("next_step_label"),
        "next_actions": after.get("next_actions") or [],
        "pmc_hint": after.get("pmc_hint"),
        "status": after.get("status"),
        "status_name": after.get("status_name"),
    }


def _pick_run_step(actions: list[dict]) -> Optional[dict]:
    """连续推进时优先一键下推，否则取第一个可执行步骤。"""
    executable = [a for a in actions if str(a.get("code") or "") in AGENT_EXECUTABLE]
    for a in executable:
        if str(a.get("code") or "") == "push_execute":
            return a
    return executable[0] if executable else None


def agent_run(
    db: Session,
    so_id: int,
    *,
    user: str,
    max_steps: int = MAX_RUN_STEPS,
) -> dict[str, Any]:
    """连续执行可自动步骤，直到人工卡点、出错或步数上限；结束时写入 handoff。"""
    from agent_orchestrator_service import record_handoff, resolve_owner_from_actions, agent_label

    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
    if not so:
        raise ValueError("销售订单不存在")
    if (so.status or "") not in PMC_ACTIVE_SO:
        raise ValueError("仅已确认及之后的订单可由 PMC 智能体推进（草稿请先由销售确认）")

    done: list[dict[str, Any]] = []
    actor = user or "pmc-agent"
    limit = max(1, min(int(max_steps or MAX_RUN_STEPS), MAX_RUN_STEPS))

    def _finish(stopped: str, stop_reason: str, chain: dict, *, failed_step: str = "") -> dict[str, Any]:
        actions = list(chain.get("next_actions") or [])
        owner, reason, action = resolve_owner_from_actions(actions, so_status=chain.get("status") or so.status or "")
        # 出错时仍交回主智能体视角下的责任岗
        to_agent = owner if stopped != "error" else owner
        hf = record_handoff(
            db,
            so_id=so_id,
            so_no=str(chain.get("so_no") or so.so_no or ""),
            from_agent="pmc",
            to_agent=to_agent,
            reason=stop_reason or reason,
            step_key=str((action or {}).get("code") or failed_step or ""),
            suggested_action=str((action or {}).get("label") or stop_reason),
            blocking=True,
            user=actor,
        )
        db.commit()
        primary = _primary_action(list(chain.get("next_actions") or []))
        out: dict[str, Any] = {
            "agent": "PMC智能体",
            "so_id": so_id,
            "so_no": chain.get("so_no") or so.so_no,
            "stopped": stopped,
            "stop_reason": stop_reason,
            "steps": done,
            "next_step_label": chain.get("next_step_label"),
            "status": chain.get("status"),
            "status_name": chain.get("status_name"),
            "current_owner_agent": to_agent,
            "current_owner_label": agent_label(to_agent),
            "handoff_id": hf.id,
        }
        if primary:
            nav = str(primary.get("navigate") or "").strip()
            if nav:
                out["navigate"] = nav
            lab = str(primary.get("label") or "").strip()
            if lab:
                out["next_action_label"] = lab
        if failed_step:
            out["failed_step"] = failed_step
        return out

    for _ in range(limit):
        chain = get_flow_chain(db, so_id)
        actions = list(chain.get("next_actions") or [])
        pick = _pick_run_step(actions)
        if not pick:
            primary = _primary_action(actions)
            if primary:
                stopped = "human_gate"
                stop_reason = str(primary.get("label") or "需人工处理")
            else:
                stopped = "idle"
                stop_reason = "流程已无自动步骤"
            return _finish(stopped, stop_reason, chain)
        code = str(pick.get("code") or "")
        try:
            result = push_flow_step(db, so_id, code, user=actor)
            db.commit()
        except Exception as e:  # noqa: BLE001
            db.rollback()
            chain = get_flow_chain(db, so_id)
            return _finish("error", str(e), chain, failed_step=code)
        done.append(
            {
                "step": code,
                "label": pick.get("label") or code,
                "message": (result or {}).get("message") or "",
            }
        )

    chain = get_flow_chain(db, so_id)
    return _finish("max_steps", f"已连续执行 {len(done)} 步，达到上限，请再点一次连续推进", chain)
