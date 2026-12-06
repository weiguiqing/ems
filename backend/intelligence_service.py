"""业务对象智能：挂在销售订单 / 加工单上的状态与待办（非聊天机器人）。"""
from __future__ import annotations

import os
from datetime import datetime, timedelta
from typing import Any, Optional

from urllib.parse import quote

from sqlalchemy import or_
from sqlalchemy.orm import Session

from models import ErpSalesOrder, ErpSalesOrderLine, FgReceipt, ProdMaterialDoc, ProductionOrder

ACTIVE_SO = frozenset({"confirmed", "planning", "executing", "partial_shipped"})
CLOSED_SO = frozenset({"done", "closed", "void"})
ACTIVE_MO = frozenset({"draft", "released", "issuing", "in_process", "qa"})
CLOSED_MO = frozenset({"fg_done", "closed", "void"})

# 首页「今日待办」业务时间窗（天）：交期/下单日/行交期落在窗内才进待办
TODO_LOOKBACK_DAYS = 90


def _stock_short_alerts_enabled() -> bool:
    """缺料告警开关：EMS_AI_STOCK_SHORT=0 关闭（库存未同步时可关，避免满屏假缺料）。"""
    v = (os.environ.get("EMS_AI_STOCK_SHORT") or "1").strip().lower()
    return v not in {"0", "false", "off", "no"}


def _so_list_path(so: ErpSalesOrder) -> str:
    cat = (so.order_category or "board").strip() or "board"
    return {
        "board": "/sales/orders/board",
        "finished": "/sales/orders/finished",
        "repair": "/sales/orders/repair",
        "self_purchase": "/sales/orders/self-purchase",
    }.get(cat, "/sales/orders/board")


def _mo_orders_path(mo: ProductionOrder) -> str:
    parts = [f"mo_id={mo.id}", f"q={quote(mo.mo_no or '')}"]
    if mo.source_so_id:
        parts.append(f"so_id={int(mo.source_so_id)}")
    return "/production/orders?" + "&".join(parts)


def _sev(level: str) -> int:
    return {"critical": 3, "warning": 2, "info": 1}.get(level, 0)


def _alert(
    code: str,
    title: str,
    *,
    level: str = "warning",
    hint: str = "",
    action_path: str = "",
    action_label: str = "",
) -> dict[str, Any]:
    return {
        "code": code,
        "title": title,
        "level": level,
        "hint": hint,
        "action_path": action_path,
        "action_label": action_label,
    }


def _parse_day(s: str) -> Optional[datetime]:
    t = (s or "").strip()[:10]
    if not t:
        return None
    try:
        return datetime.strptime(t, "%Y-%m-%d")
    except ValueError:
        return None


def _todo_cutoff(*, days: int = TODO_LOOKBACK_DAYS) -> datetime:
    return datetime.utcnow() - timedelta(days=max(1, int(days)))


def so_in_todo_window(
    so: ErpSalesOrder,
    lines: Optional[list] = None,
    *,
    days: int = TODO_LOOKBACK_DAYS,
) -> bool:
    """交期/下单日/行交期落在时间窗内；无业务日期时才退回 updated_at。"""
    cutoff = _todo_cutoff(days=days)
    dates: list[datetime] = []
    for raw in (getattr(so, "delivery_date", None), getattr(so, "doc_date", None)):
        d = _parse_day(str(raw or ""))
        if d:
            dates.append(d)
    for ln in lines or []:
        d = _parse_day(str(getattr(ln, "due_date", None) or ""))
        if d:
            dates.append(d)
    if dates:
        return any(d >= cutoff for d in dates)
    ua = getattr(so, "updated_at", None)
    return bool(ua and ua >= cutoff)


def mo_in_todo_window(mo: ProductionOrder, *, days: int = TODO_LOOKBACK_DAYS) -> bool:
    cutoff = _todo_cutoff(days=days)
    ua = getattr(mo, "updated_at", None)
    if ua and ua >= cutoff:
        return True
    ca = getattr(mo, "created_at", None)
    return bool(ca and ca >= cutoff)


def should_alert_need_mrp(
    so: ErpSalesOrder,
    *,
    ordered: float,
    shipped: float,
    has_mos: bool,
) -> bool:
    """尚无加工单需跟催：仅原生 sales，或库管王明确未出货；已出齐/部分出货的导入单不催。"""
    if so.status not in ACTIVE_SO or has_mos:
        return False
    if float(ordered or 0) > 0 and float(shipped or 0) + 1e-6 >= float(ordered or 0):
        return False
    kind = (getattr(so, "order_kind", None) or "").strip()
    if kind == "sales":
        return True
    # kgw_import / 其它：必须明确未出货
    return float(shipped or 0) <= 1e-6 and float(ordered or 0) > 0


def _confirmed_issue_count(db: Session, mo_ids: list[int]) -> int:
    if not mo_ids:
        return 0
    return (
        db.query(ProdMaterialDoc)
        .filter(
            ProdMaterialDoc.mo_id.in_(mo_ids),
            ProdMaterialDoc.kind == "issue",
            ProdMaterialDoc.status == "confirmed",
        )
        .count()
    )


def _fg_posted_qty(db: Session, mo_ids: list[int]) -> float:
    if not mo_ids:
        return 0.0
    rows = (
        db.query(FgReceipt)
        .filter(FgReceipt.mo_id.in_(mo_ids), FgReceipt.status == "posted")
        .all()
    )
    return sum(float(r.qty or 0) for r in rows)


