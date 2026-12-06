"""阶段5：生产执行链 — 生产单 → 领/补/退料 → QA → 成品入库"""
from __future__ import annotations

import re
import time
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from doc_number import next_doc_number
from mrs_master_service import (
    default_dip_line as _mrs_default_dip_line,
    default_smt_line as _mrs_default_smt_line,
    default_work_line as _mrs_default_work_line,
    dip_line_options as _mrs_dip_line_options,
    process_route_options as _mrs_process_route_options,
    smt_line_options as _mrs_smt_line_options,
    work_line_options_for_push as _mrs_work_line_options,
)
from models import (
    BomLine,
    ErpSalesOrder,
    ErpSalesOrderLine,
    FgReceipt,
    ProdMaterialDoc,
    ProdMaterialLine,
    ProductionBarcode,
    ProductionOrder,
    ProductionPlan,
    ProductionPlanLine,
    ProductionQa,
    WarehouseMaterial,
)
from warehouse_service import record_inbound

MO_TRANSITIONS = {
    "draft": frozenset({"released", "void"}),
    "released": frozenset({"issuing", "in_process", "void"}),
    "issuing": frozenset({"in_process", "qa", "void"}),
    "in_process": frozenset({"qa", "void"}),
    "qa": frozenset({"fg_done", "closed", "void"}),
    "fg_done": frozenset({"closed"}),
    "closed": frozenset(),
    "void": frozenset(),
}


def _now() -> datetime:
    return datetime.utcnow()


def _default_work_line() -> str:
    return _mrs_default_work_line()


def _default_smt_line() -> str:
    return _mrs_default_smt_line()


def _default_dip_line() -> str:
    return _mrs_default_dip_line()


def _work_line_options() -> list[dict[str, Any]]:
    return _mrs_work_line_options()


def _smt_line_options() -> list[dict[str, Any]]:
    return _mrs_smt_line_options()


def _dip_line_options() -> list[dict[str, Any]]:
    return _mrs_dip_line_options()


def _process_route_options() -> list[dict[str, Any]]:
    return _mrs_process_route_options()


def _normalize_line_pair(
    *,
    work_line: str = "",
    work_line_smt: str = "",
    work_line_dip: str = "",
) -> tuple[str, str, str]:
    """返回 (work_line_smt, work_line_dip, work_line兼容值=SMT线)。"""
    from mrs_master_service import canonicalize_line_no

    smt = (work_line_smt or "").strip()
    dip = (work_line_dip or "").strip()
    legacy = (work_line or "").strip()
    if not smt and legacy:
        # 旧字段若像 DIP 则归 DIP，否则归 SMT
        up = legacy.upper()
        if "DIP" in up and "SMT" not in up:
            dip = dip or legacy
        else:
            smt = legacy
    smt = canonicalize_line_no(smt) if smt else ""
    dip = canonicalize_line_no(dip) if dip else ""
    smt = smt or _default_smt_line()
    dip = dip or _default_dip_line()
    return smt, dip, smt


def _touch(row: Any) -> None:
    if hasattr(row, "updated_at"):
        row.updated_at = _now()


def _assert_mo(cur: str, target: str) -> None:
    if target not in MO_TRANSITIONS.get(cur, frozenset()):
        raise ValueError(f"生产单状态不可从 {cur} → {target}")


def _bridge_progress(db: Session, mo: ProductionOrder) -> None:
    """加工单写入生产进度板（srm_orders），并回写卡点落库；失败不影响主链。"""
    try:
        from progress_bridge_service import upsert_progress_from_mo

        upsert_progress_from_mo(db, mo)
    except Exception:
        pass
    try:
        from stuck_snapshot_service import safe_touch_stuck

        safe_touch_stuck(db, mo=mo)
    except Exception:
        pass


def _get_or_create_material(
    db: Session, *, stock_owner: str, material_code: str, material_name: str = ""
) -> WarehouseMaterial:
    owner = (stock_owner or "internal").strip() or "internal"
    code = (material_code or "").strip()
    if not code:
        raise ValueError("料号不能为空")
    row = (
        db.query(WarehouseMaterial)
        .filter(WarehouseMaterial.customer_id == owner, WarehouseMaterial.material_code == code)
        .first()
    )
    if row:
        from master_data_service import LINE_SIDE_LABELS, is_line_side_owner, line_side_owner_label

        if is_line_side_owner(owner):
            row.customer_name = line_side_owner_label(owner)
        elif owner in LINE_SIDE_LABELS:
            row.customer_name = LINE_SIDE_LABELS[owner]
        return row
    from master_data_service import LINE_SIDE_LABELS, is_line_side_owner, line_side_owner_label

    if is_line_side_owner(owner):
        cname = line_side_owner_label(owner)
    elif owner in LINE_SIDE_LABELS:
        cname = LINE_SIDE_LABELS[owner]
    elif owner == "internal":
        cname = "内部库存"
    elif owner == "kgw":
        cname = "库管王"
    else:
        cname = owner
    row = WarehouseMaterial(
        customer_id=owner,
        customer_name=cname,
        material_code=code,
        material_name=material_name or code,
        qty=0,
        locked_qty=0,
    )
    db.add(row)
    db.flush()
    return row


def _owner_list(*names: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for name in names:
        text = (name or "").strip()
        key = text.lower()
        if not text or key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


def _materials_for(db: Session, owner: str, code: str) -> list[WarehouseMaterial]:
    return (
        db.query(WarehouseMaterial)
        .filter(
            func.lower(WarehouseMaterial.customer_id) == owner.strip().lower(),
            WarehouseMaterial.material_code == code,
        )
        .all()
    )


def _so_customer_code(db: Session, so_id: Optional[int]) -> str:
    if not so_id:
        return ""
    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
    return (so.customer_code or "").strip() if so else ""


def _customer_stock_owners(customer_code: str) -> list[str]:
    """订单客户码 → 库存货主别名（与齐套口径一致：A096-1↔A096）。"""
    from planning_service import stock_owner_aliases

    return stock_owner_aliases(customer_code)


def _resolve_stock_material(
    db: Session,
    *,
    preferred_owner: str,
    material_code: str,
    material_name: str = "",
    extra_owners: list[str] | None = None,
    prefer_physical: bool = False,
) -> WarehouseMaterial:
    """领料扣有库存的仓：加工单货主、库管王、内部，以及本销售订单的客户货主。

    prefer_physical=True：本单软锁发料时用。全锁后可用=0，仍应命中有结存的货主行，
    不能因可用为 0 去新建空行或落到别的空仓。
    """
    code = (material_code or "").strip()
    preferred = (preferred_owner or "").strip()
    owners = _owner_list(preferred, "kgw", "internal", *(extra_owners or []))
    from master_data_service import LINE_SIDE_OWNERS

    ls = {x.lower() for x in LINE_SIDE_OWNERS}
    owners = [o for o in owners if o.strip().lower() not in ls]
    best_avail_row: WarehouseMaterial | None = None
    best_avail = -1.0
    best_phys_row: WarehouseMaterial | None = None
    best_phys = -1.0
    preferred_phys_row: WarehouseMaterial | None = None
    preferred_phys = -1.0
    pref_key = preferred.lower()
    for owner in owners:
        for row in _materials_for(db, owner, code):
            avail = _available(row)
            phys = round(float(row.qty or 0), 4)
            if avail > best_avail:
                best_avail_row = row
                best_avail = avail
            if phys > best_phys:
                best_phys_row = row
                best_phys = phys
            if pref_key and owner.strip().lower() == pref_key and phys > preferred_phys:
                preferred_phys_row = row
                preferred_phys = phys
    if prefer_physical:
        if preferred_phys_row is not None and preferred_phys > 1e-9:
            return preferred_phys_row
        if best_phys_row is not None and best_phys > 1e-9:
            return best_phys_row
    if best_avail_row is not None and best_avail > 1e-9:
        return best_avail_row
    # 全锁/可用为 0：仍返回有结存的本单货主行，避免 get_or_create 出结存 0 的空行
    if preferred_phys_row is not None and preferred_phys > 1e-9:
        return preferred_phys_row
    if best_phys_row is not None and best_phys > 1e-9:
        return best_phys_row
    if best_avail_row is not None:
        return best_avail_row
    return _get_or_create_material(
        db, stock_owner=owners[0] if owners else "kgw", material_code=code, material_name=material_name
    )


def _available(mat: WarehouseMaterial) -> float:
    return round(float(mat.qty or 0) - float(mat.locked_qty or 0), 4)


def _issuable_breakdown(
    db: Session,
    mat: WarehouseMaterial,
    *,
    soft_locks: list | None = None,
    material_code: str = "",
) -> dict[str, float]:
    """与 receive 一致：可发 = 本单软锁占用 + 未锁可用，不得吃别单 locked_qty。

    无软锁时 issuable = 结存 − 总锁（即 _available）。
    """
    phys = round(max(0.0, float(mat.qty or 0)), 4)
    locked_qty = round(max(0.0, float(mat.locked_qty or 0)), 4)
    unlocked = round(max(0.0, phys - locked_qty), 4)
    my_hold = 0.0
    locks = soft_locks or []
    if locks:
        from mc_kitting_lock import soft_lock_hold_qty

        for lk in locks:
            my_hold = round(
                my_hold
                + soft_lock_hold_qty(
                    db,
                    lk,
                    material_id=int(mat.id),
                    material_code=material_code or "",
                ),
                4,
            )
        issuable = round(min(phys, my_hold + unlocked), 4)
    else:
        issuable = unlocked
    return {
        "physical_qty": phys,
        "locked_qty": locked_qty,
        "my_hold_qty": my_hold,
        "unlocked_qty": unlocked,
        "issuable_qty": issuable,
    }


def _default_mo_stock_owner(db: Session, so_id: Optional[int]) -> str:
    """库管王导入单扣 kgw；本系统销售单扣客户货主（客供料入在客户名下）。"""
    if so_id:
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
        if so:
            if so.order_kind == "kgw_import" or so.kgw_id:
                return "kgw"
            code = (so.customer_code or "").strip()
            if code:
                return code
    return "kgw"


# —— 生产单 ——


def mo_to_dict(row: ProductionOrder) -> dict:
    return {
        "id": row.id,
        "mo_no": row.mo_no,
        "source_plan_id": row.source_plan_id,
        "source_plan_no": row.source_plan_no or "",
        "source_plan_line_id": getattr(row, "source_plan_line_id", None),
        "source_so_id": row.source_so_id,
        "source_so_no": row.source_so_no or "",
        "source_so_line_id": getattr(row, "source_so_line_id", None),
        "bom_model_id": row.bom_model_id,
        "material_code": row.material_code,
        "material_name": row.material_name,
        "qty": row.qty,
        "unit": row.unit,
        "due_date": row.due_date or "",
        "work_line": getattr(row, "work_line", None) or "",
        "work_line_smt": getattr(row, "work_line_smt", None) or "",
        "work_line_dip": getattr(row, "work_line_dip", None) or "",
        "work_team": getattr(row, "work_team", None) or "",
        "stock_owner": row.stock_owner or "internal",
        "issued_sets": row.issued_sets,
        "qa_pass_qty": row.qa_pass_qty,
        "qa_fail_qty": row.qa_fail_qty,
        "fg_qty": row.fg_qty,
        "status": row.status,
        "remark": row.remark or "",
        "route_steps": getattr(row, "route_steps", None) or "",
        "created_by": row.created_by or "",
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def attach_mo_components(db: Session, items: list[dict]) -> None:
    """加工单领料明细：应领按 BOM，已领按已确认领/补/退料，未领 = 应领 − 已领。"""
    from collections import defaultdict

    from engineering_service import normalize_code
    from models import BomLine, ErpStockProduct, ProdMaterialLine

    mo_ids = [int(it["id"]) for it in items if it.get("id")]
    if not mo_ids:
        return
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
    issued_name: dict[int, dict[str, str]] = defaultdict(dict)
    if docs:
        doc_info = {d.id: d for d in docs}
        for ln in db.query(ProdMaterialLine).filter(ProdMaterialLine.doc_id.in_(tuple(doc_info))).all():
            doc = doc_info.get(ln.doc_id)
            code = (ln.material_code or "").strip()
            if not doc or not code:
                continue
            key = normalize_code(code)
            sign = -1.0 if doc.kind == "return" else 1.0
            bucket = issued_by_mo[doc.mo_id]
            # 与 _net_issued_map 一致：发/补按实发，退按计划
            q = float(ln.qty or 0) if doc.kind == "return" else _line_post_qty(ln)
            bucket[key] = round(bucket.get(key, 0.0) + sign * q, 4)
            if (ln.material_name or "").strip() and key not in issued_name[doc.mo_id]:
                issued_name[doc.mo_id][key] = ln.material_name.strip()
    bom_ids = {int(it["bom_model_id"]) for it in items if it.get("bom_model_id")}
    bom_by: dict[int, list] = defaultdict(list)
    bom_models: dict[int, Any] = {}
    if bom_ids:
        from models import BomModel

        for bm in db.query(BomModel).filter(BomModel.id.in_(tuple(bom_ids))).all():
            bom_models[bm.id] = bm
        for bl in (
            db.query(BomLine)
            .filter(BomLine.bom_model_id.in_(tuple(bom_ids)), BomLine.is_active.is_(True))
            .order_by(BomLine.sort_order, BomLine.id)
            .all()
        ):
            bom_by[bl.bom_model_id].append(bl)
    codes = set()
    for it in items:
        if (it.get("material_code") or "").strip():
            codes.add(it["material_code"].strip())
        for key in issued_by_mo.get(int(it["id"]), {}):
            codes.add(key)
        for bl in bom_by.get(int(it.get("bom_model_id") or 0), []):
            if (bl.material_code or "").strip():
                codes.add(bl.material_code.strip())
    goods = {}
    if codes:
        for g in db.query(ErpStockProduct).filter(ErpStockProduct.material_code.in_(tuple(codes))).all():
            goods[normalize_code(g.material_code)] = g

    def profile(code: str, name: str = "", spec: str = "") -> dict:
        hit = goods.get(normalize_code(code))
        return {
            "material_code": code,
            "material_name": (name or (hit.material_name if hit else "") or "").strip(),
            "spec": (spec or (hit.spec if hit else "") or "").strip(),
        }

    for it in items:
        bom = bom_models.get(int(it.get("bom_model_id") or 0))
        bom_spec = (bom.model_spec if bom else "") or ""
        fg = profile(it.get("material_code") or "", it.get("material_name") or "", bom_spec)
        if not (it.get("material_name") or "").strip():
            it["material_name"] = fg["material_name"] or ((bom.model_name if bom else "") or "")
        it["spec"] = fg["spec"] or bom_spec
        mo_id = int(it["id"])
        issued_map = issued_by_mo.get(mo_id, {})
        names = issued_name.get(mo_id, {})
        order_qty = float(it.get("qty") or 0)
        comps: list[dict] = []
        seen: set[str] = set()
        for bl in bom_by.get(int(it.get("bom_model_id") or 0), []):
            code = (bl.material_code or "").strip()
            if not code:
                continue
            key = normalize_code(code)
            seen.add(key)
            required = round(float(bl.qty_per or 0) * order_qty, 4)
            issued = round(max(0.0, float(issued_map.get(key) or 0)), 4)
            row = profile(code, names.get(key) or bl.material_name or "", bl.spec or "")
            row["required_qty"] = required
            row["issued_qty"] = issued
            row["remain_qty"] = round(max(0.0, required - issued), 4)
            comps.append(row)
        for key, issued_raw in issued_map.items():
            if key in seen:
                continue
            issued = round(max(0.0, float(issued_raw or 0)), 4)
            if issued <= 0:
                continue
            row = profile(key, names.get(key) or "")
            row["required_qty"] = 0.0
            row["issued_qty"] = issued
            row["remain_qty"] = 0.0
            comps.append(row)
        issued_total = sum(float(c["issued_qty"] or 0) for c in comps)
        # 未领只再扣「分仓结存超出实发」的部分，避免实发和结存相加虚齐套
        mo_row = (
            db.query(ProductionOrder).filter(ProductionOrder.id == mo_id).first()
            if mo_id
            else None
        )
        ls_cover_n = 0
        if mo_row and comps:
            mount_map = _bom_line_mount_map(db, mo_row)
            cust, so_no = _mo_line_side_context(db, mo_row)
            for c in comps:
                code = (c.get("material_code") or "").strip()
                bom_rem = float(c.get("remain_qty") or 0)
                if bom_rem <= 1e-9 or not code:
                    c["line_side_qty"] = 0.0
                    continue
                mg = mount_map.get(normalize_code(code), "OTHER")
                ls = round(
                    float(
                        _line_side_cover_qty(
                            db, mo_row, code, mg, cust=cust, so_no=so_no
                        )
                        or 0
                    ),
                    4,
                )
                c["line_side_qty"] = ls
                rem = round(
                    max(
                        0.0,
                        float(c.get("required_qty") or 0)
                        - _shortage_covered_qty(float(c.get("issued_qty") or 0), ls),
                    ),
                    4,
                )
                if bom_rem > 1e-9 and rem <= 1e-9 and ls > 1e-9:
                    ls_cover_n += 1
                c["remain_qty"] = rem
        remain_total = sum(float(c["remain_qty"] or 0) for c in comps)
        if remain_total <= 1e-9:
            if ls_cover_n > 0:
                it["components_label"] = "线边已够"
            elif issued_total > 1e-9:
                it["components_label"] = "已领齐"
            elif not comps:
                # 无 BOM/无可发行：勿标「未领」，否则制令单仍出「仓库发料」
                it["components_label"] = "已领齐"
            else:
                it["components_label"] = "线边已够"
        elif issued_total <= 1e-9 and ls_cover_n <= 0:
            it["components_label"] = "未领"
        else:
            it["components_label"] = "部分已领"
        it["components"] = comps


def mo_pick_preview(db: Session, mo_id: int) -> dict[str, Any]:
    """BOM 领料操作弹窗：应领 / 已领 / 未领 / 可用库存 / 建议本次领料（含 SMT/DIP 工艺段）。

    未领会先扣本单对应工序线边仓结存：线边已够计划则无需再从仓库领料。
    """
    from engineering_service import normalize_code

    mo = get_mo(db, mo_id)
    item = mo_to_dict(mo)
    attach_mo_components(db, [item])
    comps = list(item.get("components") or [])
    owner = mo.stock_owner or "kgw"
    customer_owners = _customer_stock_owners(_so_customer_code(db, mo.source_so_id))
    soft_for_so = False
    soft_locks: list = []
    try:
        from mc_kitting_lock import active_lock_for_so, is_soft_material_lock, soft_locks_for_so

        soft_locks = soft_locks_for_so(db, int(mo.source_so_id)) if mo.source_so_id else []
        soft_for_so = bool(soft_locks)
        if not soft_for_so:
            lk = active_lock_for_so(db, int(mo.source_so_id)) if mo.source_so_id else None
            soft_for_so = bool(lk) and is_soft_material_lock(db, lk)
    except Exception:
        soft_for_so = False
        soft_locks = []
    mount_map = _bom_line_mount_map(db, mo)
    cust, so_no = _mo_line_side_context(db, mo)
    lines: list[dict[str, Any]] = []
    short_count = 0
    ls_cover_count = 0
    group_stats: dict[str, dict[str, Any]] = {
        g: {"key": g, "label": mount_group_label(g), "remain_count": 0, "short_count": 0, "line_count": 0}
        for g in _MOUNT_GROUP_ORDER
    }
    for c in comps:
        code = (c.get("material_code") or "").strip()
        if not code:
            continue
        required = round(float(c.get("required_qty") or 0), 4)
        issued = round(float(c.get("issued_qty") or 0), 4)
        # 应用 attach 可能已扣过线边，这里用应领−已领还原「单据未领」
        bom_remain = round(max(0.0, required - issued), 4)
        mg = mount_map.get(normalize_code(code), "OTHER")
        ls = round(
            max(
                0.0,
                float(
                    _line_side_cover_qty(
                        db, mo, code, mg, cust=cust, so_no=so_no
                    )
                    or 0
                ),
            ),
            4,
        )
        # 分仓结存只覆盖实发之外的缺口，够则无需再从主仓领
        remain = round(max(0.0, required - _shortage_covered_qty(issued, ls)), 4)
        if bom_remain > 1e-9 and remain <= 1e-9 and ls > 1e-9:
            ls_cover_count += 1
        mat = _resolve_stock_material(
            db,
            preferred_owner=owner,
            material_code=code,
            material_name=(c.get("material_name") or "").strip(),
            extra_owners=customer_owners or None,
            prefer_physical=soft_for_so,
        )
        # 与发料校验一致：可发 = 本单锁 + 未锁（不得把别单占用显示成可发）
        br = _issuable_breakdown(
            db, mat, soft_locks=soft_locks or None, material_code=code
        )
        stock = float(br["issuable_qty"])
        suggest = round(min(remain, stock), 4) if remain > 1e-9 else 0.0
        gap = round(max(0.0, remain - stock), 4)
        if gap > 1e-6:
            short_count += 1
        gs = group_stats[mg]
        gs["line_count"] += 1
        if remain > 1e-9:
            gs["remain_count"] += 1
        if gap > 1e-6:
            gs["short_count"] += 1
        lines.append(
            {
                "material_code": code,
                "material_name": (c.get("material_name") or "").strip(),
                "spec": (c.get("spec") or "").strip(),
                "required_qty": required,
                "issued_qty": issued,
                "bom_remain_qty": bom_remain,
                "line_side_qty": ls,
                "remain_qty": remain,
                "stock_qty": stock,
                "physical_qty": br["physical_qty"],
                "locked_qty": br["locked_qty"],
                "my_hold_qty": br["my_hold_qty"],
                "stock_owner": (mat.customer_id or "").strip(),
                "gap_qty": gap,
                "suggest_qty": suggest,
                "mount_group": mg,
                "mount_group_label": mount_group_label(mg),
            }
        )
    remain_lines = [x for x in lines if float(x["remain_qty"] or 0) > 1e-9]
    # 有 BOM 需求但线边已顶满：展示「线边已够」，避免仍提示要领料
    issued_total = sum(float(x.get("issued_qty") or 0) for x in lines)
    if not remain_lines:
        if ls_cover_count > 0:
            components_label = "线边已够"
        elif issued_total > 1e-9:
            components_label = "已领齐"
        else:
            # 无未领行（含无 BOM）：一律视为已领齐，制令单不再出「仓库发料」
            components_label = "已领齐"
    elif issued_total > 1e-9 or ls_cover_count > 0:
        components_label = "部分已领"
    else:
        components_label = "未领"
    groups = [group_stats[g] for g in _MOUNT_GROUP_ORDER if group_stats[g]["line_count"] > 0]
    return {
        "mo_id": mo.id,
        "mo_no": mo.mo_no or "",
        "material_code": mo.material_code or "",
        "material_name": mo.material_name or "",
        "qty": float(mo.qty or 0),
        "status": mo.status or "",
        "components_label": components_label,
        "short_count": short_count,
        "remain_line_count": len(remain_lines),
        "line_side_cover_count": ls_cover_count,
        "groups": groups,
        "items": lines,
    }


def list_mos(
    db: Session,
    *,
    q: str = "",
    status: str = "",
    so_id: int | None = None,
    work_line: str = "",
    page: int = 1,
    page_size: int = 50,
    limit: int = 0,
) -> tuple[list[ProductionOrder], int]:
    """加工单列表。page_size 默认 50、上限 100；limit>0 时兼容旧参数（等同 page_size）。
    work_line：匹配 SMT/DIP/兼容线体任一；传 unassigned 则三者皆空。
    """
    size = int(limit) if limit and limit > 0 else int(page_size or 50)
    size = max(1, min(size, 100))
    page_n = max(1, int(page or 1))
    query = db.query(ProductionOrder)
    if so_id:
        query = query.filter(ProductionOrder.source_so_id == so_id)
    st = (status or "").strip()
    if st:
        query = query.filter(ProductionOrder.status == st)
    else:
        # 默认不展示作废单（制令单展开/搜索都会走这里）
        query = query.filter(ProductionOrder.status != "void")
    wl = (work_line or "").strip()
    if wl == "unassigned":
        query = query.filter(
            or_(
                ProductionOrder.work_line_smt.is_(None),
                ProductionOrder.work_line_smt == "",
            ),
            or_(
                ProductionOrder.work_line_dip.is_(None),
                ProductionOrder.work_line_dip == "",
            ),
            or_(
                ProductionOrder.work_line.is_(None),
                ProductionOrder.work_line == "",
            ),
        )
    elif wl:
        like_exact = wl
        query = query.filter(
            or_(
                ProductionOrder.work_line_smt == like_exact,
                ProductionOrder.work_line_dip == like_exact,
                ProductionOrder.work_line == like_exact,
            )
        )
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(
                ProductionOrder.mo_no.ilike(like),
                ProductionOrder.material_code.ilike(like),
                ProductionOrder.material_name.ilike(like),
                ProductionOrder.source_so_no.ilike(like),
            )
        )
    total = int(query.count())
    rows = (
        query.order_by(ProductionOrder.id.desc())
        .offset((page_n - 1) * size)
        .limit(size)
        .all()
    )
    return rows, total


def mo_work_line_board(
    db: Session,
    *,
    so_id: int | None = None,
    status: str = "",
    q: str = "",
) -> dict[str, Any]:
    """按线体汇总加工单数量（不含作废），供列表顶栏线体切换。"""
    query = db.query(ProductionOrder).filter(ProductionOrder.status != "void")
    if so_id:
        query = query.filter(ProductionOrder.source_so_id == so_id)
    if status.strip() and status.strip() != "void":
        query = query.filter(ProductionOrder.status == status.strip())
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(
                ProductionOrder.mo_no.ilike(like),
                ProductionOrder.material_code.ilike(like),
                ProductionOrder.material_name.ilike(like),
                ProductionOrder.source_so_no.ilike(like),
            )
        )
    from mrs_master_service import canonicalize_line_no

    rows = query.all()
    counts: dict[str, int] = {}
    unassigned = 0
    for r in rows:
        smt = (getattr(r, "work_line_smt", None) or "").strip()
        dip = (getattr(r, "work_line_dip", None) or "").strip()
        legacy = (getattr(r, "work_line", None) or "").strip()
        keys = {x for x in (smt, dip, legacy) if x}
        if not keys:
            unassigned += 1
            continue
        for k in keys:
            ck = canonicalize_line_no(k) or k
            counts[ck] = counts.get(ck, 0) + 1
    smt_opts = _smt_line_options()
    dip_opts = _dip_line_options()
    all_opts = _work_line_options()
    known = {x["line_no"] for x in all_opts}
    for code in counts:
        if code not in known:
            all_opts.append(
                {
                    "line_no": code,
                    "line_name": code,
                    "type": "SMT" if "SMT" in code.upper() else ("DIP" if "DIP" in code.upper() else ""),
                    "type_label": "其他",
                    "label": code,
                }
            )
    lines = []
    for opt in all_opts:
        no = opt["line_no"]
        lines.append({**opt, "mo_count": int(counts.get(no, 0))})
    return {
        "total_mo": len(rows),
        "unassigned": unassigned,
        "smt_lines": [x for x in lines if (x.get("type") or "").upper() == "SMT"],
        "dip_lines": [x for x in lines if (x.get("type") or "").upper() == "DIP"],
        "lines": lines,
        "default_work_line_smt": _default_smt_line(),
        "default_work_line_dip": _default_dip_line(),
    }


