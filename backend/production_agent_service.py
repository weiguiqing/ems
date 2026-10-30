"""生产智能体：下达加工单、按 BOM 建领料草稿、催入库（不确认发料）。"""
from __future__ import annotations

from typing import Any, Optional
from urllib.parse import quote

from sqlalchemy.orm import Session

from agent_orchestrator_service import agent_label, record_handoff
from models import ErpSalesOrder, ProdMaterialDoc, ProductionOrder
from production_service import (
    create_bom_issue_docs_by_mount,
    get_mo,
    list_mos,
    mo_to_dict,
    set_mo_status,
)

OPEN_MO = frozenset({"draft", "released", "issuing", "in_process", "qa"})


def _so_no(db: Session, so_id: Optional[int]) -> str:
    if not so_id:
        return ""
    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
    return (so.so_no if so else "") or ""


def _open_issue_draft(db: Session, mo_id: int) -> Optional[ProdMaterialDoc]:
    return (
        db.query(ProdMaterialDoc)
        .filter(
            ProdMaterialDoc.mo_id == mo_id,
            ProdMaterialDoc.kind == "issue",
            ProdMaterialDoc.status == "draft",
        )
        .order_by(ProdMaterialDoc.id.desc())
        .first()
    )


def list_production_board(db: Session, *, q: str = "", limit: int = 40) -> dict[str, Any]:
    mos, _total = list_mos(db, q=q, limit=200)
    items: list[dict[str, Any]] = []
    counts = {
        "release": 0,
        "create_issue": 0,
        "urge_pick": 0,
        "urge_station": 0,
        "urge_fg": 0,
        "other": 0,
    }

    for mo in mos:
        if (mo.status or "") not in OPEN_MO and mo.status not in ("fg_done",):
            if mo.status in ("closed", "void"):
                continue
        st = mo.status or ""
        issued = float(getattr(mo, "issued_sets", 0) or 0)
        fg = float(getattr(mo, "fg_qty", 0) or 0)
        draft = _open_issue_draft(db, mo.id) if st not in ("draft", "void", "closed") else None

        action_code = ""
        action_label = ""
        executable = False
        level = "info"
        message = ""
        nav = ""
        stuck = ""

        if st == "draft":
            action_code = "release_mo"
            action_label = "下达加工单"
            executable = True
            level = "warning"
            message = "加工单未下达，生产智能体可代为下达"
            counts["release"] += 1
        elif st in ("released", "issuing", "in_process", "qa") and issued <= 0:
            if draft:
                action_code = "urge_warehouse"
                action_label = "催仓管确认发料"
                executable = False
                level = "warning"
                message = f"领料草稿已建 {draft.doc_no}，等待仓管确认（不自动扣账）"
                mat_parts = [f"id={int(draft.id)}"]
                if mo.source_so_id:
                    mat_parts.append(f"so_id={int(mo.source_so_id)}")
                qv = (draft.doc_no or mo.mo_no or "").strip()
                if qv:
                    mat_parts.append(f"q={quote(qv)}")
                nav = "/production/material?" + "&".join(mat_parts)
                counts["urge_pick"] += 1
            elif mo.bom_model_id:
                action_code = "create_issue_draft"
                action_label = "按BOM生成领料草稿"
                executable = True
                level = "warning"
                message = "可生成领料草稿，交仓管确认发料"
                counts["create_issue"] += 1
            else:
                action_code = "hint_no_bom"
                action_label = "加工单未绑BOM，请手工领料"
                executable = False
                level = "critical"
                message = "无 BOM，无法自动建领料"
                counts["other"] += 1
        elif issued > 0 and fg <= 0:
            # 已领料：优先指到卡点工位；末站已过再催成品入库
            try:
                from board_progress import progress_for_mo

                info = progress_for_mo(db, mo)
                stuck = (info.get("stuck_label") or "").strip()
                nav = (info.get("path") or "").strip()
            except Exception:
                stuck, nav = "", ""
            if stuck and stuck not in ("可入库",) and "入库" not in stuck:
                action_code = "go_station"
                action_label = f"去{stuck}"
                executable = False
                level = "warning"
                message = f"已领料，卡在{stuck}"
                counts["urge_station"] += 1
            else:
                action_code = "urge_fg"
                action_label = "催成品入库"
                executable = False
                level = "warning"
                message = "已领料，待成品入库" if not stuck else f"已领料，{stuck}"
                counts["urge_fg"] += 1
                if not nav:
                    try:
                        from board_progress import _mo_fg_path

                        nav = _mo_fg_path(mo, db)
                    except Exception:
                        nav = ""
        else:
            continue

        d = mo_to_dict(mo)
        primary: dict[str, Any] = {
            "code": action_code,
            "label": action_label,
            "executable": executable,
        }
        if nav and action_code in ("go_station", "urge_fg", "urge_warehouse"):
            primary["navigate"] = nav
        items.append(
            {
                "mo_id": mo.id,
                "mo_no": mo.mo_no,
                "so_id": mo.source_so_id,
                "so_no": d.get("source_so_no") or _so_no(db, mo.source_so_id),
                "material_code": mo.material_code,
                "material_name": mo.material_name,
                "qty": mo.qty,
                "status": st,
                "issued_sets": issued,
                "fg_qty": fg,
                "bom_model_id": mo.bom_model_id,
                "draft_issue_no": draft.doc_no if draft else "",
                "draft_issue_id": draft.id if draft else None,
                "level": level,
                "agent_message": message,
                "stuck_label": stuck,
                "primary_action": primary,
            }
        )
        if len(items) >= limit:
            break

    return {
        "agent": "生产智能体",
        "mode": "production_m2",
        "description": "下达加工单、按BOM建领料草稿、催入库；确认发料由仓管完成",
        "items": items,
        "total": len(items),
        "counts": counts,
    }