def evaluate_sales_order(db: Session, so_id: int) -> dict[str, Any]:
    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
    if not so:
        raise ValueError("销售订单不存在")
    lines = db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.so_id == so_id).all()
    mos = (
        db.query(ProductionOrder)
        .filter(ProductionOrder.source_so_id == so_id)
        .all()
    )
    mo_ids = [m.id for m in mos]
    open_mos = [m for m in mos if m.status not in CLOSED_MO]
    issue_n = _confirmed_issue_count(db, mo_ids)
    fg_qty = _fg_posted_qty(db, mo_ids)
    mo_fg = sum(float(m.fg_qty or 0) for m in mos)
    ordered = sum(float(ln.qty or 0) for ln in lines)
    shipped = sum(float(ln.shipped_qty or 0) for ln in lines)
    today = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)

    alerts: list[dict[str, Any]] = []
    in_window = so_in_todo_window(so, lines)

    if so.status not in CLOSED_SO and in_window:
        overdue_lines = 0
        cutoff = _todo_cutoff()
        for ln in lines:
            due = _parse_day(ln.due_date or "")
            # 只报「近窗内交期已过」：避免多年前历史逾期占满今日待办
            if (
                due
                and due < today
                and due >= cutoff
                and float(ln.shipped_qty or 0) + 1e-6 < float(ln.qty or 0)
            ):
                overdue_lines += 1
        if overdue_lines:
            alerts.append(
                _alert(
                    "so_overdue",
                    f"交期已过（{overdue_lines} 行未交齐）",
                    level="critical",
                    hint="请核对生产入库与出货进度",
                    action_path=f"{_so_list_path(so)}?highlight={so.id}",
                    action_label="打开订单",
                )
            )

    if should_alert_need_mrp(so, ordered=ordered, shipped=shipped, has_mos=bool(mos)) and in_window:
        alerts.append(
            _alert(
                "so_no_mo",
                "待齐套/指挥台下达加工单",
                level="warning",
                hint="主链：齐套锁帐 → 生产指挥台 → 下达加工单 → 领料 → 过站 → 入库",
                action_path=f"/sales/flow?so_id={so.id}",
                action_label="打开订单流程",
            )
        )
    if so.status in ACTIVE_SO and not lines and in_window:
        alerts.insert(
            0,
            _alert(
                "so_no_lines",
                "订单无明细行",
                level="critical",
                hint="请补明细后再走齐套与指挥台下达",
                action_path=f"{_so_list_path(so)}?highlight={so.id}",
                action_label="打开订单",
            ),
        )

    open_mos_recent = [m for m in open_mos if mo_in_todo_window(m)]
    from board_progress import _mo_pick_satisfied, progress_for_mo

    pick_pending = []
    for m in open_mos_recent:
        try:
            ok, _ = _mo_pick_satisfied(db, m)
        except Exception:
            ok = float(m.issued_sets or 0) > 1e-6
        if not ok:
            pick_pending.append(m)
    if pick_pending:
        alerts.append(
            _alert(
                "so_urge_pick",
                f"有 {len(pick_pending)} 张加工单待领料",
                level="warning",
                hint="应领未齐（含部分领后仍欠料），请发料或先补采购",
                action_path=f"/warehouse/material?so_id={so_id}",
                action_label="去发料",
            )
        )

    if open_mos_recent and not pick_pending:
        gap_mo = None
        gap = ""
        gap_path = ""
        for m in open_mos_recent:
            info = progress_for_mo(db, m)
            lab = str(info.get("stuck_label") or "").strip()
            if lab and lab not in ("可入库",) and "入库" not in lab:
                gap_mo = m
                gap = lab
                gap_path = info.get("path") or ""
                break
        if gap_mo:
            alerts.append(
                _alert(
                    "so_station",
                    f"卡在{gap}",
                    level="warning",
                    hint=f"{gap_mo.mo_no} 这一道还没扫完，不能入库",
                    action_path=gap_path or f"/production/stations?station=smt",
                    action_label=f"去{gap}",
                )
            )
        elif fg_qty + mo_fg <= 0:
            alerts.append(
                _alert(
                    "so_urge_fg",
                    "已领料尚未入库",
                    level="warning",
                    hint="工序已通或可入库，请跟进成品入库",
                    action_path=(
                        (
                            f"/production/fg-receipt?q={quote(open_mos_recent[0].mo_no or '')}"
                            + (
                                f"&so_id={int(open_mos_recent[0].source_so_id)}"
                                if open_mos_recent[0].source_so_id
                                else ""
                            )
                        )
                        if open_mos_recent
                        else "/production/fg-receipt"
                    ),
                    action_label="生产入库",
                )
            )

    fg_ready = bool(mos) and all(
        m.status in ("fg_done", "closed") or float(m.fg_qty or 0) + 1e-6 >= float(m.qty or 0) > 0
        for m in mos
        if m.status != "void"
    )
    from models import DeliveryNote, SalesIssue

    draft_issue = (
        db.query(SalesIssue).filter(SalesIssue.so_id == so.id, SalesIssue.status == "draft").first()
    )
    posted_open = None
    for iss in db.query(SalesIssue).filter(SalesIssue.so_id == so.id, SalesIssue.status == "posted").all():
        has_deli = (
            db.query(DeliveryNote.id)
            .filter(DeliveryNote.issue_id == iss.id, DeliveryNote.status != "void")
            .first()
        )
        if not has_deli:
            posted_open = iss
            break
    draft_deli = (
        db.query(DeliveryNote).filter(DeliveryNote.so_id == so.id, DeliveryNote.status == "draft").first()
    )
    confirmed_deli = (
        db.query(DeliveryNote).filter(DeliveryNote.so_id == so.id, DeliveryNote.status == "confirmed").first()
    )
    so_q = quote(so.so_no or "")
    so_suffix = f"&so_id={int(so.id)}"
    if draft_deli:
        deli_path = f"/shipping/deliveries?id={draft_deli.id}{so_suffix}"
        if so_q:
            deli_path += f"&q={so_q}"
        alerts.append(
            _alert(
                "so_delivery",
                "发货单待确认",
                level="warning",
                hint=f"{draft_deli.delivery_no} 确认后才能对账",
                action_path=deli_path,
                action_label="去发货",
            )
        )
    elif posted_open:
        issue_path = f"/shipping/issues?id={posted_open.id}{so_suffix}"
        if so_q:
            issue_path += f"&q={so_q}"
        from models import SalesIssueBarcode

        has_pack = (
            db.query(SalesIssueBarcode.id)
            .filter(SalesIssueBarcode.issue_id == int(posted_open.id))
            .first()
            is not None
        )
        if not has_pack:
            pack_path = issue_path + ("&" if "?" in issue_path else "?") + "pack=1"
            alerts.append(
                _alert(
                    "so_pack",
                    "出库已过账，待打包",
                    level="warning",
                    hint=f"{posted_open.issue_no} 先登记打包条码再生成发货单",
                    action_path=pack_path,
                    action_label="去打包",
                )
            )
        else:
            alerts.append(
                _alert(
                    "so_delivery",
                    "出库已过账，待发货",
                    level="warning",
                    hint=f"{posted_open.issue_no} 还没生成发货单",
                    action_path=issue_path,
                    action_label="去发货",
                )
            )
    elif fg_ready and ordered > 0 and shipped + 1e-6 < ordered:
        if draft_issue:
            issue_path = f"/shipping/issues?id={draft_issue.id}{so_suffix}"
            if so_q:
                issue_path += f"&q={so_q}"
            alerts.append(
                _alert(
                    "so_ship",
                    "出库单待过账",
                    level="warning",
                    hint=f"{draft_issue.issue_no} 过账后才能发货",
                    action_path=issue_path,
                    action_label="去过账",
                )
            )
        else:
            alerts.append(
                _alert(
                    "so_ship",
                    "成品已入库，待出库发货",
                    level="warning",
                    hint="扫码和入库已过，下一站是销售出库",
                    action_path=f"/shipping/issues?so_id={int(so.id)}&create=1"
                    + (f"&q={so_q}" if so_q else ""),
                    action_label="去出库",
                )
            )
    elif confirmed_deli and so.status not in CLOSED_SO:
        alerts.append(
            _alert(
                "so_finance",
                "发货已确认，待对账关账",
                level="warning",
                hint="收款核销和对账关账仍要人工点",
                action_path=f"/finance/so-recon?so_id={int(so.id)}&so_no={quote(so.so_no or '')}",
                action_label="去对账",
            )
        )

    if so.status in ACTIVE_SO and ordered > 0 and shipped + 1e-6 >= ordered and not alerts:
        alerts.append(
            _alert(
                "so_ship_done",
                "行数量已交齐，可考虑结案",
                level="info",
                hint="出货数量已覆盖订单行",
            )
        )

    alerts.sort(key=lambda a: -_sev(a["level"]))
    top = alerts[0] if alerts else None
    kit_map = _batch_mo_kit_metrics(db, list(open_mos)) if open_mos else {}
    open_kits = [kit_map.get(int(m.id)) or {} for m in open_mos]
    open_kits = [k for k in open_kits if k.get("ai_kit_ratio") is not None]
    if open_kits:
        so_kit_ratio: Any = min(float(k.get("ai_kit_ratio") or 0) for k in open_kits)
        so_kit_missing = sum(int(k.get("ai_kit_missing_count") or 0) for k in open_kits)
    elif mos:
        so_kit_ratio = 1.0
        so_kit_missing = 0
    else:
        so_kit_ratio = None
        so_kit_missing = 0
    return {
        "object_type": "sales_order",
        "object_id": so.id,
        "object_no": so.so_no,
        "status": so.status,
        "summary": {
            "ordered_qty": ordered,
            "shipped_qty": shipped,
            "mo_count": len(mos),
            "open_mo_count": len(open_mos),
            "issue_doc_count": issue_n,
            "fg_qty": fg_qty + mo_fg,
            "ai_kit_ratio": so_kit_ratio,
            "ai_kit_missing_count": so_kit_missing,
        },
        "alert_count": len(alerts),
        "top_alert": top,
        "alerts": alerts,
    }