def get_mo(db: Session, mo_id: int) -> ProductionOrder:
    row = db.query(ProductionOrder).filter(ProductionOrder.id == mo_id).first()
    if not row:
        raise ValueError("生产单不存在")
    return row


def ensure_mo_bom_bound(db: Session, mo: ProductionOrder) -> Optional[int]:
    """加工单缺 BOM 时，从计划行/销售行/进度单回填（强制 BOM 场景发料依赖此字段）。

    只补空，不覆盖已有绑定。返回最终 bom_model_id（可能仍为空）。
    """
    if mo is None:
        return None
    if mo.bom_model_id:
        return int(mo.bom_model_id)
    bid: Optional[int] = None
    # 1) 排产计划行
    if mo.source_plan_line_id:
        pl = (
            db.query(ProductionPlanLine)
            .filter(ProductionPlanLine.id == int(mo.source_plan_line_id))
            .first()
        )
        if pl and pl.bom_model_id:
            bid = int(pl.bom_model_id)
    # 2) 销售订单行（同单同料号）
    if not bid and mo.source_so_id and (mo.material_code or "").strip():
        from engineering_service import normalize_code

        want = normalize_code(mo.material_code)
        lines = (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.so_id == int(mo.source_so_id))
            .all()
        )
        for ln in lines:
            if normalize_code(ln.material_code) == want and ln.bom_model_id:
                bid = int(ln.bom_model_id)
                break
        if not bid:
            for ln in lines:
                if ln.bom_model_id and (
                    want in normalize_code(ln.material_code)
                    or normalize_code(ln.material_code) in want
                ):
                    bid = int(ln.bom_model_id)
                    break
    # 3) 进度单 srm_orders
    if not bid and (mo.source_so_no or "").strip() and (mo.material_code or "").strip():
        from engineering_service import normalize_code
        from models import SrmOrder

        want = normalize_code(mo.material_code)
        pn = (mo.source_so_no or "").strip()
        rows = (
            db.query(SrmOrder)
            .filter(SrmOrder.purchase_no == pn, SrmOrder.bom_model_id.isnot(None))
            .all()
        )
        for r in rows:
            if normalize_code(r.product_goods_no) == want:
                bid = int(r.bom_model_id)
                break
    if bid:
        mo.bom_model_id = bid
        _touch(mo)
        db.flush()
    return int(mo.bom_model_id) if mo.bom_model_id else None


def create_mo(db: Session, data: dict, *, user: str) -> ProductionOrder:
    code = (data.get("material_code") or "").strip()
    qty = float(data.get("qty") or 0)
    if not code or qty <= 0:
        raise ValueError("成品料号与数量必填")
    so_id = data.get("source_so_id")
    so_no = (data.get("source_so_no") or "").strip()
    if so_id and not so_no:
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
        if so:
            so_no = so.so_no
    # 新加工单的订单键：母单 PO80 无 -N 且能唯一落到子单时用子单。对不上则保持原号（不猜、不改历史过站）。
    if so_no:
        try:
            from engineering_service import prefer_child_issue_key

            preferred = prefer_child_issue_key(db, so_no, model_code=code)
            if preferred:
                so_no = preferred
        except Exception:
            pass
    stock_owner = (data.get("stock_owner") or "").strip() or _default_mo_stock_owner(db, so_id)
    smt, dip, wl = _normalize_line_pair(
        work_line=(data.get("work_line") or "").strip(),
        work_line_smt=(data.get("work_line_smt") or "").strip(),
        work_line_dip=(data.get("work_line_dip") or "").strip(),
    )
    so_line_id = data.get("source_so_line_id")
    try:
        so_line_id = int(so_line_id) if so_line_id else None
    except Exception:
        so_line_id = None
    if so_line_id is not None and so_line_id <= 0:
        so_line_id = None
    bom_model_id = data.get("bom_model_id")
    if not bom_model_id and so_line_id:
        so_ln = db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.id == int(so_line_id)).first()
        if so_ln and so_ln.bom_model_id:
            bom_model_id = int(so_ln.bom_model_id)
    if not bom_model_id and so_id:
        from engineering_service import normalize_code

        want = normalize_code(code)
        for ln in db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.so_id == int(so_id)).all():
            if normalize_code(ln.material_code) == want and ln.bom_model_id:
                bom_model_id = int(ln.bom_model_id)
                break
    row = ProductionOrder(
        mo_no=next_doc_number(db, "production_order"),
        source_plan_id=data.get("source_plan_id"),
        source_plan_no=(data.get("source_plan_no") or "").strip(),
        source_plan_line_id=data.get("source_plan_line_id"),
        source_so_id=so_id,
        source_so_no=so_no,
        source_so_line_id=so_line_id,
        bom_model_id=bom_model_id,
        material_code=code,
        material_name=(data.get("material_name") or "").strip(),
        qty=qty,
        unit=(data.get("unit") or "PCS").strip() or "PCS",
        due_date=(data.get("due_date") or "").strip(),
        work_line=wl,
        work_line_smt=smt,
        work_line_dip=dip,
        work_team=(data.get("work_team") or "").strip(),
        stock_owner=stock_owner,
        status="draft",
        remark=(data.get("remark") or "").strip(),
        created_by=user,
    )
    db.add(row)
    db.flush()
    from mrs_route_exec import ensure_mo_route_steps

    ensure_mo_route_steps(row)
    db.flush()
    _bridge_progress(db, row)
    return row


def _active_mos_map_by_plan_line(db: Session, plan_id: int) -> dict[int, ProductionOrder]:
    """计划行 → 未作废加工单（同一行只认最早一张；历史孤儿单按料号+销售单挂靠）。"""
    rows = (
        db.query(ProductionOrder)
        .filter(
            ProductionOrder.source_plan_id == plan_id,
            ProductionOrder.status != "void",
        )
        .order_by(ProductionOrder.id.asc())
        .all()
    )
    by_line: dict[int, ProductionOrder] = {}
    orphans: list[ProductionOrder] = []
    for mo in rows:
        lid = getattr(mo, "source_plan_line_id", None)
        if lid:
            i = int(lid)
            if i not in by_line:
                by_line[i] = mo
        else:
            orphans.append(mo)
    if orphans:
        plan_lines = (
            db.query(ProductionPlanLine)
            .filter(ProductionPlanLine.plan_id == plan_id)
            .order_by(ProductionPlanLine.sort_order, ProductionPlanLine.id)
            .all()
        )
        for mo in orphans:
            code = (mo.material_code or "").strip().upper()
            so_id = mo.source_so_id
            hit = None
            for ln in plan_lines:
                if (ln.material_code or "").strip().upper() != code:
                    continue
                if so_id and ln.source_so_id and int(ln.source_so_id) != int(so_id):
                    continue
                if int(ln.id) in by_line:
                    continue
                hit = ln
                break
            if hit and int(hit.id) not in by_line:
                by_line[int(hit.id)] = mo
    return by_line


def _pushed_qty_by_plan_line(db: Session, plan_id: int) -> dict[int, float]:
    """计划行 → 已下推且未作废的加工单数量（一计划行仅一张有效单）。"""
    by_mo = _active_mos_map_by_plan_line(db, plan_id)
    return {lid: round(float(mo.qty or 0), 4) for lid, mo in by_mo.items()}


def preview_mo_from_plan(db: Session, plan_id: int) -> dict[str, Any]:
    """下达弹窗用：计划行、已下推、可下推余量。"""
    plan = db.query(ProductionPlan).filter(ProductionPlan.id == plan_id).first()
    if not plan:
        raise ValueError("排产计划不存在")
    lines = (
        db.query(ProductionPlanLine)
        .filter(ProductionPlanLine.plan_id == plan_id)
        .order_by(ProductionPlanLine.sort_order, ProductionPlanLine.id)
        .all()
    )
    active_map = _active_mos_map_by_plan_line(db, plan_id)
    items = []
    for ln in lines:
        plan_qty = float(ln.qty or 0)
        active = active_map.get(int(ln.id))
        done = round(float(active.qty or 0), 4) if active else 0.0
        can_push = active is None and plan_qty > 0
        remain = plan_qty if can_push else 0.0
        so_no = ""
        if ln.source_so_id:
            so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == ln.source_so_id).first()
            so_no = so.so_no if so else ""
        items.append(
            {
                "plan_line_id": ln.id,
                "material_code": ln.material_code or "",
                "material_name": ln.material_name or "",
                "unit": ln.unit or "PCS",
                "due_date": ln.due_date or "",
                "bom_model_id": ln.bom_model_id,
                "source_so_id": ln.source_so_id,
                "source_so_no": so_no or ln.source_no or "",
                "plan_qty": plan_qty,
                "pushed_qty": done,
                "remain_qty": remain,
                "push_qty": remain,
                "can_push": can_push,
                "active_mo_id": int(active.id) if active else None,
                "active_mo_no": (active.mo_no or "") if active else "",
                "work_line": _default_smt_line(),
                "work_line_smt": _default_smt_line(),
                "work_line_dip": _default_dip_line(),
                "work_team": "",
            }
        )
    line_opts = _work_line_options()
    smt_opts = _smt_line_options()
    dip_opts = _dip_line_options()
    return {
        "plan_id": plan.id,
        "plan_no": plan.plan_no,
        "status": plan.status,
        "status_label": {
            "draft": "草稿",
            "confirmed": "已确认",
            "released": "已下达",
            "void": "作废",
        }.get(plan.status, plan.status),
        "lines": items,
        "remain_total": round(sum(float(x["remain_qty"] or 0) for x in items), 4),
        "default_work_line": _default_smt_line(),
        "default_work_line_smt": _default_smt_line(),
        "default_work_line_dip": _default_dip_line(),
        "work_line_options": [x["line_no"] for x in line_opts],
        "work_line_option_items": line_opts,
        "smt_line_options": smt_opts,
        "dip_line_options": dip_opts,
        "process_route_options": _process_route_options(),
        "mos": _active_mos_for_plan(db, plan_id),
    }


_MO_STATUS_LABEL = {
    "draft": "草稿",
    "released": "已下达",
    "issuing": "领料中",
    "in_process": "在制",
    "qa": "待检",
    "fg_done": "已入库",
    "closed": "已结案",
    "void": "作废",
}


def _active_mos_for_plan(db: Session, plan_id: int) -> list[dict[str, Any]]:
    rows = (
        db.query(ProductionOrder)
        .filter(
            ProductionOrder.source_plan_id == plan_id,
            ProductionOrder.status != "void",
        )
        .order_by(ProductionOrder.id.desc())
        .all()
    )
    out: list[dict[str, Any]] = []
    for mo in rows:
        st = mo.status or ""
        can_void = st in ("draft", "released", "issuing", "in_process", "qa")
        block_hint = ""
        if st in ("fg_done", "closed"):
            can_void = False
            block_hint = "已入库/结案，不可在此作废"
        elif st == "qa":
            block_hint = "有检验时可能需先处理检验单"
        out.append(
            {
                "id": mo.id,
                "mo_no": mo.mo_no,
                "material_code": mo.material_code or "",
                "material_name": mo.material_name or "",
                "qty": float(mo.qty or 0),
                "status": st,
                "status_label": _MO_STATUS_LABEL.get(st, st),
                "work_line": getattr(mo, "work_line", None) or "",
                "work_line_smt": getattr(mo, "work_line_smt", None) or "",
                "work_line_dip": getattr(mo, "work_line_dip", None) or "",
                "work_team": getattr(mo, "work_team", None) or "",
                "source_so_no": mo.source_so_no or "",
                "source_plan_line_id": getattr(mo, "source_plan_line_id", None),
                "can_void": can_void,
                "block_hint": block_hint,
            }
        )
    return out


def create_mo_from_plan(
    db: Session,
    plan_id: int,
    *,
    line_id: Optional[int] = None,
    lines: Optional[list[dict]] = None,
    work_line: str = "",
    work_line_smt: str = "",
    work_line_dip: str = "",
    work_team: str = "",
    user: str,
) -> list[ProductionOrder]:
    """
    从排产计划下推加工单。
    - lines: [{plan_line_id, qty?, work_line_smt?, work_line_dip?, work_line?, work_team?}]
    - 硬规则：同一计划行仅允许一张未作废加工单；已有有效单禁止再推
    - 首次下推数量固定为计划数量（不支持分批）
    """
    plan = db.query(ProductionPlan).filter(ProductionPlan.id == plan_id).first()
    if not plan:
        raise ValueError("排产计划不存在")
    if plan.status not in ("confirmed", "released"):
        raise ValueError("仅已确认/已下达的排产计划可下推")

    plan_lines = (
        db.query(ProductionPlanLine)
        .filter(ProductionPlanLine.plan_id == plan_id)
        .order_by(ProductionPlanLine.sort_order, ProductionPlanLine.id)
        .all()
    )
    if line_id:
        plan_lines = [ln for ln in plan_lines if int(ln.id) == int(line_id)]
    if not plan_lines:
        raise ValueError("排产计划无明细")

    # 销售单未确认不得下推加工单（草稿仅可齐套预演/生成计划草稿）
    _block_so = frozenset({"draft", "pending_finance", "pending_eng", "void"})
    so_ids = {int(ln.source_so_id) for ln in plan_lines if ln.source_so_id}
    if so_ids:
        for so in db.query(ErpSalesOrder).filter(ErpSalesOrder.id.in_(list(so_ids))).all():
            st = (so.status or "").strip()
            if st in _block_so:
                _lab = {
                    "draft": "草稿",
                    "pending_finance": "待财务审核",
                    "pending_eng": "待工程核对",
                    "void": "作废",
                }.get(st, st)
                raise ValueError(
                    f"销售单 {so.so_no or so.id} 仍为「{_lab}」，请先完成确认后再下达加工单"
                )

    by_id = {int(ln.id): ln for ln in plan_lines}
    active_map = _active_mos_map_by_plan_line(db, plan_id)
    default_smt, default_dip, default_wl = _normalize_line_pair(
        work_line=work_line,
        work_line_smt=work_line_smt,
        work_line_dip=work_line_dip,
    )

    # 规范化本次要下的行（数量一律按计划数）
    requests: list[dict] = []
    seen_lid: set[int] = set()
    if lines:
        for raw in lines:
            lid = int(raw.get("plan_line_id") or raw.get("line_id") or 0)
            if not lid or lid not in by_id:
                raise ValueError(f"无效的计划行: {lid}")
            qty_ask = float(raw.get("qty") or raw.get("push_qty") or 0)
            if qty_ask <= 0:
                continue
            if lid in seen_lid:
                raise ValueError(f"计划行 {lid} 本次重复提交，同一计划行只能下推一张加工单")
            seen_lid.add(lid)
            ln = by_id[lid]
            plan_qty = float(ln.qty or 0)
            if plan_qty <= 0:
                continue
            active = active_map.get(lid)
            if active:
                raise ValueError(
                    f"{ln.material_code or lid}：已下推加工单 {active.mo_no}，不允许再次下推。"
                    f"如需重下请先作废该单。"
                )
            smt, dip, wl = _normalize_line_pair(
                work_line=(raw.get("work_line") or work_line or "").strip(),
                work_line_smt=(raw.get("work_line_smt") or work_line_smt or "").strip(),
                work_line_dip=(raw.get("work_line_dip") or work_line_dip or "").strip(),
            )
            requests.append(
                {
                    "plan_line_id": lid,
                    "qty": plan_qty,
                    "work_line": wl,
                    "work_line_smt": smt,
                    "work_line_dip": dip,
                    "work_team": (raw.get("work_team") or work_team or "").strip(),
                }
            )
    else:
        # 兼容旧调用 / 流程链自动下推：未下推的行按计划数全推
        for ln in plan_lines:
            lid = int(ln.id)
            plan_qty = float(ln.qty or 0)
            if plan_qty <= 0:
                continue
            active = active_map.get(lid)
            if active:
                continue
            requests.append(
                {
                    "plan_line_id": lid,
                    "qty": plan_qty,
                    "work_line": default_wl,
                    "work_line_smt": default_smt,
                    "work_line_dip": default_dip,
                    "work_team": (work_team or "").strip(),
                }
            )

    if not requests:
        # 全部已有单时给出明确提示
        if active_map:
            samples = []
            for lid, mo in list(active_map.items())[:3]:
                code = (by_id.get(lid).material_code if lid in by_id else "") or str(lid)
                samples.append(f"{code}→{mo.mo_no}")
            raise ValueError(
                "没有可下推行：计划行已各有一张未作废加工单（"
                + "；".join(samples)
                + "）。如需重下请先作废对应加工单。"
            )
        raise ValueError("没有可下推数量（计划行为空或数量为 0）")

    from planning_service import assert_kitting_gate_for_mo

    out: list[ProductionOrder] = []
    for req in requests:
        ln = by_id[int(req["plan_line_id"])]
        qty = float(req["qty"])
        smt = (req.get("work_line_smt") or "").strip() or default_smt
        dip = (req.get("work_line_dip") or "").strip() or default_dip
        wl = (req.get("work_line") or "").strip() or smt
        wt = (req.get("work_team") or "").strip()
        so_no = ""
        if ln.source_so_id:
            so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == ln.source_so_id).first()
            so_no = so.so_no if so else ""
        so_line_id = int(getattr(ln, "source_so_line_id", None) or 0) or None
        bom_id = ln.bom_model_id
        if so_line_id and not bom_id:
            so_ln = db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.id == int(so_line_id)).first()
            if so_ln and so_ln.bom_model_id:
                bom_id = int(so_ln.bom_model_id)
                if not ln.bom_model_id:
                    ln.bom_model_id = bom_id
        if not bom_id and ln.source_so_id:
            from engineering_service import normalize_code

            want = normalize_code(ln.material_code)
            for so_ln in (
                db.query(ErpSalesOrderLine)
                .filter(ErpSalesOrderLine.so_id == int(ln.source_so_id))
                .all()
            ):
                if normalize_code(so_ln.material_code) == want and so_ln.bom_model_id:
                    bom_id = int(so_ln.bom_model_id)
                    if not ln.bom_model_id:
                        ln.bom_model_id = bom_id
                    break
        assert_kitting_gate_for_mo(
            db,
            material_code=ln.material_code,
            qty=qty,
            bom_model_id=bom_id,
            stock_owner="kgw",
        )
        mo = create_mo(
            db,
            {
                "source_plan_id": plan.id,
                "source_plan_no": plan.plan_no,
                "source_plan_line_id": ln.id,
                "source_so_id": ln.source_so_id,
                "source_so_no": so_no or ln.source_no,
                "source_so_line_id": so_line_id,
                "bom_model_id": bom_id,
                "material_code": ln.material_code,
                "material_name": ln.material_name,
                "qty": qty,
                "unit": ln.unit,
                "due_date": ln.due_date,
                "work_line": wl,
                "work_line_smt": smt,
                "work_line_dip": dip,
                "work_team": wt,
                "remark": (
                    f"下推自排产计划 {plan.plan_no} SMT={smt} DIP={dip}"
                    + (f" 班组={wt}" if wt else "")
                ),
            },
            user=user,
        )
        docs = _release_and_sync_issue_plan(db, mo, user=user)
        setattr(mo, "_synced_issue_docs", docs)
        out.append(mo)

    if plan.status == "confirmed":
        plan.status = "released"
        _touch(plan)
    db.flush()
    return out

def _sync_plan_status_after_mo_void(db: Session, plan_id: int | None) -> None:
    """加工单全部作废后：排产计划从「已下达」回到「已确认」，可再下达。"""
    if not plan_id or int(plan_id) <= 0:
        return
    plan = db.query(ProductionPlan).filter(ProductionPlan.id == int(plan_id)).first()
    if not plan or (plan.status or "") != "released":
        return
    alive = (
        db.query(ProductionOrder.id)
        .filter(
            ProductionOrder.source_plan_id == int(plan_id),
            ProductionOrder.status != "void",
        )
        .limit(1)
        .first()
    )
    if alive:
        return
    plan.status = "confirmed"
    plan.updated_at = _now()
    db.flush()


