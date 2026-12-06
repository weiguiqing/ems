"""加工单二合一视图：料（齐套/锁/领）+ 板（过站/WIP）+ 库（入库）一条链。"""
from __future__ import annotations

from typing import Any, Optional
from urllib.parse import quote

from sqlalchemy.orm import Session

from models import FgReceipt, ProdMaterialDoc, ProductionOrder, SalesIssue


def fusion_for_mo(db: Session, mo_id: int) -> dict[str, Any]:
    from board_progress import progress_for_mo
    from mc_kitting_lock import active_lock_for_so
    from production_service import attach_mo_components, get_mo, mo_to_dict

    mo = get_mo(db, mo_id)
    base = mo_to_dict(mo)
    attach_mo_components(db, [base])

    lock = None
    soft_lock = False
    if mo.source_so_id:
        from mc_kitting_lock import is_soft_material_lock

        lk = active_lock_for_so(db, int(mo.source_so_id))
        if lk:
            soft_lock = is_soft_material_lock(db, lk)
            lock = {
                "status": lk.status,
                "status_label": "已锁帐" if soft_lock else "已锁料扣账",
                "soft_lock": soft_lock,
                "lock_no": lk.lock_no or "",
                "lock_id": lk.id,
                "total_qty": float(lk.total_qty or 0),
                "line_count": int(lk.line_count or 0),
            }

    board = progress_for_mo(db, mo)
    docs = (
        db.query(ProdMaterialDoc)
        .filter(ProdMaterialDoc.mo_id == mo.id)
        .order_by(ProdMaterialDoc.id.desc())
        .limit(30)
        .all()
    )
    fg_docs = (
        db.query(FgReceipt)
        .filter(FgReceipt.mo_id == mo.id)
        .order_by(FgReceipt.id.desc())
        .limit(20)
        .all()
    )

    material_docs = [
        {
            "id": d.id,
            "doc_no": d.doc_no,
            "kind": d.kind,
            "status": d.status,
            "confirmed_at": d.confirmed_at.isoformat(sep=" ", timespec="seconds") if d.confirmed_at else "",
        }
        for d in docs
    ]
    stock_moves: list[dict[str, Any]] = []
    if lock:
        stock_moves.append(
            {
                "kind": "kit_lock",
                "ref_no": lock["lock_no"],
                "label": "齐套锁帐" if soft_lock else "齐套锁料扣账",
                "qty": lock["total_qty"],
                "at": "",
            }
        )
    for d in docs:
        if d.status != "confirmed":
            continue
        pick_note = ""
        if lock and d.kind in ("issue", "supplement"):
            pick_note = (
                "锁帐后领料出库并释放占用" if soft_lock else "已锁料则领料不再扣库，只记套数"
            )
        stock_moves.append(
            {
                "kind": d.kind,
                "ref_no": d.doc_no,
                "label": {"issue": "生产领料", "supplement": "生产补料", "return": "生产退料"}.get(d.kind, d.kind),
                "qty": 0,
                "at": d.confirmed_at.isoformat(sep=" ", timespec="seconds") if d.confirmed_at else "",
                "note": pick_note,
            }
        )
    for f in fg_docs:
        if (f.status or "") not in ("posted", "approved", "confirmed"):
            continue
        at = getattr(f, "posted_at", None) or getattr(f, "approved_at", None) or getattr(f, "created_at", None)
        stock_moves.append(
            {
                "kind": "fg_in",
                "ref_no": f.receipt_no,
                "label": "成品入库",
                "qty": float(f.qty or 0),
                "at": at.isoformat(sep=" ", timespec="seconds") if at else "",
            }
        )

    issued = float(mo.issued_sets or 0)
    qty = float(mo.qty or 0)
    fg = float(mo.fg_qty or 0)
    from board_progress import _mo_pick_path, _mo_pick_satisfied

    pick_ok, pick_label = _mo_pick_satisfied(db, mo)

    ship_q = quote((mo.source_so_no or mo.mo_no or "").strip())
    so_tail = f"&so_id={int(mo.source_so_id)}" if mo.source_so_id else ""
    if ship_q:
        ship_path = f"/shipping/issues?q={ship_q}{so_tail}"
    elif mo.source_so_id:
        ship_path = f"/shipping/issues?so_id={int(mo.source_so_id)}"
    else:
        ship_path = "/shipping/issues"
    kit_path = (
        f"/planning/mc-kitting?so_id={int(mo.source_so_id)}"
        if mo.source_so_id
        else "/planning/mc-kitting"
    )
    pick_path = _mo_pick_path(mo, db)
    recon_base = (
        f"/finance/so-recon?so_no={ship_q}{so_tail}"
        if ship_q
        else (f"/finance/so-recon?so_id={int(mo.source_so_id)}" if mo.source_so_id else "/finance/so-recon")
    )
    chain_hint = []
    if not lock and issued <= 1e-6:
        chain_hint.append({"step": "备料", "state": "current", "text": "未锁帐也未领料", "path": kit_path})
    elif issued <= 1e-6:
        chain_hint.append(
            {
                "step": "领料",
                "state": "current",
                "text": "已锁帐，待领料出库" if soft_lock else "已锁料，待确认领料记套数",
                "path": pick_path,
            }
        )
    else:
        chain_hint.append({"step": "备料", "state": "done", "text": f"已领 {issued:g}/{qty:g} 套", "path": pick_path})
    stuck = board.get("stuck_label") or ""
    ship_stuck = ("可出库", "待审出库", "待打包", "待发货", "待审发货", "待对账")
    if stuck and stuck not in ("", "可入库", "领料", *ship_stuck):
        chain_hint.append(
            {
                "step": "做货",
                "state": "current",
                "text": f"卡在{stuck}",
                "path": board.get("path") or "/production/stations",
            }
        )
    elif stuck == "可入库" or (issued > 1e-6 and fg + 1e-6 < qty and stuck not in ship_stuck):
        from board_progress import _mo_fg_path

        chain_hint.append(
            {
                "step": "入库",
                "state": "current",
                "text": f"可入库，已入 {fg:g}/{qty:g}",
                "path": board.get("path") or _mo_fg_path(mo, db),
            }
        )
    elif stuck in ("可出库", "待审出库"):
        text = "待审核出库" if stuck == "待审出库" else "已入库，待出库"
        chain_hint.append(
            {
                "step": "出库",
                "state": "current",
                "text": text,
                "path": board.get("path") or ship_path,
            }
        )
    elif stuck == "待打包":
        chain_hint.append({"step": "出库", "state": "done", "text": "已出库", "path": ship_path})
        chain_hint.append(
            {
                "step": "打包",
                "state": "current",
                "text": "待登记打包条码",
                "path": board.get("path") or ship_path,
            }
        )
    elif stuck in ("待发货", "待审发货"):
        chain_hint.append({"step": "出库", "state": "done", "text": "已出库", "path": ship_path})
        deli_fallback = (
            f"/shipping/deliveries?q={ship_q}{so_tail}"
            if ship_q
            else (f"/shipping/deliveries?so_id={int(mo.source_so_id)}" if mo.source_so_id else "/shipping/deliveries")
        )
        chain_hint.append(
            {
                "step": "发货",
                "state": "current",
                "text": "待确认发货" if stuck == "待审发货" else "待发货",
                "path": board.get("path") or deli_fallback,
            }
        )
    elif stuck == "待对账":
        chain_hint.append({"step": "出库", "state": "done", "text": "已出库", "path": ship_path})
        chain_hint.append(
            {
                "step": "发货",
                "state": "done",
                "text": "已发货",
                "path": (
                    f"/shipping/deliveries?q={ship_q}{so_tail}"
                    if ship_q
                    else (
                        f"/shipping/deliveries?so_id={int(mo.source_so_id)}"
                        if mo.source_so_id
                        else "/shipping/deliveries"
                    )
                ),
            }
        )
        chain_hint.append(
            {
                "step": "对账",
                "state": "current",
                "text": "待对账关账",
                "path": board.get("path") or recon_base,
            }
        )
    elif fg + 1e-6 >= qty > 0:
        # 入齐且 board 无卡点：按出库/发货/对账真实状态收口（避免关账后仍显示待发货）
        from models import DeliveryNote, SoFinanceRecon

        posted_fg_ids = [f.id for f in fg_docs if (f.status or "") == "posted"]
        has_open_issue = False
        posted_issue: SalesIssue | None = None
        for fid in posted_fg_ids:
            iss = (
                db.query(SalesIssue)
                .filter(SalesIssue.source_fg_receipt_id == fid, SalesIssue.status != "void")
                .first()
            )
            if not iss:
                has_open_issue = True
                break
            if iss.status == "draft":
                has_open_issue = True
            elif iss.status == "posted" and posted_issue is None:
                posted_issue = iss
        if has_open_issue or not posted_fg_ids:
            chain_hint.append({"step": "出库", "state": "current", "text": "已入齐，待出库", "path": ship_path})
        elif posted_issue:
            deli = (
                db.query(DeliveryNote)
                .filter(DeliveryNote.issue_id == posted_issue.id, DeliveryNote.status != "void")
                .order_by(DeliveryNote.id.desc())
                .first()
            )
            issue_parts = [f"id={posted_issue.id}"]
            if ship_q:
                issue_parts.append(f"q={ship_q}")
            if mo.source_so_id:
                issue_parts.append(f"so_id={int(mo.source_so_id)}")
            issue_path = "/shipping/issues?" + "&".join(issue_parts)
            if deli:
                deli_parts = [f"id={deli.id}"]
                if ship_q:
                    deli_parts.append(f"q={ship_q}")
                if mo.source_so_id:
                    deli_parts.append(f"so_id={int(mo.source_so_id)}")
                deli_path = "/shipping/deliveries?" + "&".join(deli_parts)
            else:
                deli_path = issue_path
            chain_hint.append({"step": "出库", "state": "done", "text": "已出库", "path": issue_path})
            if not deli:
                chain_hint.append({"step": "发货", "state": "current", "text": "待发货", "path": issue_path})
            elif deli.status == "draft":
                chain_hint.append({"step": "发货", "state": "current", "text": "待确认发货", "path": deli_path})
            else:
                so_no = (posted_issue.so_no or mo.source_so_no or "").strip()
                closed = None
                if mo.source_so_id:
                    closed = (
                        db.query(SoFinanceRecon.id)
                        .filter(SoFinanceRecon.so_id == int(mo.source_so_id), SoFinanceRecon.status == "closed")
                        .first()
                    )
                if not closed and so_no:
                    closed = (
                        db.query(SoFinanceRecon.id)
                        .filter(SoFinanceRecon.so_no == so_no, SoFinanceRecon.status == "closed")
                        .first()
                    )
                chain_hint.append({"step": "发货", "state": "done", "text": "已发货", "path": deli_path})
                recon_parts: list[str] = []
                if so_no:
                    recon_parts.append(f"so_no={quote(so_no)}")
                if mo.source_so_id:
                    recon_parts.append(f"so_id={int(mo.source_so_id)}")
                recon_path = (
                    f"/finance/so-recon?{'&'.join(recon_parts)}" if recon_parts else "/finance/so-recon"
                )
                if closed or mo.status == "closed":
                    chain_hint.append(
                        {
                            "step": "完成",
                            "state": "done",
                            "text": "已对账关账" if closed else "订单已结案",
                            "path": recon_path,
                        }
                    )
                else:
                    chain_hint.append(
                        {
                            "step": "对账",
                            "state": "current",
                            "text": "待对账关账",
                            "path": recon_path,
                        }
                    )
        else:
            from board_progress import _mo_fg_path

            chain_hint.append(
                {
                    "step": "完成",
                    "state": "done",
                    "text": "已入齐",
                    "path": board.get("path") or _mo_fg_path(mo, db),
                }
            )

    return {
        "mo": base,
        "material": {
            "lock": lock,
            "issued_sets": issued,
            "qty": qty,
            "pick_ok": bool(pick_ok),
            "pick_label": pick_label or "",
            "components": base.get("components") or [],
            "docs": material_docs,
            "lock_covers_stock": bool(lock),
        },
        "board": {
            "stuck_label": board.get("stuck_label") or "",
            "stuck_station": board.get("stuck_station") or "",
            "path": board.get("path") or "",
            "ready_qty": board.get("ready_qty") or 0,
            "steps": board.get("steps") or [],
            "fg_qty": fg,
        },
        "stock_moves": stock_moves,
        "chain": chain_hint,
    }


def enrich_stuck_slot(mo: ProductionOrder, label: str, path: str, *, station: str = "") -> dict[str, Any]:
    # 下达时间：加工单创建时间（指挥台下达即建单）
    created = getattr(mo, "created_at", None)
    pmc_released_at = ""
    if created is not None:
        try:
            if hasattr(created, "strftime"):
                pmc_released_at = created.strftime("%Y-%m-%dT%H:%M:%S")
            else:
                pmc_released_at = str(created).replace(" ", "T")[:19]
        except Exception:
            pmc_released_at = str(created).replace(" ", "T")[:19]
    return {
        "label": label,
        "path": path,
        "station": station,
        "issued_sets": float(mo.issued_sets or 0),
        "mo_qty": float(mo.qty or 0),
        "fg_qty": float(mo.fg_qty or 0),
        "mo_id": int(mo.id),
        "mo_no": mo.mo_no or "",
        "pmc_released_at": pmc_released_at,
    }
