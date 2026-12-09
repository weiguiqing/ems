"""齐套后手动锁帐：占用库存（locked_qty），领料时再出库。

历史「锁料扣账」单据（明细带 movement_ref）仍按旧逻辑解锁还账；
新锁帐不发料、不扣 qty，只增加 locked_qty。
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from doc_number import next_doc_number
from models import (
    BomLine,
    ErpSalesOrder,
    ErpSalesOrderLine,
    SoMaterialLock,
    SoMaterialLockLine,
    WarehouseMaterial,
)
from planning_service import (
    KIT_STATUS_LABELS,
    SUPPLY_NONE,
    _attach_issued_sets,
    explode_demand,
    kitting_stock_owners,
    owner_stock_coverage,
)
from warehouse_movements import MOVEMENT_RETURN
from warehouse_operation import apply_movement


def clear_mc_kitting_cache() -> None:
    from planning_service import _MC_KIT_CACHE

    _MC_KIT_CACHE.clear()


def resolve_mc_kit_list_display(
    *,
    mc_kit_status: str | None,
    mc_kit_status_label: str | None,
    material_lock_status: str | None,
    progress_issued_sets: float | int | None = 0,
    pick_statuses: list[str] | tuple[str, ...] | None = None,
    has_shop_progress: bool = False,
) -> tuple[str, str]:
    """订单进度「齐套」列展示口径（不改锁帐、不补历史锁）。

    1) 已锁帐 → 沿用物控结论（齐套/部分齐/欠料…）
    2) 未锁但已领料（进度已领/车间已领用）→「已领料」
    3) 未锁未领但已有过站/产出 →「已开线」
    4) 其余 →「未运算」
    """
    lock = (material_lock_status or "").strip()
    st = (mc_kit_status or "").strip() or "pending"
    lab = (mc_kit_status_label or "").strip()
    if lock == "posted":
        if not lab or lab in ("—", "-"):
            lab = {
                "ready": "齐套",
                "partial": "部分齐",
                "shortage": "欠料",
                "unkit": "欠料",
                "no_bom": "无BOM",
                "empty_bom": "BOM空",
            }.get(st, lab or "齐套")
        return st, lab

    # 本页临时运算结论（未锁）仍优先展示，避免刚算完被「已领料」盖掉
    if st not in ("pending", "issued", "in_prod", "", "none"):
        return st, lab or st

    issued = float(progress_issued_sets or 0) > 1e-9
    pick_issued = any((p or "").strip().lower() == "issued" for p in (pick_statuses or []))
    if issued or pick_issued:
        return "issued", "已领料"
    if has_shop_progress:
        return "in_prod", "已开线"
    return "pending", "未运算"


def backfill_issued_as_locked_ready(
    db: Session,
    *,
    operator: str = "system-backfill-issued",
    limit_so: int = 5000,
    dry_run: bool = False,
) -> dict[str, Any]:
    """历史补记：已领料且在产、尚未锁帐的销售订单行 → 登记「已锁+齐套」。

    仅写锁单头+快照，不占 locked_qty、不扣库存、不新建排产。
    用于现场已领料旁路后，把流程状态补成与事实一致。
    """
    from models import ErpSalesOrder, ProductionOrder

    try:
        from board_progress import normalize_code
    except Exception:

        def normalize_code(v: Any) -> str:  # type: ignore[misc]
            return str(v or "").strip().upper()

    op = (operator or "").strip() or "system-backfill-issued"
    # 在产加工单且已有领料套数
    mos = (
        db.query(ProductionOrder)
        .filter(
            ProductionOrder.source_so_id.isnot(None),
            ProductionOrder.issued_sets > 0,
            ProductionOrder.status.notin_(("void", "closed", "cancelled")),
        )
        .order_by(ProductionOrder.id.desc())
        .all()
    )
    # so_id -> {line candidates by material}
    want_by_so: dict[int, dict[str, Any]] = {}
    for mo in mos:
        sid = int(mo.source_so_id or 0)
        if sid <= 0:
            continue
        bucket = want_by_so.setdefault(
            sid,
            {"materials": set(), "issued_sets": 0.0, "mo_nos": []},
        )
        code = normalize_code(mo.material_code)
        if code:
            bucket["materials"].add(code)
        bucket["issued_sets"] = float(bucket["issued_sets"] or 0) + float(mo.issued_sets or 0)
        if mo.mo_no:
            bucket["mo_nos"].append(str(mo.mo_no))

    created = 0
    skipped_locked = 0
    skipped_no_line = 0
    skipped_whole_lock = 0
    so_touched = 0
    line_touched = 0
    samples: list[dict[str, Any]] = []

    for sid, meta in list(want_by_so.items())[: max(1, min(int(limit_so or 5000), 20000))]:
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == sid).first()
        if not so:
            continue
        if (so.status or "") in ("void",):
            continue

        existing = posted_locks_for_so(db, sid)
        locked_line_ids: set[int] = set()
        has_whole = False
        for lk in existing:
            lids = _parse_lock_line_ids(lk)
            if not lids:
                has_whole = True
            else:
                locked_line_ids.update(lids)
        if has_whole:
            skipped_whole_lock += 1
            continue

        lines = (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.so_id == sid)
            .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
            .all()
        )
        mats = meta.get("materials") or set()
        candidates: list[ErpSalesOrderLine] = []
        for ln in lines:
            lid = int(ln.id)
            if lid in locked_line_ids:
                skipped_locked += 1
                continue
            if float(ln.qty or 0) <= 0:
                continue
            code = normalize_code(ln.material_code)
            # 有加工单料号集合则按料号对齐；集合空则整单未锁行都补（极少）
            if mats and code and code not in mats:
                continue
            candidates.append(ln)
        # 仅当本单还没有任何锁、且料号全对不齐时，才整单未锁行兜底（避免误锁同单其它未领机型）
        if not candidates and mats and not locked_line_ids:
            for ln in lines:
                lid = int(ln.id)
                if float(ln.qty or 0) <= 0:
                    continue
                candidates.append(ln)

        if not candidates:
            skipped_no_line += 1
            continue

        line_ids = [int(ln.id) for ln in candidates]
        snap_items = []
        for ln in candidates:
            snap_items.append(
                {
                    "so_id": sid,
                    "so_no": so.so_no or "",
                    "so_status": so.status or "",
                    "customer_name": so.customer_name or "",
                    "customer_code": (so.customer_code or "").strip(),
                    "line_id": int(ln.id),
                    "material_code": ln.material_code or "",
                    "material_name": ln.material_name or "",
                    "qty": float(ln.qty or 0),
                    "unit": ln.unit or "PCS",
                    "due_date": (ln.due_date or so.delivery_date or "").strip(),
                    "bom_model_id": ln.bom_model_id,
                    "kitting_status": "ready",
                    "kitting_status_label": "齐套",
                    "component_count": 0,
                    "shortage_count": 0,
                    "components": [],
                    "computed": True,
                    "backfill": True,
                    "backfill_reason": "issued_in_process",
                }
            )
        snap = {
            "mode": "run",
            "run_at": _now().isoformat(),
            "items": snap_items,
            "frozen": True,
            "so_line_ids": line_ids,
            "backfill": True,
            "backfill_reason": "issued_in_process",
        }
        mo_hint = ",".join(list(dict.fromkeys(meta.get("mo_nos") or []))[:6])
        remark = (
            f"历史补记：已领料在产视作已运算已锁（不占库）；"
            f"机型行 {len(line_ids)} 条；issued≈{round(float(meta.get('issued_sets') or 0), 3)}"
            + (f"；MO {mo_hint}" if mo_hint else "")
        )
        so_touched += 1
        line_touched += len(line_ids)
        if dry_run:
            if len(samples) < 12:
                samples.append(
                    {
                        "so_id": sid,
                        "so_no": so.so_no,
                        "line_ids": line_ids,
                        "issued_sets": meta.get("issued_sets"),
                    }
                )
            created += 1
            continue

        lock_no = next_doc_number(db, "so_material_lock")
        lock = SoMaterialLock(
            lock_no=lock_no,
            so_id=sid,
            so_no=so.so_no or "",
            status="posted",
            line_count=0,
            total_qty=0,
            locked_by=op,
            locked_at=_now(),
            remark=remark[:512],
            kit_status="ready",
            kit_status_label="齐套",
            kit_shortage_count=0,
            kit_snapshot_json=json.dumps(snap, ensure_ascii=False, default=str),
            so_line_ids_json=json.dumps(line_ids, ensure_ascii=False),
        )
        db.add(lock)
        db.flush()
        created += 1
        if len(samples) < 12:
            samples.append(
                {
                    "so_id": sid,
                    "so_no": so.so_no,
                    "lock_no": lock.lock_no,
                    "line_ids": line_ids,
                }
            )
        if created % 50 == 0:
            db.commit()

    if not dry_run and created:
        clear_mc_kitting_cache()
        try:
            from production_service import invalidate_pick_status_cache

            invalidate_pick_status_cache()
        except Exception:
            pass
        db.flush()

    return {
        "dry_run": bool(dry_run),
        "candidate_so": len(want_by_so),
        "so_touched": so_touched,
        "line_touched": line_touched,
        "locks_created": created,
        "skipped_whole_lock": skipped_whole_lock,
        "skipped_locked_lines": skipped_locked,
        "skipped_no_line": skipped_no_line,
        "samples": samples,
    }


def _now() -> datetime:
    return datetime.utcnow()


def _parse_lock_line_ids(lock: SoMaterialLock) -> list[int]:
    """锁单覆盖的销售订单行 id；空列表表示历史整单锁。"""
    raw = (getattr(lock, "so_line_ids_json", None) or "").strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            return [int(x) for x in data if int(x or 0) > 0]
    except Exception:
        return []
    return []


def posted_locks_for_so(db: Session, so_id: int) -> list[SoMaterialLock]:
    return (
        db.query(SoMaterialLock)
        .filter(SoMaterialLock.so_id == int(so_id), SoMaterialLock.status == "posted")
        .order_by(SoMaterialLock.id.desc())
        .all()
    )


def active_lock_for_so(db: Session, so_id: int) -> Optional[SoMaterialLock]:
    """任一已锁记录（整单或按机型）。用于「订单是否已有锁料」卡关。"""
    rows = posted_locks_for_so(db, so_id)
    return rows[0] if rows else None


def _snapshot_items_of_lock(row: SoMaterialLock) -> list[dict]:
    raw = (getattr(row, "kit_snapshot_json", None) or "").strip()
    if not raw:
        return []
    try:
        snap = json.loads(raw)
    except Exception:
        return []
    if not isinstance(snap, dict):
        return []
    items = snap.get("items") or []
    return [it for it in items if isinstance(it, dict)]


def _kit_status_prefer_snapshot(row: SoMaterialLock) -> tuple[str, str, int]:
    """列表/卡关与明细抽屉一致：有快照时以快照 items 为准，避免锁单头「部分齐」与明细「齐套」打架。"""
    items = _snapshot_items_of_lock(row)
    if items:
        return _kit_status_from_items(items)
    kit_st = (getattr(row, "kit_status", None) or "").strip()
    kit_lab = (getattr(row, "kit_status_label", None) or "").strip()
    kit_short = int(getattr(row, "kit_shortage_count", 0) or 0)
    if not kit_st:
        # 不再用 remark 含「部分」推断：备注里「部分锁料/未占满」不等于齐套缺料
        kit_st = "ready"
    if not kit_lab:
        kit_lab = "部分齐" if kit_st == "partial" else "齐套"
    return kit_st, kit_lab, kit_short


def _lock_info_dict(db: Session, row: SoMaterialLock) -> dict:
    soft = "锁帐" in (row.remark or "") or not _lock_has_movements(db, int(row.id))
    remark = row.remark or ""
    kit_st, kit_lab, kit_short = _kit_status_prefer_snapshot(row)
    partial = kit_st == "partial" or kit_short > 0
    return {
        "status": "posted",
        "status_label": "已锁料" if soft else "已锁料扣账",
        "lock_id": row.id,
        "lock_no": row.lock_no,
        "locked_by": row.locked_by or "",
        "locked_at": row.locked_at.isoformat() if row.locked_at else "",
        "line_count": int(row.line_count or 0),
        "total_qty": float(row.total_qty or 0),
        "soft_lock": soft,
        "remark": remark,
        "partial": partial,
        "kit_status": kit_st,
        "kit_status_label": kit_lab,
        "kit_shortage_count": kit_short,
        "so_line_ids": _parse_lock_line_ids(row),
    }


def lock_status_map(db: Session, so_ids: list[int]) -> dict[int, dict]:
    """so_id -> 最新一把锁的摘要（兼容旧调用；多机型锁时仅为其中最新一张）。"""
    if not so_ids:
        return {}
    rows = (
        db.query(SoMaterialLock)
        .filter(SoMaterialLock.so_id.in_(so_ids), SoMaterialLock.status == "posted")
        .order_by(SoMaterialLock.id.desc())
        .all()
    )
    out: dict[int, dict] = {}
    for row in rows:
        if row.so_id in out:
            continue
        out[int(row.so_id)] = _lock_info_dict(db, row)
    return out


def mc_kit_column_status_map(db: Session, so_ids: list[int]) -> dict[int, dict]:
    """兼容：so_id -> 齐套列（有任一锁则按最新锁展示）。列表请用 by_line。"""
    if not so_ids:
        return {}
    ids = [int(x) for x in so_ids if int(x or 0) > 0]
    if not ids:
        return {}
    locks = lock_status_map(db, ids)

    out: dict[int, dict] = {}
    for sid in ids:
        lock = locks.get(sid) or {}
        if lock.get("status") == "posted":
            st = str(lock.get("kit_status") or ("partial" if lock.get("partial") else "ready"))
            label = str(lock.get("kit_status_label") or ("部分齐" if st == "partial" else "齐套"))
            shortage = int(lock.get("kit_shortage_count") or (1 if lock.get("partial") else 0))
        else:
            st, label, shortage = "pending", "未运算", 0
        out[sid] = {
            "mc_kit_status": st,
            "mc_kit_status_label": label,
            "shortage_count": shortage,
            "material_lock_status": lock.get("status") or "none",
            "material_lock_status_label": lock.get("status_label") or "未锁",
            "material_lock_no": lock.get("lock_no") or "",
            "material_lock_id": lock.get("lock_id"),
        }
    return out


def mc_kit_column_status_by_line(db: Session, so_ids: list[int]) -> dict[int, dict]:
    """销售订单行 id -> 齐套/锁料列。仅已锁机型行有结论；未锁行不在此 map（列表视作未运算）。"""
    if not so_ids:
        return {}
    ids = [int(x) for x in so_ids if int(x or 0) > 0]
    if not ids:
        return {}
    rows = (
        db.query(SoMaterialLock)
        .filter(SoMaterialLock.so_id.in_(ids), SoMaterialLock.status == "posted")
        .order_by(SoMaterialLock.id.desc())
        .all()
    )
    # 每个 so 下各行的全部成品行（历史整单锁要摊到每一行）
    all_lines_by_so: dict[int, list[int]] = {}
    out: dict[int, dict] = {}
    for row in rows:
        info = _lock_info_dict(db, row)
        covered = list(info.get("so_line_ids") or [])
        if not covered:
            # 旧锁单无行范围：优先从快照 items 推断；再不行才摊到整单
            raw = (getattr(row, "kit_snapshot_json", None) or "").strip()
            if raw:
                try:
                    snap = json.loads(raw)
                    if isinstance(snap, dict):
                        covered = sorted(
                            {
                                int(it.get("line_id") or 0)
                                for it in (snap.get("items") or [])
                                if int(it.get("line_id") or 0) > 0
                            }
                        )
                        # 快照若显式带 so_line_ids 更准
                        snap_lids = snap.get("so_line_ids") or snap.get("line_priority") or []
                        if isinstance(snap_lids, list) and snap_lids:
                            covered = [int(x) for x in snap_lids if int(x or 0) > 0] or covered
                except Exception:
                    covered = []
            if not covered:
                sid = int(row.so_id)
                if sid not in all_lines_by_so:
                    all_lines_by_so[sid] = [
                        int(r[0])
                        for r in db.query(ErpSalesOrderLine.id)
                        .filter(ErpSalesOrderLine.so_id == sid)
                        .all()
                    ]
                covered = all_lines_by_so.get(sid) or []
        snap_items = _snapshot_items_of_lock(row)
        by_line_item = {
            int(it.get("line_id") or 0): it
            for it in snap_items
            if int(it.get("line_id") or 0) > 0
        }
        head_st = str(info.get("kit_status") or "ready")
        head_lab = str(info.get("kit_status_label") or "齐套")
        head_short = int(info.get("kit_shortage_count") or 0)
        for lid in covered:
            if lid <= 0 or lid in out:
                continue
            it = by_line_item.get(lid)
            if it:
                st = str(it.get("kitting_status") or head_st or "ready")
                label = str(
                    it.get("kitting_status_label")
                    or ("部分齐" if st == "partial" else "齐套" if st == "ready" else head_lab)
                )
                shortage = int(it.get("shortage_count") or 0)
            else:
                st, label, shortage = head_st, head_lab, head_short
            out[lid] = {
                "mc_kit_status": st,
                "mc_kit_status_label": label,
                "shortage_count": shortage,
                "material_lock_status": "posted",
                "material_lock_status_label": info.get("status_label") or "已锁料",
                "material_lock_no": info.get("lock_no") or "",
                "material_lock_id": info.get("lock_id"),
            }
    return out



def _lock_has_movements(db: Session, lock_id: int) -> bool:
    row = (
        db.query(SoMaterialLockLine.id)
        .filter(
            SoMaterialLockLine.lock_id == int(lock_id),
            SoMaterialLockLine.movement_ref != "",
            SoMaterialLockLine.movement_ref.isnot(None),
        )
        .first()
    )
    return row is not None


def is_soft_material_lock(db: Session, lock: SoMaterialLock) -> bool:
    """新锁帐=True；旧「锁料扣账」=False。"""
    if not lock:
        return False
    if "锁帐" in (lock.remark or ""):
        return True
    return not _lock_has_movements(db, int(lock.id))


def _materials_by_owners(db: Session, material_code: str, owners: list[str]) -> list[WarehouseMaterial]:
    code = (material_code or "").strip()
    if not code or not owners:
        return []
    owner_keys = {(o or "").strip().lower() for o in owners if (o or "").strip()}
    rows = (
        db.query(WarehouseMaterial)
        .filter(WarehouseMaterial.material_code == code)
        .order_by(WarehouseMaterial.id)
        .all()
    )
    ranked: list[WarehouseMaterial] = []
    for o in owners:
        key = (o or "").strip().lower()
        if not key:
            continue
        for row in rows:
            if (row.customer_id or "").strip().lower() == key:
                ranked.append(row)
    # 兜底：同料号其它货主有库存也可用（不在 owners 时跳过）
    return ranked


def _reserve_component(
    db: Session,
    *,
    material_code: str,
    material_name: str,
    need: float,
    owners: list[str],
    process: str,
    allow_partial: bool = True,
) -> tuple[list[dict], float]:
    """按货主顺序增加 locked_qty（锁帐占库，不扣 qty），返回 (锁帐明细, 未锁到的缺口)。"""
    left = round(float(need or 0), 4)
    if left <= 1e-9:
        return [], 0.0
    mats = _materials_by_owners(db, material_code, owners)
    taken: list[dict] = []
    for mat in mats:
        if left <= 1e-9:
            break
        avail = round(float(mat.qty or 0) - float(mat.locked_qty or 0), 4)
        if avail <= 1e-9:
            continue
        use = round(min(avail, left), 4)
        if use <= 1e-9:
            continue
        mat.locked_qty = round(float(mat.locked_qty or 0) + use, 4)
        mat.updated_at = _now()
        taken.append(
            {
                "material_id": mat.id,
                "material_code": mat.material_code,
                "material_name": mat.material_name or material_name or "",
                "owner": mat.customer_id or "",
                "qty": use,
                "unit": mat.unit or "PCS",
                "process": process or "",
                "movement_ref": "",
            }
        )
        left = round(left - use, 4)
    short = round(max(0.0, left), 4)
    if short > 1e-6 and not allow_partial:
        raise HTTPException(
            status_code=400,
            detail=f"{material_code} 可用库存不足，还需 {short:g}（货主：{'/'.join(owners) or '—'}）",
        )
    return taken, short


def _enrich_component_specs(db: Session, items: list[dict]) -> None:
    """锁料快照补规格：BOM 行优先，其次仓库物料档案。"""
    codes: set[str] = set()
    for it in items:
        for c in it.get("components") or []:
            if not isinstance(c, dict):
                continue
            if (c.get("spec") or "").strip():
                continue
            code = (c.get("material_code") or "").strip()
            if code:
                codes.add(code)
    if not codes:
        return
    bom_spec: dict[str, str] = {}
    for code, spec in (
        db.query(BomLine.material_code, BomLine.spec)
        .filter(BomLine.material_code.in_(list(codes)), BomLine.is_active.is_(True))
        .all()
    ):
        s = (spec or "").strip()
        if s and (code or "").strip() and (code or "").strip() not in bom_spec:
            bom_spec[(code or "").strip()] = s
    wh_spec: dict[str, str] = {}
    for code, spec in (
        db.query(WarehouseMaterial.material_code, WarehouseMaterial.spec)
        .filter(WarehouseMaterial.material_code.in_(list(codes)))
        .all()
    ):
        s = (spec or "").strip()
        k = (code or "").strip()
        if s and k and k not in wh_spec:
            wh_spec[k] = s
    for it in items:
        comps = it.get("components")
        if not isinstance(comps, list):
            continue
        for c in comps:
            if not isinstance(c, dict):
                continue
            if (c.get("spec") or "").strip():
                continue
            code = (c.get("material_code") or "").strip()
            c["spec"] = bom_spec.get(code) or wh_spec.get(code) or ""


def _kit_status_from_items(items: list[dict]) -> tuple[str, str, int]:
    if not items:
        return "no_bom", "无运算行", 0
    short_n = sum(int(it.get("shortage_count") or 0) for it in items)
    statuses = {str(it.get("kitting_status") or "") for it in items}
    if short_n > 0 or "shortage" in statuses or "partial" in statuses:
        return "partial", "部分齐", short_n
    if "no_bom" in statuses or "empty_bom" in statuses:
        # 有行但无 BOM 混排时仍按最差展示
        if all(s in ("no_bom", "empty_bom", "") for s in statuses):
            st = next(iter(statuses - {""}), "no_bom")
            return st, "无BOM" if st == "no_bom" else "BOM空", 0
        return "partial", "部分齐", short_n
    return "ready", "齐套", 0


def _snapshot_from_cache(so_id: int) -> Optional[dict]:
    try:
        from planning_service import _MC_KIT_CACHE

        entry = _MC_KIT_CACHE.get(f"so|{int(so_id)}")
        if entry and (entry[1] or {}).get("mode") == "run":
            cached = dict(entry[1] or {})
            its = list(cached.get("items") or [])
            if its:
                return {
                    "mode": "run",
                    "run_at": cached.get("run_at") or _now().isoformat(),
                    "items": its,
                    "frozen": True,
                }
        for key, (_ver, cached) in list(_MC_KIT_CACHE.items()):
            if not str(key).startswith("run|"):
                continue
            if (cached or {}).get("mode") != "run":
                continue
            its = [it for it in (cached.get("items") or []) if int(it.get("so_id") or 0) == int(so_id)]
            if its:
                return {
                    "mode": "run",
                    "run_at": (cached or {}).get("run_at") or _now().isoformat(),
                    "items": its,
                    "frozen": True,
                }
    except Exception:
        return None
    return None


def locked_kit_view(
    db: Session,
    so_id: int,
    *,
    so_line_ids: Optional[list[int]] = None,
) -> Optional[dict]:
    """已锁帐：返回锁帐前齐套快照（不再实时重算）。

    so_line_ids 有值时：只拼这些机型行对应的锁单快照；若焦点行均未锁则返回 None。
    """
    locks = posted_locks_for_so(db, int(so_id))
    if not locks:
        return None
    focus = {int(x) for x in (so_line_ids or []) if int(x or 0) > 0}
    relevant: list[SoMaterialLock] = []
    for lock in locks:
        covered = set(_parse_lock_line_ids(lock))
        if not covered:
            # 历史整单锁
            relevant.append(lock)
        elif not focus or (focus & covered):
            relevant.append(lock)
    if not relevant:
        return None
    if focus:
        # 焦点行无一被锁 → 视作未锁（抽屉可继续运算）
        covered_any: set[int] = set()
        for lock in relevant:
            lids = _parse_lock_line_ids(lock)
            if lids:
                covered_any.update(lids)
            else:
                covered_any.update(focus)
        if not (focus & covered_any):
            return None

    items: list[dict] = []
    run_at = ""
    lock_nos: list[str] = []
    lock_ids: list[int] = []
    seen_line: set[int] = set()
    for lock in relevant:
        lock_ids.append(int(lock.id))
        if lock.lock_no:
            lock_nos.append(str(lock.lock_no))
        kit_st = (lock.kit_status or "").strip() or ("partial" if "部分" in (lock.remark or "") else "ready")
        kit_lab = (lock.kit_status_label or "").strip() or ("部分齐" if kit_st == "partial" else "齐套")
        raw = (getattr(lock, "kit_snapshot_json", None) or "").strip()
        snap_items: list[dict] = []
        if raw:
            try:
                snap = json.loads(raw)
                if isinstance(snap, dict):
                    snap_items = list(snap.get("items") or [])
                    if not run_at:
                        run_at = str(snap.get("run_at") or "")
            except Exception:
                snap_items = []
        if not run_at and lock.locked_at:
            run_at = lock.locked_at.isoformat()
        covered = set(_parse_lock_line_ids(lock))
        for it in snap_items:
            lid = int(it.get("line_id") or 0)
            if focus and lid > 0 and lid not in focus:
                continue
            if covered and lid > 0 and lid not in covered:
                continue
            if lid > 0 and lid in seen_line:
                continue
            if lid > 0:
                seen_line.add(lid)
            it = dict(it)
            it["material_lock_status"] = "posted"
            it["material_lock_status_label"] = "已锁料"
            it["material_lock_no"] = lock.lock_no or ""
            if not it.get("kitting_status"):
                it["kitting_status"] = kit_st
            if not it.get("kitting_status_label"):
                it["kitting_status_label"] = kit_lab
            items.append(it)

    _enrich_component_specs(db, items)
    kit_st, kit_lab, kit_short = _kit_status_from_items(items)
    primary = relevant[0]
    if not items:
        kit_st = (primary.kit_status or "").strip() or "ready"
        kit_lab = (primary.kit_status_label or "").strip() or "齐套"
        kit_short = int(getattr(primary, "kit_shortage_count", 0) or 0)
        items = [
            {
                "so_id": int(primary.so_id),
                "so_no": primary.so_no or "",
                "line_id": 0,
                "material_code": "",
                "material_name": "",
                "qty": 0,
                "kitting_status": kit_st,
                "kitting_status_label": kit_lab,
                "shortage_count": kit_short,
                "components": [],
                "material_lock_status": "posted",
                "material_lock_status_label": "已锁料",
                "material_lock_no": primary.lock_no or "",
                "computed": True,
            }
        ]
    return {
        "mode": "run",
        "run_at": run_at,
        "frozen": True,
        "lock_id": primary.id,
        "lock_no": " / ".join(lock_nos) if lock_nos else (primary.lock_no or ""),
        "lock_ids": lock_ids,
        "mc_kit_status": kit_st,
        "mc_kit_status_label": kit_lab,
        "shortage_count": kit_short,
        "items": items,
        "hint": "已锁帐：齐套状态与明细以锁帐前运算快照为准，不再按实时库存重算。",
    }


def lock_and_deduct_so_materials(
    db: Session,
    so_id: int,
    operator: str,
    *,
    kit_snapshot: Optional[dict[str, Any]] = None,
    line_priority: Optional[list[int]] = None,
    so_line_ids: Optional[list[int]] = None,
) -> dict:
    """运算后手动锁帐：占用库存（locked_qty），领料时再出库。

    so_line_ids / line_priority：本次锁料的销售订单行。
    - 有值：只锁这些机型行（line_priority 同时决定占库先后）
    - 都空：锁整单，但仍把全部行 id 写入 so_line_ids_json（禁止空范围）
    """
    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == int(so_id)).first()
    if not so:
        raise HTTPException(status_code=404, detail="销售订单不存在")
    if (so.status or "") in ("void", "closed", "done"):
        raise HTTPException(status_code=400, detail=f"订单状态 {so.status} 不可锁帐")

    prio_ids = [int(x) for x in (line_priority or []) if int(x or 0) > 0]
    scope_ids = [int(x) for x in (so_line_ids or []) if int(x or 0) > 0]
    # 范围：优先 line_priority（抽屉占库顺序），否则 so_line_ids
    if prio_ids:
        scope_set = set(prio_ids)
    elif scope_ids:
        scope_set = set(scope_ids)
        prio_ids = list(scope_ids)
    else:
        scope_set = set()

    existing = posted_locks_for_so(db, so.id)
    locked_line_ids: set[int] = set()
    has_whole_lock = False
    for lk in existing:
        lids = _parse_lock_line_ids(lk)
        if not lids:
            has_whole_lock = True
        else:
            locked_line_ids.update(lids)
    if has_whole_lock:
        raise HTTPException(status_code=400, detail=f"订单 {so.so_no} 已整单锁帐，请先解锁")
    if scope_set:
        overlap = sorted(scope_set & locked_line_ids)
        if overlap:
            raise HTTPException(
                status_code=400,
                detail=f"机型行已锁料（行 id {','.join(str(x) for x in overlap[:8])}），请先解锁或换行",
            )
    elif locked_line_ids:
        raise HTTPException(
            status_code=400,
            detail=f"订单 {so.so_no} 已有按机型锁料，请指定机型行锁料或先解锁已锁机型",
        )

    lines = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id == so.id)
        .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
        .all()
    )
    pending: list[dict] = []
    for ln in lines:
        qty = float(ln.qty or 0)
        if qty <= 0:
            continue
        if scope_set and int(ln.id) not in scope_set:
            continue
        pending.append(
            {
                "source_type": "sales",
                "source_id": so.id,
                "source_no": so.so_no,
                "source_line_id": ln.id,
                "customer_name": so.customer_name or "",
                "customer_code": (so.customer_code or "").strip(),
                "material_code": ln.material_code or "",
                "material_name": ln.material_name or "",
                "qty": qty,
                "unit": ln.unit or "PCS",
                "due_date": (ln.due_date or so.delivery_date or "").strip(),
                "bom_model_id": ln.bom_model_id,
            }
        )
    if not pending:
        raise HTTPException(
            status_code=400,
            detail="订单无有效成品行" if not scope_set else "指定机型行无有效数量，无法锁料",
        )
    _attach_issued_sets(db, pending)

    # 占库顺序：前端指定的成品行优先；未列入的排后，再按交期/行号
    prio_rank = {lid: i for i, lid in enumerate(prio_ids)}
    pending.sort(
        key=lambda d: (
            prio_rank.get(int(d["source_line_id"] or 0), 10_000),
            d["due_date"] or "9999-99-99",
            int(d["source_line_id"] or 0),
        )
    )
    locked_so_line_ids = [int(d["source_line_id"]) for d in pending if int(d["source_line_id"] or 0) > 0]

    # 按机型顺序展开：共用料先给前面的机型，并生成锁帐快照
    stock_pool: dict[str, dict[str, float]] = {}
    snap_items: list[dict] = []
    coverage_cache: dict[str, dict] = {}
    need_rows: list[dict] = []  # 按机型顺序的占库需求（不合并，保证先后）
    for demand in pending:
        ex = explode_demand(db, demand, stock_pool=stock_pool)
        st = ex.get("kitting_status") or "no_bom"
        if st in ("no_bom", "empty_bom"):
            raise HTTPException(status_code=400, detail=f"{demand['material_code']} 无 BOM，无法锁帐")
        cc = (demand.get("customer_code") or "").strip()
        if cc not in coverage_cache:
            coverage_cache[cc] = owner_stock_coverage(db, cc)
        cov = coverage_cache[cc]
        snap_items.append(
            {
                "so_id": demand["source_id"],
                "so_no": demand["source_no"],
                "so_status": so.status or "",
                "customer_name": demand["customer_name"],
                "customer_code": cc,
                "line_id": demand["source_line_id"],
                "material_code": demand["material_code"],
                "material_name": demand["material_name"],
                "qty": demand["qty"],
                "unit": demand["unit"],
                "due_date": demand["due_date"],
                "bom_model_id": ex.get("bom_model_id"),
                "kitting_status": st,
                "kitting_status_label": KIT_STATUS_LABELS.get(st, st),
                "component_count": ex.get("component_count") or 0,
                "shortage_count": sum(
                    1 for c in (ex.get("components") or []) if float(c.get("shortage_qty") or 0) > 0
                ),
                "purchase_shortage_qty": round(
                    sum(float(p.get("qty") or 0) for p in ex.get("purchase") or []), 4
                ),
                "outsource_shortage_qty": round(
                    sum(float(o.get("qty") or 0) for o in ex.get("outsource") or []), 4
                ),
                "stock_owners": kitting_stock_owners(
                    cc, so_no=(demand.get("source_no") or "")
                ),
                "owner_positive_rows": int(cov.get("positive_rows") or 0),
                "owner_stock_hint": cov.get("hint") or "",
                "components": ex.get("components") or [],
                "computed": True,
                "lock_priority": prio_rank.get(int(demand["source_line_id"] or 0), 10_000) + 1,
            }
        )
        for c in ex.get("components") or []:
            code = (c.get("material_code") or "").strip()
            if not code:
                continue
            if (c.get("supply_mode") or "") == SUPPLY_NONE:
                continue
            required = float(c.get("required_qty") or 0)
            issued = float(c.get("issued_qty") or 0)
            need = round(max(0.0, required - issued), 4)
            if need <= 1e-9:
                continue
            # 只占本机型在顺序分配里分到的可用量（后序机型分到 0 则不再抢库）
            alloc = round(float(c.get("available_qty") or 0), 4)
            take = round(min(need, max(0.0, alloc)), 4)
            if take <= 1e-9:
                continue
            owners = list(c.get("stock_owners") or []) or kitting_stock_owners(
                cc, so_no=(demand.get("source_no") or "")
            )
            # 锁帐只占主仓：线边已在现场，不再对线边 locked_qty 加锁
            from master_data_service import is_line_side_owner

            wh_owners = [o for o in owners if not is_line_side_owner(o)]
            need_rows.append(
                {
                    "material_code": code,
                    "material_name": c.get("material_name") or "",
                    "qty": take,
                    "owners": wh_owners or owners,
                    "process": c.get("process") or "",
                    "unit": c.get("unit") or "PCS",
                    "fg_code": demand["material_code"],
                    "line_id": demand["source_line_id"],
                }
            )

    # 无可占主仓行时仍登记锁料快照（已领齐 / 线边已够 / 全缺料），
    # 与前端「欠料也可锁」一致，避免齐套列一直「未运算」。
    all_ready = bool(snap_items) and all(
        (it.get("kitting_status") or "") == "ready" for it in snap_items
    )
    snapshot_only = not need_rows

    op = (operator or "").strip() or "system"
    reserved: list[dict] = []
    short_items: list[dict] = []
    if not snapshot_only:
        can_take_any = False
        for item in need_rows:
            for mat in _materials_by_owners(db, item["material_code"], item["owners"]):
                avail = round(float(mat.qty or 0) - float(mat.locked_qty or 0), 4)
                if avail > 1e-9:
                    can_take_any = True
                    break
            if can_take_any:
                break
        if not can_take_any:
            # 齐套算到的可用量可能在线边；锁帐只占主仓，主仓为 0 时改为仅快照
            snapshot_only = True

    if not snapshot_only:
        # 按机型顺序逐行占库：先序机型先锁到料
        for item in need_rows:
            taken, short = _reserve_component(
                db,
                material_code=item["material_code"],
                material_name=item["material_name"],
                need=float(item["qty"]),
                owners=item["owners"],
                process=item.get("process") or "",
                allow_partial=True,
            )
            for t in taken:
                t["fg_code"] = item.get("fg_code") or ""
                t["line_id"] = item.get("line_id") or 0
            reserved.extend(taken)
            if short > 1e-6:
                short_items.append(
                    {
                        "material_code": item["material_code"],
                        "material_name": item["material_name"],
                        "fg_code": item.get("fg_code") or "",
                        "need_qty": float(item["qty"]),
                        "locked_qty": round(float(item["qty"]) - short, 4),
                        "short_qty": short,
                    }
                )

        if not reserved:
            snapshot_only = True
    # 快照：按占库顺序重算的结果（优先于前端旧快照）
    snap = {
        "mode": "run",
        "run_at": _now().isoformat(),
        "items": snap_items,
        "frozen": True,
        "line_priority": prio_ids,
        "so_line_ids": locked_so_line_ids,
    }
    # 若顺序展开失败无行，回退前端/缓存快照（仍裁到本次机型行）
    scope_for_snap = set(locked_so_line_ids)

    def _filter_snap_items(raw_items: list) -> list:
        out = []
        for it in raw_items or []:
            if int(it.get("so_id") or 0) not in (0, int(so.id)):
                continue
            lid = int(it.get("line_id") or 0)
            if scope_for_snap and lid > 0 and lid not in scope_for_snap:
                continue
            out.append(it)
        return out

    if not snap_items and isinstance(kit_snapshot, dict) and (kit_snapshot.get("items") or []):
        its = _filter_snap_items(list(kit_snapshot.get("items") or []))
        if not its:
            its = _filter_snap_items(
                [it for it in (kit_snapshot.get("items") or []) if int(it.get("so_id") or 0) in (0, int(so.id))]
            )
        snap = {
            "mode": "run",
            "run_at": kit_snapshot.get("run_at") or _now().isoformat(),
            "items": its,
            "frozen": True,
            "line_priority": prio_ids,
            "so_line_ids": locked_so_line_ids,
        }
    if not snap.get("items"):
        cached = _snapshot_from_cache(int(so.id))
        if cached:
            cached = dict(cached)
            cached["items"] = _filter_snap_items(list(cached.get("items") or []))
            cached["line_priority"] = prio_ids
            cached["so_line_ids"] = locked_so_line_ids
            snap = cached
    snap["so_line_ids"] = locked_so_line_ids

    lock_no = next_doc_number(db, "so_material_lock")
    total_qty = round(sum(float(x["qty"]) for x in reserved), 4)
    # 齐套状态以运算快照为准。主仓 soft-lock 占不满（料已在线边/已发）不算缺料，
    # 否则会把本来「齐套」误标成「部分齐」。
    kit_st, kit_lab, kit_short = _kit_status_from_items(list(snap.get("items") or []))
    if all_ready:
        kit_st, kit_lab, kit_short = "ready", "齐套", 0
    partial = kit_short > 0
    n_lines = len(locked_so_line_ids)
    wh_short_n = len(short_items)
    if snapshot_only:
        if all_ready:
            remark = (
                f"齐套锁料（料已领齐或线边已够，仅登记快照、不占主仓）；机型行 {n_lines} 条"
            )
        else:
            remark = (
                f"齐套锁料（主仓无可占量，仅登记快照；缺料 {kit_short or 0} 项）；机型行 {n_lines} 条"
            )
    elif partial:
        remark = (
            f"齐套部分锁料（缺料 {kit_short} 项；仅占库，不扣库存；领料时再出库）"
            f"；机型行 {n_lines} 条"
        )
    else:
        remark = "齐套锁料（仅占库，不扣库存；领料时再出库）"
        remark += f"；机型行 {n_lines} 条"
        if wh_short_n > 0:
            remark += f"；主仓未占满 {wh_short_n} 项（线边/已发已覆盖，不影响齐套）"
    if prio_ids:
        remark += f"；占库顺序 {len(prio_ids)} 机型"
    snap_json = ""
    try:
        snap_json = json.dumps(snap, ensure_ascii=False, default=str)
    except Exception:
        snap_json = ""
    # 新锁单必须落库行范围；禁止空 JSON（空会被列表误判成整单已锁）
    if not locked_so_line_ids:
        raise HTTPException(status_code=400, detail="锁料范围为空，无法锁帐")
    try:
        line_ids_json = json.dumps(locked_so_line_ids, ensure_ascii=False)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"锁料行范围序列化失败：{exc}") from exc
    lock = SoMaterialLock(
        lock_no=lock_no,
        so_id=so.id,
        so_no=so.so_no or "",
        status="posted",
        line_count=len(reserved),
        total_qty=total_qty,
        locked_by=op,
        locked_at=_now(),
        remark=remark,
        kit_status=kit_st,
        kit_status_label=kit_lab,
        kit_shortage_count=int(kit_short or 0),
        kit_snapshot_json=snap_json or None,
        so_line_ids_json=line_ids_json,
    )
    db.add(lock)
    db.flush()
    for row in reserved:
        db.add(
            SoMaterialLockLine(
                lock_id=lock.id,
                material_id=int(row["material_id"]),
                material_code=row["material_code"],
                material_name=row["material_name"],
                owner=row["owner"],
                qty=float(row["qty"]),
                unit=row.get("unit") or "PCS",
                process=row.get("process") or "",
                movement_ref="",
                remark="soft_lock",
            )
        )
    clear_mc_kitting_cache()
    try:
        from production_service import invalidate_pick_status_cache

        invalidate_pick_status_cache()
    except Exception:
        pass
    db.flush()
    kit_result = locked_kit_view(db, int(so.id), so_line_ids=locked_so_line_ids or None)
    # 根治：锁料后强制写 ems_so 进度投影，并收掉 ems|MO 孤儿（草稿单也能对齐齐套列）
    try:
        from progress_bridge_service import ensure_progress_for_so, heal_mo_keyed_progress_orphans

        ensure_progress_for_so(db, int(so.id))
        heal_mo_keyed_progress_orphans(db, so_id=int(so.id), limit=200)
    except Exception:
        import logging

        logging.getLogger(__name__).exception(
            "齐套锁料后进度投影修复失败 so_id=%s lock=%s", so.id, lock.lock_no
        )
    auto_plan = None
    try:
        from planning_service import ensure_draft_production_after_kit_lock

        auto_plan = ensure_draft_production_after_kit_lock(
            db,
            so_id=int(so.id),
            so_line_ids=list(locked_so_line_ids),
            kit_items=list((kit_result or {}).get("items") or snap.get("items") or []),
            lock_no=lock.lock_no or "",
            user=op,
            overall_ready=kit_st == "ready",
        )
    except Exception:
        # 锁料已成功：建计划失败不阻断
        import logging

        logging.getLogger(__name__).exception(
            "齐套锁料后自动建排产计划草稿失败 so_id=%s lock=%s", so.id, lock.lock_no
        )
        auto_plan = None
    return {
        "lock_id": lock.id,
        "lock_no": lock.lock_no,
        "so_id": so.id,
        "so_no": so.so_no,
        "status": lock.status,
        "status_label": "已部分锁料" if partial else "已锁料",
        "soft_lock": True,
        "partial": partial,
        "short_count": len(short_items),
        "short_items": short_items[:50],
        "line_count": lock.line_count,
        "total_qty": lock.total_qty,
        "locked_by": lock.locked_by,
        "locked_at": lock.locked_at.isoformat() if lock.locked_at else "",
        "mc_kit_status": kit_st,
        "mc_kit_status_label": kit_lab,
        "shortage_count": int(kit_short or 0),
        "line_priority": prio_ids,
        "so_line_ids": locked_so_line_ids,
        "kit_result": kit_result,
        "production_plan": auto_plan,
        "lines": reserved,
    }


def _release_one_lock(db: Session, lock: SoMaterialLock, operator: str) -> dict:
    """释放单张锁单占用。"""
    lines = (
        db.query(SoMaterialLockLine)
        .filter(SoMaterialLockLine.lock_id == lock.id)
        .order_by(SoMaterialLockLine.id)
        .all()
    )
    op = (operator or "").strip() or "system"
    soft = is_soft_material_lock(db, lock)
    restored = 0
    for ln in lines:
        qty = float(ln.qty or 0)
        if qty <= 1e-9:
            continue
        if soft:
            mat = db.query(WarehouseMaterial).filter(WarehouseMaterial.id == int(ln.material_id)).first()
            if mat:
                mat.locked_qty = round(max(0.0, float(mat.locked_qty or 0) - qty), 4)
                mat.updated_at = _now()
            restored += 1
            continue
        apply_movement(
            db,
            int(ln.material_id),
            MOVEMENT_RETURN,
            qty,
            op,
            order_no=lock.so_no or "",
            process=(ln.process or "").strip().lower() or None,
            remark=f"齐套解锁还账 · {lock.so_no} · {lock.lock_no}",
            allow_negative=True,
            giver=op,
            receiver=op,
            department="pmc",
        )
        restored += 1
    lock.status = "released"
    lock.released_by = op
    lock.released_at = _now()
    return {
        "lock_id": lock.id,
        "lock_no": lock.lock_no,
        "so_line_ids": _parse_lock_line_ids(lock),
        "soft_lock": soft,
        "restored_lines": restored,
        "status_label": "已解锁" if soft else "已解锁还账",
    }


def unlock_and_restore_so_materials(
    db: Session,
    so_id: int,
    operator: str,
    *,
    so_line_ids: Optional[list[int]] = None,
) -> dict:
    """解锁：软锁帐释放 locked_qty；旧扣账单则退料还账。

    so_line_ids 有值时：只解锁这些机型行。
    - 锁单只含这些行：整张释放
    - 锁单还含其它机型：释放后按原快照给剩余机型重新锁上（避免「解一行整单全开」）
    - 空 so_line_ids：释放该订单全部已锁单
    """
    locks = posted_locks_for_so(db, so_id)
    if not locks:
        raise HTTPException(status_code=400, detail="该订单没有已锁帐记录")
    focus = {int(x) for x in (so_line_ids or []) if int(x or 0) > 0}

    # (lock, drop_line_ids)；drop 为空集合表示历史整单/无行范围 → 整张释放
    plans: list[tuple[SoMaterialLock, set[int]]] = []
    for lock in locks:
        covered = set(_parse_lock_line_ids(lock))
        if not focus:
            plans.append((lock, covered))
        elif not covered:
            # 历史整单锁：指定任意机型行解锁则整单释放
            plans.append((lock, set()))
        else:
            hit = focus & covered
            if hit:
                plans.append((lock, hit))
    if not plans:
        raise HTTPException(status_code=400, detail="指定机型行没有已锁帐记录")

    released: list[dict] = []
    total_restored = 0
    soft_any = False
    released_line_ids: list[int] = []
    relock_jobs: list[tuple[list[int], dict]] = []

    for lock, drop in plans:
        covered = set(_parse_lock_line_ids(lock))
        keep = (covered - drop) if covered and drop else set()
        snap_keep: dict | None = None
        if keep:
            try:
                raw = json.loads(lock.kit_snapshot_json or "{}")
            except Exception:
                raw = {}
            items = [
                it
                for it in (raw.get("items") or [])
                if isinstance(it, dict) and int(it.get("line_id") or 0) in keep
            ]
            snap_keep = {
                "mode": "run",
                "run_at": raw.get("run_at") or _now().isoformat(),
                "items": items,
                "frozen": True,
                "line_priority": sorted(keep),
                "so_line_ids": sorted(keep),
            }

        info = _release_one_lock(db, lock, operator)
        released.append(info)
        total_restored += int(info.get("restored_lines") or 0)
        soft_any = soft_any or bool(info.get("soft_lock"))
        if drop:
            released_line_ids.extend(sorted(drop))
        else:
            # 历史整单 / 无范围：视为该单全部行已解
            released_line_ids.extend(sorted(covered))
        if keep and snap_keep is not None:
            relock_jobs.append((sorted(keep), snap_keep))

    db.flush()

    # 多机型合锁时：解开指定行后，把其余机型按原快照重新锁上
    relocked_nos: list[str] = []
    for keep_ids, snap in relock_jobs:
        try:
            again = lock_and_deduct_so_materials(
                db,
                int(so_id),
                operator,
                kit_snapshot=snap,
                so_line_ids=list(keep_ids),
                line_priority=list(keep_ids),
            )
            if again.get("lock_no"):
                relocked_nos.append(str(again["lock_no"]))
        except Exception:
            import logging

            logging.getLogger(__name__).exception(
                "按机型部分解锁后重锁剩余机型失败 so_id=%s keep=%s", so_id, keep_ids
            )
            raise HTTPException(
                status_code=400,
                detail=f"已解锁指定机型，但其余机型重新锁料失败（行 {','.join(str(x) for x in keep_ids[:8])}），请对剩余机型重新运算锁料",
            ) from None

    clear_mc_kitting_cache()
    try:
        from production_service import invalidate_pick_status_cache

        invalidate_pick_status_cache()
    except Exception:
        pass
    db.flush()
    primary = plans[0][0]
    unlocked = sorted({int(x) for x in released_line_ids if int(x or 0) > 0})
    return {
        "lock_id": primary.id,
        "lock_no": " / ".join(
            [str(x.get("lock_no") or "") for x in released if x.get("lock_no")] + relocked_nos
        ),
        "so_id": primary.so_id,
        "so_no": primary.so_no,
        "status": "released",
        "status_label": "已解锁" if soft_any else "已解锁还账",
        "soft_lock": soft_any,
        "restored_lines": total_restored,
        "so_line_ids": unlocked,
        "released_lock_ids": [int(x.id) for x, _ in plans],
        "relocked_line_ids": sorted({i for ids, _ in relock_jobs for i in ids}),
        "released_by": (operator or "").strip() or "system",
        "released_at": _now().isoformat(),
    }


def soft_lock_hold_qty(
    db: Session,
    lock: SoMaterialLock,
    *,
    material_id: int,
    material_code: str = "",
) -> float:
    """本锁帐对指定库存行（或同料号）的剩余占用。"""
    if not lock:
        return 0.0
    lines = (
        db.query(SoMaterialLockLine)
        .filter(SoMaterialLockLine.lock_id == int(lock.id))
        .order_by(SoMaterialLockLine.id)
        .all()
    )
    code = (material_code or "").strip().lower()
    total = 0.0
    for ln in lines:
        if (ln.movement_ref or "").strip():
            continue
        hold = round(float(ln.qty or 0), 4)
        if hold <= 1e-9:
            continue
        mid = int(ln.material_id or 0)
        if mid == int(material_id):
            total = round(total + hold, 4)
            continue
        if code and (ln.material_code or "").strip().lower() == code:
            total = round(total + hold, 4)
    return total


def soft_locks_for_so(db: Session, so_id: int) -> list[SoMaterialLock]:
    """销售单下全部已过账软锁（含按机型多把锁）。"""
    out: list[SoMaterialLock] = []
    for lk in posted_locks_for_so(db, so_id):
        if is_soft_material_lock(db, lk):
            out.append(lk)
    return out


def consume_soft_lock_on_issue(
    db: Session,
    lock: SoMaterialLock,
    *,
    material_id: int,
    qty: float,
    material_code: str = "",
) -> float:
    """领料时从软锁帐释放占用：只减本锁行与对应 locked_qty，绝不兜底吃别单占用。"""
    need = round(float(qty or 0), 4)
    if need <= 1e-9 or not lock:
        return 0.0
    lines = (
        db.query(SoMaterialLockLine)
        .filter(SoMaterialLockLine.lock_id == int(lock.id))
        .order_by(SoMaterialLockLine.id)
        .all()
    )
    # 优先同 material_id，其次同料号
    code = (material_code or "").strip().lower()
    ordered = [ln for ln in lines if int(ln.material_id) == int(material_id)]
    if code:
        ordered.extend(
            ln
            for ln in lines
            if int(ln.material_id) != int(material_id)
            and (ln.material_code or "").strip().lower() == code
        )
    released_by_mat: dict[int, float] = {}
    left = need
    for ln in ordered:
        if left <= 1e-9:
            break
        if (ln.movement_ref or "").strip():
            continue
        hold = round(float(ln.qty or 0), 4)
        if hold <= 1e-9:
            continue
        use = round(min(hold, left), 4)
        ln.qty = round(hold - use, 4)
        mid = int(ln.material_id)
        released_by_mat[mid] = round(released_by_mat.get(mid, 0.0) + use, 4)
        left = round(left - use, 4)
    total = 0.0
    for mid, use in released_by_mat.items():
        mat = db.query(WarehouseMaterial).filter(WarehouseMaterial.id == mid).first()
        if mat:
            mat.locked_qty = round(max(0.0, float(mat.locked_qty or 0) - use), 4)
            mat.updated_at = _now()
        total = round(total + use, 4)
    return total


def consume_soft_locks_on_issue(
    db: Session,
    locks: list[SoMaterialLock],
    *,
    material_id: int,
    qty: float,
    material_code: str = "",
) -> float:
    """按销售单多把软锁依次释放，直到满足发料量。"""
    left = round(float(qty or 0), 4)
    total = 0.0
    for lk in locks or []:
        if left <= 1e-9:
            break
        got = consume_soft_lock_on_issue(
            db,
            lk,
            material_id=material_id,
            qty=left,
            material_code=material_code,
        )
        total = round(total + got, 4)
        left = round(left - got, 4)
    return total


def restore_soft_lock_on_reverse(
    db: Session,
    lock: SoMaterialLock,
    *,
    material_id: int,
    qty: float,
    material_code: str = "",
) -> float:
    """反审领料时把软锁帐占用加回。"""
    need = round(float(qty or 0), 4)
    if need <= 1e-9 or not lock:
        return 0.0
    lines = (
        db.query(SoMaterialLockLine)
        .filter(SoMaterialLockLine.lock_id == int(lock.id))
        .order_by(SoMaterialLockLine.id)
        .all()
    )
    code = (material_code or "").strip().lower()
    target = next((ln for ln in lines if int(ln.material_id) == int(material_id)), None)
    if target is None and code:
        target = next(
            (ln for ln in lines if (ln.material_code or "").strip().lower() == code),
            None,
        )
    if target is not None:
        target.qty = round(float(target.qty or 0) + need, 4)
        mid = int(target.material_id)
    else:
        mid = int(material_id)
    mat = db.query(WarehouseMaterial).filter(WarehouseMaterial.id == mid).first()
    if mat:
        mat.locked_qty = round(float(mat.locked_qty or 0) + need, 4)
        mat.updated_at = _now()
    return need


def _norm_mat_code(code: str) -> str:
    try:
        from engineering_service import normalize_code

        return normalize_code(code) or (code or "").strip().upper()
    except Exception:
        return (code or "").strip().upper()


def so_ids_touched_by_inbound_materials(db: Session, material_codes: list[str] | set[str]) -> list[int]:
    """入库料号 → 可能受影响的销售单（已锁欠料 / 欠料通知）。"""
    raw = [(c or "").strip() for c in (material_codes or []) if (c or "").strip()]
    codes = {_norm_mat_code(c) for c in raw}
    codes.discard("")
    if not codes:
        return []
    # 库内料号大小写不一：原值 + 规范化一起查
    code_list = list({*raw, *codes})[:300]
    so_ids: set[int] = set()

    # 1) 锁料明细命中
    for (sid,) in (
        db.query(SoMaterialLock.so_id)
        .join(SoMaterialLockLine, SoMaterialLockLine.lock_id == SoMaterialLock.id)
        .filter(
            SoMaterialLock.status == "posted",
            SoMaterialLockLine.material_code.in_(code_list),
        )
        .distinct()
        .all()
    ):
        if sid:
            so_ids.add(int(sid))

    # 2) 未关闭欠料通知
    try:
        from models import McShortageNotice

        notices = (
            db.query(McShortageNotice)
            .filter(McShortageNotice.status.in_(("open", "following")))
            .order_by(McShortageNotice.id.desc())
            .limit(500)
            .all()
        )
        for row in notices:
            sid = int(row.so_id or 0)
            if sid <= 0:
                continue
            detail_raw = getattr(row, "shortage_detail_json", "") or ""
            if not (detail_raw or "").strip():
                so_ids.add(sid)
                continue
            try:
                detail = json.loads(detail_raw)
            except Exception:
                so_ids.add(sid)
                continue
            if not isinstance(detail, list):
                so_ids.add(sid)
                continue
            detail_codes = {_norm_mat_code(str(x.get("material_code") or "")) for x in detail if isinstance(x, dict)}
            if detail_codes & codes:
                so_ids.add(sid)
    except Exception:
        pass

    # 3) 欠料锁单快照组件命中（缺料项可能未占库，明细表无行）
    if len(so_ids) < 40:
        from sqlalchemy import or_

        locks = (
            db.query(SoMaterialLock)
            .filter(
                SoMaterialLock.status == "posted",
                or_(
                    SoMaterialLock.kit_shortage_count > 0,
                    SoMaterialLock.kit_status.in_(("partial", "shortage", "short")),
                ),
            )
            .order_by(SoMaterialLock.id.desc())
            .limit(200)
            .all()
        )
        for lock in locks:
            sid = int(lock.so_id or 0)
            if sid <= 0 or sid in so_ids:
                continue
            raw = getattr(lock, "kit_snapshot_json", None) or ""
            if not raw:
                continue
            # 粗筛：任一料号字面出现再解析
            if not any((c and c in raw) for c in code_list):
                continue
            try:
                snap = json.loads(raw)
            except Exception:
                continue
            if not isinstance(snap, dict):
                continue
            hit = False
            for it in snap.get("items") or []:
                if not isinstance(it, dict):
                    continue
                for comp in it.get("components") or []:
                    if not isinstance(comp, dict):
                        continue
                    if _norm_mat_code(str(comp.get("material_code") or "")) in codes:
                        hit = True
                        break
                if hit:
                    break
            if hit:
                so_ids.add(sid)

    return sorted(so_ids)[:40]


def refresh_kit_locks_after_inbound(
    db: Session,
    *,
    material_codes: list[str] | None = None,
    so_ids: list[int] | None = None,
    operator: str = "入库",
) -> dict[str, Any]:
    """入库/反审后：对受影响销售单的已锁行重跑齐套，写回锁单快照（不改占库量）。

    so_ids 有值时按指定销售单刷新（物料进度自愈/手工重算）；否则按入库料号反查。
    """
    codes = [(c or "").strip() for c in (material_codes or []) if (c or "").strip()]
    if so_ids:
        so_ids = sorted({int(x) for x in so_ids if int(x or 0) > 0})[:40]
    else:
        so_ids = so_ids_touched_by_inbound_materials(db, codes)
    if not so_ids:
        return {"so_count": 0, "lock_updated": 0, "operator": operator or ""}

    from planning_service import run_mc_kitting

    clear_mc_kitting_cache()
    lock_updated = 0
    for so_id in so_ids:
        locks = posted_locks_for_so(db, int(so_id))
        if not locks:
            continue
        line_ids: list[int] = []
        for lock in locks:
            lids = _parse_lock_line_ids(lock)
            if lids:
                line_ids.extend(lids)
            else:
                for it in _snapshot_items_of_lock(lock):
                    lid = int(it.get("line_id") or 0)
                    if lid > 0:
                        line_ids.append(lid)
        line_ids = sorted({int(x) for x in line_ids if int(x or 0) > 0})
        try:
            result = run_mc_kitting(
                db,
                so_ids=[int(so_id)],
                so_line_ids=line_ids or None,
                use_cache=False,
            )
        except Exception:
            continue
        items = [it for it in (result.get("items") or []) if isinstance(it, dict)]
        by_line = {
            int(it.get("line_id") or 0): it
            for it in items
            if int(it.get("line_id") or 0) > 0 and int(it.get("so_id") or 0) in (0, int(so_id))
        }
        so_items = [it for it in items if int(it.get("so_id") or 0) in (0, int(so_id))]
        run_at = (result.get("run_at") or _now().isoformat())
        for lock in locks:
            lids = _parse_lock_line_ids(lock)
            if lids:
                new_items = [by_line[lid] for lid in lids if lid in by_line]
            else:
                new_items = list(so_items)
            if not new_items and so_items:
                new_items = list(so_items)
            if not new_items:
                continue
            kit_st, kit_lab, kit_short = _kit_status_from_items(new_items)
            # 行级若全是 shortage，锁单头也标 shortage，便于列表「欠料」
            row_sts = {str(it.get("kitting_status") or "") for it in new_items}
            if kit_short > 0 and row_sts and row_sts <= {"shortage", "short"}:
                kit_st, kit_lab = "shortage", "欠料"
            snap = {
                "mode": "run",
                "run_at": run_at,
                "items": new_items,
                "frozen": True,
                "so_line_ids": lids or [int(it.get("line_id") or 0) for it in new_items if int(it.get("line_id") or 0) > 0],
                "refreshed_by": "inbound",
                "refreshed_op": (operator or "")[:64],
            }
            try:
                snap_json = json.dumps(snap, ensure_ascii=False, default=str)
            except Exception:
                snap_json = ""
            lock.kit_status = kit_st
            lock.kit_status_label = kit_lab
            lock.kit_shortage_count = int(kit_short or 0)
            if snap_json:
                lock.kit_snapshot_json = snap_json
            lock_updated += 1
    if lock_updated:
        db.flush()
        clear_mc_kitting_cache()
    return {"so_count": len(so_ids), "lock_updated": lock_updated, "operator": operator or ""}