def set_mo_status(db: Session, mo_id: int, status: str, *, user: str = "") -> ProductionOrder:
    row = get_mo(db, mo_id)
    target = (status or "").strip()
    _assert_mo(row.status, target)
    if target == "void":
        # 已有确认领料 / 成品入库 / 非草稿 QA 时不允许直接作废
        mat = (
            db.query(ProdMaterialDoc.id)
            .filter(
                ProdMaterialDoc.mo_id == mo_id,
                ProdMaterialDoc.status == "confirmed",
            )
            .first()
        )
        if mat:
            raise ValueError("已有确认领料/补料单据，请先反审相关领料后再作废加工单")
        qa = (
            db.query(ProductionQa.id)
            .filter(ProductionQa.mo_id == mo_id, ProductionQa.status != "void")
            .first()
        )
        if qa:
            raise ValueError("已有生产检验单，请先处理/作废检验单后再作废加工单")
        fg = (
            db.query(FgReceipt.id)
            .filter(FgReceipt.mo_id == mo_id, FgReceipt.status != "void")
            .first()
        )
        if fg:
            raise ValueError("已有成品入库单，请先反审/作废入库后再作废加工单")
    plan_id = int(row.source_plan_id or 0) or None
    row.status = target
    if target == "released":
        from mrs_route_exec import ensure_mo_route_steps

        ensure_mo_route_steps(row)
    _touch(row)
    db.flush()
    if target == "void":
        _sync_plan_status_after_mo_void(db, plan_id)
    _bridge_progress(db, row)
    return row


# —— 条码 ——


def register_barcode(db: Session, mo_id: int, barcode: str, *, user: str, remark: str = "") -> ProductionBarcode:
    mo = get_mo(db, mo_id)
    if mo.status in ("void", "closed"):
        raise ValueError(f"生产单状态 {mo.status} 不可挂条码")
    code = (barcode or "").strip()
    if not code:
        raise ValueError("条码不能为空")
    if db.query(ProductionBarcode).filter(ProductionBarcode.barcode == code).first():
        raise ValueError(f"条码已存在：{code}")
    row = ProductionBarcode(
        mo_id=mo.id,
        barcode=code,
        source_so_id=mo.source_so_id,
        scanned_by=user,
        remark=remark or "",
    )
    db.add(row)
    if mo.status == "released":
        mo.status = "in_process"
        _touch(mo)
    db.flush()
    return row


def list_barcodes(db: Session, mo_id: int) -> list[ProductionBarcode]:
    return (
        db.query(ProductionBarcode)
        .filter(ProductionBarcode.mo_id == mo_id)
        .order_by(ProductionBarcode.id.desc())
        .all()
    )


def barcode_to_dict(row: ProductionBarcode) -> dict:
    return {
        "id": row.id,
        "mo_id": row.mo_id,
        "barcode": row.barcode,
        "source_so_id": row.source_so_id,
        "scanned_by": row.scanned_by,
        "scanned_at": row.scanned_at,
        "remark": row.remark,
    }


# —— 领/补/退料 ——


def _net_issued_map(db: Session, mo: ProductionOrder) -> dict[str, float]:
    """已确认领料+补料−退料，按料号。发/补按实发计（支持分批调拨），退按计划数。"""
    from engineering_service import normalize_code

    net: dict[str, float] = {}
    docs = (
        db.query(ProdMaterialDoc)
        .filter(
            ProdMaterialDoc.mo_id == mo.id,
            ProdMaterialDoc.status == "confirmed",
            ProdMaterialDoc.kind.in_(("issue", "supplement", "return")),
        )
        .all()
    )
    for doc in docs:
        sign = -1.0 if doc.kind == "return" else 1.0
        for ln in db.query(ProdMaterialLine).filter(ProdMaterialLine.doc_id == doc.id).all():
            code = normalize_code(ln.material_code)
            if not code:
                continue
            # 发/补：按实发，未扫=0，才不会把「计划」当成已领满而堵死后续分批
            qty = float(ln.qty or 0) if doc.kind == "return" else _line_post_qty(ln)
            net[code] = round(net.get(code, 0.0) + sign * qty, 4)
    return net


def _pick_kinds_from_major_codes(codes: list[str] | None) -> set[str]:
    """大工序码 → 发料列：仅 SMT / DIP / 组装。"""
    out: set[str] = set()
    for c in codes or []:
        u = str(c or "").strip().upper()
        if u in ("SMT", "DIP", "ASSY"):
            out.add(u)
    return out


def _pick_kinds_from_mrs_route(route: dict[str, Any] | None) -> set[str]:
    """MRS 已启用 W 站 → 发料列（SMT/DIP/组装）。"""
    if not route:
        return set()
    from mrs_route_exec import enabled_steps, normalize_station_code
    from so_eng_process_service import MAJOR_PROCESS_DEFS, ORDER_PROCESS_CATALOG

    by_no: dict[str, str] = {}
    type_map = {"SMT": "SMT", "DIP": "DIP", "ZZ": "ASSY"}
    for d in ORDER_PROCESS_CATALOG:
        kind = type_map.get(str(d.get("type") or "").upper())
        if not kind:
            continue
        by_no[str(d.get("route_no") or "").upper()] = kind
    for d in MAJOR_PROCESS_DEFS:
        code = str(d.get("code") or "").upper()
        if code not in ("SMT", "DIP", "ASSY"):
            continue
        for rn in d.get("route_nos") or ():
            by_no[str(rn).upper()] = code
    by_no["W21"] = "ASSY"  # 旧组装站

    out: set[str] = set()
    for s in enabled_steps(route):
        no = normalize_station_code(str(s.get("route_no") or "")).upper()
        if no in by_no:
            out.add(by_no[no])
    return out


def _pick_kinds_from_goods_name(name: str | None) -> set[str] | None:
    """品名里的工艺段「（SMT-DIP-测试-三防）」反推发料列；无法识别则返回 None。

    兼容后缀、前缀，以及「成品板（料号）（SMT-DIP-三防）」多段括号（取含工艺词的那段）。
    """
    text = (name or "").strip()
    if not text:
        return None
    process_tokens = ("SMT", "DIP", "组装", "三防", "测试", "ICT", "ATE", "FCT", "包装")
    bodies = [m.group(1) or "" for m in re.finditer(r"[（(]([^）)]+)[）)]", text)]
    body = ""
    for cand in reversed(bodies):
        if any(tok in cand for tok in process_tokens):
            body = cand
            break
    if not body:
        return None
    out: set[str] = set()
    if "SMT" in body:
        out.add("SMT")
    if "DIP" in body:
        out.add("DIP")
    if "组装" in body:
        out.add("ASSY")
    return out


def _resolve_pick_route_allowed(
    *,
    majors: list[str] | None,
    goods_name: str | None,
    mrs_kinds: set[str] | None,
    mo_kinds: set[str] | None,
) -> set[str] | None:
    """解析本行允许的发料工艺段。

    - 有大工序 / 品名工艺段：以其为准（无「组装」绝不带出组装）。
    - 组装不能单靠 BOM 贴装分类带出：须大工序、品名或工程 MRS/加工单路线明确含组装。
    - SMT/DIP：有路线按路线；完全无路线信息时返回 None，交由 BOM。
    """
    if majors:
        return _pick_kinds_from_major_codes(majors)
    from_name = _pick_kinds_from_goods_name(goods_name)
    if from_name is not None:
        return from_name
    merged: set[str] = set()
    if mrs_kinds:
        merged |= mrs_kinds
    if mo_kinds:
        merged |= mo_kinds
    if merged:
        return merged
    return None


_PICK_STATUS_CACHE: dict[str, tuple[float, dict[str, dict]]] = {}
_PICK_STATUS_TTL_SEC = 60.0
_PICK_STATUS_CACHE_MAX = 64


def invalidate_pick_status_cache() -> None:
    _PICK_STATUS_CACHE.clear()


def _prefetch_line_side_qty_index(db: Session, material_codes: set[str]) -> dict[str, list[tuple[str, float]]]:
    """批量预取线边仓结存：normalize_code -> [(owner, qty), ...]。避免按料号 N+1 查库。"""
    from engineering_service import normalize_code

    codes = {(c or "").strip() for c in (material_codes or []) if (c or "").strip()}
    if not codes:
        return {}
    code_list = list(codes | {c.upper() for c in codes})
    # 上限防止异常 BOM 撑爆 IN
    if len(code_list) > 8000:
        code_list = code_list[:8000]
    rows = (
        db.query(WarehouseMaterial)
        .filter(
            WarehouseMaterial.material_code.in_(code_list),
            WarehouseMaterial.customer_id.like("LS-%"),
        )
        .all()
    )
    merged: dict[tuple[str, str], float] = {}
    for r in rows:
        key = normalize_code(r.material_code)
        owner = (r.customer_id or "").strip()
        if not key or not owner:
            continue
        merged[(key, owner)] = round(float(merged.get((key, owner), 0.0)) + float(r.qty or 0), 4)
    out: dict[str, list[tuple[str, float]]] = {}
    for (key, owner), qty in merged.items():
        out.setdefault(key, []).append((owner, qty))
    return out


def _line_side_cover_qty_from_index(
    index: dict[str, list[tuple[str, float]]],
    material_code: str,
    mount_group: str,
    *,
    cust: str = "",
    so_no: str = "",
) -> float:
    from engineering_service import normalize_code
    from master_data_service import LINE_SIDE_BY_MOUNT

    mg = normalize_mount_group(mount_group) if (mount_group or "").strip() else ""
    if mg == "OTHER":
        mg = "SMT"
    bin_u = LINE_SIDE_BY_MOUNT.get(mg, "")
    if not bin_u:
        return 0.0
    key = normalize_code(material_code)
    if not key:
        return 0.0
    cust_u = (cust or "").strip().upper()
    so_u = (so_no or "").strip()
    total = 0.0
    prefix = f"{bin_u}|"
    for owner, qty in index.get(key) or []:
        if owner != bin_u and not owner.startswith(prefix):
            continue
        if not _line_side_owner_covers(owner, bin_u, cust=cust_u, so_no=so_u):
            continue
        total = round(total + float(qty or 0), 4)
    return total


def _order_line_side_cover_qty_from_index(
    index: dict[str, list[tuple[str, float]]],
    contexts: list[tuple[str, str]],
    material_code: str,
    mount_group: str,
) -> float:
    seen: set[tuple[str, str]] = set()
    total = 0.0
    for cust, so_no in contexts:
        key = ((cust or "").strip().upper(), (so_no or "").strip())
        if key in seen:
            continue
        seen.add(key)
        total = round(
            total
            + _line_side_cover_qty_from_index(
                index, material_code, mount_group, cust=cust, so_no=so_no
            ),
            4,
        )
    return total


def _batch_mo_line_side_contexts(db: Session, mos: list[ProductionOrder]) -> dict[int, tuple[str, str]]:
    """批量加工单 → (客户码, 订单号)，避免逐单查销售单。"""
    out: dict[int, tuple[str, str]] = {}
    if not mos:
        return out
    so_ids = sorted({int(m.source_so_id) for m in mos if int(getattr(m, "source_so_id", 0) or 0) > 0})
    so_map: dict[int, ErpSalesOrder] = {}
    if so_ids:
        so_map = {
            int(s.id): s
            for s in db.query(ErpSalesOrder).filter(ErpSalesOrder.id.in_(so_ids)).all()
        }
    for mo in mos:
        so_no = (mo.source_so_no or "").strip()
        cust = ""
        sid = int(getattr(mo, "source_so_id", 0) or 0)
        so = so_map.get(sid)
        if so:
            cust = (getattr(so, "customer_code", None) or "").strip()
            if not so_no:
                so_no = (getattr(so, "external_po_no", None) or so.so_no or "").strip()
        # 列表场景跳过 prefer_child_issue_key（逐单查库）；分仓货主多数已挂子单号
        out[int(mo.id)] = (cust, so_no)
    return out


def batch_pick_group_status(db: Session, orders: list) -> dict[str, dict]:
    """生产进度领料：按 SMT / DIP / 组装看已确认领料是否领齐。

    - SMT/DIP：BOM 有对应贴装料就显示；品名/大工序写了 SMT-DIP 但 BOM 漏分/占位时，
      仍显示「未发」，避免列表整列「—」。
    - 组装：仍按工艺/品名门控，禁止仅靠 BOM 贴装带出。
    """
    from collections import defaultdict

    from engineering_service import load_placement_index, normalize_code
    from material_mount_service import load_mount_overrides
    from mount_classification import classify_lines_mount
    from models import BomLine, BomModel, ErpSalesOrderLine
    from mrs_route_exec import enabled_steps, loads_route_steps
    from so_eng_process_service import loads_major_processes, parse_so_mrs_route

    blank = {
        "pick_smt": "",
        "pick_smt_label": "",
        "pick_smt_doc_id": 0,
        "pick_dip": "",
        "pick_dip_label": "",
        "pick_dip_doc_id": 0,
        "pick_assy": "",
        "pick_assy_label": "",
        "pick_assy_doc_id": 0,
        "progress_issued_sets": 0.0,
        "book_issued_sets": 0.0,
    }
    if not orders:
        return {}

    # 短缓存：同页翻回/静默刷新避免反复 classify BOM（常 2～3s）
    cache_key = "\0".join(
        sorted(
            f"{(getattr(o, 'line_key', None) or '')}|{getattr(o, 'bom_model_id', None) or 0}|"
            f"{(getattr(o, 'workorder_no', None) or '')}|{float(getattr(o, 'batch_pur_qty', 0) or 0):.4f}"
            for o in orders
        )
    )
    now = time.monotonic()
    hit = _PICK_STATUS_CACHE.get(cache_key)
    if hit and now - hit[0] < _PICK_STATUS_TTL_SEC:
        return hit[1]

    wo_nos = {(getattr(o, "workorder_no", None) or "").strip() for o in orders}
    wo_nos.discard("")
    so_nos = {(getattr(o, "purchase_no", None) or "").strip() for o in orders}
    so_nos.discard("")
    q = db.query(ProductionOrder).filter(ProductionOrder.status != "void")
    conds = []
    if wo_nos:
        conds.append(ProductionOrder.mo_no.in_(list(wo_nos)))
    if so_nos:
        conds.append(ProductionOrder.source_so_no.in_(list(so_nos)))
    mos = q.filter(or_(*conds)).all() if conds else []
    by_mo_no = {m.mo_no: m for m in mos if m.mo_no}
    by_so: dict[str, list[ProductionOrder]] = defaultdict(list)
    for m in mos:
        if (m.source_so_no or "").strip():
            by_so[m.source_so_no.strip()].append(m)

    # 销售单大工序 / 工程 MRS：按路线决定是否展示发料列
    so_by_key: dict[str, ErpSalesOrder] = {}
    if so_nos:
        sos = (
            db.query(ErpSalesOrder)
            .filter(
                or_(
                    ErpSalesOrder.so_no.in_(list(so_nos)),
                    ErpSalesOrder.external_po_no.in_(list(so_nos)),
                )
            )
            .all()
        )
        for so in sos:
            for k in ((so.so_no or "").strip(), (so.external_po_no or "").strip()):
                if k:
                    so_by_key[k] = so
    so_ids = list({so.id for so in so_by_key.values()})
    majors_by_so_mat: dict[tuple[int, str], list[str]] = {}
    majors_by_so: dict[int, list[str]] = {}
    if so_ids:
        for ln in db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.so_id.in_(so_ids)).all():
            majors = loads_major_processes(getattr(ln, "major_process_json", "") or "")
            if not majors:
                continue
            mat = normalize_code(ln.material_code or "")
            if mat:
                majors_by_so_mat[(int(ln.so_id), mat)] = majors
            bucket = majors_by_so.setdefault(int(ln.so_id), [])
            for code in majors:
                if code not in bucket:
                    bucket.append(code)

    mo_ids = [m.id for m in mos]
    net_by_mo: dict[int, dict[str, float]] = defaultdict(dict)
    # 已审核/扫码中但未确认入线边仓的发料单 → 生产进度显示「发料中」
    in_progress_mounts: dict[int, set[str]] = defaultdict(set)
    # 已入线边、车间尚未确认领用 → 「待领用」
    pending_dept_docs: dict[int, dict[str, int]] = defaultdict(dict)
    # 草稿/已审/已发：全链路点「发料/发料中」时打开的单据
    acting_issue_docs: dict[int, dict[str, int]] = defaultdict(dict)
    # 已确认且车间已领用 → 无 BOM 明细时仍显示「已领用」（避免要点开才出来）
    dept_done_mounts: dict[int, set[str]] = defaultdict(set)
    if mo_ids:
        docs = (
            db.query(ProdMaterialDoc)
            .filter(
                ProdMaterialDoc.mo_id.in_(mo_ids),
                ProdMaterialDoc.status.in_(("confirmed", "audited", "received", "draft")),
                ProdMaterialDoc.kind.in_(("issue", "supplement", "return")),
            )
            .all()
        )
        doc_by_id = {d.id: d for d in docs}
        for doc in docs:
            st = (doc.status or "").strip()
            mg = effective_pick_mount_group(doc)
            if doc.kind not in ("issue", "supplement"):
                continue
            if mg not in ("SMT", "DIP", "ASSY"):
                continue
            if st in ("draft", "audited", "received"):
                prev_a = acting_issue_docs[doc.mo_id].get(mg)
                if prev_a is None or int(doc.id) > int(prev_a):
                    acting_issue_docs[doc.mo_id][mg] = int(doc.id)
            if st != "confirmed":
                continue
            if getattr(doc, "dept_received_at", None):
                dept_done_mounts[doc.mo_id].add(mg)
                continue
            # 同工艺段取最新待领用单，供进度页一键确认
            prev = pending_dept_docs[doc.mo_id].get(mg)
            if prev is None or int(doc.id) > int(prev):
                pending_dept_docs[doc.mo_id][mg] = int(doc.id)
        if doc_by_id:
            for ln in db.query(ProdMaterialLine).filter(ProdMaterialLine.doc_id.in_(list(doc_by_id))).all():
                doc = doc_by_id.get(ln.doc_id)
                code = normalize_code(ln.material_code)
                if not doc or not code:
                    continue
                st = (doc.status or "").strip()
                mg = effective_pick_mount_group(doc)
                if st in ("audited", "received") and mg in ("SMT", "DIP", "ASSY"):
                    in_progress_mounts[doc.mo_id].add(mg)
                if st != "confirmed":
                    continue
                sign = -1.0 if doc.kind == "return" else 1.0
                qty = _line_post_qty(ln) if doc.kind != "return" else float(ln.qty or 0)
                bucket = net_by_mo[doc.mo_id]
                bucket[code] = round(bucket.get(code, 0.0) + sign * qty, 4)

    bom_ids = sorted({int(o.bom_model_id) for o in orders if getattr(o, "bom_model_id", None)})
    grouped: dict[int, dict[str, list[tuple[str, float]]]] = {}
    # 全 BOM 物料（含贴装分类），供进度「已领」折套
    all_parts_by_bom: dict[int, list[tuple[str, float, str]]] = {}
    if bom_ids:
        boms = {b.id: b for b in db.query(BomModel).filter(BomModel.id.in_(bom_ids)).all()}
        lines_by: dict[int, list[BomLine]] = defaultdict(list)
        for ln in (
            db.query(BomLine)
            .filter(BomLine.bom_model_id.in_(bom_ids), BomLine.is_active.is_(True))
            .order_by(BomLine.sort_order, BomLine.id)
            .all()
        ):
            lines_by[ln.bom_model_id].append(ln)
        for bid, bom in boms.items():
            lines = lines_by.get(bid) or []
            if not lines:
                grouped[bid] = {"SMT": [], "DIP": [], "ASSY": []}
                all_parts_by_bom[bid] = []
                continue
            _, mounts = classify_lines_mount(
                lines,
                placement_index=load_placement_index(db, bom),
                profile_override=bom.mount_profile_override,
                master_overrides=load_mount_overrides(db, internal_code=bom.internal_code or ""),
                internal_code=bom.internal_code or "",
            )
            buckets: dict[str, list[tuple[str, float]]] = {"SMT": [], "DIP": [], "ASSY": []}
            parts: list[tuple[str, float, str]] = []
            for line, mount in zip(lines, mounts):
                kind = (mount.get("mount_type") or "").strip().upper()
                per = float(line.qty_per or 0)
                code = normalize_code(line.material_code)
                if per <= 0 or not code:
                    continue
                # 未识别贴装（N/A/OTHER/客供占位）按 SMT 覆盖，避免列表 SMT/DIP 整列「—」、要点开才有状态
                cover_kind = kind if kind in ("SMT", "DIP", "ASSY") else "SMT"
                parts.append((code, per, cover_kind))
                buckets[cover_kind].append((code, per))
            grouped[bid] = buckets
            all_parts_by_bom[bid] = parts

    # 线边覆盖：一次预取全部相关料号的 LS-* 结存，避免按料号 N+1
    ls_codes: set[str] = set()
    for parts in all_parts_by_bom.values():
        for code, _per, _kind in parts:
            if code:
                ls_codes.add(code)
    for buckets in grouped.values():
        for kind_parts in (buckets or {}).values():
            for code, _per in kind_parts or []:
                if code:
                    ls_codes.add(code)
    ls_index = _prefetch_line_side_qty_index(db, ls_codes)
    mo_ctx = _batch_mo_line_side_contexts(db, mos)

    out: dict[str, dict] = {}
    for order in orders:
        lk = (getattr(order, "line_key", None) or "").strip()
        if not lk:
            continue
        wo = (getattr(order, "workorder_no", None) or "").strip()
        pn = (getattr(order, "purchase_no", None) or "").strip()
        fg = normalize_code(getattr(order, "product_goods_no", None) or "")
        if wo and wo in by_mo_no:
            hit = by_mo_no[wo]
            # 工单料号必须与本行成品一致，否则视为误挂
            if fg and normalize_code(hit.material_code) != fg:
                linked = [
                    m
                    for m in (by_so.get(pn) or [])
                    if normalize_code(m.material_code) == fg
                ]
            else:
                linked = [hit]
        else:
            linked = [
                m
                for m in (by_so.get(pn) or [])
                if not fg or normalize_code(m.material_code) == fg
            ]
        issued: dict[str, float] = defaultdict(float)
        pending_by_kind: dict[str, int] = {}
        acting_by_kind: dict[str, int] = {}
        done_kinds: set[str] = set()
        for mo in linked:
            for code, qty in (net_by_mo.get(mo.id) or {}).items():
                issued[code] += qty
            for mg, doc_id in (pending_dept_docs.get(mo.id) or {}).items():
                prev = pending_by_kind.get(mg)
                if prev is None or int(doc_id) > int(prev):
                    pending_by_kind[mg] = int(doc_id)
            for mg, doc_id in (acting_issue_docs.get(mo.id) or {}).items():
                prev = acting_by_kind.get(mg)
                if prev is None or int(doc_id) > int(prev):
                    acting_by_kind[mg] = int(doc_id)
            done_kinds |= dept_done_mounts.get(mo.id) or set()
        order_qty = float(getattr(order, "batch_pur_qty", 0) or getattr(order, "output_qty", 0) or 0)
        shipped = float(getattr(order, "delivery_qty", 0) or 0)
        # 已结案 / 已发齐：不再用「未领」吓人（历史单常无本系统领料流水）
        closed = bool(getattr(order, "is_completed", False)) or (
            order_qty > 0 and shipped + 1e-6 >= order_qty
        )
        buckets = grouped.get(int(getattr(order, "bom_model_id", 0) or 0)) or {"SMT": [], "DIP": [], "ASSY": []}
        progress_mounts: set[str] = set()
        for mo in linked:
            progress_mounts |= in_progress_mounts.get(mo.id) or set()

        # 路线门控：大工序/品名工艺段优先；组装必须路线明确，禁止仅靠 BOM 带出
        so = so_by_key.get(pn)
        majors: list[str] = []
        mrs_kinds: set[str] | None = None
        if so:
            majors = majors_by_so_mat.get((int(so.id), fg)) or majors_by_so.get(int(so.id)) or []
            if not majors:
                mrs = parse_so_mrs_route(so)
                if mrs and enabled_steps(mrs):
                    mrs_kinds = _pick_kinds_from_mrs_route(mrs)
        mo_kinds: set[str] | None = None
        for mo in linked:
            route = loads_route_steps(getattr(mo, "route_steps", None))
            if route and enabled_steps(route):
                mo_kinds = _pick_kinds_from_mrs_route(route)
                break
        allowed = _resolve_pick_route_allowed(
            majors=majors,
            goods_name=getattr(order, "product_goods_name", None),
            mrs_kinds=mrs_kinds,
            mo_kinds=mo_kinds,
        )
        # 组装：只认大工序 ASSY 或品名工艺段含「组装」；不采信默认 MRS/BOM 贴装，避免误带出
        name_kinds = _pick_kinds_from_goods_name(getattr(order, "product_goods_name", None))
        assy_explicit = ("ASSY" in _pick_kinds_from_major_codes(majors)) or (
            bool(name_kinds) and "ASSY" in name_kinds
        )

        row = dict(blank)
        # 本单客户/订单：线边分仓覆盖（已在 SMT 仓的料不算「还要发」）
        cust_so = [mo_ctx.get(int(mo.id), ("", "")) for mo in linked] if linked else []
        for kind, key in (("SMT", "pick_smt"), ("DIP", "pick_dip"), ("ASSY", "pick_assy")):
            # 组装：必须工艺/品名明确；SMT/DIP：BOM 有料就显示，不管工艺有没有站
            if kind == "ASSY":
                if not assy_explicit:
                    continue
                if allowed is not None and kind not in allowed:
                    continue
            parts = buckets.get(kind) or []
            pending_doc = int(pending_by_kind.get(kind) or 0)
            acting_doc = int(acting_by_kind.get(kind) or 0)
            scanning_raw = kind in progress_mounts
            # 品名/大工序是否点名了本段（如 PCBA（SMT-DIP-包装））
            route_wants = (allowed is not None and kind in allowed) or (
                bool(name_kinds) and kind in name_kinds
            )
            # 占位/失效 BOM / 漏分类：无贴装明细时，仍用发料单或工艺段把列带出来（避免「—」要点开才显示）
            if not parts:
                if pending_doc > 0:
                    row[key] = "ready"
                    row[f"{key}_label"] = "待领用"
                    row[f"{key}_doc_id"] = pending_doc
                elif acting_doc > 0 or scanning_raw:
                    row[key] = "partial"
                    row[f"{key}_label"] = "发料中" if scanning_raw else "部分发"
                    row[f"{key}_doc_id"] = acting_doc
                elif kind in done_kinds:
                    row[key] = "issued"
                    row[f"{key}_label"] = "已领用"
                    row[f"{key}_doc_id"] = 0
                elif kind in ("SMT", "DIP") and route_wants and not closed:
                    row[key] = "open"
                    row[f"{key}_label"] = "未发"
                    row[f"{key}_doc_id"] = 0
                continue
            need_total = 0.0
            got_total = 0.0
            for code, per in parts:
                need = round(per * order_qty, 4)
                if need <= 1e-6:
                    continue
                need_total = round(need_total + need, 4)
                issued_qty = float(issued.get(code) or 0)
                # 同一订单的分仓只计一次；与实发取较大者，再按需求封顶
                ls_qty = _order_line_side_cover_qty_from_index(ls_index, cust_so, code, kind)
                got_total = round(
                    got_total + min(need, _shortage_covered_qty(issued_qty, ls_qty)),
                    4,
                )
            done = order_qty > 0 and need_total > 1e-6 and got_total + 1e-6 >= need_total
            partial = got_total > 1e-6 and not done
            scanning = scanning_raw and not done
            # 无可作业发料单（无草稿/待发/扫码中）且无待领用：与 prepare「无需再发/领用完毕」同口径
            no_open_pick = acting_doc <= 0 and not scanning and pending_doc <= 0
            if done and pending_doc > 0:
                # 仓库已入线边，车间待确认领用
                row[key] = "ready"
                row[f"{key}_label"] = "待领用"
                row[f"{key}_doc_id"] = pending_doc
            elif done:
                row[key] = "issued"
                row[f"{key}_label"] = "已领用"
                row[f"{key}_doc_id"] = 0
            elif closed and not partial and not scanning and pending_doc <= 0:
                # 结案且无发料流水：不展示「未发」，避免误导
                continue
            elif pending_doc > 0:
                # 分批：部分已入线边待领用（优先于「部分发」）
                row[key] = "ready"
                row[f"{key}_label"] = "待领用"
                row[f"{key}_doc_id"] = pending_doc
            elif acting_doc > 0 or scanning:
                row[key] = "partial"
                row[f"{key}_label"] = "发料中" if scanning and not partial else "部分发"
                row[f"{key}_doc_id"] = acting_doc
            elif partial and no_open_pick:
                # BOM 缺口仍在，但发料单已确认/领用完毕、不能再开单 → 显示已领用，勿再点出发料
                row[key] = "issued"
                row[f"{key}_label"] = "已领用"
                row[f"{key}_doc_id"] = 0
            elif partial:
                row[key] = "partial"
                row[f"{key}_label"] = "部分发"
                row[f"{key}_doc_id"] = 0
            else:
                row[key] = "open"
                row[f"{key}_label"] = "未发"
                row[f"{key}_doc_id"] = acting_doc
        book = round(
            max((float(getattr(m, "issued_sets", 0) or 0) for m in linked), default=0.0),
            4,
        )
        bid = int(getattr(order, "bom_model_id", 0) or 0)
        row["book_issued_sets"] = book
        row["progress_issued_sets"] = progress_issued_sets_from_parts(
            db,
            linked,
            parts=all_parts_by_bom.get(bid) or [],
            issued_net=dict(issued),
            order_qty=order_qty,
            ls_index=ls_index,
            contexts=cust_so if linked else None,
        )
        out[lk] = row
    _PICK_STATUS_CACHE[cache_key] = (now, out)
    if len(_PICK_STATUS_CACHE) > _PICK_STATUS_CACHE_MAX:
        oldest = sorted(_PICK_STATUS_CACHE.items(), key=lambda kv: kv[1][0])
        for k, _ in oldest[: max(1, len(oldest) - _PICK_STATUS_CACHE_MAX)]:
            _PICK_STATUS_CACHE.pop(k, None)
    return out