def evaluate_sales_orders_batch(
    db: Session,
    so_ids: list[int],
    *,
    light: bool = False,
) -> dict[str, dict[str, Any]]:
    """列表页批量智能：一次查库，跳过逐单工序卡点（避免 N 次 progress_for_mo）。

    light=True：跳过齐套库存扫描，首页待办用。
    """
    ids = [int(x) for x in so_ids if x]
    if not ids:
        return {}
    sos = db.query(ErpSalesOrder).filter(ErpSalesOrder.id.in_(ids)).all()
    so_by_id = {int(s.id): s for s in sos}
    lines = db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.so_id.in_(ids)).all()
    lines_by: dict[int, list] = {}
    for ln in lines:
        lines_by.setdefault(int(ln.so_id), []).append(ln)
    mos = db.query(ProductionOrder).filter(ProductionOrder.source_so_id.in_(ids)).all()
    mos_by: dict[int, list] = {}
    all_mo_ids: list[int] = []
    for m in mos:
        sid = int(m.source_so_id or 0)
        if not sid:
            continue
        mos_by.setdefault(sid, []).append(m)
        all_mo_ids.append(int(m.id))

    issue_by_mo: dict[int, int] = {}
    if all_mo_ids:
        from sqlalchemy import func

        for mo_id, cnt in (
            db.query(ProdMaterialDoc.mo_id, func.count(ProdMaterialDoc.id))
            .filter(
                ProdMaterialDoc.mo_id.in_(all_mo_ids),
                ProdMaterialDoc.kind == "issue",
                ProdMaterialDoc.status == "confirmed",
            )
            .group_by(ProdMaterialDoc.mo_id)
            .all()
        ):
            issue_by_mo[int(mo_id)] = int(cnt or 0)

    fg_by_mo: dict[int, float] = {}
    if all_mo_ids:
        fg_rows = (
            db.query(FgReceipt)
            .filter(FgReceipt.mo_id.in_(all_mo_ids), FgReceipt.status == "posted")
            .all()
        )
        for r in fg_rows:
            mid = int(r.mo_id or 0)
            fg_by_mo[mid] = fg_by_mo.get(mid, 0.0) + float(r.qty or 0)

    kit_by_mo = {} if light else (_batch_mo_kit_metrics(db, mos) if mos else {})

    today = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    out: dict[str, dict[str, Any]] = {}
    for sid in ids:
        so = so_by_id.get(sid)
        if not so:
            continue
        so_lines = lines_by.get(sid, [])
        so_mos = mos_by.get(sid, [])
        mo_ids = [int(m.id) for m in so_mos]
        open_mos = [m for m in so_mos if m.status not in CLOSED_MO]
        issue_n = sum(issue_by_mo.get(mid, 0) for mid in mo_ids)
        fg_qty = sum(fg_by_mo.get(mid, 0.0) for mid in mo_ids)
        mo_fg = sum(float(m.fg_qty or 0) for m in so_mos)
        ordered = sum(float(ln.qty or 0) for ln in so_lines)
        shipped = sum(float(ln.shipped_qty or 0) for ln in so_lines)

        # 销售单齐套：取未关闭加工单中最差齐套率 + 缺项合计
        open_kits = [kit_by_mo.get(int(m.id)) or {} for m in open_mos]
        open_kits = [k for k in open_kits if k.get("ai_kit_ratio") is not None]
        if open_kits:
            so_kit_ratio = min(float(k.get("ai_kit_ratio") or 0) for k in open_kits)
            so_kit_missing = sum(int(k.get("ai_kit_missing_count") or 0) for k in open_kits)
        elif so_mos:
            so_kit_ratio = 1.0
            so_kit_missing = 0
        else:
            so_kit_ratio = None
            so_kit_missing = 0

        alerts: list[dict[str, Any]] = []
        in_window = so_in_todo_window(so, so_lines)
        if so.status not in CLOSED_SO and in_window:
            overdue_lines = 0
            cutoff = _todo_cutoff()
            for ln in so_lines:
                due = _parse_day(ln.due_date or "")
                if (
                    due
                    and due < today
                    and due >= cutoff
                    and float(ln.shipped_qty or 0) + 1e-6 < float(ln.qty or 0)
                ):
                    overdue_lines += 1
            if overdue_lines:
                alerts.append(
                    _alert(
                        "so_overdue",
                        f"交期已过（{overdue_lines} 行未交齐）",
                        level="critical",
                        hint="请核对生产入库与出货进度",
                        action_path=f"{_so_list_path(so)}?highlight={so.id}",
                        action_label="打开订单",
                    )
                )
        if should_alert_need_mrp(so, ordered=ordered, shipped=shipped, has_mos=bool(so_mos)) and in_window:
            alerts.append(
                _alert(
                    "so_no_mo",
                    "待齐套/指挥台下达加工单",
                    level="warning",
                    hint="主链：齐套锁帐 → 生产指挥台 → 下达加工单 → 领料 → 过站 → 入库",
                    action_path=f"/sales/flow?so_id={so.id}",
                    action_label="打开订单流程",
                )
            )
        if so.status in ACTIVE_SO and not so_lines and in_window:
            alerts.insert(
                0,
                _alert(
                    "so_no_lines",
                    "订单无明细行",
                    level="critical",
                    hint="请补明细后再走齐套与指挥台下达",
                    action_path=f"{_so_list_path(so)}?highlight={so.id}",
                    action_label="打开订单",
                ),
            )
        open_mos_recent = [m for m in open_mos if mo_in_todo_window(m)]
        from board_progress import _mo_pick_satisfied, progress_for_mo

        pick_pending = []
        for m in open_mos_recent:
            try:
                ok, _ = _mo_pick_satisfied(db, m)
            except Exception:
                ok = float(m.issued_sets or 0) > 1e-6
            if not ok:
                pick_pending.append(m)
        if pick_pending:
            alerts.append(
                _alert(
                    "so_urge_pick",
                    f"有 {len(pick_pending)} 张加工单待领料",
                    level="warning",
                    hint="应领未齐（含部分领后仍欠料），请发料或先补采购",
                    action_path=f"/warehouse/material?so_id={sid}",
                    action_label="去发料",
                )
            )
        if open_mos_recent and not pick_pending:
            gap_mo = None
            gap = ""
            gap_path = ""
            for m in open_mos_recent:
                try:
                    info = progress_for_mo(db, m)
                except Exception:
                    info = {}
                lab = str(info.get("stuck_label") or "").strip()
                if lab and lab not in ("可入库",) and "入库" not in lab:
                    gap_mo = m
                    gap = lab
                    gap_path = str(info.get("path") or "")
                    break
            if gap_mo:
                alerts.append(
                    _alert(
                        "so_station",
                        f"卡在{gap}",
                        level="warning",
                        hint=f"{gap_mo.mo_no} 这一道还没扫完，不能入库",
                        action_path=gap_path or "/production/stations?station=smt",
                        action_label=f"去{gap}",
                    )
                )
            elif fg_qty + mo_fg <= 0:
                mo0 = open_mos_recent[0]
                fg_path = (
                    f"/production/fg-receipt?q={quote(mo0.mo_no or '')}"
                    + (f"&so_id={int(mo0.source_so_id)}" if mo0.source_so_id else f"&so_id={sid}")
                )
                alerts.append(
                    _alert(
                        "so_urge_fg",
                        "已领料尚未入库",
                        level="warning",
                        hint="工序已通或可入库，请跟进成品入库",
                        action_path=fg_path,
                        action_label="生产入库",
                    )
                )
        alerts.sort(key=lambda a: -_sev(a["level"]))
        top = alerts[0] if alerts else None
        out[str(sid)] = {
            "object_type": "sales_order",
            "object_id": so.id,
            "object_no": so.so_no,
            "status": so.status,
            "summary": {
                "ordered_qty": ordered,
                "shipped_qty": shipped,
                "mo_count": len(so_mos),
                "open_mo_count": len(open_mos),
                "issue_doc_count": issue_n,
                "fg_qty": fg_qty + mo_fg,
                "ai_kit_ratio": so_kit_ratio,
                "ai_kit_missing_count": so_kit_missing,
            },
            "alert_count": len(alerts),
            "top_alert": top,
            "alerts": alerts,
        }
    return out


