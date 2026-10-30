"""仓管智能体：待确认发料/待办队列（仅催办，不自动扣账）。"""
from __future__ import annotations

from typing import Any, Optional
from urllib.parse import quote

from sqlalchemy.orm import Session

from models import DeliveryNote, ErpSalesOrder, ProductionOrder, SalesIssue
from production_service import get_material_doc, list_material_docs, material_doc_to_dict


def _so_no(db: Session, so_id: Optional[int]) -> str:
    if not so_id:
        return ""
    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
    return (so.so_no if so else "") or ""


def _resolve_so_id(db: Session, *, so_id: Optional[int], so_no: str = "", issue_id: Optional[int] = None) -> Optional[int]:
    if so_id:
        return int(so_id)
    if issue_id:
        iss = db.query(SalesIssue).filter(SalesIssue.id == int(issue_id)).first()
        if iss and iss.so_id:
            return int(iss.so_id)
        if iss and (iss.so_no or "").strip():
            so_no = iss.so_no or so_no
    no = (so_no or "").strip()
    if no:
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == no).first()
        if so:
            return int(so.id)
    return None


def list_warehouse_board(db: Session, *, q: str = "", limit: int = 40) -> dict[str, Any]:
    """待确认领料草稿队列 + 说明（确认须在领料页人工点）。"""
    docs = list_material_docs(db, kind="issue", limit=200)
    items: list[dict[str, Any]] = []
    qq = (q or "").strip().lower()

    for doc in docs:
        if doc.status != "draft":
            continue
        mo = db.query(ProductionOrder).filter(ProductionOrder.id == doc.mo_id).first()
        so_id = mo.source_so_id if mo else None
        so_no = _so_no(db, so_id)
        if qq:
            blob = f"{doc.doc_no} {doc.mo_no} {so_no}".lower()
            if qq not in blob:
                continue
        _, lines = get_material_doc(db, doc.id)
        d = material_doc_to_dict(doc, lines)
        items.append(
            {
                "doc_id": doc.id,
                "doc_no": doc.doc_no,
                "mo_id": doc.mo_id,
                "mo_no": doc.mo_no,
                "so_id": so_id,
                "so_no": so_no,
                "status": doc.status,
                "line_count": len(lines),
                "created_by": doc.created_by or "",
                "created_at": doc.created_at.isoformat() if doc.created_at else "",
                "agent_message": "待仓管在领料页确认发料（智能体不自动扣账）",
                "primary_action": {
                    "code": "open_confirm",
                    "label": "去确认发料",
                    "executable": False,
                    "navigate": (
                        f"/production/material?id={doc.id}"
                        + (f"&so_id={int(so_id)}" if so_id else "")
                        + (f"&q={quote(doc.doc_no or doc.mo_no or '')}" if (doc.doc_no or doc.mo_no) else "")
                    ),
                },
                "lines_preview": [
                    f"{ln.material_code}×{ln.qty}" for ln in lines[:5]
                ],
            }
        )
        if len(items) >= limit:
            break

    ship_items: list[dict[str, Any]] = []
    issues = (
        db.query(SalesIssue)
        .filter(SalesIssue.status == "draft")
        .order_by(SalesIssue.id.desc())
        .limit(100)
        .all()
    )
    for row in issues:
        blob = f"{row.issue_no} {row.so_no} {row.customer_name}".lower()
        if qq and qq not in blob:
            continue
        sid = _resolve_so_id(db, so_id=row.so_id, so_no=row.so_no or "")
        issue_parts = [f"id={int(row.id)}"]
        if sid:
            issue_parts.append(f"so_id={int(sid)}")
        if row.issue_no:
            issue_parts.append(f"q={quote(row.issue_no)}")
        ship_items.append(
            {
                "kind": "sales_issue",
                "doc_id": row.id,
                "doc_no": row.issue_no,
                "so_id": sid,
                "so_no": row.so_no or _so_no(db, sid),
                "customer_name": row.customer_name or "",
                "status": row.status,
                "agent_message": "销售出库草稿待过账。智能体不自动扣成品库存。",
                "primary_action": {
                    "code": "open_post_issue",
                    "label": "去过账出库",
                    "executable": False,
                    "navigate": "/shipping/issues?" + "&".join(issue_parts),
                },
            }
        )

    # 已过账出库、尚未生成发货单
    dn_issue_ids = {
        int(r[0])
        for r in db.query(DeliveryNote.issue_id)
        .filter(DeliveryNote.status != "void", DeliveryNote.issue_id.isnot(None))
        .all()
        if r[0]
    }
    posted_issues = (
        db.query(SalesIssue)
        .filter(SalesIssue.status == "posted")
        .order_by(SalesIssue.id.desc())
        .limit(100)
        .all()
    )
    for row in posted_issues:
        if row.id in dn_issue_ids:
            continue
        blob = f"{row.issue_no} {row.so_no} {row.customer_name}".lower()
        if qq and qq not in blob:
            continue
        sid = _resolve_so_id(db, so_id=row.so_id, so_no=row.so_no or "")
        issue_parts = [f"id={int(row.id)}"]
        if sid:
            issue_parts.append(f"so_id={int(sid)}")
        if row.issue_no:
            issue_parts.append(f"q={quote(row.issue_no)}")
        from models import SalesIssueBarcode

        has_pack = (
            db.query(SalesIssueBarcode.id)
            .filter(SalesIssueBarcode.issue_id == int(row.id))
            .first()
            is not None
        )
        ship_items.append(
            {
                "kind": "sales_issue_posted",
                "doc_id": row.id,
                "doc_no": row.issue_no,
                "so_id": sid,
                "so_no": row.so_no or _so_no(db, sid),
                "customer_name": row.customer_name or "",
                "status": row.status,
                "agent_message": (
                    "出库已过账，待登记打包条码后再生成发货。智能体不代办。"
                    if not has_pack
                    else "出库已过账且已打包，待生成发货单。智能体不代建发货。"
                ),
                "primary_action": {
                    "code": "open_pack" if not has_pack else "open_create_delivery",
                    "label": "去打包" if not has_pack else "去生成发货",
                    "executable": False,
                    "navigate": "/shipping/issues?"
                    + "&".join(issue_parts + (["pack=1"] if not has_pack else [])),
                },
            }
        )

    deliveries = (
        db.query(DeliveryNote)
        .filter(DeliveryNote.status == "draft")
        .order_by(DeliveryNote.id.desc())
        .limit(100)
        .all()
    )
    for row in deliveries:
        blob = f"{row.delivery_no} {row.issue_no} {row.so_no} {row.customer_name}".lower()
        if qq and qq not in blob:
            continue
        sid = _resolve_so_id(
            db,
            so_id=row.so_id,
            so_no=row.so_no or "",
            issue_id=getattr(row, "issue_id", None),
        )
        deli_parts = [f"id={int(row.id)}"]
        if sid:
            deli_parts.append(f"so_id={int(sid)}")
        if row.delivery_no:
            deli_parts.append(f"q={quote(row.delivery_no)}")
        ship_items.append(
            {
                "kind": "delivery",
                "doc_id": row.id,
                "doc_no": row.delivery_no,
                "so_id": sid,
                "so_no": row.so_no or _so_no(db, sid),
                "customer_name": row.customer_name or "",
                "status": row.status,
                "agent_message": "发货单待确认。确认后才生成应收，智能体不代确认。",
                "primary_action": {
                    "code": "open_confirm_delivery",
                    "label": "去确认发货",
                    "executable": False,
                    "navigate": "/shipping/deliveries?" + "&".join(deli_parts),
                },
            }
        )

    # 客供 / 入库汇合 / 预生产 / 齐套：镜像流程链下一步
    _HUB_CODES = {
        "hint_material_inbound": (
            "material_inbound",
            "物料入库未就绪：客供请入客户货主，自购走采购入库。",
        ),
        "hint_pre_production": ("pre_production", "入库已汇合，待确认预生产计划。"),
        "hint_mc_kitting": ("mc_kitting", "预生产已就绪，待物料齐套锁帐。"),
    }
    cs_items: list[dict[str, Any]] = []
    try:
        from flow_chain_service import batch_flow_board_summaries

        sos = (
            db.query(ErpSalesOrder)
            .filter(ErpSalesOrder.status.in_(("confirmed", "planning", "executing", "partial_shipped")))
            .order_by(ErpSalesOrder.id.desc())
            .limit(80)
            .all()
        )
        summaries = batch_flow_board_summaries(db, [int(s.id) for s in sos]) if sos else {}
        for so in sos:
            chain = summaries.get(int(so.id)) or {}
            acts = list(chain.get("next_actions") or [])
            a0 = acts[0] if acts else None
            code = str((a0 or {}).get("code") or "")
            if not a0 or code not in _HUB_CODES:
                continue
            kind, msg = _HUB_CODES[code]
            so_no = (so.so_no or "").strip()
            seed_q = (getattr(so, "external_po_no", None) or so_no or "").strip()
            if qq:
                blob = (
                    f"{so_no} {seed_q} {so.customer_name or ''} "
                    f"{getattr(so, 'customer_code', '') or ''}"
                ).lower()
                if qq not in blob:
                    continue
            nav = str(a0.get("navigate") or "").strip()
            if not nav:
                if code == "hint_material_inbound":
                    nav = f"/warehouse/material-inbounds?so_id={int(so.id)}" + (
                        f"&q={quote(seed_q)}" if seed_q else ""
                    )
                elif code == "hint_pre_production":
                    nav = f"/planning/pre-production?so_id={int(so.id)}" + (
                        f"&q={quote(seed_q)}" if seed_q else ""
                    )
                else:
                    nav = f"/planning/mc-kitting?so_id={int(so.id)}" + (
                        f"&q={quote(seed_q)}" if seed_q else ""
                    )
            cs_items.append(
                {
                    "kind": kind,
                    "doc_id": 0,
                    "doc_no": so_no,
                    "so_id": so.id,
                    "so_no": so_no,
                    "customer_name": so.customer_name or "",
                    "status": so.status or "",
                    "agent_message": msg,
                    "primary_action": {
                        "code": code,
                        "label": str(a0.get("label") or "去处理"),
                        "executable": False,
                        "navigate": nav,
                    },
                }
            )
            if len(cs_items) >= limit:
                break
    except Exception:
        cs_items = []

    return {
        "agent": "仓管智能体",
        "mode": "warehouse_m3",
        "description": "物料入库、生产领料、出库/发货；客供入客户货主后领料；全部须人工点",
        "items": items,
        "cs_items": cs_items[:limit],
        "ship_items": ship_items[:limit],
        "total": len(items),
        "counts": {
            "pending_confirm": len(items),
            "pending_customer_supply": sum(1 for x in cs_items if x["kind"] == "customer_supply"),
            "pending_hub": sum(1 for x in cs_items if x["kind"] != "customer_supply"),
            "pending_issue": sum(1 for x in ship_items if x["kind"] in ("sales_issue", "sales_issue_posted")),
            "pending_delivery": sum(1 for x in ship_items if x["kind"] == "delivery"),
        },
        "policy": "C_prompt_only",
    }