def _required_map(db: Session, mo: ProductionOrder) -> dict[str, float]:
    """应领 = BOM 用量 × 加工单数量。无 BOM 时为空，不挡手工单。"""
    from engineering_service import normalize_code

    out: dict[str, float] = {}
    if not mo.bom_model_id:
        return out
    for bl in (
        db.query(BomLine)
        .filter(BomLine.bom_model_id == mo.bom_model_id, BomLine.is_active.is_(True))
        .all()
    ):
        per = float(bl.qty_per or 0)
        key = normalize_code(bl.material_code)
        if per <= 0 or not key:
            continue
        out[key] = round(out.get(key, 0.0) + per * float(mo.qty or 0), 4)
    return out


def _assert_pick_room(db: Session, mo: ProductionOrder, kind: str, lines: list) -> None:
    """领/补不能超过应领−已领；退不能超过已领。数量取实发（received_qty），SMT 超计划仍不得超应领。"""
    if kind not in ("issue", "supplement", "return"):
        return
    from engineering_service import normalize_code

    required = _required_map(db, mo)
    net = _net_issued_map(db, mo)
    overs: list[str] = []
    for ln in lines:
        if isinstance(ln, dict):
            code = (ln.get("material_code") or "").strip()
            if "received_qty" in ln and ln.get("received_qty") is not None:
                qty = float(ln.get("received_qty") or 0)
            else:
                qty = float(ln.get("qty") or 0)
            plan = float(ln.get("qty") or 0)
        else:
            code = (ln.material_code or "").strip()
            qty = _line_post_qty(ln)
            plan = float(ln.qty or 0)
        if qty <= 0:
            continue
        key = normalize_code(code)
        issued = round(max(0.0, float(net.get(key) or 0)), 4)
        if kind == "return":
            if qty > issued + 1e-6:
                overs.append(f"{code} 已领 {issued:g}，不能退 {qty:g}")
            continue
        if required:
            need = round(float(required.get(key) or 0), 4)
            remain = round(max(0.0, need - issued), 4)
            if qty > remain + 1e-6:
                overs.append(
                    f"{code} 应领 {need:g}，已领 {issued:g}，还能领 {remain:g}，本次 {qty:g}"
                )
        else:
            # 无 BOM：不得超本行计划
            if qty > plan + 1e-6:
                overs.append(f"{code} 无 BOM 应领，实发 {qty:g} 不能大于计划 {plan:g}")
    if overs:
        raise ValueError("超过应领：" + "；".join(overs))


def _void_material_doc_if_empty(db: Session, doc: ProdMaterialDoc) -> bool:
    """无明细行的发/补料单作废，避免空壳堆在列表里。"""
    if (doc.status or "") == "void":
        return False
    if doc.kind not in ("issue", "supplement"):
        return False
    n = (
        db.query(ProdMaterialLine.id)
        .filter(ProdMaterialLine.doc_id == int(doc.id))
        .limit(1)
        .first()
    )
    if n:
        return False
    doc.status = "void"
    remark = (doc.remark or "").strip()
    if "[[EMPTY_VOID]]" not in remark:
        doc.remark = f"{remark} [[EMPTY_VOID]]".strip()
    _touch(doc)
    return True


def purge_empty_material_shells(db: Session, *, mo_id: int | None = None) -> int:
    """清理空壳发料单（草稿/已审/已发/已确认且无行）。"""
    q = db.query(ProdMaterialDoc).filter(
        ProdMaterialDoc.kind.in_(("issue", "supplement")),
        ProdMaterialDoc.status.in_(("draft", "audited", "received", "confirmed")),
    )
    if mo_id and int(mo_id) > 0:
        q = q.filter(ProdMaterialDoc.mo_id == int(mo_id))
    n = 0
    for doc in q.all():
        if _void_material_doc_if_empty(db, doc):
            n += 1
    if n:
        db.flush()
    return n


def _mo_line_side_context(db: Session, mo: ProductionOrder) -> tuple[str, str]:
    """加工单 → (客户码, 订单号)，用于匹配线边分仓货主。"""
    so_no = (mo.source_so_no or "").strip()
    cust = ""
    if mo.source_so_id:
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == int(mo.source_so_id)).first()
        if so:
            cust = (getattr(so, "customer_code", None) or "").strip()
            if not so_no:
                so_no = (getattr(so, "external_po_no", None) or so.so_no or "").strip()
    # 线边欠料覆盖用的订单键：有唯一子单时不用母单 PO80 无 -N。多子单对不上料号则保持原号，避免猜错仓。
    if so_no:
        try:
            from engineering_service import prefer_child_issue_key

            preferred = prefer_child_issue_key(db, so_no, model_code=(mo.material_code or ""))
            if preferred:
                so_no = preferred
        except Exception:
            pass
    return cust, so_no


def _line_side_owner_covers(owner: str, bin_u: str, *, cust: str, so_no: str) -> bool:
    """这条线边货主能否抵本单欠料。裸仓（无客户且无订单）不能抵任何销售订单。"""
    from master_data_service import line_side_bin

    raw = (owner or "").strip()
    if line_side_bin(raw) != (bin_u or "").strip().upper():
        return False
    parts = raw.split("|")
    row_cust = (parts[1] if len(parts) > 1 else "").strip().upper()
    row_so = (parts[2] if len(parts) > 2 else "").strip()
    # 没有「客户|订单」后缀的裸仓是未分单结存，不能拿去顶任意订单的缺口
    if not row_cust and not row_so:
        return False
    so_u = (so_no or "").strip()
    cust_u = (cust or "").strip().upper()
    if so_u and row_so and row_so != so_u:
        return False
    if cust_u and row_cust and row_cust != cust_u:
        return False
    # 已有订单号时只认同单分仓；只挂客户、没挂订单的仓不算本单
    if so_u and not row_so:
        return False
    return True


def _shortage_covered_qty(issued_qty: float, line_side_qty: float) -> float:
    """实发与本单分仓结存的覆盖量，重叠只算一次。

    发料入线边后，分仓结存里含尚未领出的实发。两者相加再按需求封顶，会把同一批料算两次，造成虚齐套。
    实发单独表示已经调给本单的数量；分仓结存只在高于实发时，多出来的部分才额外覆盖。两者取较大者。
    """
    return round(max(0.0, float(issued_qty or 0), float(line_side_qty or 0)), 4)


def _order_line_side_cover_qty(
    db: Session,
    mos: list[ProductionOrder],
    contexts: list[tuple[str, str]],
    material_code: str,
    mount_group: str,
) -> float:
    """多张加工单挂同一客户+订单时，分仓结存只计一次。"""
    seen: set[tuple[str, str]] = set()
    total = 0.0
    for mo, ctx in zip(mos, contexts):
        cust, so_no = ctx
        key = ((cust or "").strip().upper(), (so_no or "").strip())
        if key in seen:
            continue
        seen.add(key)
        total = round(
            total
            + _line_side_cover_qty(
                db,
                mo,
                material_code,
                mount_group,
                cust=cust,
                so_no=so_no,
            ),
            4,
        )
    return total


def _line_side_cover_qty(
    db: Session,
    mo: ProductionOrder,
    material_code: str,
    mount_group: str,
    *,
    cust: str = "",
    so_no: str = "",
) -> float:
    """本单对应工序的订单分仓结存（同客户+同订单）。不含未分单裸仓。

    线边已够计划时不再开仓库备料/发料行；只统计本单货主，不拿别的订单或裸仓库存顶本单。
    """
    from engineering_service import normalize_code
    from master_data_service import LINE_SIDE_BY_MOUNT

    mg = normalize_mount_group(mount_group) if (mount_group or "").strip() else ""
    # 「其他」与 SMT 共用 SMT 线边仓（建单默认 LS-SMT）
    if mg == "OTHER":
        mg = "SMT"
    bin_u = LINE_SIDE_BY_MOUNT.get(mg, "")
    if not bin_u:
        return 0.0
    code = (material_code or "").strip()
    if not code:
        return 0.0
    key = normalize_code(code)
    if not cust and not so_no:
        cust, so_no = _mo_line_side_context(db, mo)
    so_u = so_no.strip()
    cust_u = cust.strip().upper()
    rows = (
        db.query(WarehouseMaterial)
        .filter(
            or_(
                WarehouseMaterial.material_code == code,
                WarehouseMaterial.material_code == code.upper(),
            ),
            or_(
                WarehouseMaterial.customer_id == bin_u,
                WarehouseMaterial.customer_id.like(f"{bin_u}|%"),
            ),
        )
        .all()
    )
    total = 0.0
    for r in rows:
        if normalize_code(r.material_code) != key:
            continue
        owner = (r.customer_id or "").strip()
        if not _line_side_owner_covers(owner, bin_u, cust=cust_u, so_no=so_u):
            continue
        total = round(total + float(r.qty or 0), 4)
    return total


def _trim_open_issue_to_remain(db: Session, mo: ProductionOrder, doc: ProdMaterialDoc) -> None:
    """草稿/已审（未入线边）发料单：按「应领 − 实发与本单分仓结存的覆盖量」改行；全够则作废空单。

    已入线边/已确认的单据不改（结存本身来自该单，避免误删）。
    """
    st = (doc.status or "").strip()
    if st not in ("draft", "audited"):
        return
    required = _required_map(db, mo)
    if not required:
        return
    from engineering_service import normalize_code

    net = _net_issued_map(db, mo)
    mg = parse_doc_mount_group(doc.remark)
    mount_map = _bom_line_mount_map(db, mo) if not mg else {}
    cust, so_no = _mo_line_side_context(db, mo)
    lines = db.query(ProdMaterialLine).filter(ProdMaterialLine.doc_id == doc.id).all()
    kept = False
    for ln in lines:
        key = normalize_code(ln.material_code)
        issued = round(max(0.0, float(net.get(key) or 0)), 4)
        need = round(float(required.get(key) or 0), 4)
        line_mg = mg or mount_map.get(key, "OTHER")
        ls = _line_side_cover_qty(
            db, mo, ln.material_code or "", line_mg, cust=cust, so_no=so_no
        )
        remain = round(max(0.0, need - _shortage_covered_qty(issued, ls)), 4)
        if remain <= 1e-6:
            # 已领齐或线边已够：多余备料行直接去掉（含重复开的已扫行）
            db.delete(ln)
            continue
        recv = round(float(ln.received_qty or 0), 4)
        # 仍需仓库备料时，计划数不低于已扫数，避免扫码中途被砍掉
        target = round(max(remain, recv), 4)
        if float(ln.qty or 0) > target + 1e-6:
            ln.qty = target
        kept = True
    db.flush()
    if not kept:
        _void_material_doc_if_empty(db, doc)
        raise ValueError("线边仓已够或已领齐，没有可领数量")


def _trim_draft_to_remain(db: Session, mo: ProductionOrder, doc: ProdMaterialDoc) -> None:
    """兼容旧名：裁剪未入线边的发料单。"""
    _trim_open_issue_to_remain(db, mo, doc)


def purge_fully_issued_open_docs(
    db: Session,
    *,
    doc_ids: list[int] | None = None,
    mo_ids: list[int] | None = None,
) -> int:
    """轻量收口：草稿/已审发料单若应领已满（或线边已够），裁行并作废空单。

    发料计划列表默认不跑 ensure_open_issue_plans，否则已发齐的「已审核待发」会一直挂着
    一键调拨/发出入口。本函数只处理给定单据或工单，避免全库扫。
    """
    q = db.query(ProdMaterialDoc).filter(
        ProdMaterialDoc.kind.in_(("issue", "supplement")),
        ProdMaterialDoc.status.in_(("draft", "audited")),
    )
    if doc_ids:
        ids = [int(x) for x in doc_ids if int(x or 0) > 0]
        if not ids:
            return 0
        q = q.filter(ProdMaterialDoc.id.in_(ids))
    elif mo_ids:
        mids = [int(x) for x in mo_ids if int(x or 0) > 0]
        if not mids:
            return 0
        q = q.filter(ProdMaterialDoc.mo_id.in_(mids))
    docs = q.all()
    if not docs:
        return 0
    mo_cache: dict[int, ProductionOrder | None] = {}
    voided = 0
    for doc in docs:
        mid = int(doc.mo_id or 0)
        if mid not in mo_cache:
            mo_cache[mid] = (
                db.query(ProductionOrder).filter(ProductionOrder.id == mid).first()
                if mid > 0
                else None
            )
        mo = mo_cache[mid]
        if not mo:
            continue
        before = (doc.status or "").strip()
        try:
            _trim_open_issue_to_remain(db, mo, doc)
        except ValueError:
            pass
        if before != "void" and (doc.status or "").strip() == "void":
            voided += 1
    if voided:
        db.flush()
    return voided


_MG_TAG_RE = re.compile(r"\[\[MG:([A-Z]+)\]\]")
_MOUNT_GROUP_LABELS = {"SMT": "SMT", "DIP": "DIP", "ASSY": "组装", "OTHER": "其他"}
_MOUNT_GROUP_ORDER = ("SMT", "DIP", "ASSY", "OTHER")


def normalize_mount_group(raw: str | None) -> str:
    """贴装/领料工艺段：SMT / DIP / ASSY / OTHER。"""
    t = (raw or "").strip().upper()
    if t in ("SMT", "DIP", "ASSY"):
        return t
    if t in ("OTHER", "N/A", "NA", "未知", "其他"):
        return "OTHER"
    return "OTHER" if t else "OTHER"


def mount_group_label(group: str) -> str:
    g = normalize_mount_group(group)
    return _MOUNT_GROUP_LABELS.get(g, g)


def parse_doc_mount_group(remark: str | None) -> str:
    """从领料单备注解析工艺段标记 [[MG:SMT]]；无标记返回空（表示整 BOM 旧单）。"""
    m = _MG_TAG_RE.search(remark or "")
    if not m:
        return ""
    return normalize_mount_group(m.group(1))


def effective_pick_mount_group(doc: ProdMaterialDoc) -> str:
    """发料单在进度「SMT/DIP/组装」列上的有效工艺段。

    进 SMT/DIP/组装线边仓的「其他」单，按目标仓归入对应列，避免已领用仍显示发料。
    """
    from master_data_service import LINE_SIDE_PROCESS_LABELS, line_side_bin

    mg = parse_doc_mount_group(doc.remark)
    if mg in ("SMT", "DIP", "ASSY"):
        return mg
    saved = (getattr(doc, "line_wh_code", None) or "").strip()
    bin_u = line_side_bin(saved) or saved.upper()
    if not bin_u or bin_u not in LINE_SIDE_PROCESS_LABELS:
        # 与 line_side_bin_for_doc 一致：未标工艺段的旧单默认 SMT 仓
        if mg == "OTHER" or not mg:
            bin_u = "LS-SMT"
        else:
            return ""
    return LINE_SIDE_PROCESS_LABELS.get(bin_u, "") or ""


def stamp_mount_group_remark(remark: str, mount_group: str) -> str:
    g = normalize_mount_group(mount_group)
    base = _MG_TAG_RE.sub("", remark or "").strip()
    tag = f"[[MG:{g}]]"
    label = mount_group_label(g)
    # 兼容旧备注里的「领料」字样，统一为调拨发料
    base = base.replace(f"{label}领料", f"{label}调拨发料")
    # 历史「其他调拨发料」改标 SMT 后去掉易混淆字样
    if g == "SMT":
        base = base.replace("其他调拨发料", "SMT调拨发料").replace("其他领料", "SMT调拨发料")
    if base:
        if label not in base:
            base = f"{label}调拨发料 {base}"
        return f"{tag} {base}".strip()
    return f"{tag} {label}调拨发料"


def prepare_chain_pick(
    db: Session,
    *,
    mo_id: int,
    mount_group: str,
    user: str = "",
) -> dict:
    """全链路「发料/发料中」：确保该工艺段有已审核发料单，返回可扫码 doc_id。

    步骤：补开缺失草稿 → 自动审核草稿 → 返回最新可作业单据。
    """
    mg = normalize_mount_group(mount_group)
    if mg not in ("SMT", "DIP", "ASSY"):
        raise ValueError("工艺段须为 SMT / DIP / 组装")
    mo = db.query(ProductionOrder).filter(ProductionOrder.id == int(mo_id)).first()
    if not mo or (mo.status or "") == "void":
        raise ValueError("加工单不存在")

    # 强制 BOM 单：加工单漏绑时从销售行回填，避免「齐套了却发不了料」
    ensure_mo_bom_bound(db, mo)

    ensure_open_issue_plans(db, user=user or "chain-pick")
    db.flush()

    def _docs() -> list[ProdMaterialDoc]:
        rows = (
            db.query(ProdMaterialDoc)
            .filter(
                ProdMaterialDoc.mo_id == int(mo.id),
                ProdMaterialDoc.kind.in_(("issue", "supplement")),
                ProdMaterialDoc.status != "void",
            )
            .order_by(ProdMaterialDoc.id.desc())
            .all()
        )
        out = []
        for d in rows:
            if effective_pick_mount_group(d) == mg:
                out.append(d)
        return out

    docs = _docs()
    # 没有该段单：尝试按工艺段再建
    if not docs:
        try:
            create_material_doc(
                db,
                mo_id=int(mo.id),
                kind="issue",
                from_bom=True,
                mount_group=mg,
                user=user or "chain-pick",
                remark=f"全链路发料 {mount_group_label(mg)}",
            )
            db.flush()
        except ValueError as e:
            msg = str(e)
            if "线边" not in msg and "已发齐" not in msg and "已领齐" not in msg and "没有可发" not in msg:
                raise
        docs = _docs()

    if not docs:
        raise ValueError(f"{mount_group_label(mg)} 无需再发或无可发数量（线边已够/已发齐）")

    # 优先已审/扫码中；否则把最新草稿自动审核
    for d in docs:
        st = (d.status or "").strip()
        if st in ("audited", "received"):
            return {
                "doc_id": int(d.id),
                "doc_no": d.doc_no,
                "status": st,
                "mount_group": mg,
                "mo_id": int(mo.id),
                "mo_no": mo.mo_no or "",
            }
    for d in docs:
        if (d.status or "").strip() == "confirmed" and not getattr(d, "dept_received_at", None):
            return {
                "doc_id": int(d.id),
                "doc_no": d.doc_no,
                "status": "confirmed",
                "mount_group": mg,
                "mo_id": int(mo.id),
                "mo_no": mo.mo_no or "",
                "ready_for_dept": True,
            }
    draft = next((d for d in docs if (d.status or "").strip() == "draft"), None)
    if draft:
        approve_material_doc(db, int(draft.id), user=user or "chain-pick")
        db.flush()
        return {
            "doc_id": int(draft.id),
            "doc_no": draft.doc_no,
            "status": "audited",
            "mount_group": mg,
            "mo_id": int(mo.id),
            "mo_no": mo.mo_no or "",
            "auto_approved": True,
        }
    # 全部已确认且已领用
    done = next((d for d in docs if (d.status or "").strip() == "confirmed"), None)
    if done:
        raise ValueError(f"{mount_group_label(mg)} 已调入线边并领用完毕，无需再发")
    raise ValueError(f"{mount_group_label(mg)} 发料单状态异常，请到发料计划查看")