def _batch_mo_kit_metrics(
    db: Session, mos: list[ProductionOrder]
) -> dict[int, dict[str, Any]]:
    """批量齐套（增强）：可发 = 已领 + 库存，对比 BOM 应领。

    返回 mo_id → {ai_kit_ratio, ai_kit_missing_count}
    """
    from collections import defaultdict

    from engineering_service import normalize_code
    from models import BomLine, ProdMaterialLine, WarehouseMaterial

    if not mos:
        return {}
    mo_ids = [int(m.id) for m in mos]
    bom_ids = {int(m.bom_model_id) for m in mos if m.bom_model_id}
    bom_by: dict[int, list] = defaultdict(list)
    if bom_ids:
        for bl in (
            db.query(BomLine)
            .filter(BomLine.bom_model_id.in_(tuple(bom_ids)), BomLine.is_active.is_(True))
            .all()
        ):
            bom_by[int(bl.bom_model_id)].append(bl)

    docs = (
        db.query(ProdMaterialDoc)
        .filter(
            ProdMaterialDoc.mo_id.in_(tuple(mo_ids)),
            ProdMaterialDoc.kind.in_(("issue", "supplement", "return")),
            ProdMaterialDoc.status == "confirmed",
        )
        .all()
    )
    issued_by_mo: dict[int, dict[str, float]] = defaultdict(dict)
    if docs:
        doc_info = {d.id: d for d in docs}
        for ln in db.query(ProdMaterialLine).filter(ProdMaterialLine.doc_id.in_(tuple(doc_info))).all():
            doc = doc_info.get(ln.doc_id)
            code = (ln.material_code or "").strip()
            if not doc or not code:
                continue
            key = normalize_code(code)
            sign = -1.0 if doc.kind == "return" else 1.0
            bucket = issued_by_mo[int(doc.mo_id)]
            bucket[key] = round(bucket.get(key, 0.0) + sign * float(ln.qty or 0), 4)

    raw_codes: set[str] = set()
    for lines in bom_by.values():
        for bl in lines:
            c = (bl.material_code or "").strip()
            if c:
                raw_codes.add(c)
    stock_by: dict[str, float] = defaultdict(float)
    if raw_codes:
        for code, qty in (
            db.query(WarehouseMaterial.material_code, WarehouseMaterial.qty)
            .filter(WarehouseMaterial.material_code.in_(tuple(raw_codes)))
            .all()
        ):
            key = normalize_code(str(code or ""))
            if key:
                stock_by[key] = round(stock_by[key] + float(qty or 0), 4)

    out: dict[int, dict[str, Any]] = {}
    for mo in mos:
        mid = int(mo.id)
        order_qty = float(mo.qty or 0)
        lines = bom_by.get(int(mo.bom_model_id or 0), [])
        issued_map = issued_by_mo.get(mid, {})
        if not lines:
            if order_qty <= 0:
                out[mid] = {"ai_kit_ratio": 1.0, "ai_kit_missing_count": 0, "shortage_lines": []}
            else:
                ratio = min(1.0, max(0.0, float(mo.issued_sets or 0) / order_qty))
                out[mid] = {
                    "ai_kit_ratio": round(ratio, 4),
                    "ai_kit_missing_count": 0 if ratio >= 1.0 - 1e-6 else 1,
                    "shortage_lines": [],
                }
            continue
        required_total = 0.0
        covered_total = 0.0
        missing = 0
        shortage_lines: list[dict[str, Any]] = []
        for bl in lines:
            code = (bl.material_code or "").strip()
            if not code:
                continue
            key = normalize_code(code)
            required = round(float(bl.qty_per or 0) * order_qty, 4)
            if required <= 1e-9:
                continue
            issued = round(max(0.0, float(issued_map.get(key) or 0)), 4)
            stock = round(max(0.0, float(stock_by.get(key) or 0)), 4)
            covered = min(required, issued + stock)
            required_total += required
            covered_total += covered
            gap = round(max(0.0, required - issued - stock), 4)
            if gap > 1e-6:
                missing += 1
                shortage_lines.append(
                    {
                        "material_code": code,
                        "material_name": (bl.material_name or "").strip(),
                        "required_qty": required,
                        "issued_qty": issued,
                        "stock_qty": stock,
                        "gap_qty": gap,
                    }
                )
        if required_total <= 1e-9:
            out[mid] = {"ai_kit_ratio": 1.0, "ai_kit_missing_count": 0, "shortage_lines": []}
        else:
            out[mid] = {
                "ai_kit_ratio": round(covered_total / required_total, 4),
                "ai_kit_missing_count": missing,
                "shortage_lines": shortage_lines,
            }
    return out