def production_act(
    db: Session,
    mo_id: int,
    *,
    action: str,
    user: str,
) -> dict[str, Any]:
    mo = get_mo(db, mo_id)
    code = (action or "").strip()
    actor = user or "production-agent"

    if code == "release_mo":
        if mo.status != "draft":
            raise ValueError(f"仅草稿可下达（当前 {mo.status}）")
        set_mo_status(db, mo_id, "released", user=actor)
        db.commit()
        mo = get_mo(db, mo_id)
        # 下达后责任仍在生产（下一步建领料）
        if mo.source_so_id:
            record_handoff(
                db,
                so_id=int(mo.source_so_id),
                so_no=_so_no(db, mo.source_so_id),
                from_agent="production",
                to_agent="production",
                reason="加工单已下达，待建领料草稿",
                step_key="release_mo",
                suggested_action="按BOM生成领料草稿",
                user=actor,
            )
            db.commit()
        return {
            "agent": "生产智能体",
            "ok": True,
            "message": f"已下达 {mo.mo_no}",
            "mo": mo_to_dict(mo),
        }

    if code == "create_issue_draft":
        if mo.status in ("draft", "void", "closed"):
            raise ValueError("请先下达加工单")
        docs = create_bom_issue_docs_by_mount(
            db,
            mo_id=mo_id,
            user=actor,
            remark="生产智能体按BOM分工艺生成",
        )
        db.commit()
        nos = "、".join(d.doc_no for d in docs)
        if mo.source_so_id:
            record_handoff(
                db,
                so_id=int(mo.source_so_id),
                so_no=_so_no(db, mo.source_so_id),
                from_agent="production",
                to_agent="warehouse",
                reason=f"领料草稿 {nos} 待仓管确认发料",
                step_key="material_issue",
                suggested_action="确认发料",
                user=actor,
            )
            db.commit()
        return {
            "agent": "生产智能体",
            "ok": True,
            "message": f"已建领料草稿 {nos}（按 SMT/DIP 分单），已交接仓管智能体（需仓管确认发料）",
            "doc_id": docs[0].id,
            "doc_no": docs[0].doc_no,
            "doc_ids": [d.id for d in docs],
            "doc_nos": [d.doc_no for d in docs],
            "current_owner_agent": "warehouse",
            "current_owner_label": agent_label("warehouse"),
        }

    raise ValueError(f"不支持的动作：{code}")