def find_pending_dept_doc_id(db: Session, *, mo_id: int, mount_group: str) -> int:
    """全链路待领用：定位该工艺段已入线边未领用的发料单。"""
    mg = normalize_mount_group(mount_group)
    rows = (
        db.query(ProdMaterialDoc)
        .filter(
            ProdMaterialDoc.mo_id == int(mo_id),
            ProdMaterialDoc.kind.in_(("issue", "supplement")),
            ProdMaterialDoc.status == "confirmed",
        )
        .order_by(ProdMaterialDoc.id.desc())
        .all()
    )
    for d in rows:
        if getattr(d, "dept_received_at", None):
            continue
        if effective_pick_mount_group(d) == mg:
            return int(d.id)
    return 0


def scrub_other_docs_to_smt_wh(db: Session, *, mo_id: int | None = None) -> dict:
    """历史：目标仓为 SMT 线边仓的「其他」发料单改标为 SMT，与进度列口径一致。"""
    from master_data_service import line_side_bin

    q = db.query(ProdMaterialDoc).filter(
        ProdMaterialDoc.kind.in_(("issue", "supplement")),
        ProdMaterialDoc.status != "void",
    )
    if mo_id and int(mo_id) > 0:
        q = q.filter(ProdMaterialDoc.mo_id == int(mo_id))
    n = 0
    for doc in q.all():
        mg = parse_doc_mount_group(doc.remark)
        if mg != "OTHER":
            continue
        saved = (getattr(doc, "line_wh_code", None) or "").strip()
        bin_u = line_side_bin(saved) or saved.upper()
        # 未写死仓码的「其他」单默认进 SMT 仓
        if bin_u and bin_u != "LS-SMT":
            continue
        if not bin_u:
            doc.line_wh_code = "LS-SMT"
        doc.remark = stamp_mount_group_remark(doc.remark or "", "SMT")
        _touch(doc)
        n += 1
    if n:
        db.flush()
    return {"scrubbed": n}


def _bom_line_mount_map(db: Session, mo: ProductionOrder) -> dict[str, str]:
    """BOM 料号(normalize) → SMT/DIP/ASSY/OTHER。与进度领料分组同一套贴装判定。"""
    from engineering_service import normalize_code
    from material_mount_service import load_mount_overrides
    from mount_classification import classify_lines_mount, load_placement_index
    from models import BomModel

    out: dict[str, str] = {}
    if not mo.bom_model_id:
        return out
    bom = db.query(BomModel).filter(BomModel.id == int(mo.bom_model_id)).first()
    if not bom:
        return out
    lines = (
        db.query(BomLine)
        .filter(BomLine.bom_model_id == bom.id, BomLine.is_active.is_(True))
        .order_by(BomLine.sort_order, BomLine.id)
        .all()
    )
    if not lines:
        return out
    _, mounts = classify_lines_mount(
        lines,
        placement_index=load_placement_index(db, bom),
        profile_override=bom.mount_profile_override,
        master_overrides=load_mount_overrides(db, internal_code=bom.internal_code or ""),
        internal_code=bom.internal_code or "",
    )
    for ln, mount in zip(lines, mounts):
        key = normalize_code(ln.material_code)
        if not key:
            continue
        raw = (mount.get("mount_type") or "").strip().upper()
        if raw in ("SMT", "DIP", "ASSY"):
            out[key] = raw
        else:
            out[key] = "OTHER"
    return out


def _bom_issue_lines(db: Session, mo: ProductionOrder, *, mount_group: str = "") -> list[dict]:
    ensure_mo_bom_bound(db, mo)
    if not mo.bom_model_id:
        raise ValueError("生产单未绑定 BOM，请手工填写领料行")
    lines = (
        db.query(BomLine)
        .filter(BomLine.bom_model_id == mo.bom_model_id, BomLine.is_active.is_(True))
        .order_by(BomLine.sort_order, BomLine.id)
        .all()
    )
    if not lines:
        raise ValueError("BOM 无明细")
    net = _net_issued_map(db, mo)
    from engineering_service import normalize_code

    want = normalize_mount_group(mount_group) if (mount_group or "").strip() else ""
    # 始终取贴装映射：按工序扣对应线边结存
    mount_map = _bom_line_mount_map(db, mo)
    cust, so_no = _mo_line_side_context(db, mo)

    out = []
    for ln in lines:
        need = round(float(ln.qty_per or 0) * float(mo.qty or 0), 4)
        if need <= 0:
            continue
        key = normalize_code(ln.material_code)
        line_mg = mount_map.get(key, "OTHER")
        # 进 SMT 线边仓的「其他」并入 SMT 发料，不再单独开「其他」单
        if want == "OTHER":
            continue
        if want == "SMT" and line_mg == "OTHER":
            line_mg = "SMT"
        elif want and line_mg != want:
            continue
        issued = round(max(0.0, float(net.get(key) or 0)), 4)
        remain = round(max(0.0, need - issued), 4)
        if remain <= 1e-6:
            continue
        ls = _line_side_cover_qty(
            db, mo, ln.material_code or "", line_mg, cust=cust, so_no=so_no
        )
        remain = round(max(0.0, need - _shortage_covered_qty(issued, ls)), 4)
        if remain <= 1e-6:
            continue
        out.append(
            {
                "material_code": ln.material_code or "",
                "material_name": ln.material_name or "",
                "qty": remain,
                "unit": ln.unit or "PCS",
                "mount_group": line_mg,
            }
        )
    if not out:
        label = mount_group_label(want) if want else ""
        raise ValueError(
            f"{label}线边仓已够或已领齐，没有可领数量" if label else "线边仓已够或已领齐，没有可领数量"
        )
    return out


def _allowed_issue_mount_groups_for_mo(db: Session, mo: ProductionOrder) -> set[str] | None:
    """发料可建工艺段。

    - SMT / DIP：以 BOM 贴装为准，不按过站大工序门控。
      半成品/客供贴片等路线常从「后焊」起，大工序无 SMT，但 BOM 仍有 SMT 料要进 SMT 线边仓。
    - 组装：须大工序或品名明确含组装，避免误建。
    """
    from models import ErpSalesOrderLine
    from engineering_service import normalize_code
    from so_eng_process_service import loads_major_processes

    # SMT/DIP 始终开放；无对应 BOM 料时 create_material_doc 会跳过
    allowed: set[str] = {"SMT", "DIP", "OTHER"}

    majors: list[str] = []
    goods_name = (mo.material_name or "").strip()
    so = None
    if getattr(mo, "source_so_id", None):
        so = db.get(ErpSalesOrder, int(mo.source_so_id))
    if so is None and (mo.source_so_no or "").strip():
        so_no = mo.source_so_no.strip()
        so = (
            db.query(ErpSalesOrder)
            .filter(or_(ErpSalesOrder.so_no == so_no, ErpSalesOrder.external_po_no == so_no))
            .first()
        )
    if so:
        fg = normalize_code(mo.material_code or "")
        lines = (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.so_id == int(so.id))
            .all()
        )
        for ln in lines:
            codes = loads_major_processes(getattr(ln, "major_process_json", "") or "")
            if not codes:
                continue
            if fg and normalize_code(ln.material_code or "") == fg:
                majors = codes
                if (ln.material_name or "").strip():
                    goods_name = ln.material_name.strip()
                break
            if not majors:
                majors = codes
                if (ln.material_name or "").strip():
                    goods_name = ln.material_name.strip()

    name_kinds = _pick_kinds_from_goods_name(goods_name)
    assy_ok = ("ASSY" in _pick_kinds_from_major_codes(majors)) or (
        bool(name_kinds) and "ASSY" in name_kinds
    )
    if assy_ok:
        allowed.add("ASSY")
    return allowed


def create_bom_issue_docs_by_mount(
    db: Session,
    *,
    mo_id: int,
    user: str,
    remark: str = "",
) -> list[ProdMaterialDoc]:
    """按 SMT / DIP / 组装 / 其他 分建调拨发料草稿（有可发数量才建）。"""
    docs: list[ProdMaterialDoc] = []
    suppressed = _suppressed_issue_mount_groups(db, mo_id)
    # 用户删过整 BOM 发料单：不再按工艺段自动拆补
    if "" in suppressed:
        raise ValueError("已发齐，没有可发数量")
    mo = db.query(ProductionOrder).filter(ProductionOrder.id == int(mo_id)).first()
    if mo:
        ensure_mo_bom_bound(db, mo)
    allowed = _allowed_issue_mount_groups_for_mo(db, mo) if mo else None
    for g in _MOUNT_GROUP_ORDER:
        if g == "OTHER":
            # 「其他」料并入 SMT 发料单，不再单独建「其他→SMT仓」造成进度误判
            continue
        if g in suppressed:
            continue
        if allowed is not None and g not in allowed:
            continue
        try:
            doc = create_material_doc(
                db,
                mo_id=mo_id,
                kind="issue",
                from_bom=True,
                mount_group=g,
                user=user,
                remark=remark or f"按BOM生成 {mount_group_label(g)}调拨发料",
            )
            docs.append(doc)
        except ValueError as e:
            msg = str(e)
            if (
                "没有可领" in msg
                or "已领齐" in msg
                or "没有可发" in msg
                or "已发齐" in msg
                or "线边仓已够" in msg
                or "至少一行" in msg
            ):
                continue
            raise
    if not docs:
        raise ValueError("已发齐，没有可发数量")
    return docs


def material_doc_to_dict(
    row: ProdMaterialDoc,
    lines: list[ProdMaterialLine] | None = None,
    *,
    resolve_mo: bool = True,
) -> dict:
    so_id = None
    so_no = ""
    if resolve_mo:
        from sqlalchemy.orm import object_session

        sess = object_session(row)
        if sess and row.mo_id:
            mo = sess.query(ProductionOrder).filter(ProductionOrder.id == int(row.mo_id)).first()
            if mo:
                so_id = mo.source_so_id
                so_no = mo.source_so_no or ""
    mg = parse_doc_mount_group(row.remark)
    from master_data_service import LINE_SIDE_BY_MOUNT, LINE_SIDE_LABELS, line_side_bin

    saved_wh = (getattr(row, "line_wh_code", None) or "").strip()
    wh_code = line_side_bin(saved_wh) or saved_wh.upper()
    if not wh_code and mg:
        wh_code = LINE_SIDE_BY_MOUNT.get(mg, "")
    d = {
        "id": row.id,
        "doc_no": row.doc_no,
        "kind": row.kind,
        "mo_id": row.mo_id,
        "mo_no": row.mo_no,
        "source_so_id": so_id,
        "source_so_no": so_no,
        "status": row.status,
        "remark": row.remark,
        "mount_group": mg,
        "mount_group_label": mount_group_label(mg) if mg else "",
        "created_by": row.created_by,
        "confirmed_by": row.confirmed_by,
        "confirmed_at": row.confirmed_at,
        "audited_by": getattr(row, "audited_by", "") or "",
        "audited_at": getattr(row, "audited_at", None),
        "received_by": getattr(row, "received_by", "") or "",
        "received_at": getattr(row, "received_at", None),
        "dept_received_by": getattr(row, "dept_received_by", "") or "",
        "dept_received_at": getattr(row, "dept_received_at", None),
        "dept_received": bool(getattr(row, "dept_received_at", None)),
        "line_wh_code": wh_code,
        "line_wh_name": "",
        "source": getattr(row, "source", "") or "",
        "ticket_id": getattr(row, "ticket_id", None),
        "supplement_category": getattr(row, "supplement_category", "") or "",
        "shop_segment": getattr(row, "shop_segment", "") or "",
        "l1_by": getattr(row, "l1_by", "") or "",
        "l1_at": getattr(row, "l1_at", None),
        "l2_by": getattr(row, "l2_by", "") or "",
        "l2_at": getattr(row, "l2_at", None),
        "created_at": row.created_at,
    }
    d["line_wh_name"] = LINE_SIDE_LABELS.get((d["line_wh_code"] or "").upper(), "")
    cat = (d.get("supplement_category") or "").strip()
    src = (d.get("source") or "").strip()
    _SUPP_CAT_LABEL = {
        "repair_fail": "维修坏料补料",
        "loss": "生产超损补料",
        "repair": "维修坏料补料",
    }
    d["supplement_category_label"] = _SUPP_CAT_LABEL.get(cat, cat)
    if cat == "repair_fail" or src in ("repair",) or (src == "shop_supp" and cat == "repair_fail"):
        d["kind_label"] = "维修补料"
    elif cat == "loss" or (src == "shop_supp" and cat == "loss"):
        d["kind_label"] = "超损补料"
    elif (row.kind or "") == "supplement" or src == "shop_supp":
        d["kind_label"] = d["supplement_category_label"] or "车间申补"
    elif (row.kind or "") == "return":
        d["kind_label"] = "线边退仓"
    else:
        d["kind_label"] = "调拨发料"
    # 展示状态：已调入线边后细分「待领用 / 已领用」
    if (row.status or "") == "confirmed":
        d["status_label"] = "已领用" if d["dept_received"] else "待领用"
    elif (row.status or "") == "l1_ok":
        d["status_label"] = "待二级审核"
    elif (row.status or "") == "draft" and (
        src in ("shop_supp", "repair", "loss") or cat
    ):
        d["status_label"] = "待一级审核"
    else:
        d["status_label"] = ""
    if lines is not None:
        d["lines"] = [
            {
                "id": ln.id,
                "material_code": ln.material_code,
                "material_name": ln.material_name,
                "spec": "",
                "qty": ln.qty,
                "received_qty": ln.received_qty if getattr(ln, "received_qty", None) is not None else ln.qty,
                "unit": ln.unit,
                "remark": ln.remark,
            }
            for ln in lines
        ]
    return d


def attach_next_station(db: Session, items: list[dict]) -> None:
    """已入线边：车间确认领用后进工序；待领用不再跳线边仓作业页。"""
    from board_progress import progress_for_mo

    cache: dict[int, tuple[str, str]] = {}
    for it in items:
        mo_id = int(it.get("mo_id") or 0)
        if mo_id <= 0 or it.get("status") != "confirmed" or it.get("kind") not in ("issue", "supplement"):
            it["next_path"] = ""
            it["next_label"] = ""
            continue
        if not it.get("dept_received"):
            # 本页可直接确认领用；进度页 SMT/DIP/组装 也可一键领用
            it["next_path"] = ""
            it["next_label"] = ""
            continue
        if mo_id not in cache:
            mo = db.query(ProductionOrder).filter(ProductionOrder.id == mo_id).first()
            if not mo:
                cache[mo_id] = ("", "")
            else:
                info = progress_for_mo(db, mo)
                cache[mo_id] = (info.get("path") or "", info.get("stuck_label") or "")
        path, label = cache[mo_id]
        it["next_path"] = path
        it["next_label"] = label


def fill_issue_line_profiles(db: Session, items: list[dict]) -> None:
    """领料单补订单上下文（销售单/客户/成品/数量）与明细品名、规格、位号。

    列表轻载（无 lines）时只补单据头，不拉 BOM/货品明细，加快发料计划首屏。
    """
    from engineering_service import normalize_code

    from models import BomLine, ErpSalesOrder, ErpStockProduct

    mo_ids = {int(it["mo_id"]) for it in items if it.get("mo_id")}
    mos: dict[int, ProductionOrder] = {}
    if mo_ids:
        for mo in db.query(ProductionOrder).filter(ProductionOrder.id.in_(tuple(mo_ids))).all():
            mos[mo.id] = mo
    so_ids = {int(mo.source_so_id) for mo in mos.values() if mo.source_so_id}
    sos: dict[int, ErpSalesOrder] = {}
    if so_ids:
        for so in db.query(ErpSalesOrder).filter(ErpSalesOrder.id.in_(tuple(so_ids))).all():
            sos[so.id] = so
    need_line_enrich = any(it.get("lines") for it in items)
    bom_by: dict[int, dict[str, BomLine]] = {}
    goods: dict = {}
    if need_line_enrich:
        bom_ids = {int(mo.bom_model_id) for mo in mos.values() if mo.bom_model_id}
        if bom_ids:
            for bl in (
                db.query(BomLine)
                .filter(BomLine.bom_model_id.in_(tuple(bom_ids)), BomLine.is_active.is_(True))
                .all()
            ):
                bucket = bom_by.setdefault(int(bl.bom_model_id), {})
                key = normalize_code(bl.material_code)
                if key and key not in bucket:
                    bucket[key] = bl
        codes = {
            (ln.get("material_code") or "").strip()
            for it in items
            for ln in (it.get("lines") or [])
            if (ln.get("material_code") or "").strip()
        }
        if codes:
            for row in db.query(ErpStockProduct).filter(ErpStockProduct.material_code.in_(tuple(codes))).all():
                goods[normalize_code(row.material_code)] = row
    for it in items:
        mo = mos.get(int(it.get("mo_id") or 0))
        so = sos.get(int(mo.source_so_id)) if mo and mo.source_so_id else None
        it["pcba_code"] = (mo.material_code if mo else "") or ""
        it["pcba_name"] = (mo.material_name if mo else "") or ""
        it["mo_qty"] = float(mo.qty or 0) if mo else 0.0
        it["mo_unit"] = (mo.unit if mo else "") or "PCS"
        it["mo_due_date"] = (mo.due_date if mo else "") or ""
        it["work_line_smt"] = (mo.work_line_smt if mo else "") or (mo.work_line if mo else "") or ""
        it["work_line_dip"] = (mo.work_line_dip if mo else "") or ""
        if mo and (mo.source_so_no or "").strip():
            it["source_so_no"] = mo.source_so_no.strip()
        if so:
            it["source_so_id"] = so.id
            it["source_so_no"] = so.so_no or it.get("source_so_no") or ""
            it["customer_name"] = so.customer_name or ""
            it["customer_code"] = so.customer_code or ""
            it["external_po_no"] = so.external_po_no or ""
            it["delivery_date"] = so.delivery_date or it.get("mo_due_date") or ""
            it["salesperson"] = so.salesperson or ""
        else:
            it.setdefault("customer_name", "")
            it.setdefault("customer_code", "")
            it.setdefault("external_po_no", "")
            it.setdefault("delivery_date", it.get("mo_due_date") or "")
            it.setdefault("salesperson", "")
        bom_map = bom_by.get(int(mo.bom_model_id or 0)) if mo else None
        for ln in it.get("lines") or []:
            key = normalize_code(ln.get("material_code"))
            hit = goods.get(key)
            bl = (bom_map or {}).get(key) if key else None
            if not (ln.get("material_name") or "").strip():
                ln["material_name"] = (hit.material_name if hit else "") or (bl.material_name if bl else "") or ""
            if not (ln.get("spec") or "").strip():
                ln["spec"] = (hit.spec if hit else "") or (bl.spec if bl else "") or ""
            if not (ln.get("unit") or "").strip():
                ln["unit"] = (bl.unit if bl else "") or "PCS"
            ln["position"] = (bl.position if bl else "") or ""
            ln["qty_per"] = float(bl.qty_per or 0) if bl else None


def get_material_doc(db: Session, doc_id: int) -> tuple[ProdMaterialDoc, list[ProdMaterialLine]]:
    row = db.query(ProdMaterialDoc).filter(ProdMaterialDoc.id == doc_id).first()
    if not row:
        raise ValueError("物料单据不存在")
    lines = (
        db.query(ProdMaterialLine)
        .filter(ProdMaterialLine.doc_id == doc_id)
        .order_by(ProdMaterialLine.id)
        .all()
    )
    return row, lines


def _consolidate_open_issue_by_mount(db: Session, mo_id: int) -> int:
    """同工单同工艺段进行中单据去重：只留一张（优先已审/有实发），其余作废。"""
    open_docs = (
        db.query(ProdMaterialDoc)
        .filter(
            ProdMaterialDoc.mo_id == int(mo_id),
            ProdMaterialDoc.kind == "issue",
            ProdMaterialDoc.status.in_(("draft", "audited")),
        )
        .order_by(ProdMaterialDoc.id.asc())
        .all()
    )
    if len(open_docs) <= 1:
        return 0
    buckets: dict[str, list[ProdMaterialDoc]] = {}
    for d in open_docs:
        key = parse_doc_mount_group(d.remark) or "_"
        buckets.setdefault(key, []).append(d)
    voided = 0
    for group in buckets.values():
        if len(group) <= 1:
            continue

        def _score(doc: ProdMaterialDoc) -> tuple[int, float, int]:
            st_pri = 2 if (doc.status or "") == "audited" else 1
            recv = 0.0
            for ln in db.query(ProdMaterialLine).filter(ProdMaterialLine.doc_id == doc.id).all():
                recv += float(getattr(ln, "received_qty", None) or 0)
            return (st_pri, recv, int(doc.id or 0))

        keep = max(group, key=_score)
        for d in group:
            if int(d.id) == int(keep.id):
                continue
            remark = (d.remark or "").strip()
            if "[[DUP_VOID]]" not in remark:
                remark = f"{remark} [[DUP_VOID]]".strip()
            d.remark = remark
            d.status = "void"
            voided += 1
        try:
            mo = db.query(ProductionOrder).filter(ProductionOrder.id == int(mo_id)).first()
            if mo:
                _trim_open_issue_to_remain(db, mo, keep)
        except ValueError:
            pass
    if voided:
        db.flush()
    return voided


def list_material_docs(
    db: Session,
    *,
    kind: str = "",
    mo_id: Optional[int] = None,
    limit: int = 500,
    include_confirmed: bool | None = None,
) -> list[ProdMaterialDoc]:
    """发料/调拨单据列表。

    默认（未指定 mo_id 时）不含已入线边的 confirmed，避免历史单占满 500 条上限把待发单挤掉。
    指定 mo_id 时默认含全状态（单工单明细要看齐）。线边领料等入口显式 include_confirmed=True。
    """
    q = db.query(ProdMaterialDoc).filter(ProdMaterialDoc.status != "void")
    if kind.strip():
        q = q.filter(ProdMaterialDoc.kind == kind.strip())
    if mo_id:
        q = q.filter(ProdMaterialDoc.mo_id == mo_id)
    # None → 无 mo 时排除 confirmed；有 mo 时全含
    want_confirmed = bool(include_confirmed) if include_confirmed is not None else bool(mo_id)
    if not want_confirmed:
        q = q.filter(
            ProdMaterialDoc.status.in_(("draft", "l1_ok", "audited", "received"))
        )
    return q.order_by(ProdMaterialDoc.id.desc()).limit(limit).all()