def mo_shortage_detail(db: Session, mo_id: int) -> dict[str, Any]:
    """加工单缺料明细（弹窗用）。"""
    mo = db.query(ProductionOrder).filter(ProductionOrder.id == int(mo_id)).first()
    if not mo:
        raise ValueError("加工单不存在")
    kit = _batch_mo_kit_metrics(db, [mo]).get(int(mo.id)) or {}
    return {
        "mo_id": mo.id,
        "mo_no": mo.mo_no,
        "ai_kit_ratio": kit.get("ai_kit_ratio"),
        "ai_kit_missing_count": kit.get("ai_kit_missing_count"),
        "items": kit.get("shortage_lines") or [],
    }


def _batch_mo_rework_flags(db: Session, mo_ids: list[int]) -> dict[int, dict[str, Any]]:
    """连续工序不合格 / QA 不良 → 返工风险。返回 mo_id → {fail_streak, qa_fail}。"""
    from collections import defaultdict

    from models import ProcessStationRecord, ProductionQa

    if not mo_ids:
        return {}
    out: dict[int, dict[str, Any]] = {int(i): {"fail_streak": 0, "qa_fail": 0.0} for i in mo_ids}

    rows = (
        db.query(ProcessStationRecord)
        .filter(ProcessStationRecord.mo_id.in_(tuple(mo_ids)))
        .order_by(ProcessStationRecord.mo_id, ProcessStationRecord.created_at.desc())
        .all()
    )
    by_mo: dict[int, list] = defaultdict(list)
    for r in rows:
        mid = int(r.mo_id or 0)
        if len(by_mo[mid]) >= 5:
            continue
        by_mo[mid].append(r)
    for mid, recs in by_mo.items():
        streak = 0
        for r in recs:
            if (r.result or "") == "fail" or float(r.fail_qty or 0) > 1e-6:
                streak += 1
            else:
                break
        out.setdefault(mid, {"fail_streak": 0, "qa_fail": 0.0})["fail_streak"] = streak

    for mid, fail in (
        db.query(ProductionQa.mo_id, ProductionQa.fail_qty)
        .filter(
            ProductionQa.mo_id.in_(tuple(mo_ids)),
            ProductionQa.status == "judged",
            ProductionQa.fail_qty > 0,
        )
        .all()
    ):
        m = int(mid or 0)
        bucket = out.setdefault(m, {"fail_streak": 0, "qa_fail": 0.0})
        bucket["qa_fail"] = round(float(bucket.get("qa_fail") or 0) + float(fail or 0), 4)

    for mo in db.query(ProductionOrder).filter(ProductionOrder.id.in_(tuple(mo_ids))).all():
        mid = int(mo.id)
        bucket = out.setdefault(mid, {"fail_streak": 0, "qa_fail": 0.0})
        mo_fail = float(mo.qa_fail_qty or 0)
        if mo_fail > float(bucket.get("qa_fail") or 0):
            bucket["qa_fail"] = mo_fail
    return out


