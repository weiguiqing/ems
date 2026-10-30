"""阶段5：生产执行链 — 生产单 → 领/补/退料 → QA → 成品入库"""
from __future__ import annotations

import re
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
    """加工单写入生产进度板（srm_orders），失败不影响主链。"""
    try:
        from progress_bridge_service import upsert_progress_from_mo

        upsert_progress_from_mo(db, mo)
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
        # 未领再扣本单线边结存：线边已够则不算「还要领」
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
                rem = round(max(0.0, bom_rem - ls), 4)
                if bom_rem > 1e-9 and rem <= 1e-9 and ls > 1e-9:
                    ls_cover_n += 1
                c["remain_qty"] = rem
        remain_total = sum(float(c["remain_qty"] or 0) for c in comps)
        if remain_total <= 1e-9:
            if ls_cover_n > 0:
                it["components_label"] = "线边已够"
            elif issued_total > 1e-9:
                it["components_label"] = "已领齐"
            else:
                it["components_label"] = "未领" if not comps else "线边已够"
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
    try:
        from mc_kitting_lock import active_lock_for_so, is_soft_material_lock

        lk = active_lock_for_so(db, int(mo.source_so_id)) if mo.source_so_id else None
        soft_for_so = bool(lk) and is_soft_material_lock(db, lk)
    except Exception:
        soft_for_so = False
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
        # 线边结存顶未领：够则无需再从主仓领
        remain = round(max(0.0, bom_remain - ls), 4)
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
        # 本单软锁：可用可能为 0，领料预览按结存（本单可发量）展示
        stock = round(max(0.0, float(mat.qty or 0) if soft_for_so else _available(mat)), 4)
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
        if ls_cover_count > 0 and issued_total <= 1e-9:
            components_label = "线边已够"
        elif ls_cover_count > 0:
            components_label = "线边已够"
        elif issued_total > 1e-9:
            components_label = "已领齐"
        else:
            components_label = item.get("components_label") or "已领齐"
    elif issued_total > 1e-9 or ls_cover_count > 0:
        components_label = "部分已领"
    else:
        components_label = item.get("components_label") or "未领"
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
    if status.strip():
        query = query.filter(ProductionOrder.status == status.strip())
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
            counts[k] = counts.get(k, 0) + 1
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
    stock_owner = (data.get("stock_owner") or "").strip() or _default_mo_stock_owner(db, so_id)
    smt, dip, wl = _normalize_line_pair(
        work_line=(data.get("work_line") or "").strip(),
        work_line_smt=(data.get("work_line_smt") or "").strip(),
        work_line_dip=(data.get("work_line_dip") or "").strip(),
    )
    row = ProductionOrder(
        mo_no=next_doc_number(db, "production_order"),
        source_plan_id=data.get("source_plan_id"),
        source_plan_no=(data.get("source_plan_no") or "").strip(),
        source_plan_line_id=data.get("source_plan_line_id"),
        source_so_id=so_id,
        source_so_no=so_no,
        bom_model_id=data.get("bom_model_id"),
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


def _pushed_qty_by_plan_line(db: Session, plan_id: int) -> dict[int, float]:
    """计划行 → 已下推且未作废的加工单数量合计。"""
    from collections import defaultdict

    rows = (
        db.query(ProductionOrder)
        .filter(
            ProductionOrder.source_plan_id == plan_id,
            ProductionOrder.status != "void",
        )
        .all()
    )
    by_line: dict[int, float] = defaultdict(float)
    orphans: list[ProductionOrder] = []
    for mo in rows:
        lid = getattr(mo, "source_plan_line_id", None)
        if lid:
            by_line[int(lid)] = round(by_line[int(lid)] + float(mo.qty or 0), 4)
        else:
            orphans.append(mo)
    # 历史单无 plan_line_id：按料号+销售单摊到第一条匹配计划行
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
                hit = ln
                break
            if hit:
                by_line[int(hit.id)] = round(by_line[int(hit.id)] + float(mo.qty or 0), 4)
    return dict(by_line)


def preview_mo_from_plan(db: Session, plan_id: int) -> dict[str, Any]:
    """下达弹窗用：计划行、已下推、可下推余量。"""
    plan = db.query(ProductionPlan).filter(ProductionPlan.id == plan_id).first()
    if not plan:
        raise ValueError("生产计划不存在")
    lines = (
        db.query(ProductionPlanLine)
        .filter(ProductionPlanLine.plan_id == plan_id)
        .order_by(ProductionPlanLine.sort_order, ProductionPlanLine.id)
        .all()
    )
    pushed = _pushed_qty_by_plan_line(db, plan_id)
    items = []
    for ln in lines:
        plan_qty = float(ln.qty or 0)
        done = float(pushed.get(int(ln.id), 0) or 0)
        remain = round(max(0.0, plan_qty - done), 4)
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
    从生产计划下推加工单。
    - lines: [{plan_line_id, qty, work_line_smt?, work_line_dip?, work_line?, work_team?}]
    - 同一计划行累计下推量不可超过计划数量；已齐量禁止再推
    """
    plan = db.query(ProductionPlan).filter(ProductionPlan.id == plan_id).first()
    if not plan:
        raise ValueError("生产计划不存在")
    if plan.status not in ("confirmed", "released"):
        raise ValueError("仅已确认/已下达的生产计划可下推")

    plan_lines = (
        db.query(ProductionPlanLine)
        .filter(ProductionPlanLine.plan_id == plan_id)
        .order_by(ProductionPlanLine.sort_order, ProductionPlanLine.id)
        .all()
    )
    if line_id:
        plan_lines = [ln for ln in plan_lines if int(ln.id) == int(line_id)]
    if not plan_lines:
        raise ValueError("生产计划无明细")

    by_id = {int(ln.id): ln for ln in plan_lines}
    pushed = _pushed_qty_by_plan_line(db, plan_id)
    default_smt, default_dip, default_wl = _normalize_line_pair(
        work_line=work_line,
        work_line_smt=work_line_smt,
        work_line_dip=work_line_dip,
    )

    # 规范化本次要下的行
    requests: list[dict] = []
    if lines:
        for raw in lines:
            lid = int(raw.get("plan_line_id") or raw.get("line_id") or 0)
            if not lid or lid not in by_id:
                raise ValueError(f"无效的计划行: {lid}")
            qty = float(raw.get("qty") or raw.get("push_qty") or 0)
            if qty <= 0:
                continue
            smt, dip, wl = _normalize_line_pair(
                work_line=(raw.get("work_line") or work_line or "").strip(),
                work_line_smt=(raw.get("work_line_smt") or work_line_smt or "").strip(),
                work_line_dip=(raw.get("work_line_dip") or work_line_dip or "").strip(),
            )
            requests.append(
                {
                    "plan_line_id": lid,
                    "qty": qty,
                    "work_line": wl,
                    "work_line_smt": smt,
                    "work_line_dip": dip,
                    "work_team": (raw.get("work_team") or work_team or "").strip(),
                }
            )
    else:
        # 兼容旧调用 / PMC 自动下推：对有余量的行按剩余量全推
        for ln in plan_lines:
            remain = round(max(0.0, float(ln.qty or 0) - float(pushed.get(int(ln.id), 0) or 0)), 4)
            if remain <= 0:
                continue
            requests.append(
                {
                    "plan_line_id": int(ln.id),
                    "qty": remain,
                    "work_line": default_wl,
                    "work_line_smt": default_smt,
                    "work_line_dip": default_dip,
                    "work_team": (work_team or "").strip(),
                }
            )

    if not requests:
        raise ValueError("没有可下推数量（计划行已全部下推或未填写本次数量）")

    # 校验余量
    need_by: dict[int, float] = {}
    for req in requests:
        lid = int(req["plan_line_id"])
        need_by[lid] = round(need_by.get(lid, 0) + float(req["qty"]), 4)
    for lid, need in need_by.items():
        ln = by_id[lid]
        plan_qty = float(ln.qty or 0)
        done = float(pushed.get(lid, 0) or 0)
        remain = round(max(0.0, plan_qty - done), 4)
        if need > remain + 1e-6:
            raise ValueError(
                f"{ln.material_code or lid}：本次 {need:g} 超过可下推余量 {remain:g}"
                f"（计划 {plan_qty:g}，已下 {done:g}）"
            )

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
        assert_kitting_gate_for_mo(
            db,
            material_code=ln.material_code,
            qty=qty,
            bom_model_id=ln.bom_model_id,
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
                "bom_model_id": ln.bom_model_id,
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
                    f"下推自生产计划 {plan.plan_no} SMT={smt} DIP={dip}"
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
    """加工单全部作废后：生产计划从「已下达」回到「已确认」，可再下达。"""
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


def batch_pick_group_status(db: Session, orders: list) -> dict[str, dict]:
    """生产进度领料：按 SMT / DIP / 组装看已确认领料是否领齐。没有这类料则为空。"""
    from collections import defaultdict

    from engineering_service import load_placement_index, normalize_code
    from material_mount_service import load_mount_overrides
    from mount_classification import classify_lines_mount
    from models import BomLine, BomModel

    blank = {
        "pick_smt": "",
        "pick_smt_label": "",
        "pick_dip": "",
        "pick_dip_label": "",
        "pick_assy": "",
        "pick_assy_label": "",
    }
    if not orders:
        return {}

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

    mo_ids = [m.id for m in mos]
    net_by_mo: dict[int, dict[str, float]] = defaultdict(dict)
    # 已审核/扫码中但未确认入线边仓的发料单 → 生产进度显示「发料中」
    in_progress_mounts: dict[int, set[str]] = defaultdict(set)
    if mo_ids:
        docs = (
            db.query(ProdMaterialDoc)
            .filter(
                ProdMaterialDoc.mo_id.in_(mo_ids),
                ProdMaterialDoc.status.in_(("confirmed", "audited", "received")),
                ProdMaterialDoc.kind.in_(("issue", "supplement", "return")),
            )
            .all()
        )
        doc_by_id = {d.id: d for d in docs}
        if doc_by_id:
            for ln in db.query(ProdMaterialLine).filter(ProdMaterialLine.doc_id.in_(list(doc_by_id))).all():
                doc = doc_by_id.get(ln.doc_id)
                code = normalize_code(ln.material_code)
                if not doc or not code:
                    continue
                st = (doc.status or "").strip()
                mg = parse_doc_mount_group(doc.remark)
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
                continue
            _, mounts = classify_lines_mount(
                lines,
                placement_index=load_placement_index(db, bom),
                profile_override=bom.mount_profile_override,
                master_overrides=load_mount_overrides(db, internal_code=bom.internal_code or ""),
                internal_code=bom.internal_code or "",
            )
            buckets: dict[str, list[tuple[str, float]]] = {"SMT": [], "DIP": [], "ASSY": []}
            for line, mount in zip(lines, mounts):
                kind = (mount.get("mount_type") or "").strip().upper()
                per = float(line.qty_per or 0)
                if kind not in buckets or per <= 0:
                    continue
                buckets[kind].append((normalize_code(line.material_code), per))
            grouped[bid] = buckets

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
        for mo in linked:
            for code, qty in (net_by_mo.get(mo.id) or {}).items():
                issued[code] += qty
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
        row = dict(blank)
        for kind, key in (("SMT", "pick_smt"), ("DIP", "pick_dip"), ("ASSY", "pick_assy")):
            parts = buckets.get(kind) or []
            if not parts:
                continue
            need_total = 0.0
            got_total = 0.0
            for code, per in parts:
                need = round(per * order_qty, 4)
                if need <= 1e-6:
                    continue
                need_total = round(need_total + need, 4)
                got_total = round(got_total + min(need, float(issued.get(code) or 0)), 4)
            done = order_qty > 0 and need_total > 1e-6 and got_total + 1e-6 >= need_total
            partial = got_total > 1e-6 and not done
            scanning = kind in progress_mounts and not done
            if done:
                row[key] = "issued"
                row[f"{key}_label"] = "已发"
            elif closed and not partial and not scanning:
                # 结案且无发料流水：不展示「未发」，避免误导
                continue
            elif partial or scanning:
                row[key] = "partial"
                row[f"{key}_label"] = "发料中" if scanning and not partial else "部分发"
            else:
                row[key] = "open"
                row[f"{key}_label"] = "未发"
        out[lk] = row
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
    """领/补不能超过应领−已领；退不能超过已领。"""
    if kind not in ("issue", "supplement", "return"):
        return
    required = _required_map(db, mo)
    if not required:
        return
    from engineering_service import normalize_code

    net = _net_issued_map(db, mo)
    overs: list[str] = []
    for ln in lines:
        if isinstance(ln, dict):
            code = (ln.get("material_code") or "").strip()
            qty = float(ln.get("qty") or 0)
        else:
            code = (ln.material_code or "").strip()
            qty = float(ln.qty or 0)
        if qty <= 0:
            continue
        key = normalize_code(code)
        issued = round(max(0.0, float(net.get(key) or 0)), 4)
        if kind == "return":
            if qty > issued + 1e-6:
                overs.append(f"{code} 已领 {issued:g}，不能退 {qty:g}")
            continue
        need = round(float(required.get(key) or 0), 4)
        remain = round(max(0.0, need - issued), 4)
        if qty > remain + 1e-6:
            overs.append(f"{code} 应领 {need:g}，已领 {issued:g}，还能领 {remain:g}，本次 {qty:g}")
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
    return cust, so_no


def _line_side_cover_qty(
    db: Session,
    mo: ProductionOrder,
    material_code: str,
    mount_group: str,
    *,
    cust: str = "",
    so_no: str = "",
) -> float:
    """本单对应工序线边仓结存（同客户+同订单；含未分单的裸 LS-*）。

    线边已够计划时不再开仓库备料/发料行；只统计本单货主，不拿别的订单库存顶本单。
    """
    from engineering_service import normalize_code
    from master_data_service import LINE_SIDE_BY_MOUNT, line_side_bin

    mg = normalize_mount_group(mount_group) if (mount_group or "").strip() else ""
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
        if line_side_bin(owner) != bin_u:
            continue
        parts = owner.split("|")
        # 未分单裸仓，可顶本单缺口
        if owner == bin_u or len(parts) == 1:
            total = round(total + float(r.qty or 0), 4)
            continue
        row_cust = (parts[1] if len(parts) > 1 else "").strip().upper()
        row_so = (parts[2] if len(parts) > 2 else "").strip()
        if so_u and row_so and row_so != so_u:
            continue
        if cust_u and row_cust and row_cust != cust_u:
            continue
        # 有订单号时只认同单；仅客户分仓且无订单时也认
        if so_u and not row_so:
            continue
        total = round(total + float(r.qty or 0), 4)
    return total


def _trim_open_issue_to_remain(db: Session, mo: ProductionOrder, doc: ProdMaterialDoc) -> None:
    """草稿/已审（未入线边）发料单：按「应领−已实发−本单线边结存」改行；全够则作废空单。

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
        remain = round(max(0.0, float(required.get(key) or 0) - issued), 4)
        line_mg = mg or mount_map.get(key, "OTHER")
        ls = _line_side_cover_qty(
            db, mo, ln.material_code or "", line_mg, cust=cust, so_no=so_no
        )
        remain = round(max(0.0, remain - ls), 4)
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


def stamp_mount_group_remark(remark: str, mount_group: str) -> str:
    g = normalize_mount_group(mount_group)
    base = _MG_TAG_RE.sub("", remark or "").strip()
    tag = f"[[MG:{g}]]"
    label = mount_group_label(g)
    # 兼容旧备注里的「领料」字样，统一为调拨发料
    base = base.replace(f"{label}领料", f"{label}调拨发料")
    if base:
        if label not in base:
            base = f"{label}调拨发料 {base}"
        return f"{tag} {base}".strip()
    return f"{tag} {label}调拨发料"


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
        if want and line_mg != want:
            continue
        remain = round(max(0.0, need - float(net.get(key) or 0)), 4)
        if remain <= 1e-6:
            continue
        ls = _line_side_cover_qty(
            db, mo, ln.material_code or "", line_mg, cust=cust, so_no=so_no
        )
        remain = round(max(0.0, remain - ls), 4)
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
    for g in _MOUNT_GROUP_ORDER:
        if g in suppressed:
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
            ):
                continue
            raise
    if not docs:
        raise ValueError("已发齐，没有可发数量")
    return docs