def create_material_doc(
    db: Session,
    *,
    mo_id: int,
    kind: str,
    lines: list[dict] | None = None,
    from_bom: bool = False,
    mount_group: str = "",
    user: str,
    remark: str = "",
    source: str = "",
    ticket_id: int | None = None,
    require_ticket: bool | None = None,
) -> ProdMaterialDoc:
    mo = get_mo(db, mo_id)
    if mo.status in ("void", "closed", "draft"):
        raise ValueError("请先下达生产单后再发退料")
    k = (kind or "issue").strip()
    if k not in ("issue", "supplement", "return"):
        raise ValueError("kind 须为 issue/supplement/return")
    if from_bom and k in ("issue", "supplement"):
        ensure_mo_bom_bound(db, mo)
    mg = normalize_mount_group(mount_group) if (mount_group or "").strip() else ""
    from master_data_service import LINE_SIDE_BY_MOUNT

    if from_bom and k == "issue":
        # 同工单同工艺段：进行中单据（草稿/已审）只保留一张并刷新，禁止再开新单
        open_docs = (
            db.query(ProdMaterialDoc)
            .filter(
                ProdMaterialDoc.mo_id == mo.id,
                ProdMaterialDoc.kind == "issue",
                ProdMaterialDoc.status.in_(("draft", "audited")),
            )
            .order_by(ProdMaterialDoc.id.desc())
            .all()
        )
        existing = None
        for d in open_docs:
            dg = parse_doc_mount_group(d.remark)
            if mg:
                if dg == mg:
                    existing = d
                    break
            elif not dg:
                # 未指定工艺段：只复用旧的「整 BOM」单，不吞掉已拆的 SMT/DIP 单
                existing = d
                break
        if existing:
            try:
                _trim_draft_to_remain(db, mo, existing)
            except ValueError as e:
                if "没有可领" in str(e) or "已领齐" in str(e) or "线边仓已够" in str(e):
                    _void_material_doc_if_empty(db, existing)
                raise
            if (existing.status or "") == "void":
                raise ValueError("线边仓已够或已领齐，没有可领数量")
            if mg and not parse_doc_mount_group(existing.remark):
                existing.remark = stamp_mount_group_remark(existing.remark or "", mg)
            if mg and not (getattr(existing, "line_wh_code", None) or "").strip():
                existing.line_wh_code = LINE_SIDE_BY_MOUNT.get(mg, "")
            return existing
    doc_type = {"issue": "material_issue", "supplement": "material_supplement", "return": "material_return"}[k]
    if from_bom and k in ("issue", "supplement"):
        lines = _bom_issue_lines(db, mo, mount_group=mg)
    if not lines:
        raise ValueError("物料单至少一行")
    remark_final = stamp_mount_group_remark(remark or "", mg) if mg else (remark or "")
    line_wh = LINE_SIDE_BY_MOUNT.get(mg, "") if mg else ""
    src = (source or "").strip()
    tid = int(ticket_id) if ticket_id else None
    # 旧 repair 源默认强制挂票；车间申补 shop_supp 由上层按类别校验
    must_ticket = require_ticket if require_ticket is not None else (src == "repair")
    if must_ticket and not tid:
        raise ValueError("维修补料须带 ticket_id")
    doc = ProdMaterialDoc(
        doc_no=next_doc_number(db, doc_type),
        kind=k,
        mo_id=mo.id,
        mo_no=mo.mo_no,
        status="draft",
        remark=remark_final,
        line_wh_code=line_wh,
        source=src,
        ticket_id=tid,
        created_by=user,
    )
    db.add(doc)
    db.flush()
    for raw in lines:
        qty = float(raw.get("qty") or 0)
        if qty <= 0:
            continue
        db.add(
            ProdMaterialLine(
                doc_id=doc.id,
                material_code=(raw.get("material_code") or "").strip(),
                material_name=(raw.get("material_name") or "").strip(),
                qty=qty,
                unit=(raw.get("unit") or "PCS").strip() or "PCS",
                remark=(raw.get("remark") or "").strip(),
            )
        )
    db.flush()
    lines2 = db.query(ProdMaterialLine).filter(ProdMaterialLine.doc_id == doc.id).all()
    if not lines2:
        db.delete(doc)
        db.flush()
        raise ValueError("物料单无有效行")
    _assert_pick_room(db, mo, k, lines2)
    if mo.status == "released":
        mo.status = "issuing"
        _touch(mo)
    return doc


def _release_and_sync_issue_plan(db: Session, mo: ProductionOrder, *, user: str) -> list[ProdMaterialDoc]:
    """排产计划下达后：加工单立即下达，并按 BOM 生成发料计划草稿（不扣库存）。"""
    if (mo.status or "") == "draft":
        set_mo_status(db, mo.id, "released", user=user)
        mo = get_mo(db, mo.id)
    ensure_mo_bom_bound(db, mo)
    if not mo.bom_model_id:
        return []
    try:
        return create_bom_issue_docs_by_mount(
            db,
            mo_id=mo.id,
            user=user,
            remark="排产计划下达同步发料计划",
        )
    except ValueError:
        try:
            return [
                create_material_doc(
                    db,
                    mo_id=mo.id,
                    kind="issue",
                    from_bom=True,
                    user=user,
                    remark="排产计划下达同步发料计划",
                )
            ]
        except ValueError:
            return []


def ensure_open_issue_plans(
    db: Session,
    *,
    user: str = "",
    mode: str = "light",
) -> list[ProdMaterialDoc]:
    """已下达加工单补生成发料草稿；已有部分调拨的，按未发齐数量补「分批剩余」草稿。

    用户主动删除的发料单带 [[NO_AUTO_ISSUE]]，对应工艺段不再自动补；删光后也不整单重建。
    同工单同工艺段进行中只保留一张（草稿/已审复用刷新，不重复建单）。

    mode:
      - light（默认，列表刷新）：只给「完全没有发料单」的工单补草稿；不做全库裁行/分批重算
      - full：原逻辑（去重、裁行、分批剩余），较慢，适合后台维护
    """
    light = (mode or "light").strip().lower() != "full"
    purge_empty_material_shells(db)
    created: list[ProdMaterialDoc] = []
    mos = (
        db.query(ProductionOrder)
        .filter(~ProductionOrder.status.in_(("void", "closed")))
        .order_by(ProductionOrder.id.asc())
        .all()
    )
    # light：先批量查出已有发料单的 mo，跳过绝大多数工单
    has_issue_mo_ids: set[int] = set()
    if light and mos:
        has_issue_mo_ids = {
            int(r[0])
            for r in (
                db.query(ProdMaterialDoc.mo_id)
                .filter(
                    ProdMaterialDoc.kind == "issue",
                    ProdMaterialDoc.status != "void",
                    ProdMaterialDoc.mo_id.in_([int(m.id) for m in mos]),
                )
                .distinct()
                .all()
            )
        }
    for mo in mos:
        st = (mo.status or "").strip() or "draft"
        if st == "draft":
            plan = None
            if mo.source_plan_id:
                plan = db.query(ProductionPlan).filter(ProductionPlan.id == int(mo.source_plan_id)).first()
            if not plan or (plan.status or "") != "released":
                continue
        if light and int(mo.id) in has_issue_mo_ids:
            continue
        # 漏绑 BOM 的加工单先从销售/计划回填，再补发料
        ensure_mo_bom_bound(db, mo)
        if not light:
            # 先去重：同工艺段多张进行中单据合并为一张
            _consolidate_open_issue_by_mount(db, int(mo.id))
            # 线边已够：裁掉草稿/已审发料单中无需再从仓库备的行
            open_docs = (
                db.query(ProdMaterialDoc)
                .filter(
                    ProdMaterialDoc.mo_id == mo.id,
                    ProdMaterialDoc.kind == "issue",
                    ProdMaterialDoc.status.in_(("draft", "audited")),
                )
                .all()
            )
            for od in open_docs:
                try:
                    _trim_open_issue_to_remain(db, mo, od)
                except ValueError:
                    pass
        suppressed = _suppressed_issue_mount_groups(db, mo.id)
        has = (
            db.query(ProdMaterialDoc.id)
            .filter(
                ProdMaterialDoc.mo_id == mo.id,
                ProdMaterialDoc.kind == "issue",
                ProdMaterialDoc.status != "void",
            )
            .first()
        )
        if not has:
            # 用户删过发料单：不再因「列表为空」整单自动重建
            if suppressed:
                continue
            docs = _release_and_sync_issue_plan(db, mo, user=user or "system")
            created.extend(docs)
            continue
        if light:
            continue
        # full：已有发料单按实发差额补开/刷新剩余草稿
        before_ids = {
            int(r[0])
            for r in db.query(ProdMaterialDoc.id)
            .filter(ProdMaterialDoc.mo_id == mo.id, ProdMaterialDoc.kind == "issue")
            .all()
        }
        try:
            docs = create_bom_issue_docs_by_mount(
                db,
                mo_id=mo.id,
                user=user or "system",
                remark="分批调拨剩余",
            )
            for d in docs:
                if int(d.id) not in before_ids:
                    created.append(d)
        except ValueError:
            pass
    return created


def _recalc_issued_sets(db: Session, mo: ProductionOrder) -> float:
    """账面已领套数：仅已确认发料/补料/退料按 BOM 折算（不写线边库存）。"""
    from engineering_service import normalize_code

    bom_lines = []
    if mo.bom_model_id:
        bom_lines = (
            db.query(BomLine)
            .filter(BomLine.bom_model_id == mo.bom_model_id, BomLine.is_active.is_(True))
            .all()
        )
    net: dict[str, float] = {}
    docs = (
        db.query(ProdMaterialDoc)
        .filter(
            ProdMaterialDoc.mo_id == mo.id,
            ProdMaterialDoc.status == "confirmed",
            ProdMaterialDoc.kind.in_(("issue", "supplement", "return")),
        )
        .all()
    )
    for doc in docs:
        sign = -1.0 if doc.kind == "return" else 1.0
        for ln in db.query(ProdMaterialLine).filter(ProdMaterialLine.doc_id == doc.id).all():
            code = normalize_code(ln.material_code)
            if not code:
                continue
            net[code] = net.get(code, 0.0) + sign * _line_post_qty(ln)
    sets: list[float] = []
    for bl in bom_lines:
        per = float(bl.qty_per or 0)
        if per <= 0:
            continue
        sets.append(net.get(normalize_code(bl.material_code), 0.0) / per)
    if not sets:
        return 0.0
    return round(max(0.0, min(sets)), 4)


def progress_issued_sets_from_parts(
    db: Session,
    mos: list[ProductionOrder],
    *,
    parts: list[tuple[str, float, str]],
    issued_net: dict[str, float],
    order_qty: float = 0.0,
    ls_index: dict[str, list[tuple[str, float]]] | None = None,
    contexts: list[tuple[str, str]] | None = None,
) -> float:
    """进度已领套数：实发与本单分仓结存取较大者，按 BOM 取最小套数；不写账面 issued_sets。

    parts: [(material_code, qty_per, mount_group), ...]
    ls_index/contexts：批量预取时传入，避免按料号 N+1 查库。
    """
    if not mos:
        return 0.0
    if not parts:
        return round(max((float(getattr(m, "issued_sets", 0) or 0) for m in mos), default=0.0), 4)
    ctx = contexts if contexts is not None else [_mo_line_side_context(db, mo) for mo in mos]
    sets: list[float] = []
    for code, per, mount in parts:
        p = float(per or 0)
        if p <= 1e-9 or not code:
            continue
        got = float(issued_net.get(code) or 0)
        mg = (mount or "SMT").strip().upper() or "SMT"
        if ls_index is not None:
            ls = _order_line_side_cover_qty_from_index(ls_index, ctx, code, mg)
        else:
            ls = _order_line_side_cover_qty(db, mos, ctx, code, mg)
        sets.append(_shortage_covered_qty(got, ls) / p)
    if not sets:
        return round(max((float(getattr(m, "issued_sets", 0) or 0) for m in mos), default=0.0), 4)
    out = round(max(0.0, min(sets)), 4)
    cap = float(order_qty or 0)
    if cap <= 1e-9:
        cap = max((float(getattr(m, "qty", 0) or 0) for m in mos), default=0.0)
    if cap > 1e-9:
        out = round(min(out, cap), 4)
    return out


def _line_post_qty(ln: ProdMaterialLine) -> float:
    if getattr(ln, "received_qty", None) is not None:
        return float(ln.received_qty or 0)
    return float(ln.qty or 0)


def _line_dept_out_qty(ln: ProdMaterialLine) -> float:
    """线边领出：计划与实发取小——超发留线边，欠发只领已调入。"""
    plan = round(float(ln.qty or 0), 4)
    got = round(_line_post_qty(ln), 4)
    if plan <= 1e-9 or got <= 1e-9:
        return 0.0
    return round(min(plan, got), 4)


def _shrink_confirmed_lines_to_received(db: Session, doc: ProdMaterialDoc, lines: list[ProdMaterialLine]) -> None:
    """分批调拨：本单未发/少发的计划收口为实发，未扫行删除，剩余由后续草稿承接。"""
    if doc.kind not in ("issue", "supplement"):
        return
    for ln in list(lines):
        got = round(_line_post_qty(ln), 4)
        plan = round(float(ln.qty or 0), 4)
        if got <= 1e-9:
            db.delete(ln)
            continue
        if got + 1e-9 < plan:
            ln.qty = got
            if getattr(ln, "received_qty", None) is not None:
                ln.received_qty = got
    db.flush()
    _void_material_doc_if_empty(db, doc)


def _shrink_mo_partial_confirmed(db: Session, mo: ProductionOrder) -> None:
    """历史分批单：已确认但计划仍大于实发的，收口计划，避免「已领」展示与剩余草稿重复。"""
    docs = (
        db.query(ProdMaterialDoc)
        .filter(
            ProdMaterialDoc.mo_id == mo.id,
            ProdMaterialDoc.kind.in_(("issue", "supplement")),
            ProdMaterialDoc.status == "confirmed",
        )
        .all()
    )
    for doc in docs:
        lines = db.query(ProdMaterialLine).filter(ProdMaterialLine.doc_id == doc.id).all()
        _shrink_confirmed_lines_to_received(db, doc, lines)


def _ensure_remain_issue_draft(
    db: Session,
    mo: ProductionOrder,
    *,
    mount_group: str = "",
    user: str = "",
) -> ProdMaterialDoc | None:
    """按 BOM 未发齐数量生成/刷新后续发料草稿（分批调拨）。"""
    if (mo.status or "") in ("void", "closed", "draft"):
        return None
    _shrink_mo_partial_confirmed(db, mo)
    mg = normalize_mount_group(mount_group) if (mount_group or "").strip() else ""
    suppressed = _suppressed_issue_mount_groups(db, mo.id)
    if "" in suppressed or (mg and mg in suppressed):
        return None
    try:
        if mg:
            return create_material_doc(
                db,
                mo_id=mo.id,
                kind="issue",
                from_bom=True,
                mount_group=mg,
                user=user or "system",
                remark=f"分批调拨剩余 {mount_group_label(mg)}",
            )
        docs = create_bom_issue_docs_by_mount(
            db,
            mo_id=mo.id,
            user=user or "system",
            remark="分批调拨剩余",
        )
        return docs[0] if docs else None
    except ValueError as e:
        msg = str(e)
        if any(x in msg for x in ("已领齐", "已发齐", "没有可领", "没有可发")):
            return None
        raise


def line_side_bin_for_doc(doc: ProdMaterialDoc) -> str:
    """发料单对应工序仓：LS-SMT / LS-DIP / LS-ASSY。"""
    from master_data_service import LINE_SIDE_BY_MOUNT, LINE_SIDE_OWNERS, line_side_bin

    saved = (getattr(doc, "line_wh_code", None) or "").strip()
    bin_u = line_side_bin(saved)
    if bin_u:
        return bin_u
    # 兼容旧数据：line_wh_code 只存了 LS-SMT
    saved_u = saved.upper()
    if saved_u in LINE_SIDE_OWNERS:
        return saved_u
    mg = parse_doc_mount_group(doc.remark)
    return LINE_SIDE_BY_MOUNT.get(mg, "LS-SMT")


def line_side_owner_for_doc(doc: ProdMaterialDoc, db: Session | None = None) -> str:
    """线边货主键：按工序×客户×订单分仓（LS-SMT|客户|订单号）。"""
    from master_data_service import build_line_side_owner

    bin_u = line_side_bin_for_doc(doc)
    cust = ""
    so_no = ""
    so_id = 0
    mo: ProductionOrder | None = None
    if db is not None and doc.mo_id:
        mo = db.query(ProductionOrder).filter(ProductionOrder.id == int(doc.mo_id)).first()
    if mo:
        so_no = (mo.source_so_no or "").strip()
        so_id = int(mo.source_so_id or 0)
    if db is not None and so_id:
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
        if so:
            cust = (getattr(so, "customer_code", None) or "").strip()
            if not so_no:
                so_no = (getattr(so, "external_po_no", None) or so.so_no or "").strip()
    return build_line_side_owner(bin_code=bin_u, customer_code=cust, so_no=so_no)


def _material_profile_for_code(
    db: Session, *, material_code: str, material_name: str = ""
) -> dict[str, str]:
    """料号 → 品名/规格/单位（主仓账 → 货品主档 → BOM）。"""
    from engineering_service import normalize_code
    from master_data_service import exclude_line_side_stock_sql
    from models import BomLine, ErpStockProduct

    code = (material_code or "").strip()
    out = {
        "material_name": (material_name or "").strip(),
        "spec": "",
        "unit": "PCS",
    }
    if not code:
        return out
    key = normalize_code(code)
    # 主仓有结存的行优先（通常入库时已带规格）
    for row in (
        db.query(WarehouseMaterial)
        .filter(
            WarehouseMaterial.material_code == code,
            exclude_line_side_stock_sql(WarehouseMaterial.customer_id),
        )
        .order_by(WarehouseMaterial.qty.desc())
        .limit(8)
        .all()
    ):
        if not out["material_name"] and (row.material_name or "").strip():
            out["material_name"] = (row.material_name or "").strip()
        if not out["spec"] and (row.spec or "").strip():
            out["spec"] = (row.spec or "").strip()
        if (row.unit or "").strip():
            out["unit"] = (row.unit or "").strip() or "PCS"
        if out["spec"] and out["material_name"]:
            break
    if not out["spec"] or not out["material_name"]:
        sp = (
            db.query(ErpStockProduct)
            .filter(ErpStockProduct.material_code == code)
            .first()
        )
        if sp:
            if not out["material_name"] and (sp.material_name or "").strip():
                out["material_name"] = (sp.material_name or "").strip()
            if not out["spec"] and (sp.spec or "").strip():
                out["spec"] = (sp.spec or "").strip()
            if (sp.unit or "").strip():
                out["unit"] = (sp.unit or "").strip() or out["unit"]
    if not out["spec"] or not out["material_name"]:
        bl = (
            db.query(BomLine)
            .filter(BomLine.is_active.is_(True), BomLine.material_code == code)
            .order_by(BomLine.id.desc())
            .first()
        )
        if not bl and key:
            bl = (
                db.query(BomLine)
                .filter(
                    BomLine.is_active.is_(True),
                    func.lower(BomLine.material_code) == key.lower(),
                )
                .order_by(BomLine.id.desc())
                .first()
            )
        if bl:
            if not out["material_name"] and (bl.material_name or "").strip():
                out["material_name"] = (bl.material_name or "").strip()
            if not out["spec"] and (bl.spec or "").strip():
                out["spec"] = (bl.spec or "").strip()
            if (getattr(bl, "unit", None) or "").strip():
                out["unit"] = (bl.unit or "").strip() or out["unit"]
    if not out["material_name"]:
        out["material_name"] = code
    return out


def _apply_line_side_delta(
    db: Session,
    *,
    doc: ProdMaterialDoc,
    ln: ProdMaterialLine,
    qty: float,
    user: str,
    inbound: bool,
    purpose: str = "",
) -> str:
    """线边增减。purpose=dept_issue：部门从线边领出 / 撤销领出回线边；否则为仓库调入/反审退回。"""
    from master_data_service import line_side_bin, line_side_owner_label
    from warehouse_service import _append_ledger

    owner = line_side_owner_for_doc(doc, db)
    label = line_side_owner_label(owner)
    dest = _get_or_create_material(
        db, stock_owner=owner, material_code=ln.material_code, material_name=ln.material_name or ""
    )
    dest.customer_name = label
    # 线边仓行补规格/品名/单位（调拨入时写入，便于明细展示与导出）
    if not (dest.spec or "").strip() or not (dest.material_name or "").strip() or not (dest.unit or "").strip():
        prof = _material_profile_for_code(
            db, material_code=ln.material_code or "", material_name=ln.material_name or ""
        )
        if not (dest.material_name or "").strip() and prof["material_name"]:
            dest.material_name = prof["material_name"]
        if not (dest.spec or "").strip() and prof["spec"]:
            dest.spec = prof["spec"]
        if not (dest.unit or "").strip() and prof["unit"]:
            dest.unit = prof["unit"]
        elif not (dest.unit or "").strip() and (ln.unit or "").strip():
            dest.unit = (ln.unit or "").strip()
    dept_issue = (purpose or "").strip() == "dept_issue"
    if inbound:
        dest.qty = round(float(dest.qty or 0) + qty, 4)
        dest.updated_at = _now()
        if dept_issue:
            _append_ledger(
                db,
                dest,
                "line_side_issue_rev",
                qty,
                ref_no=doc.doc_no,
                operator=user,
                remark=f"撤销部门领出回{label} {doc.doc_no}",
            )
        else:
            _append_ledger(
                db,
                dest,
                "line_side_in",
                qty,
                ref_no=doc.doc_no,
                operator=user,
                remark=f"仓库发料入{label} {doc.doc_no}",
            )
    else:
        avail = round(float(dest.qty or 0), 4)
        if qty > avail + 1e-9:
            raise ValueError(f"{ln.material_code} {label}结存 {avail:g}，不能出 {qty:g}")
        dest.qty = round(avail - qty, 4)
        dest.updated_at = _now()
        if dept_issue:
            _append_ledger(
                db,
                dest,
                "line_side_issue",
                -qty,
                ref_no=doc.doc_no,
                operator=user,
                remark=f"部门领出{label} {doc.doc_no}",
            )
        else:
            _append_ledger(
                db,
                dest,
                "line_side_out",
                -qty,
                ref_no=doc.doc_no,
                operator=user,
                remark=f"{label}退回仓库 {doc.doc_no}",
            )
    # 单据上仍记工序仓码，便于列表筛选；分仓细节在库存货主键
    doc.line_wh_code = line_side_bin(owner) or line_side_bin_for_doc(doc)
    return owner


def _dept_issue_stock_posted(db: Session, doc: ProdMaterialDoc) -> bool:
    """是否已按新逻辑从线边扣过账（排除旧版仅点收未扣账）。"""
    from models import StockLedger

    doc_no = (doc.doc_no or "").strip()
    if not doc_no:
        return False
    hit = (
        db.query(StockLedger.id)
        .filter(
            StockLedger.ref_no == doc_no,
            StockLedger.movement_type == "line_side_issue",
        )
        .first()
    )
    return bool(hit)


def audit_material_doc(db: Session, doc_id: int, *, user: str) -> ProdMaterialDoc:
    """发料审核：可发，不扣库存。"""
    from master_data_service import LINE_SIDE_BY_MOUNT

    doc, lines = get_material_doc(db, doc_id)
    src = (getattr(doc, "source", None) or "").strip()
    cat = (getattr(doc, "supplement_category", None) or "").strip()
    if src in ("shop_supp", "repair", "loss") or cat:
        raise ValueError("车间申补单须走一级/二级审核，不能在发料计划直接审核")
    if doc.status != "draft":
        raise ValueError(f"单据状态 {doc.status} 不可审核，仅草稿可审核")
    if not lines or not any(float(ln.qty or 0) > 1e-9 for ln in lines):
        _void_material_doc_if_empty(db, doc)
        raise ValueError("空壳发料单不能审核（已自动作废）")
    mg = parse_doc_mount_group(doc.remark)
    if mg and not (getattr(doc, "line_wh_code", None) or "").strip():
        doc.line_wh_code = LINE_SIDE_BY_MOUNT.get(mg, "")
    doc.status = "audited"
    doc.audited_by = user
    doc.audited_at = _now()
    _touch(doc)
    db.flush()
    return doc