def _derive_mo_stuck_code(alerts: list[dict[str, Any]]) -> str:
    """卡点码：wait_pick / no_scan / wait_fg（与方案字段一致）。"""
    codes = {str(a.get("code") or "") for a in alerts}
    if "mo_urge_pick" in codes or "mo_stock_short" in codes:
        return "wait_pick"
    if "mo_station" in codes or "mo_stalled" in codes or "mo_rework_risk" in codes:
        return "no_scan"
    if "mo_urge_fg" in codes:
        return "wait_fg"
    return ""


def evaluate_production_orders_batch(
    db: Session,
    mo_ids: list[int],
    *,
    include_station: bool = False,
    max_n: int = 200,
    light: bool = False,
) -> dict[str, dict[str, Any]]:
    """加工单智能批量：一次预取领料/入库/齐套；默认跳过工序机台扫（避免 N× progress_for_mo）。

    列表/首页传 include_station=False；单卡详情可用 True 或走 evaluate_production_order。
    light=True：首页待办加速——跳过齐套库存扫、返工统计、逐单 pick_satisfied / 机台 maps。
    summary 含 ai_stuck_code / ai_kit_ratio / ai_kit_missing_count。
    """
    from sqlalchemy import func

    ids: list[int] = []
    seen: set[int] = set()
    for x in mo_ids or []:
        try:
            mid = int(x)
        except (TypeError, ValueError):
            continue
        if mid <= 0 or mid in seen:
            continue
        seen.add(mid)
        ids.append(mid)
        if len(ids) >= max(1, int(max_n or 200)):
            break
    if not ids:
        return {}

    mos = db.query(ProductionOrder).filter(ProductionOrder.id.in_(ids)).all()
    mo_by = {int(m.id): m for m in mos}
    kit_by: dict[int, dict[str, Any]] = {} if light else _batch_mo_kit_metrics(db, mos)
    rework_by: dict[int, dict[str, Any]] = {} if light else _batch_mo_rework_flags(db, ids)

    pick_ok_by: dict[int, bool] = {}
    count_maps = None
    if light:
        # 轻量：用已领套数近似「是否已开领」
        for m in mos:
            pick_ok_by[int(m.id)] = float(m.issued_sets or 0) > 1e-6
    else:
        from board_progress import _mo_pick_satisfied

        for m in mos:
            try:
                ok, _ = _mo_pick_satisfied(db, m)
            except Exception:
                ok = float(m.issued_sets or 0) > 1e-6
            pick_ok_by[int(m.id)] = bool(ok)
        need_station = [
            m
            for m in mos
            if pick_ok_by.get(int(m.id), False)
            and m.status in ACTIVE_MO
            and float(m.fg_qty or 0) + 1e-6 < float(m.qty or 0)
        ]
        if need_station:
            try:
                from board_progress import load_device_count_maps

                pns = [(m.source_so_no or "").strip() for m in need_station if (m.source_so_no or "").strip()]
                if pns:
                    count_maps = load_device_count_maps(db, list(set(pns)))
            except Exception:
                count_maps = None

    issue_by_mo: dict[int, int] = {
        int(mo_id): int(cnt or 0)
        for mo_id, cnt in (
            db.query(ProdMaterialDoc.mo_id, func.count(ProdMaterialDoc.id))
            .filter(
                ProdMaterialDoc.mo_id.in_(ids),
                ProdMaterialDoc.kind == "issue",
                ProdMaterialDoc.status == "confirmed",
            )
            .group_by(ProdMaterialDoc.mo_id)
            .all()
        )
    }
    fg_by_mo: dict[int, float] = {}
    for r in (
        db.query(FgReceipt)
        .filter(FgReceipt.mo_id.in_(ids), FgReceipt.status == "posted")
        .all()
    ):
        mid = int(r.mo_id or 0)
        fg_by_mo[mid] = fg_by_mo.get(mid, 0.0) + float(r.qty or 0)

    now = datetime.utcnow()
    stale_days = 3
    out: dict[str, dict[str, Any]] = {}
    for mid in ids:
        mo = mo_by.get(mid)
        if not mo:
            continue
        issue_n = issue_by_mo.get(mid, 0)
        fg = max(fg_by_mo.get(mid, 0.0), float(mo.fg_qty or 0))
        qty = float(mo.qty or 0)
        issued = float(mo.issued_sets or 0)
        stale = bool(
            mo.updated_at
            and mo.status in ACTIVE_MO
            and mo.updated_at < now - timedelta(days=stale_days)
        )
        alerts: list[dict[str, Any]] = []

        if mo.status in {"released", "issuing", "in_process"} and not pick_ok_by.get(mid, False):
            if mo_in_todo_window(mo):
                alerts.append(
                    _alert(
                        "mo_urge_pick",
                        "催领料：应领未齐" if issued > 0 else "催领料：尚未确认领料",
                        level="critical" if stale else "warning",
                        hint="下达后请按 BOM 发料（部分领后仍欠料也催）",
                        action_path=_mo_orders_path(mo).replace("/production/orders", "/warehouse/material")
                        if "/production/orders" in _mo_orders_path(mo)
                        else "/warehouse/material",
                        action_label="去发料",
                    )
                )

        kit_info = kit_by.get(mid) or {}
        kit_ratio = float(kit_info.get("ai_kit_ratio") or 0)
        kit_missing = int(kit_info.get("ai_kit_missing_count") or 0)
        if (
            _stock_short_alerts_enabled()
            and mo.status in {"released", "issuing", "in_process", "draft"}
            and kit_missing > 0
            and kit_ratio < 1.0 - 1e-6
            and mo_in_todo_window(mo)
        ):
            alerts.append(
                _alert(
                    "mo_stock_short",
                    f"缺料风险：缺 {kit_missing} 项",
                    level="critical" if kit_ratio < 0.5 else "warning",
                    hint="库存+已领仍盖不住 BOM 应领，发料前请先补料",
                    action_path=_mo_orders_path(mo),
                    action_label="看加工单",
                )
            )

        rework = rework_by.get(mid) or {}
        fail_streak = int(rework.get("fail_streak") or 0)
        qa_fail = float(rework.get("qa_fail") or 0)
        if mo.status in ACTIVE_MO and (fail_streak >= 3 or qa_fail >= 2):
            detail = (
                f"连续 {fail_streak} 次工序不良"
                if fail_streak >= 3
                else f"QA 不良累计 {qa_fail:g}"
            )
            alerts.append(
                _alert(
                    "mo_rework_risk",
                    f"返工风险：{detail}",
                    level="critical" if fail_streak >= 3 or qa_fail >= 5 else "warning",
                    hint="建议暂停下批投料，先查不良原因",
                    action_path=_mo_orders_path(mo),
                    action_label="加工单",
                )
            )

        if (
            mo.status in ACTIVE_MO
            and pick_ok_by.get(mid, False)
            and qty > 0
            and fg + 1e-6 < qty
        ):
            station_info: dict[str, Any] = {}
            # 列表批量：共享 count_maps；单卡 include_station=True 时无 maps 也扫工序
            if count_maps is not None or include_station:
                try:
                    from board_progress import progress_for_mo

                    station_info = progress_for_mo(db, mo, count_maps=count_maps) or {}
                except Exception:
                    station_info = {}
            stuck_lab = str(station_info.get("stuck_label") or "").strip()
            # 「领料」由催领料告警覆盖；「可入库」走催入库；其余为真实工序卡点
            if stuck_lab and stuck_lab not in ("领料", "可入库") and "入库" not in stuck_lab:
                alerts.append(
                    _alert(
                        "mo_station",
                        f"卡在{stuck_lab}",
                        level="warning",
                        hint="这一道还没合格，不能入库",
                        action_path=station_info.get("path") or "",
                        action_label=f"去{stuck_lab}",
                    )
                )
            else:
                alerts.append(
                    _alert(
                        "mo_urge_fg",
                        f"催入库：已入 {fg:g}/{qty:g}",
                        level="warning",
                        hint="已领料且工序可入库，请跟进成品入库",
                        action_path=(
                            f"/production/fg-receipt?q={quote(mo.mo_no or '')}"
                            + (f"&so_id={int(mo.source_so_id)}" if mo.source_so_id else "")
                        ),
                        action_label="入库单",
                    )
                )

        if stale and mo.status in ACTIVE_MO:
            alerts.append(
                _alert(
                    "mo_stalled",
                    f"超过 {stale_days} 天无进展",
                    level="info",
                    hint="请确认是否停工或缺料",
                    action_path=_mo_orders_path(mo),
                    action_label="加工单",
                )
            )

        if mo.source_so_id and mo.status == "draft":
            alerts.append(
                _alert(
                    "mo_need_release",
                    "草稿待下达",
                    level="info",
                    hint="下达后才能领料与过站",
                    action_path=_mo_orders_path(mo),
                    action_label="加工单",
                )
            )

        alerts.sort(key=lambda a: -_sev(a["level"]))
        top = alerts[0] if alerts else None
        stuck = _derive_mo_stuck_code(alerts)
        out[str(mid)] = {
            "object_type": "production_order",
            "object_id": mo.id,
            "object_no": mo.mo_no,
            "status": mo.status,
            "source_so_id": mo.source_so_id,
            "source_so_no": mo.source_so_no,
            "summary": {
                "qty": qty,
                "issued_sets": issued,
                "fg_qty": fg,
                "issue_doc_count": issue_n,
                "ai_stuck_code": stuck,
                "ai_kit_ratio": kit_ratio,
                "ai_kit_missing_count": kit_missing,
            },
            "alert_count": len(alerts),
            "top_alert": top,
            "alerts": alerts,
        }
    return out


