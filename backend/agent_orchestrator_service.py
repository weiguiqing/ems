"""订单主智能体：编排责任岗 + handoff 交接。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from flow_chain_service import batch_flow_board_summaries
from models import AgentHandoff, ErpSalesOrder

# 与方案一致的岗位智能体编码
AGENT_LABELS = {
    "orchestrator": "订单主智能体",
    "sales": "销售智能体",
    "engineering": "工程智能体",
    "pmc": "PMC智能体",
    "purchase": "采购智能体",
    "production": "生产智能体",
    "warehouse": "仓管智能体",
    "quality": "品质智能体",
    "finance": "财务（人工）",
    "human": "人工处理",
}

ACTIVE_SO = frozenset({"confirmed", "planning", "executing", "partial_shipped"})
DRAFT_SO = frozenset({"draft"})

# next_action.code → 责任智能体
_CODE_OWNER = {
    "confirm_so": "engineering",
    "confirm_eng_process": "engineering",
    "hint_bind_bom": "pmc",
    "mrp": "pmc",
    "confirm_plans": "pmc",
    "push_purchase": "pmc",
    "push_production": "pmc",
    "push_outsource": "pmc",
    "push_execute": "pmc",
    "hint_customer_supply": "warehouse",
    "hint_material_inbound": "warehouse",
    "hint_pre_production": "pmc",
    "hint_mc_kitting": "pmc",
    "hint_mo_pick": "production",
    "hint_mo_fg": "production",
    "hint_station": "production",
    "hint_partial_ship": "warehouse",
    "issue_from_so": "warehouse",
    "post_issue": "warehouse",
    "delivery_from_issue": "warehouse",
    "confirm_delivery": "warehouse",
    "hint_finance_recon": "finance",
}


def agent_label(code: str) -> str:
    return AGENT_LABELS.get(code, code or "—")


def resolve_owner_from_actions(actions: list[dict], *, so_status: str) -> tuple[str, str, Optional[dict]]:
    """根据 next_actions 解析当前责任智能体。"""
    if (so_status or "") in DRAFT_SO:
        return "engineering", "待工程核对订单", {"code": "confirm_so", "label": "去工程核对订单", "executable": False}
    if not actions:
        return "human", "暂无自动步骤，请查看订单流程", None
    a0 = actions[0]
    code = str(a0.get("code") or "")
    owner = _CODE_OWNER.get(code, "human")
    # 领料：生产催建单后实质等仓管确认 → 展示为 production 催办，handoff 可指向 warehouse
    reason = str(a0.get("label") or code)
    return owner, reason, a0


def _handoff_dict(row: AgentHandoff) -> dict[str, Any]:
    return {
        "id": row.id,
        "so_id": row.so_id,
        "so_no": row.so_no,
        "from_agent": row.from_agent,
        "from_agent_label": agent_label(row.from_agent),
        "to_agent": row.to_agent,
        "to_agent_label": agent_label(row.to_agent),
        "reason": row.reason or "",
        "step_key": row.step_key or "",
        "suggested_action": row.suggested_action or "",
        "blocking": bool(row.blocking),
        "status": row.status,
        "created_by": row.created_by or "",
        "created_at": row.created_at.isoformat() if row.created_at else "",
        "resolved_at": row.resolved_at.isoformat() if row.resolved_at else "",
    }


def record_handoff(
    db: Session,
    *,
    so_id: int,
    so_no: str,
    from_agent: str,
    to_agent: str,
    reason: str,
    step_key: str = "",
    suggested_action: str = "",
    blocking: bool = True,
    user: str = "",
    close_previous: bool = True,
) -> AgentHandoff:
    """写入交接；可选关闭同单未关闭的旧交接。"""
    if close_previous:
        open_rows = (
            db.query(AgentHandoff)
            .filter(AgentHandoff.so_id == so_id, AgentHandoff.status == "open")
            .all()
        )
        now = datetime.utcnow()
        for r in open_rows:
            # 若目标相同且原因相同，复用
            if r.to_agent == to_agent and (r.reason or "") == (reason or ""):
                return r
            r.status = "superseded"
            r.resolved_at = now
    row = AgentHandoff(
        so_id=so_id,
        so_no=so_no or "",
        from_agent=from_agent or "orchestrator",
        to_agent=to_agent,
        reason=(reason or "")[:512],
        step_key=(step_key or "")[:64],
        suggested_action=(suggested_action or "")[:256],
        blocking=blocking,
        status="open",
        created_by=(user or "orchestrator")[:64],
        created_at=datetime.utcnow(),
    )
    db.add(row)
    db.flush()
    return row


def sync_ownership_handoff(
    db: Session,
    so_id: int,
    *,
    from_agent: str = "orchestrator",
    user: str = "",
) -> dict[str, Any]:
    """根据当前流程刷新责任岗并写 handoff。"""
    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
    if not so:
        raise ValueError("销售订单不存在")
    from flow_chain_service import get_flow_chain

    chain = get_flow_chain(db, so_id)
    actions = list(chain.get("next_actions") or [])
    owner, reason, action = resolve_owner_from_actions(actions, so_status=so.status or "")
    step_key = str((action or {}).get("code") or "")
    suggested = str((action or {}).get("label") or reason)
    row = record_handoff(
        db,
        so_id=so_id,
        so_no=so.so_no or "",
        from_agent=from_agent,
        to_agent=owner,
        reason=reason,
        step_key=step_key,
        suggested_action=suggested,
        blocking=True,
        user=user,
    )
    db.commit()
    return {
        "so_id": so_id,
        "so_no": so.so_no,
        "current_owner_agent": owner,
        "current_owner_label": agent_label(owner),
        "stop_reason": reason,
        "handoff": _handoff_dict(row),
        "next_actions": actions,
        "status": chain.get("status"),
        "status_name": chain.get("status_name"),
    }


def list_orchestrator_board(
    db: Session,
    *,
    q: str = "",
    owner: str = "",
    limit: int = 40,
) -> dict[str, Any]:
    """主智能体看板：草稿待确认 + 确认后活跃单，标注当前责任岗。"""
    from intelligence_service import TODO_LOOKBACK_DAYS, so_in_todo_window, _todo_cutoff
    from models import ErpSalesOrderLine
    from sqlalchemy import or_

    cutoff = _todo_cutoff(days=TODO_LOOKBACK_DAYS)
    cutoff_day = cutoff.strftime("%Y-%m-%d")

    query = db.query(ErpSalesOrder).filter(
        ErpSalesOrder.status.in_(list(ACTIVE_SO | DRAFT_SO))
    )
    qq = (q or "").strip()
    if qq:
        like = f"%{qq}%"
        query = query.filter(
            (ErpSalesOrder.so_no.ilike(like))
            | (ErpSalesOrder.customer_name.ilike(like))
            | (ErpSalesOrder.customer_code.ilike(like))
        )
    # 草稿不过窗；活跃单优先业务日期在窗内（避免 sync 刷新 updated_at 把历史单顶上来）
    query = query.filter(
        or_(
            ErpSalesOrder.status == "draft",
            ErpSalesOrder.doc_date >= cutoff_day,
            ErpSalesOrder.delivery_date >= cutoff_day,
            ErpSalesOrder.updated_at >= cutoff,
        )
    )
    probe_n = max(limit * 5, 80)
    rows = query.order_by(ErpSalesOrder.delivery_date.desc(), ErpSalesOrder.id.desc()).limit(probe_n).all()

    # Sprint-3：批量摘要；窗口过滤用预取行
    so_ids = [int(s.id) for s in rows]
    lines_by: dict[int, list] = {}
    if so_ids:
        for ln in db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.so_id.in_(so_ids)).all():
            lines_by.setdefault(int(ln.so_id), []).append(ln)

    candidates: list[ErpSalesOrder] = []
    for so in rows:
        if so.status != "draft":
            if not so_in_todo_window(so, lines_by.get(int(so.id), []), days=TODO_LOOKBACK_DAYS):
                continue
        candidates.append(so)
        if len(candidates) >= max(limit * 2, limit + 10):
            # 多取一点供 owner 过滤；最终仍截到 limit
            break

    summaries = batch_flow_board_summaries(db, [int(s.id) for s in candidates])
    cand_ids = [int(s.id) for s in candidates]
    handoff_by: dict[int, AgentHandoff] = {}
    if cand_ids:
        for hf in (
            db.query(AgentHandoff)
            .filter(AgentHandoff.so_id.in_(cand_ids), AgentHandoff.status == "open")
            .order_by(AgentHandoff.id.desc())
            .all()
        ):
            sid = int(hf.so_id)
            if sid not in handoff_by:
                handoff_by[sid] = hf

    items: list[dict[str, Any]] = []
    counts = {
        k: 0
        for k in (
            "sales",
            "pmc",
            "purchase",
            "production",
            "warehouse",
            "quality",
            "finance",
            "human",
            "other",
        )
    }

    for so in candidates:
        sid = int(so.id)
        chain = summaries.get(sid)
        if not chain:
            items.append(
                {
                    "so_id": so.id,
                    "so_no": so.so_no,
                    "customer_name": so.customer_name or "",
                    "status": so.status,
                    "status_name": getattr(so, "status_name", "") or so.status,
                    "current_owner_agent": "human",
                    "current_owner_label": agent_label("human"),
                    "stop_reason": "流程摘要缺失",
                    "suggested_action": "",
                    "can_dispatch_pmc": False,
                    "path": "/sales/flow",
                }
            )
            counts["human"] += 1
            if len(items) >= limit:
                break
            continue

        actions = list(chain.get("next_actions") or [])
        owner_code, reason, action = resolve_owner_from_actions(actions, so_status=so.status or "")
        if owner and owner_code != owner:
            continue
        bucket = owner_code if owner_code in counts else "other"
        counts[bucket] = counts.get(bucket, 0) + 1
        open_hf = handoff_by.get(sid)

        nav = str((action or {}).get("navigate") or "").strip()
        items.append(
            {
                "so_id": so.id,
                "so_no": chain.get("so_no") or so.so_no,
                "customer_name": chain.get("customer_name") or so.customer_name or "",
                "status": chain.get("status") or so.status,
                "status_name": chain.get("status_name") or getattr(so, "status_name", "") or "",
                "delivery_date": getattr(so, "delivery_date", "") or "",
                "current_owner_agent": owner_code,
                "current_owner_label": agent_label(owner_code),
                "stop_reason": reason,
                "suggested_action": str((action or {}).get("label") or ""),
                "suggested_code": str((action or {}).get("code") or ""),
                "navigate": nav,
                "can_dispatch_pmc": owner_code == "pmc",
                "next_step_label": chain.get("next_step_label") or "",
                "open_handoff": _handoff_dict(open_hf) if open_hf else None,
                "path_flow": f"/sales/flow?so_id={so.id}",
                "path_pmc": f"/pmc/agent?so_id={so.id}&q={so.so_no or ''}",
            }
        )
        if len(items) >= limit:
            break

    return {
        "agent": "订单主智能体",
        "mode": "orchestrator_m1",
        "description": "销售确认后编排各岗智能体；仅展示近窗内活跃单",
        "lookback_days": TODO_LOOKBACK_DAYS,
        "items": items,
        "total": len(items),
        "counts": counts,
        "agent_labels": AGENT_LABELS,
    }


def list_handoffs(db: Session, *, so_id: int = 0, limit: int = 50) -> dict[str, Any]:
    q = db.query(AgentHandoff)
    if so_id:
        q = q.filter(AgentHandoff.so_id == so_id)
    rows = q.order_by(AgentHandoff.id.desc()).limit(limit).all()
    return {"items": [_handoff_dict(r) for r in rows], "total": len(rows)}