def material_doc_to_dict(row: ProdMaterialDoc, lines: list[ProdMaterialLine] | None = None) -> dict:
    so_id = None
    so_no = ""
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
        "created_at": row.created_at,
    }
    d["line_wh_name"] = LINE_SIDE_LABELS.get((d["line_wh_code"] or "").upper(), "")
    # 展示状态：已调入线边后细分「待领出 / 已领出」
    if (row.status or "") == "confirmed":
        d["status_label"] = "已领出" if d["dept_received"] else "待领出"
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
    """已确认领料/补料：先从线边仓领出，再进工序。"""
    from board_progress import progress_for_mo

    cache: dict[int, tuple[str, str]] = {}
    for it in items:
        mo_id = int(it.get("mo_id") or 0)
        if mo_id <= 0 or it.get("status") != "confirmed" or it.get("kind") not in ("issue", "supplement"):
            it["next_path"] = ""
            it["next_label"] = ""
            continue
        if not it.get("dept_received"):
            mg = (it.get("mount_group") or "").strip().upper() or "SMT"
            bin_u = "LS-DIP" if mg == "DIP" else "LS-ASSY" if mg == "ASSY" else "LS-SMT"
            it["next_path"] = (
                f"/warehouse/line-side?tab=receive&bin={bin_u}&doc_id={int(it.get('id') or 0)}"
            )
            it["next_label"] = "线边领料"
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
    """领料单补订单上下文（销售单/客户/成品/数量）与明细品名、规格、位号。"""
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
    bom_ids = {int(mo.bom_model_id) for mo in mos.values() if mo.bom_model_id}
    bom_by: dict[int, dict[str, BomLine]] = {}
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
    goods = {}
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