def preview_one_click_transfer(db: Session, doc_id: int) -> dict[str, Any]:
    """一键调拨预览：按主库存现有量建议实发（有多少调多少，默认不超过计划）。

    有 BOM 应领时再按「还能领 = 应领 − 已领」封顶，避免界面建议整单计划、提交却被超过应领挡住。
    不改单据；前端可改数量后再调 receive_material_doc。
    """
    doc, lines = get_material_doc(db, doc_id)
    if doc.status != "audited":
        raise ValueError("仅「已审核待发」的发料单可一键调拨（请先审核）")
    if doc.kind not in ("issue", "supplement"):
        raise ValueError("仅调拨发料/补料单支持一键调拨")
    if not lines:
        raise ValueError("发料单无物料行")

    mo = get_mo(db, doc.mo_id)
    owner = mo.stock_owner or "kgw"
    customer_owners = _customer_stock_owners(_so_customer_code(db, mo.source_so_id))
    soft_for_so = False
    soft_locks: list = []
    try:
        from mc_kitting_lock import soft_locks_for_so

        soft_locks = soft_locks_for_so(db, int(mo.source_so_id)) if mo.source_so_id else []
        soft_for_so = bool(soft_locks)
    except Exception:
        soft_for_so = False
        soft_locks = []

    from engineering_service import normalize_code

    required = _required_map(db, mo)
    net = _net_issued_map(db, mo) if required else {}
    allow_over = parse_doc_mount_group(doc.remark) == "SMT"
    mg = parse_doc_mount_group(doc.remark) or ""
    items: list[dict[str, Any]] = []
    sum_plan = sum_stock = sum_suggest = sum_remain = 0.0
    short_count = zero_stock = remain_blocked = 0
    for ln in lines:
        plan = round(float(ln.qty or 0), 4)
        mat = _resolve_stock_material(
            db,
            preferred_owner=owner,
            material_code=ln.material_code,
            material_name=(ln.material_name or "").strip(),
            extra_owners=customer_owners or None,
            prefer_physical=soft_for_so,
        )
        br = _issuable_breakdown(
            db,
            mat,
            soft_locks=soft_locks or None,
            material_code=ln.material_code or "",
        )
        phys = float(br["physical_qty"])
        avail = float(br["issuable_qty"])
        key = normalize_code(ln.material_code)
        if required:
            need = round(float(required.get(key) or 0), 4)
            issued = round(max(0.0, float(net.get(key) or 0)), 4)
            remain = round(max(0.0, need - issued), 4)
            cap = remain
        else:
            need = 0.0
            issued = 0.0
            remain = plan
            cap = plan
        # 建议数：计划 ∩ 本单可发 ∩ 还能领（与 receive 校验一致）
        transferable = round(min(plan, cap), 4) if plan > 1e-9 else 0.0
        suggest = round(min(transferable, avail), 4) if transferable > 1e-9 else 0.0
        gap = round(max(0.0, transferable - avail), 4)
        if plan > 1e-9 and remain <= 1e-9 and required:
            remain_blocked += 1
        if gap > 1e-6:
            short_count += 1
        if avail <= 1e-9 and transferable > 1e-9:
            zero_stock += 1
        sum_plan += plan
        sum_stock += avail
        sum_suggest += suggest
        sum_remain += remain if required else transferable
        items.append(
            {
                "id": ln.id,
                "material_code": ln.material_code or "",
                "material_name": ln.material_name or "",
                "spec": "",
                "position": "",
                "unit": ln.unit or "PCS",
                "plan_qty": plan,
                "stock_qty": avail,
                "physical_qty": phys,
                "locked_qty": br["locked_qty"],
                "my_hold_qty": br["my_hold_qty"],
                "unlocked_qty": br["unlocked_qty"],
                "required_qty": need if required else None,
                "issued_qty": issued if required else None,
                "remain_qty": remain if required else plan,
                "suggest_qty": suggest,
                "transfer_qty": suggest,
                "gap_qty": gap,
                "stock_owner": (mat.customer_id or "").strip(),
            }
        )

    data = material_doc_to_dict(doc, lines)
    fill_issue_line_profiles(db, [data])
    # 用预览行覆盖 lines（含库存/建议数）
    code_pos = {(ln.get("material_code") or "").strip(): ln for ln in (data.get("lines") or [])}
    for it in items:
        hit = code_pos.get(it["material_code"])
        if hit:
            if not it["material_name"]:
                it["material_name"] = hit.get("material_name") or ""
            if not it["spec"]:
                it["spec"] = hit.get("spec") or ""
            if not it["position"]:
                it["position"] = hit.get("position") or ""
            if not it["unit"]:
                it["unit"] = hit.get("unit") or "PCS"

    # 有 BOM 且本单计划行「还能领」全为 0 → 已发齐，不应再引导调拨
    planned = [x for x in items if float(x["plan_qty"] or 0) > 1e-9]
    issue_complete = bool(required) and bool(planned) and all(
        float(x.get("remain_qty") or 0) <= 1e-9 for x in planned
    )

    return {
        "doc_id": doc.id,
        "doc_no": doc.doc_no or "",
        "status": doc.status or "",
        "kind": doc.kind or "",
        "mo_id": doc.mo_id,
        "mo_no": data.get("mo_no") or "",
        "source_so_no": data.get("source_so_no") or "",
        "customer_name": data.get("customer_name") or "",
        "pcba_code": data.get("pcba_code") or "",
        "mount_group": mg or data.get("mount_group") or "",
        "mount_group_label": data.get("mount_group_label") or mount_group_label(mg),
        "line_wh_code": data.get("line_wh_code") or "",
        "line_wh_name": data.get("line_wh_name") or "",
        "allow_over": allow_over,
        "issue_complete": issue_complete,
        "summary": {
            "line_count": len(items),
            "plan_qty": round(sum_plan, 4),
            "stock_qty": round(sum_stock, 4),
            "suggest_qty": round(sum_suggest, 4),
            "remain_qty": round(sum_remain, 4),
            "short_count": short_count,
            "zero_stock_count": zero_stock,
            "remain_blocked_count": remain_blocked,
            "transferable_count": sum(1 for x in items if float(x["suggest_qty"] or 0) > 1e-9),
            "issue_complete": issue_complete,
        },
        "lines": items,
    }


def receive_material_doc(
    db: Session,
    doc_id: int,
    *,
    user: str,
    line_qtys: list[dict] | None = None,
    from_scan: bool = False,
) -> ProdMaterialDoc:
    """审核后调拨发出：填实发明细，仓库发出同时入对应线边仓。

    SMT 允许整盘超发（实发 > 计划）；DIP/组装仍不得超过计划。
    """
    doc, lines = get_material_doc(db, doc_id)
    if doc.status != "audited":
        raise ValueError("请先发料审核，再扫码发出并入线边仓")
    mo = get_mo(db, int(doc.mo_id))
    # SMT 整盘可超本行计划，但仍受应领−已领约束；无 BOM 时不允许超计划
    allow_over = parse_doc_mount_group(doc.remark) == "SMT" and bool(_required_map(db, mo))
    qty_map = {}
    for raw in line_qtys or []:
        lid = int(raw.get("id") or 0)
        if lid > 0 and "received_qty" in raw:
            qty_map[lid] = float(raw.get("received_qty") or 0)
    for ln in lines:
        plan = float(ln.qty or 0)
        if ln.id in qty_map:
            recv = qty_map[ln.id]
        elif ln.received_qty is not None:
            recv = float(ln.received_qty or 0)
        elif from_scan:
            recv = 0.0
        else:
            recv = plan
        if recv < -1e-9:
            raise ValueError(f"{ln.material_code} 实发不能为负")
        if (not allow_over) and recv > plan + 1e-9:
            raise ValueError(f"{ln.material_code} 实发 {recv:g} 不能大于计划 {plan:g}")
        ln.received_qty = round(recv, 4)
    if from_scan and not any(float(ln.received_qty or 0) > 1e-9 for ln in lines):
        raise ValueError("尚未扫入任何物料")
    doc.status = "received"
    doc.received_by = user
    doc.received_at = _now()
    _touch(doc)
    db.flush()
    return _post_material_stock(db, doc, lines, user=user)


def post_material_doc(db: Session, doc_id: int, *, user: str) -> ProdMaterialDoc:
    """已发出未入账的旧单：仓库发出并入线边仓。"""
    doc, lines = get_material_doc(db, doc_id)
    if doc.status != "received":
        raise ValueError("请先扫码确认实发，再入线边仓")
    return _post_material_stock(db, doc, lines, user=user)


def confirm_material_doc(db: Session, doc_id: int, *, user: str) -> ProdMaterialDoc:
    """兼容旧脚本：草稿一键审核 + 调拨入线边仓。"""
    doc, _ = get_material_doc(db, doc_id)
    if doc.status == "draft":
        audit_material_doc(db, doc_id, user=user)
        return receive_material_doc(db, doc_id, user=user)
    if doc.status == "audited":
        return receive_material_doc(db, doc_id, user=user)
    if doc.status == "received":
        return post_material_doc(db, doc_id, user=user)
    raise ValueError(f"单据状态 {doc.status} 不可确认")


def _post_material_stock(
    db: Session, doc: ProdMaterialDoc, lines: list[ProdMaterialLine], *, user: str
) -> ProdMaterialDoc:
    mo = get_mo(db, doc.mo_id)
    _assert_pick_room(db, mo, doc.kind, lines)
    if doc.kind in ("issue", "supplement"):
        from customer_supply_service import assert_customer_supply_ready_for_pick

        assert_customer_supply_ready_for_pick(
            db,
            so_id=mo.source_so_id,
            already_issued=float(getattr(mo, "issued_sets", 0) or 0),
        )
    owner = mo.stock_owner or "kgw"
    customer_owners = _customer_stock_owners(_so_customer_code(db, mo.source_so_id))
    from mc_kitting_lock import (
        active_lock_for_so,
        consume_soft_locks_on_issue,
        is_soft_material_lock,
        soft_locks_for_so,
    )

    locked = active_lock_for_so(db, int(mo.source_so_id)) if mo.source_so_id else None
    soft_locks = soft_locks_for_so(db, int(mo.source_so_id)) if mo.source_so_id else []
    # 旧锁料扣账：领料只记套；新锁帐：领料才真正出库并释放占用
    soft_locked = bool(soft_locks)
    legacy_locked = bool(locked) and not soft_locked and not is_soft_material_lock(db, locked)
    shortages: list[str] = []
    resolved: list[tuple[ProdMaterialLine, WarehouseMaterial, float]] = []
    for ln in lines:
        mat = _resolve_stock_material(
            db,
            preferred_owner=owner,
            material_code=ln.material_code,
            material_name=ln.material_name,
            extra_owners=customer_owners or None,
            # 本单软锁：必须命中有结存的行（即本单锁住的货），不能因可用=0 建空行
            prefer_physical=bool(soft_locked or legacy_locked),
        )
        qty = _line_post_qty(ln)
        if qty <= 0:
            continue
        if doc.kind in ("issue", "supplement") and legacy_locked:
            resolved.append((ln, mat, qty))
        elif doc.kind in ("issue", "supplement") and soft_locked:
            br = _issuable_breakdown(
                db,
                mat,
                soft_locks=soft_locks,
                material_code=ln.material_code or "",
            )
            issuable = float(br["issuable_qty"])
            if qty > issuable + 1e-9:
                shortages.append(
                    f"{ln.material_code} 实发 {qty:g}，本单可发 {issuable:g}"
                    f"（本单锁 {br['my_hold_qty']:g} + 未锁 {br['unlocked_qty']:g}；"
                    f"结存 {br['physical_qty']:g} / 他单占用 {br['locked_qty']:g}）"
                )
            else:
                resolved.append((ln, mat, qty))
        elif doc.kind in ("issue", "supplement"):
            br = _issuable_breakdown(db, mat, soft_locks=None, material_code=ln.material_code or "")
            avail = float(br["issuable_qty"])
            if qty > avail + 1e-9:
                shortages.append(
                    f"{ln.material_code} 实发 {qty:g}，可用 {avail:g}"
                    + (
                        f"（结存 {br['physical_qty']:g}，已锁 {br['locked_qty']:g}）"
                        if br["locked_qty"] > 1e-9
                        else f"（结存 {br['physical_qty']:g}）"
                    )
                )
            else:
                resolved.append((ln, mat, qty))
        else:
            resolved.append((ln, mat, qty))
    if shortages:
        raise ValueError(
            "库存不足，无法调拨：\n"
            + "；".join(shortages)
            + "。结存含他单已锁；请先入库、解锁他单，或把调拨数改为「本单可发」后再发"
        )

    from warehouse_service import _append_ledger

    for ln, mat, qty in resolved:
        if doc.kind in ("issue", "supplement"):
            if legacy_locked:
                _append_ledger(
                    db,
                    mat,
                    "prod_issue_against_lock",
                    0,
                    ref_no=doc.doc_no,
                    operator=user,
                    remark=f"调拨发料记套（齐套已锁 {locked.lock_no}）{doc.doc_no}",
                )
            else:
                mat.qty = round(float(mat.qty or 0) - qty, 4)
                mat.updated_at = _now()
                if soft_locked and soft_locks:
                    consume_soft_locks_on_issue(
                        db,
                        soft_locks,
                        material_id=int(mat.id),
                        qty=qty,
                        material_code=ln.material_code or "",
                    )
                    lock_nos = "、".join((lk.lock_no or str(lk.id)) for lk in soft_locks[:3])
                    remark = f"调拨发料扣账（释放锁帐 {lock_nos}）{doc.doc_no}"
                else:
                    remark = f"调拨发料扣账 {doc.doc_no}"
                _append_ledger(
                    db,
                    mat,
                    "prod_issue",
                    -qty,
                    ref_no=doc.doc_no,
                    operator=user,
                    remark=remark,
                )
                if mat.customer_id and mo.stock_owner != mat.customer_id:
                    mo.stock_owner = mat.customer_id
            _apply_line_side_delta(db, doc=doc, ln=ln, qty=qty, user=user, inbound=True)
        else:
            mat.qty = round(float(mat.qty or 0) + qty, 4)
            mat.updated_at = _now()
            record_inbound(
                db,
                mat,
                qty,
                "return",
                operator=user,
                remark=f"生产退料 {doc.doc_no}",
                ref_no=doc.doc_no,
            )
            _apply_line_side_delta(db, doc=doc, ln=ln, qty=qty, user=user, inbound=False)
    doc.line_wh_code = line_side_bin_for_doc(doc)
    doc.status = "confirmed"
    doc.confirmed_by = user
    doc.confirmed_at = _now()
    _touch(doc)
    if doc.kind in ("issue", "supplement"):
        # 先确认再收口计划，使「已领」=实发；并自动开剩余发料草稿
        _shrink_confirmed_lines_to_received(db, doc, lines)
        lines = db.query(ProdMaterialLine).filter(ProdMaterialLine.doc_id == doc.id).all()
        mg = parse_doc_mount_group(doc.remark)
        _ensure_remain_issue_draft(db, mo, mount_group=mg, user=user)
    if doc.kind in ("issue", "supplement", "return"):
        db.flush()
        mo.issued_sets = _recalc_issued_sets(db, mo)
        if doc.kind in ("issue", "supplement") and mo.status in ("released", "issuing"):
            mo.status = "in_process"
        _touch(mo)
        _bridge_progress(db, mo)
    db.flush()
    # 车间申补入线边 → 通知维修台
    if doc.kind == "supplement" and (doc.status or "") == "confirmed":
        try:
            from shop_supplement_service import notify_repair_supp_arrived

            notify_repair_supp_arrived(db, doc, user=user)
        except Exception:
            pass
    # 入线边后列表「待领用/已领用」口径变化，清短缓存
    if doc.kind in ("issue", "supplement"):
        invalidate_pick_status_cache()
    return doc


def approve_material_doc(db: Session, doc_id: int, *, user: str) -> ProdMaterialDoc:
    """发料审核（不扣账）。"""
    return audit_material_doc(db, doc_id, user=user)


def reverse_material_doc(db: Session, doc_id: int, *, user: str) -> ProdMaterialDoc:
    """反审：已调入→已审核；已发出→已审核；已审核→草稿。"""
    doc, lines = get_material_doc(db, doc_id)
    if doc.status == "audited":
        doc.status = "draft"
        doc.audited_by = ""
        doc.audited_at = None
        _touch(doc)
        db.flush()
        return doc
    if doc.status == "received":
        doc.status = "audited"
        doc.received_by = ""
        doc.received_at = None
        _touch(doc)
        db.flush()
        return doc
    if doc.status != "confirmed":
        raise ValueError(f"单据状态 {doc.status} 不可反审")
    if getattr(doc, "dept_received_at", None) and _dept_issue_stock_posted(db, doc):
        raise ValueError("本单已从线边仓领出，请先到线边仓「撤销领出」后再反审")
    # 旧版仅点收未扣线边：清标记后继续反审（线边仍有结存可退回仓库）
    if getattr(doc, "dept_received_at", None):
        doc.dept_received_by = ""
        doc.dept_received_at = None
    mo = get_mo(db, doc.mo_id)
    owner = mo.stock_owner or "kgw"
    customer_owners = _customer_stock_owners(_so_customer_code(db, mo.source_so_id))
    from mc_kitting_lock import (
        active_lock_for_so,
        is_soft_material_lock,
        restore_soft_lock_on_reverse,
        soft_locks_for_so,
    )

    locked = active_lock_for_so(db, int(mo.source_so_id)) if mo.source_so_id else None
    soft_locks = soft_locks_for_so(db, int(mo.source_so_id)) if mo.source_so_id else []
    soft_locked = bool(soft_locks)
    legacy_locked = bool(locked) and not soft_locked and not is_soft_material_lock(db, locked)
    for ln in lines:
        qty = _line_post_qty(ln)
        if qty <= 0:
            continue
        mat = _resolve_stock_material(
            db,
            preferred_owner=owner,
            material_code=ln.material_code,
            material_name=ln.material_name,
            extra_owners=customer_owners or None,
            prefer_physical=bool(soft_locked or legacy_locked),
        )
        if doc.kind in ("issue", "supplement"):
            if (getattr(doc, "line_wh_code", None) or "").strip():
                _apply_line_side_delta(db, doc=doc, ln=ln, qty=qty, user=user, inbound=False)
            if legacy_locked:
                from warehouse_service import _append_ledger

                _append_ledger(
                    db,
                    mat,
                    "prod_issue_reverse_lock",
                    0,
                    ref_no=doc.doc_no,
                    operator=user,
                    remark=f"反审领料记套（齐套已锁）{doc.doc_no}",
                )
                continue
            mat.qty = round(float(mat.qty or 0) + qty, 4)
            mat.updated_at = _now()
            if soft_locked and soft_locks:
                # 反审占用加回最新一把软锁（与发料释放同源）
                restore_soft_lock_on_reverse(
                    db,
                    soft_locks[0],
                    material_id=int(mat.id),
                    qty=qty,
                    material_code=ln.material_code or "",
                )
            from warehouse_service import _append_ledger

            _append_ledger(
                db,
                mat,
                "return_in",
                qty,
                ref_no=doc.doc_no,
                operator=user,
                remark=f"领料反审回库 {doc.doc_no}",
            )
        else:
            if (getattr(doc, "line_wh_code", None) or "").strip():
                _apply_line_side_delta(db, doc=doc, ln=ln, qty=qty, user=user, inbound=True)
            avail = _available(mat)
            if qty > avail + 1e-9:
                raise ValueError(f"{ln.material_code} 可用不足，无法反审退料单")
            mat.qty = round(float(mat.qty or 0) - qty, 4)
            mat.updated_at = _now()
            from warehouse_service import _append_ledger

            _append_ledger(
                db,
                mat,
                "stock_out",
                -qty,
                ref_no=doc.doc_no,
                operator=user,
                remark=f"退料反审 {doc.doc_no}",
            )
    doc.status = "audited"
    doc.confirmed_by = ""
    doc.confirmed_at = None
    doc.received_by = ""
    doc.received_at = None
    doc.dept_received_by = ""
    doc.dept_received_at = None
    doc.line_wh_code = ""
    _touch(doc)
    db.flush()
    mo.issued_sets = _recalc_issued_sets(db, mo)
    _touch(mo)
    _bridge_progress(db, mo)
    db.flush()
    invalidate_pick_status_cache()
    return doc


# 用户主动删除发料单后写入；ensure_open_issue_plans / 分批补单不再自动重建该工艺段
_NO_AUTO_ISSUE_TAG = "[[NO_AUTO_ISSUE]]"


def _suppressed_issue_mount_groups(db: Session, mo_id: int) -> set[str]:
    """用户删除过的发料工艺段（含 ''=整BOM）。空壳作废仍可自动补。"""
    rows = (
        db.query(ProdMaterialDoc.remark)
        .filter(
            ProdMaterialDoc.mo_id == int(mo_id),
            ProdMaterialDoc.kind == "issue",
            ProdMaterialDoc.status == "void",
        )
        .all()
    )
    out: set[str] = set()
    for (remark,) in rows:
        r = (remark or "").strip()
        if "[[EMPTY_VOID]]" in r:
            continue
        # 新删带 [[NO_AUTO_ISSUE]]；此前删除仅有 [[VOID by …]]
        if _NO_AUTO_ISSUE_TAG not in r and "[[VOID by" not in r:
            continue
        out.add(parse_doc_mount_group(r))
    return out


def void_material_doc(db: Session, doc_id: int, *, user: str = "") -> ProdMaterialDoc:
    """作废发/补/退料单。草稿/已审/已发出可直接删；已入线边须先反审。"""
    doc, _lines = get_material_doc(db, doc_id)
    st = (doc.status or "").strip()
    if st == "void":
        raise ValueError("单据已作废")
    if st == "confirmed":
        raise ValueError("已入线边仓，请先反审退回后再删除")
    if st not in ("draft", "audited", "received"):
        raise ValueError(f"单据状态 {st or '未知'} 不可删除")
    doc.status = "void"
    doc.audited_by = ""
    doc.audited_at = None
    doc.received_by = ""
    doc.received_at = None
    doc.confirmed_by = ""
    doc.confirmed_at = None
    doc.dept_received_by = ""
    doc.dept_received_at = None
    doc.line_wh_code = ""
    remark = (doc.remark or "").strip()
    tag = f"[[VOID by {user or '-'}]]"
    parts = [remark] if remark else []
    if tag not in remark:
        parts.append(tag)
    if _NO_AUTO_ISSUE_TAG not in remark and (doc.kind or "") == "issue":
        parts.append(_NO_AUTO_ISSUE_TAG)
    doc.remark = " ".join(parts).strip()
    _touch(doc)
    db.flush()
    return doc


def _reverse_dept_issue_stock(db: Session, doc: ProdMaterialDoc, *, user: str) -> None:
    """按当时领出流水原量回补线边（兼容曾按实发扣账的旧单）。"""
    from models import StockLedger, WarehouseMaterial

    doc_no = (doc.doc_no or "").strip()
    if not doc_no:
        return
    rows = (
        db.query(StockLedger)
        .filter(
            StockLedger.ref_no == doc_no,
            StockLedger.movement_type == "line_side_issue",
        )
        .order_by(StockLedger.id.asc())
        .all()
    )
    for led in rows:
        qty = abs(float(led.qty_delta or 0))
        if qty <= 1e-9:
            continue
        mat = db.query(WarehouseMaterial).filter(WarehouseMaterial.id == int(led.material_id)).first()
        if not mat:
            raise ValueError(f"{led.material_code} 线边库存行不存在，无法撤销领出")
        mat.qty = round(float(mat.qty or 0) + qty, 4)
        mat.updated_at = _now()
        from warehouse_service import _append_ledger

        _append_ledger(
            db,
            mat,
            "line_side_issue_rev",
            qty,
            ref_no=doc_no,
            operator=user,
            remark=f"撤销部门领出回线边 {doc_no}",
        )