def evaluate_production_order(db: Session, mo_id: int) -> dict[str, Any]:
    """单加工单详情：含工序卡点（progress_for_mo）。"""
    batch = evaluate_production_orders_batch(db, [mo_id], include_station=True, max_n=1)
    row = batch.get(str(int(mo_id)))
    if not row:
        raise ValueError("加工单不存在")
    return row


_TODO_CACHE: dict[str, Any] = {"at": 0.0, "payload": None}
_TODO_CACHE_TTL_SEC = 45.0


def list_smart_todos(db: Session, *, limit: int = 40, light: bool = True) -> dict[str, Any]:
    """首页待办：近窗内活跃 SO / MO 报警，按严重度排序（WP-B + Sprint-1 batch）。

    默认 light=True：缩小候选集、跳过齐套/机台重扫，并短缓存，避免首页 20s 超时。
    """
    import time

    limit = max(1, min(int(limit or 40), 100))
    cache_key = f"l{int(bool(light))}:{limit}"
    now = time.time()
    cached = _TODO_CACHE.get("payload")
    if (
        cached
        and _TODO_CACHE.get("key") == cache_key
        and now - float(_TODO_CACHE.get("at") or 0) < _TODO_CACHE_TTL_SEC
    ):
        return cached

    todos: list[dict[str, Any]] = []
    cutoff = _todo_cutoff()
    cutoff_day = cutoff.strftime("%Y-%m-%d")
    # 首页轻量：最多扫 48 条；完整模式仍可到 120（不再 200）
    scan_n = 48 if light else 120

    mos = (
        db.query(ProductionOrder)
        .filter(
            ProductionOrder.status.in_(list(ACTIVE_MO)),
            ProductionOrder.updated_at >= cutoff,
        )
        .order_by(ProductionOrder.updated_at.desc())
        .limit(scan_n)
        .all()
    )
    mo_candidates = [m for m in mos if mo_in_todo_window(m)]
    mo_intel = evaluate_production_orders_batch(
        db,
        [int(m.id) for m in mo_candidates],
        include_station=False,
        max_n=scan_n,
        light=light,
    )
    for m in mo_candidates:
        intel = mo_intel.get(str(int(m.id)))
        if not intel:
            continue
        for a in intel["alerts"]:
            if a["level"] == "info" and a["code"] == "mo_need_release":
                continue
            todos.append(
                {
                    "object_type": "production_order",
                    "object_id": m.id,
                    "object_no": m.mo_no,
                    "title": a["title"],
                    "level": a["level"],
                    "hint": a["hint"],
                    "code": a["code"],
                    "path": a.get("action_path") or "/production/orders",
                    "extra": m.source_so_no or "",
                }
            )

    sos = (
        db.query(ErpSalesOrder)
        .filter(
            ErpSalesOrder.status.in_(list(ACTIVE_SO)),
            or_(
                ErpSalesOrder.doc_date >= cutoff_day,
                ErpSalesOrder.delivery_date >= cutoff_day,
            ),
        )
        .order_by(ErpSalesOrder.delivery_date.desc(), ErpSalesOrder.id.desc())
        .limit(scan_n)
        .all()
    )
    so_ids = [int(s.id) for s in sos]
    so_intel = evaluate_sales_orders_batch(db, so_ids, light=light)
    lines_by: dict[int, list] = {}
    if so_ids:
        for ln in db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.so_id.in_(so_ids)).all():
            lines_by.setdefault(int(ln.so_id), []).append(ln)

    for so in sos:
        sid = int(so.id)
        lines = lines_by.get(sid, [])
        if not so_in_todo_window(so, lines):
            continue
        intel = so_intel.get(str(sid))
        if not intel:
            continue
        for a in intel["alerts"]:
            if a["level"] == "info":
                continue
            if a["code"] == "so_no_mo" and (so.order_kind or "") != "sales":
                shipped = sum(float(ln.shipped_qty or 0) for ln in lines)
                if shipped > 1e-6:
                    continue
            todos.append(
                {
                    "object_type": "sales_order",
                    "object_id": so.id,
                    "object_no": so.so_no,
                    "title": a["title"],
                    "level": a["level"],
                    "hint": a["hint"],
                    "code": a["code"],
                    "path": a.get("action_path") or "/sales/orders",
                    "extra": so.customer_name or "",
                }
            )

    todos.sort(key=lambda t: (-_sev(t["level"]), t["object_no"]))
    seen_k: set[str] = set()
    uniq: list[dict[str, Any]] = []
    for t in todos:
        k = f"{t['object_type']}:{t['object_id']}:{t['code']}"
        if k in seen_k:
            continue
        seen_k.add(k)
        uniq.append(t)
        if len(uniq) >= limit:
            break

    counts = {"critical": 0, "warning": 0, "info": 0}
    for t in uniq:
        counts[t["level"]] = counts.get(t["level"], 0) + 1

    payload = {
        "items": uniq,
        "total": len(uniq),
        "counts": counts,
        "lookback_days": TODO_LOOKBACK_DAYS,
        "light": bool(light),
    }
    _TODO_CACHE["at"] = now
    _TODO_CACHE["key"] = cache_key
    _TODO_CACHE["payload"] = payload
    return payload