def list_material_docs(db: Session, *, kind: str = "", mo_id: Optional[int] = None, limit: int = 500) -> list[ProdMaterialDoc]:
    q = db.query(ProdMaterialDoc).filter(ProdMaterialDoc.status != "void")
    if kind.strip():
        q = q.filter(ProdMaterialDoc.kind == kind.strip())
    if mo_id:
        q = q.filter(ProdMaterialDoc.mo_id == mo_id)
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
) -> ProdMaterialDoc:
    mo = get_mo(db, mo_id)
    if mo.status in ("void", "closed", "draft"):
        raise ValueError("请先下达生产单后再发退料")
    k = (kind or "issue").strip()
    if k not in ("issue", "supplement", "return"):
        raise ValueError("kind 须为 issue/supplement/return")
    mg = normalize_mount_group(mount_group) if (mount_group or "").strip() else ""
    from master_data_service import LINE_SIDE_BY_MOUNT

    if from_bom and k == "issue":
        drafts = (
            db.query(ProdMaterialDoc)
            .filter(
                ProdMaterialDoc.mo_id == mo.id,
                ProdMaterialDoc.kind == "issue",
                ProdMaterialDoc.status == "draft",
            )
            .order_by(ProdMaterialDoc.id.desc())
            .all()
        )
        existing = None
        for d in drafts:
            dg = parse_doc_mount_group(d.remark)
            if mg:
                if dg == mg:
                    existing = d
                    break
            elif not dg:
                # 未指定工艺段：只复用旧的「整 BOM」草稿，不吞掉已拆的 SMT/DIP 单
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
    doc = ProdMaterialDoc(
        doc_no=next_doc_number(db, doc_type),
        kind=k,
        mo_id=mo.id,
        mo_no=mo.mo_no,
        status="draft",
        remark=remark_final,
        line_wh_code=line_wh,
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
    """生产计划下达后：加工单立即下达，并按 BOM 生成发料计划草稿（不扣库存）。"""
    if (mo.status or "") == "draft":
        set_mo_status(db, mo.id, "released", user=user)
        mo = get_mo(db, mo.id)
    if not mo.bom_model_id:
        return []
    try:
        return create_bom_issue_docs_by_mount(
            db,
            mo_id=mo.id,
            user=user,
            remark="生产计划下达同步发料计划",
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
                    remark="生产计划下达同步发料计划",
                )
            ]
        except ValueError:
            return []