def dept_receive_material_doc(db: Session, doc_id: int, *, user: str) -> ProdMaterialDoc:
    """部门从线边仓领出：计划与实发取小扣账（超发留线边；分批欠发只领本批已调入）。"""
    doc, lines = get_material_doc(db, doc_id)
    if doc.kind not in ("issue", "supplement"):
        raise ValueError("仅调拨发料/补料单可从线边领出")
    if doc.status != "confirmed":
        raise ValueError("请先由仓库调入线边仓，再由部门领出")
    if getattr(doc, "dept_received_at", None):
        raise ValueError("本单已从线边领出，无需重复操作")
    if not any(_line_dept_out_qty(ln) > 1e-9 for ln in lines):
        raise ValueError("本单无可领出数量（需有实发）")
    for ln in lines:
        qty = _line_dept_out_qty(ln)
        if qty <= 0:
            continue
        _apply_line_side_delta(
            db, doc=doc, ln=ln, qty=qty, user=user, inbound=False, purpose="dept_issue"
        )
    doc.dept_received_by = (user or "").strip()
    doc.dept_received_at = _now()
    _touch(doc)
    db.flush()
    invalidate_pick_status_cache()
    return doc


def dept_unreceive_material_doc(db: Session, doc_id: int, *, user: str = "") -> ProdMaterialDoc:
    """撤销线边领出：有扣账记录则按流水原量回补；旧版仅点收则只清标记。"""
    doc, _lines = get_material_doc(db, doc_id)
    if doc.status != "confirmed":
        raise ValueError("仅已调入线边的单据可撤销领出")
    if not getattr(doc, "dept_received_at", None):
        raise ValueError("本单尚未从线边领出")
    if _dept_issue_stock_posted(db, doc):
        _reverse_dept_issue_stock(db, doc, user=user or "")
    doc.dept_received_by = ""
    doc.dept_received_at = None
    _touch(doc)
    db.flush()
    invalidate_pick_status_cache()
    return doc


# —— QA ——


def qa_to_dict(row: ProductionQa) -> dict:
    so_id = None
    so_no = ""
    material_code = ""
    material_name = ""
    mo_qty = 0.0
    mo_fg_qty = 0.0
    mo_issued = 0.0
    mo_status = ""
    from sqlalchemy.orm import object_session

    sess = object_session(row)
    if sess and row.mo_id:
        mo = sess.query(ProductionOrder).filter(ProductionOrder.id == int(row.mo_id)).first()
        if mo:
            so_id = mo.source_so_id
            so_no = mo.source_so_no or ""
            material_code = mo.material_code or ""
            material_name = mo.material_name or ""
            mo_qty = float(mo.qty or 0)
            mo_fg_qty = float(mo.fg_qty or 0)
            mo_issued = float(mo.issued_sets or 0)
            mo_status = mo.status or ""
    st = (row.status or "").strip()
    rs = (row.result or "").strip()
    return {
        "id": row.id,
        "qa_no": row.qa_no,
        "mo_id": row.mo_id,
        "mo_no": row.mo_no,
        "source_so_id": so_id,
        "source_so_no": so_no,
        "material_code": material_code,
        "material_name": material_name,
        "mo_qty": mo_qty,
        "mo_fg_qty": mo_fg_qty,
        "mo_issued_sets": mo_issued,
        "mo_status": mo_status,
        "status": st,
        "status_label": {"draft": "待判定", "judged": "已判定", "void": "作废"}.get(st, st),
        "result": rs,
        "result_label": {
            "pending": "待判定",
            "pass": "合格",
            "fail": "不合格",
            "partial": "部分合格",
        }.get(rs, rs),
        "qty": row.qty,
        "pass_qty": row.pass_qty,
        "fail_qty": row.fail_qty,
        "judged_by": row.judged_by,
        "judged_at": row.judged_at,
        "remark": row.remark,
        "created_by": row.created_by,
        "created_at": row.created_at,
    }


def create_qa_from_mo(db: Session, mo_id: int, *, user: str, qty: Optional[float] = None) -> ProductionQa:
    mo = get_mo(db, mo_id)
    if mo.status not in ("in_process", "issuing", "qa"):
        raise ValueError("生产进行中才可建 QA 单")
    remain = round(float(mo.qty or 0) - float(mo.fg_qty or 0), 4)
    if remain <= 0:
        raise ValueError("加工单已全部入库，无需再建 QA")
    q = float(qty) if qty is not None else remain
    if q <= 0:
        raise ValueError("检验数量须大于 0")
    if round(q, 4) > remain + 1e-6:
        raise ValueError(f"本批送检量 {q} 超过未入库余量 {remain}")
    row = ProductionQa(
        qa_no=next_doc_number(db, "production_qa"),
        mo_id=mo.id,
        mo_no=mo.mo_no,
        status="draft",
        result="pending",
        qty=q,
        created_by=user,
    )
    db.add(row)
    db.flush()
    if mo.status != "qa":
        mo.status = "qa"
        _touch(mo)
        _bridge_progress(db, mo)
    db.flush()
    return row


def list_qas(db: Session, *, limit: int = 100) -> list[ProductionQa]:
    return db.query(ProductionQa).order_by(ProductionQa.id.desc()).limit(limit).all()


def get_qa(db: Session, qa_id: int) -> ProductionQa:
    row = db.query(ProductionQa).filter(ProductionQa.id == qa_id).first()
    if not row:
        raise ValueError("QA 单不存在")
    return row


def judge_qa(
    db: Session,
    qa_id: int,
    *,
    pass_qty: float,
    fail_qty: float,
    user: str,
    remark: str = "",
) -> ProductionQa:
    row = get_qa(db, qa_id)
    if row.status != "draft":
        raise ValueError(f"QA 状态 {row.status} 不可判定")
    p = float(pass_qty or 0)
    f = float(fail_qty or 0)
    if p < 0 or f < 0:
        raise ValueError("数量不能为负")
    if round(p + f, 4) > round(float(row.qty or 0) + 1e-6, 4):
        raise ValueError("判定数量超过送检量")
    if p <= 0 and f <= 0:
        raise ValueError("请填写合格或不合格数量")
    row.pass_qty = p
    row.fail_qty = f
    if f <= 0 and p > 0:
        row.result = "pass"
    elif p <= 0 and f > 0:
        row.result = "fail"
    else:
        row.result = "partial"
    row.status = "judged"
    row.judged_by = user
    row.judged_at = _now()
    if (remark or "").strip():
        row.remark = (remark or "").strip()
    _touch(row)
    mo = get_mo(db, row.mo_id)
    mo.qa_pass_qty = round(float(mo.qa_pass_qty or 0) + p, 4)
    mo.qa_fail_qty = round(float(mo.qa_fail_qty or 0) + f, 4)
    _touch(mo)
    _bridge_progress(db, mo)
    db.flush()
    return row


def reverse_qa(db: Session, qa_id: int, *, user: str = "") -> ProductionQa:
    """反审 QA 判定：回退加工单 qa_pass/fail，单据回草稿。已生成成品入库则禁止。"""
    row = get_qa(db, qa_id)
    if row.status != "judged":
        raise ValueError(f"QA 状态 {row.status} 不可反审，仅已判定可反审")
    fg = db.query(FgReceipt).filter(FgReceipt.qa_id == row.id).first()
    if fg:
        raise ValueError(f"已生成成品入库 {fg.receipt_no}，请先反审入库后再反审判定")
    p = float(row.pass_qty or 0)
    f = float(row.fail_qty or 0)
    mo = get_mo(db, row.mo_id)
    mo.qa_pass_qty = max(0.0, round(float(mo.qa_pass_qty or 0) - p, 4))
    mo.qa_fail_qty = max(0.0, round(float(mo.qa_fail_qty or 0) - f, 4))
    _touch(mo)
    row.pass_qty = 0.0
    row.fail_qty = 0.0
    row.result = ""
    row.status = "draft"
    row.judged_by = ""
    row.judged_at = None
    _touch(row)
    _bridge_progress(db, mo)
    db.flush()
    return row


# —— 成品入库 ——


def _so_order_category(db: Session, so_id: Optional[int]) -> str:
    """销售单类型：board=PCBA/单板，finished=成品。无单默认 board。"""
    from sales_service import normalize_so_category

    if not so_id:
        return "board"
    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == int(so_id)).first()
    if not so:
        return "board"
    return normalize_so_category(getattr(so, "order_category", None), default="board")


def fg_to_dict(row: FgReceipt) -> dict:
    so_id = None
    so_no = ""
    order_category = "board"
    from sqlalchemy.orm import object_session

    sess = object_session(row)
    if sess and row.mo_id:
        mo = sess.query(ProductionOrder).filter(ProductionOrder.id == int(row.mo_id)).first()
        if mo:
            so_id = mo.source_so_id
            so_no = mo.source_so_no or ""
            order_category = _so_order_category(sess, so_id)
    return {
        "id": row.id,
        "receipt_no": row.receipt_no,
        "mo_id": row.mo_id,
        "mo_no": row.mo_no,
        "qa_id": row.qa_id,
        "source_so_id": so_id,
        "source_so_no": so_no,
        "order_category": order_category,
        "material_code": row.material_code,
        "material_name": row.material_name,
        "qty": row.qty,
        "warehouse_code": row.warehouse_code,
        "direct_outbound": bool(row.direct_outbound),
        "status": row.status,
        "posted_by": row.posted_by,
        "posted_at": row.posted_at,
        "remark": row.remark,
        "created_by": row.created_by,
        "created_at": row.created_at,
    }


def _posted_fg_qty(db: Session, mo_id: int) -> float:
    total = (
        db.query(func.coalesce(func.sum(FgReceipt.qty), 0))
        .filter(FgReceipt.mo_id == mo_id, FgReceipt.status == "posted")
        .scalar()
    )
    return round(float(total or 0), 4)


def _assert_fg_room(mo: ProductionOrder, qty: float, already: float) -> None:
    order_qty = round(float(mo.qty or 0), 4)
    done = round(float(already or 0), 4)
    remain = round(order_qty - done, 4)
    if remain <= 1e-6:
        raise ValueError(f"订单数量 {order_qty:g} 已入满，不能再入库")
    if round(float(qty or 0), 4) > remain + 1e-6:
        raise ValueError(
            f"本批入库 {float(qty):g} 超过剩余可入库 {remain:g}（订单 {order_qty:g}，已入 {done:g}），不能通过"
        )


def create_fg_from_qa(
    db: Session, qa_id: int, *, user: str, direct_outbound: bool = False
) -> FgReceipt:
    qa = get_qa(db, qa_id)
    if qa.status != "judged":
        raise ValueError("仅已判定 QA 可生成成品入库")
    if float(qa.pass_qty or 0) <= 0:
        raise ValueError("无合格数量，禁止成品入库")
    dup = db.query(FgReceipt).filter(FgReceipt.qa_id == qa.id).first()
    if dup:
        raise ValueError(f"该 QA 已生成入库单 {dup.receipt_no}，禁止重复生成")
    mo = get_mo(db, qa.mo_id)
    qty = float(qa.pass_qty or 0)
    _assert_fg_room(mo, qty, _posted_fg_qty(db, mo.id))
    from board_progress import assert_scan_inbound

    assert_scan_inbound(db, mo, qty)
    from sales_service import warehouse_code_for_so_category

    wh = warehouse_code_for_so_category(_so_order_category(db, getattr(mo, "source_so_id", None)))
    row = FgReceipt(
        receipt_no=next_doc_number(db, "fg_receipt"),
        mo_id=mo.id,
        mo_no=mo.mo_no,
        qa_id=qa.id,
        material_code=mo.material_code,
        material_name=mo.material_name,
        qty=qty,
        warehouse_code=wh,
        direct_outbound=bool(direct_outbound),
        status="draft",
        created_by=user,
        remark=f"来源 QA {qa.qa_no}" + ("；入库直接出库" if direct_outbound else ""),
    )
    db.add(row)
    db.flush()
    return row


def _match_fg_category(cat: str | None, want: str | None) -> bool:
    """与前端 FgReceiptView.matchCategory 对齐。"""
    w = (want or "").strip().lower()
    if not w:
        return True
    c = (cat or "board").strip().lower()
    if w == "board":
        return c in ("board", "pcba", "")
    if w == "finished":
        return c in ("finished", "self_purchase")
    return c == w


def list_fg(db: Session, *, limit: int = 100, category: str | None = None) -> list[FgReceipt]:
    """草稿始终保留；已过账按 limit 截历史。可选 category=board|finished 按销售单类型过滤。"""
    want = (category or "").strip().lower() or None
    draft_cap = max(int(limit or 100), 500)
    # 有类型过滤时多取一些再筛，避免被另一类占满窗口
    hist_fetch = max(int(limit or 100) * (5 if want else 1), int(limit or 100))
    drafts = (
        db.query(FgReceipt)
        .filter(FgReceipt.status == "draft")
        .order_by(FgReceipt.id.desc())
        .limit(draft_cap)
        .all()
    )
    done = (
        db.query(FgReceipt)
        .filter(FgReceipt.status != "draft")
        .order_by(FgReceipt.id.desc())
        .limit(hist_fetch)
        .all()
    )
    if not want:
        return list(drafts) + list(done)[:limit]

    mo_ids = {int(r.mo_id) for r in list(drafts) + list(done) if r.mo_id}
    cat_by_mo: dict[int, str] = {}
    if mo_ids:
        mos = db.query(ProductionOrder).filter(ProductionOrder.id.in_(list(mo_ids))).all()
        so_ids = {int(m.source_so_id) for m in mos if m.source_so_id}
        cat_by_so: dict[int, str] = {}
        if so_ids:
            from sales_service import normalize_so_category

            for so in db.query(ErpSalesOrder).filter(ErpSalesOrder.id.in_(list(so_ids))).all():
                cat_by_so[int(so.id)] = normalize_so_category(
                    getattr(so, "order_category", None), default="board"
                )
        for m in mos:
            sid = int(m.source_so_id) if m.source_so_id else 0
            cat_by_mo[int(m.id)] = cat_by_so.get(sid, "board")

    def _keep(row: FgReceipt) -> bool:
        return _match_fg_category(cat_by_mo.get(int(row.mo_id or 0), "board"), want)

    open_rows = [r for r in drafts if _keep(r)]
    hist_rows = [r for r in done if _keep(r)][:limit]
    return open_rows + hist_rows


def list_fg_ready(db: Session, *, category: str | None = None, mo_limit: int = 500) -> list[dict]:
    """最后一道已有合格板、还没入完的加工单。"""
    from board_progress import progress_for_mo

    want = (category or "").strip().lower() or None
    fetch_n = max(int(mo_limit or 500), 500 if want else 200)
    mos = (
        db.query(ProductionOrder)
        .filter(~ProductionOrder.status.in_(["void", "draft"]))
        .order_by(ProductionOrder.id.desc())
        .limit(fetch_n)
        .all()
    )
    so_ids = {int(m.source_so_id) for m in mos if m.source_so_id}
    cat_by_so: dict[int, str] = {}
    if so_ids:
        from sales_service import normalize_so_category

        for so in db.query(ErpSalesOrder).filter(ErpSalesOrder.id.in_(list(so_ids))).all():
            cat_by_so[int(so.id)] = normalize_so_category(
                getattr(so, "order_category", None), default="board"
            )
    out = []
    for mo in mos:
        if float(mo.issued_sets or 0) <= 0:
            continue
        info = progress_for_mo(db, mo)
        posted = _posted_fg_qty(db, mo.id)
        draft = (
            db.query(func.coalesce(func.sum(FgReceipt.qty), 0))
            .filter(FgReceipt.mo_id == mo.id, FgReceipt.status == "draft")
            .scalar()
        )
        held = round(posted + float(draft or 0), 4)
        ready = float(info["ready_qty"] or 0)
        can = round(min(float(mo.qty or 0), ready) - held, 4)
        if can <= 1e-6:
            continue
        sid = int(mo.source_so_id) if mo.source_so_id else 0
        order_category = cat_by_so.get(sid, "board")
        if not _match_fg_category(order_category, want):
            continue
        # 成品列表上的订单键：能唯一落到子单就显示子单。母单无 -N 只在对不上时保留（展示，不当新的发料键）。
        so_no = info["purchase_no"] or mo.source_so_no or ""
        try:
            from engineering_service import prefer_child_issue_key

            preferred = prefer_child_issue_key(db, so_no, model_code=mo.material_code or "")
            if preferred:
                so_no = preferred
        except Exception:
            pass
        out.append(
            {
                "mo_id": mo.id,
                "mo_no": mo.mo_no,
                "source_so_id": mo.source_so_id,
                "so_no": so_no,
                "order_category": order_category,
                "material_code": mo.material_code,
                "material_name": mo.material_name,
                "order_qty": mo.qty,
                "ready_qty": ready,
                "last_label": info["last_label"],
                "stuck_label": info["stuck_label"],
                "posted_qty": posted,
                "can_qty": can,
            }
        )
    return out


def create_fg_from_scan(db: Session, mo_id: int, *, user: str) -> FgReceipt:
    from board_progress import assert_scan_inbound

    mo = get_mo(db, mo_id)
    if mo.status in ("void", "draft"):
        raise ValueError("加工单还没下达，不能入库")
    draft = (
        db.query(FgReceipt)
        .filter(FgReceipt.mo_id == mo.id, FgReceipt.status == "draft")
        .first()
    )
    if draft:
        raise ValueError(f"已有待过账入库单 {draft.receipt_no}")
    posted = _posted_fg_qty(db, mo.id)
    from board_progress import progress_for_mo

    info = progress_for_mo(db, mo)
    ready = float(info["ready_qty"] or 0)
    qty = round(min(float(mo.qty or 0), ready) - posted, 4)
    if qty <= 1e-6:
        if info["stuck_label"]:
            raise ValueError(f"卡在{info['stuck_label']}，还没合格，不能入库")
        raise ValueError("没有可入库数量")
    _assert_fg_room(mo, qty, posted)
    assert_scan_inbound(db, mo, qty)
    from sales_service import warehouse_code_for_so_category

    wh = warehouse_code_for_so_category(_so_order_category(db, getattr(mo, "source_so_id", None)))
    row = FgReceipt(
        receipt_no=next_doc_number(db, "fg_receipt"),
        mo_id=mo.id,
        mo_no=mo.mo_no,
        material_code=mo.material_code,
        material_name=mo.material_name,
        qty=qty,
        warehouse_code=wh,
        status="draft",
        created_by=user,
        remark=f"按{info['last_label'] or '最后一道'}合格 {ready:g} 生成",
    )
    db.add(row)
    db.flush()
    return row


def get_fg(db: Session, rid: int) -> FgReceipt:
    row = db.query(FgReceipt).filter(FgReceipt.id == rid).first()
    if not row:
        raise ValueError("成品入库单不存在")
    return row


def post_fg(db: Session, rid: int, *, user: str) -> FgReceipt:
    row = get_fg(db, rid)
    if row.status != "draft":
        raise ValueError(f"入库单状态 {row.status} 不可过账")
    wh_u = (row.warehouse_code or "").strip().upper()
    if wh_u not in ("GOOD", "FG_PCBA", "FG_SELF"):
        raise ValueError("成品入库仅允许 GOOD / FG_PCBA(PCBA半成品仓) / FG_SELF(整机成品仓)")
    if row.qa_id:
        qa = get_qa(db, row.qa_id)
        if qa.result == "fail" or float(qa.pass_qty or 0) <= 0:
            raise ValueError("QA 不合格，禁止成品入库")
    mo = get_mo(db, row.mo_id)
    qty = float(row.qty or 0)
    if qty <= 0:
        raise ValueError("入库数量须大于 0")
    already = round(_posted_fg_qty(db, mo.id), 4)
    _assert_fg_room(mo, qty, already)
    from board_progress import assert_scan_inbound

    assert_scan_inbound(db, mo, qty)
    mat = _get_or_create_material(
        db,
        stock_owner=mo.stock_owner or "internal",
        material_code=row.material_code,
        material_name=row.material_name,
    )
    mat.qty = round(float(mat.qty or 0) + qty, 4)
    mat.updated_at = _now()
    record_inbound(
        db,
        mat,
        qty,
        "production",
        operator=user,
        remark=f"成品入库 {row.receipt_no}"
        + ("（待出库草稿标记）" if row.direct_outbound else ""),
        ref_no=row.receipt_no,
    )
    row.status = "posted"
    row.posted_by = user
    row.posted_at = _now()
    _touch(row)
    mo.fg_qty = round(float(mo.fg_qty or 0) + qty, 4)
    if float(mo.fg_qty or 0) + 1e-6 >= float(mo.qty or 0):
        mo.status = "fg_done"
    _touch(mo)
    _bridge_progress(db, mo)
    if row.direct_outbound:
        from shipping_service import create_issue_from_fg

        try:
            create_issue_from_fg(db, row.id, user=user, so_id=mo.source_so_id)
        except ValueError:
            # 无库存/无可出数量时不阻断成品入库；草稿可后续手工补
            pass
    db.flush()
    return row


def approve_fg(db: Session, rid: int, *, user: str) -> FgReceipt:
    """审核成品入库（=过账加库存）。"""
    return post_fg(db, rid, user=user)


def reverse_fg(db: Session, rid: int, *, user: str) -> FgReceipt:
    """反审成品入库：扣回库存，单据回草稿。已有非作废出库单则禁止。"""
    from models import SalesIssue

    row = get_fg(db, rid)
    if row.status != "posted":
        raise ValueError(f"入库单状态 {row.status} 不可反审，仅已审核可反审")
    linked = (
        db.query(SalesIssue.id)
        .filter(SalesIssue.source_fg_receipt_id == row.id, SalesIssue.status != "void")
        .first()
    )
    if linked:
        raise ValueError("已生成销售出库单，请先作废/反审出库单后再反审成品入库")
    mo = get_mo(db, row.mo_id)
    qty = float(row.qty or 0)
    mat = _get_or_create_material(
        db,
        stock_owner=mo.stock_owner or "internal",
        material_code=row.material_code,
        material_name=row.material_name,
    )
    avail = round(float(mat.qty or 0) - float(mat.locked_qty or 0), 4)
    if qty > avail + 1e-9:
        raise ValueError(f"{row.material_code} 可用不足（{avail:g}），可能已出库，不能反审")
    # 只扣一次结存；流水用 ledger（record_outbound 会再扣一遍）
    mat.qty = round(float(mat.qty or 0) - qty, 4)
    mat.updated_at = _now()
    from warehouse_service import _append_ledger

    _append_ledger(
        db,
        mat,
        "stock_out",
        -qty,
        ref_no=row.receipt_no,
        operator=user,
        remark=f"成品入库反审 {row.receipt_no}",
    )
    row.status = "draft"
    row.posted_by = ""
    row.posted_at = None
    _touch(row)
    mo.fg_qty = max(0.0, round(float(mo.fg_qty or 0) - qty, 4))
    if mo.status == "fg_done" and float(mo.fg_qty or 0) + 1e-6 < float(mo.qty or 0):
        mo.status = "in_process"
    _touch(mo)
    _bridge_progress(db, mo)
    db.flush()
    return row


def pmc_mo_board(db: Session, *, limit: int = 50) -> list[dict]:
    rows = (
        db.query(ProductionOrder)
        .filter(ProductionOrder.status.notin_(("void",)))
        .order_by(ProductionOrder.id.desc())
        .limit(limit)
        .all()
    )
    status_cn = {
        "draft": "草稿",
        "released": "已下达",
        "issuing": "领料中",
        "in_process": "生产中",
        "qa": "QA中",
        "fg_done": "已入库",
        "closed": "已结案",
        "void": "作废",
    }
    return [
        {
            "mo_no": r.mo_no,
            "material_code": r.material_code,
            "qty": r.qty,
            "status": r.status,
            "issued_sets": r.issued_sets,
            "qa_pass_qty": r.qa_pass_qty,
            "fg_qty": r.fg_qty,
            "source_so_no": r.source_so_no,
            "progress": (
                f"{status_cn.get(r.status, r.status)} | "
                f"发料套数={r.issued_sets} QA合={r.qa_pass_qty} 入库={r.fg_qty}/{r.qty}"
            ),
        }
        for r in rows
    ]
