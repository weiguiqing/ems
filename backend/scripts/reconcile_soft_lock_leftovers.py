"""对账：软锁帐 posted 行仍挂 qty>0，但该销售单对该料已发齐 → 清占用并回写 locked_qty。

不改发料/锁帐业务规则，只修「发完后占用未扣干净」的脏数据（会导致可发=0、一键调拨点不了）。

用法:
  python scripts/reconcile_soft_lock_leftovers.py              # dry-run
  python scripts/reconcile_soft_lock_leftovers.py --apply
  python scripts/reconcile_soft_lock_leftovers.py --apply --limit 200
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from database import SessionLocal
from engineering_service import normalize_code
from mc_kitting_lock import clear_mc_kitting_cache, is_soft_material_lock
from models import ProductionOrder, SoMaterialLock, SoMaterialLockLine, WarehouseMaterial
from production_service import _net_issued_map, _required_map, invalidate_pick_status_cache
from sqlalchemy.orm import Session


def _so_material_fully_issued(
    db: Session,
    so_id: int,
    material_code: str,
    *,
    so_no: str = "",
) -> tuple[bool, float, float]:
    """该销售单下全部非作废加工单：对该料应领合计 >0 且已领 ≥ 应领。"""
    from sqlalchemy import or_

    code = normalize_code(material_code)
    if not code or (not so_id and not (so_no or "").strip()):
        return False, 0.0, 0.0
    conds = []
    if so_id:
        conds.append(ProductionOrder.source_so_id == int(so_id))
    if (so_no or "").strip():
        conds.append(ProductionOrder.source_so_no == so_no.strip())
    mos = (
        db.query(ProductionOrder)
        .filter(or_(*conds), ProductionOrder.status != "void")
        .all()
    )
    if not mos:
        # 无加工单时不自作主张清锁
        return False, 0.0, 0.0
    need_sum = 0.0
    issued_sum = 0.0
    for mo in mos:
        req = _required_map(db, mo) or {}
        net = _net_issued_map(db, mo) if req else {}
        need = float(req.get(code) or 0)
        if need <= 1e-9:
            continue
        need_sum = round(need_sum + need, 4)
        issued_sum = round(issued_sum + float(net.get(code) or 0), 4)
    if need_sum <= 1e-9:
        return False, need_sum, issued_sum
    return issued_sum + 1e-9 >= need_sum, need_sum, issued_sum


def reconcile(db: Session, *, apply: bool, limit: int) -> dict:
    q = (
        db.query(SoMaterialLockLine, SoMaterialLock)
        .join(SoMaterialLock, SoMaterialLock.id == SoMaterialLockLine.lock_id)
        .filter(
            SoMaterialLock.status == "posted",
            SoMaterialLockLine.qty > 1e-9,
        )
        .order_by(SoMaterialLockLine.qty.desc(), SoMaterialLockLine.id.asc())
    )
    rows = q.limit(max(1, int(limit or 500))).all()
    candidates: list[dict] = []
    cleared = 0
    skipped = 0
    locked_delta = 0.0

    for ln, lock in rows:
        if (ln.movement_ref or "").strip():
            skipped += 1
            continue
        if not is_soft_material_lock(db, lock):
            skipped += 1
            continue
        code = (ln.material_code or "").strip()
        so_id = int(lock.so_id or 0)
        ok, need, issued = _so_material_fully_issued(
            db, so_id, code, so_no=(lock.so_no or "").strip()
        )
        hold = round(float(ln.qty or 0), 4)
        item = {
            "lock_no": lock.lock_no,
            "so_no": lock.so_no,
            "so_id": so_id,
            "line_id": ln.id,
            "material_id": ln.material_id,
            "material_code": code,
            "hold_qty": hold,
            "need": need,
            "issued": issued,
            "fully_issued": ok,
        }
        if not ok:
            skipped += 1
            item["action"] = "skip_not_fully_issued"
            candidates.append(item)
            continue
        item["action"] = "clear" if apply else "would_clear"
        candidates.append(item)
        if not apply:
            continue
        ln.qty = 0.0
        tag = f" | cleared_stale_hold {datetime.utcnow().isoformat()}Z was={hold}"
        ln.remark = ((ln.remark or "") + tag)[:512]
        mid = int(ln.material_id or 0)
        if mid > 0:
            mat = db.query(WarehouseMaterial).filter(WarehouseMaterial.id == mid).first()
            if mat:
                before = float(mat.locked_qty or 0)
                mat.locked_qty = round(max(0.0, before - hold), 4)
                locked_delta = round(locked_delta + (before - float(mat.locked_qty)), 4)
        cleared += 1

    # 第二遍：仓库 locked_qty 高于全部 posted soft hold 之和时压齐（orphan）
    orphan_fixed = 0
    if apply:
        from sqlalchemy import text

        orphans = db.execute(
            text(
                """
                SELECT m.id,
                       COALESCE(m.locked_qty, 0) AS locked_qty,
                       COALESCE((
                         SELECT SUM(ln.qty)
                         FROM so_material_lock_lines ln
                         JOIN so_material_locks l ON l.id = ln.lock_id
                         WHERE l.status = 'posted'
                           AND COALESCE(ln.movement_ref, '') = ''
                           AND ln.material_id = m.id
                           AND COALESCE(ln.qty, 0) > 0
                       ), 0) AS hold_sum
                FROM warehouse_materials m
                WHERE COALESCE(m.locked_qty, 0) > 0.0001
                """
            )
        ).fetchall()
        for mid, locked, hold_sum in orphans:
            locked_f = float(locked or 0)
            hold_f = float(hold_sum or 0)
            if locked_f <= hold_f + 1e-6:
                continue
            mat = db.query(WarehouseMaterial).filter(WarehouseMaterial.id == int(mid)).first()
            if not mat:
                continue
            mat.locked_qty = round(max(0.0, hold_f), 4)
            orphan_fixed += 1
            locked_delta = round(locked_delta + (locked_f - hold_f), 4)

    if apply and (cleared or orphan_fixed):
        clear_mc_kitting_cache()
        invalidate_pick_status_cache()
        db.flush()

    return {
        "scanned": len(rows),
        "cleared_lines": cleared,
        "orphan_locked_fixed": orphan_fixed,
        "skipped": skipped,
        "locked_qty_released": locked_delta,
        "apply": apply,
        "samples": candidates[:40],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真正写库；默认 dry-run")
    ap.add_argument("--limit", type=int, default=500, help="最多扫描多少条 qty>0 的锁行")
    args = ap.parse_args()
    db = SessionLocal()
    try:
        result = reconcile(db, apply=bool(args.apply), limit=int(args.limit or 500))
        if args.apply:
            db.commit()
        else:
            db.rollback()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