def ensure_open_issue_plans(db: Session, *, user: str = "") -> list[ProdMaterialDoc]:
    """已下达加工单补生成发料草稿；已有部分调拨的，按未发齐数量补「分批剩余」草稿。

    用户主动删除的发料单带 [[NO_AUTO_ISSUE]]，对应工艺段不再自动补；删光后也不整单重建。
    """
    purge_empty_material_shells(db)
    created: list[ProdMaterialDoc] = []
    mos = (
        db.query(ProductionOrder)
        .filter(~ProductionOrder.status.in_(("void", "closed")))
        .order_by(ProductionOrder.id.asc())
        .all()
    )
    for mo in mos:
        st = (mo.status or "").strip() or "draft"
        if st == "draft":
            plan = None
            if mo.source_plan_id:
                plan = db.query(ProductionPlan).filter(ProductionPlan.id == int(mo.source_plan_id)).first()
            if not plan or (plan.status or "") != "released":
                continue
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
        # 已有发料单：按实发差额补开/刷新剩余草稿（客户来料后续批）；跳过用户删过的工艺段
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
    """已确认领料/补料/退料，按 BOM 每套用量折算已发套数。"""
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
    allow_over = parse_doc_mount_group(doc.remark) == "SMT"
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
        consume_soft_lock_on_issue,
        is_soft_material_lock,
    )

    locked = active_lock_for_so(db, int(mo.source_so_id)) if mo.source_so_id else None
    # 旧锁料扣账：领料只记套；新锁帐：领料才真正出库并释放占用
    soft_locked = bool(locked) and is_soft_material_lock(db, locked)
    legacy_locked = bool(locked) and not soft_locked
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
            # 本单软锁：结存未扣；本单发料可用结存（含已锁给本单的量），实发不得超过结存
            phys = round(float(mat.qty or 0), 4)
            locked_qty = round(float(mat.locked_qty or 0), 4)
            if qty > phys + 1e-9:
                shortages.append(
                    f"{ln.material_code} 实发 {qty:g}，结存仅 {phys:g}"
                    + (f"（本单已锁 {locked_qty:g}，锁料留给本单发，但不能超过结存）" if locked_qty > 1e-9 else "")
                )
            else:
                resolved.append((ln, mat, qty))
        elif doc.kind in ("issue", "supplement"):
            avail = _available(mat)
            phys = round(float(mat.qty or 0), 4)
            locked_qty = round(float(mat.locked_qty or 0), 4)
            if qty > avail + 1e-9:
                shortages.append(
                    f"{ln.material_code} 实发 {qty:g}，可用 {avail:g}"
                    + (f"（结存 {phys:g}，已锁 {locked_qty:g}）" if locked_qty > 1e-9 else f"（结存 {phys:g}）")
                )
            else:
                resolved.append((ln, mat, qty))
        else:
            resolved.append((ln, mat, qty))
    if shortages:
        raise ValueError("库存不足，无法发料：\n" + "；".join(shortages) + "。请先物料入库或采购到货后再发")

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
                if soft_locked and locked:
                    consume_soft_lock_on_issue(
                        db,
                        locked,
                        material_id=int(mat.id),
                        qty=qty,
                        material_code=ln.material_code or "",
                    )
                    remark = f"调拨发料扣账（释放锁帐 {locked.lock_no}）{doc.doc_no}"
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
    )

    locked = active_lock_for_so(db, int(mo.source_so_id)) if mo.source_so_id else None
    soft_locked = bool(locked) and is_soft_material_lock(db, locked)
    legacy_locked = bool(locked) and not soft_locked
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
            if soft_locked and locked:
                restore_soft_lock_on_reverse(
                    db,
                    locked,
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
    row = FgReceipt(
        receipt_no=next_doc_number(db, "fg_receipt"),
        mo_id=mo.id,
        mo_no=mo.mo_no,
        qa_id=qa.id,
        material_code=mo.material_code,
        material_name=mo.material_name,
        qty=qty,
        warehouse_code="GOOD",
        direct_outbound=bool(direct_outbound),
        status="draft",
        created_by=user,
        remark=f"来源 QA {qa.qa_no}" + ("；入库直接出库" if direct_outbound else ""),
    )
    db.add(row)
    db.flush()
    return row


def list_fg(db: Session, *, limit: int = 100) -> list[FgReceipt]:
    return db.query(FgReceipt).order_by(FgReceipt.id.desc()).limit(limit).all()


def list_fg_ready(db: Session) -> list[dict]:
    """最后一道已有合格板、还没入完的加工单。"""
    from board_progress import progress_for_mo

    mos = (
        db.query(ProductionOrder)
        .filter(~ProductionOrder.status.in_(["void", "draft"]))
        .order_by(ProductionOrder.id.desc())
        .limit(200)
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
        out.append(
            {
                "mo_id": mo.id,
                "mo_no": mo.mo_no,
                "source_so_id": mo.source_so_id,
                "so_no": info["purchase_no"] or mo.source_so_no or "",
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
    row = FgReceipt(
        receipt_no=next_doc_number(db, "fg_receipt"),
        mo_id=mo.id,
        mo_no=mo.mo_no,
        material_code=mo.material_code,
        material_name=mo.material_name,
        qty=qty,
        warehouse_code="GOOD",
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
    if (row.warehouse_code or "").upper() != "GOOD":
        raise ValueError("成品入库仅允许 GOOD")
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
    mat.qty = round(float(mat.qty or 0) - qty, 4)
    mat.updated_at = _now()
    from warehouse_service import record_outbound

    record_outbound(
        db,
        mat,
        qty,
        "sales",
        operator=user,
        remark=f"成品入库反审 {row.receipt_no}",
        ref_no=row.receipt_no,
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
