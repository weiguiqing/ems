"""加工单进度卡点落库：列表只读，事件回写。"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from models import ProductionOrder

logger = logging.getLogger(__name__)

# AOI 等高频写入：同采购单短时内合并回写，避免每板都跑 progress_for_mo
_debounce_lock = threading.Lock()
_debounce_at: dict[str, float] = {}
_DEBOUNCE_SEC = 5.0


def _slot_from_mo(mo: ProductionOrder) -> dict[str, Any]:
    from mo_fusion_service import enrich_stuck_slot

    return enrich_stuck_slot(
        mo,
        mo.stuck_label or "",
        mo.stuck_path or "",
        station=mo.stuck_station or "",
    )


def compute_stuck_fields(
    db: Session,
    mo: ProductionOrder,
    *,
    count_maps: dict[str, dict] | None = None,
) -> tuple[str, str, str]:
    """现算卡点，返回 (label, path, station)。

    领料未齐但工序已有水位时，进度跟工序（与生产状态同步），不再死卡「领料」。
    """
    from board_progress import (
        _mo_fg_path,
        progress_for_mo,
    )

    info = progress_for_mo(db, mo, count_maps=count_maps)
    if info.get("stuck_label"):
        return (
            str(info.get("stuck_label") or ""),
            str(info.get("path") or ""),
            str(info.get("stuck_station") or ""),
        )

    label = info.get("pick_satisfied_label") or "线边已够"
    path = info.get("path") or _mo_fg_path(mo, db)
    station = ""
    if label in ("线边已够", "已领齐", "已领") and info.get("steps"):
        nxt = next(
            (
                s
                for s in (info.get("steps") or [])
                if (s.get("state") == "current" and s.get("station"))
            ),
            None,
        )
        if nxt:
            label = nxt.get("label") or label
            path = nxt.get("path") or path
            station = nxt.get("station") or ""
    if not path:
        label, path = "可入库", _mo_fg_path(mo, db)
    return str(label or ""), str(path or ""), str(station or "")


def refresh_mo_stuck(
    db: Session,
    mo: ProductionOrder | None,
    *,
    count_maps: dict[str, dict] | None = None,
) -> dict[str, Any] | None:
    """现算并写回加工单卡点字段（不 commit）。"""
    if mo is None or not getattr(mo, "id", None):
        return None
    if (mo.status or "") in ("void", "draft"):
        return None
    try:
        label, path, station = compute_stuck_fields(db, mo, count_maps=count_maps)
    except Exception:
        logger.exception("refresh_mo_stuck compute failed mo=%s", getattr(mo, "mo_no", ""))
        return None
    mo.stuck_label = (label or "")[:64]
    mo.stuck_path = (path or "")[:512]
    mo.stuck_station = (station or "")[:32]
    mo.stuck_updated_at = datetime.utcnow()
    try:
        mo.updated_at = datetime.utcnow()
    except Exception:
        pass
    return _slot_from_mo(mo)


def refresh_stuck_for_purchase(
    db: Session,
    purchase_no: str,
    *,
    model_code: str = "",
    mo: ProductionOrder | None = None,
    debounce: bool = False,
) -> int:
    """按采购单（可选料号）回写在制加工单卡点。返回更新张数。"""
    pn = (purchase_no or "").strip()
    if mo is not None:
        refresh_mo_stuck(db, mo)
        return 1
    if not pn:
        return 0
    if debounce:
        key = f"{pn}|{(model_code or '').strip()}"
        now = time.monotonic()
        with _debounce_lock:
            last = _debounce_at.get(key, 0.0)
            if now - last < _DEBOUNCE_SEC:
                return 0
            _debounce_at[key] = now

    from engineering_service import normalize_code

    mk = normalize_code(model_code)
    q = db.query(ProductionOrder).filter(
        ~ProductionOrder.status.in_(["void", "draft", "fg_done", "closed"]),
        ProductionOrder.source_so_no == pn,
    )
    if mk:
        q = q.filter(ProductionOrder.material_code == mk)
    mos = q.order_by(ProductionOrder.id.desc()).limit(20).all()
    # 兼容 source_so_no 空、用 so 外链的情况：再按 so 外部单号兜底
    if not mos:
        from models import ErpSalesOrder

        so = (
            db.query(ErpSalesOrder)
            .filter(
                (ErpSalesOrder.external_po_no == pn) | (ErpSalesOrder.so_no == pn)
            )
            .first()
        )
        if so:
            q2 = db.query(ProductionOrder).filter(
                ~ProductionOrder.status.in_(["void", "draft", "fg_done", "closed"]),
                ProductionOrder.source_so_id == int(so.id),
            )
            if mk:
                q2 = q2.filter(ProductionOrder.material_code == mk)
            mos = q2.order_by(ProductionOrder.id.desc()).limit(20).all()

    n = 0
    # 同料号只刷最新一张
    seen: set[str] = set()
    for row in mos:
        mat = normalize_code(row.material_code)
        if mat in seen:
            continue
        seen.add(mat)
        if refresh_mo_stuck(db, row):
            n += 1
    return n


def refresh_stuck_for_mo_id(db: Session, mo_id: int | None) -> bool:
    if not mo_id:
        return False
    mo = db.get(ProductionOrder, int(mo_id))
    return bool(refresh_mo_stuck(db, mo))


def backfill_stuck_snapshots(db: Session, *, limit: int = 2000) -> dict[str, int]:
    """历史在制单回填卡点。"""
    mos = (
        db.query(ProductionOrder)
        .filter(~ProductionOrder.status.in_(["void", "draft"]))
        .order_by(ProductionOrder.id.desc())
        .limit(max(1, int(limit or 2000)))
        .all()
    )
    filled = 0
    skipped = 0
    for mo in mos:
        if (mo.stuck_label or "").strip() and mo.stuck_updated_at:
            skipped += 1
            continue
        if refresh_mo_stuck(db, mo):
            filled += 1
    return {"scanned": len(mos), "filled": filled, "skipped": skipped}


def safe_touch_stuck(
    db: Session,
    *,
    mo: ProductionOrder | None = None,
    mo_id: int | None = None,
    purchase_no: str = "",
    model_code: str = "",
    debounce: bool = False,
) -> None:
    """事件钩子：失败不影响主流程。顺带回写工序数量快照（独立吞错）。"""
    pn = (purchase_no or "").strip()
    mk = (model_code or "").strip()
    try:
        if mo is not None:
            refresh_mo_stuck(db, mo)
            pn = pn or (getattr(mo, "source_so_no", None) or "").strip()
            mk = mk or (getattr(mo, "material_code", None) or "").strip()
        elif mo_id:
            refresh_stuck_for_mo_id(db, mo_id)
            if not pn or not mk:
                mo2 = db.get(ProductionOrder, int(mo_id))
                if mo2 is not None:
                    pn = pn or (getattr(mo2, "source_so_no", None) or "").strip()
                    mk = mk or (getattr(mo2, "material_code", None) or "").strip()
        else:
            refresh_stuck_for_purchase(
                db, purchase_no, model_code=model_code, debounce=debounce
            )
    except Exception:
        logger.exception(
            "safe_touch_stuck failed pn=%s mo_id=%s", purchase_no, mo_id
        )
    # 工序数量快照：后台线程 + 独立会话，绝不延长扫码/推送返回
    if pn:
        _spawn_station_snap_refresh(pn, mk)


def _spawn_station_snap_refresh(purchase_no: str, model_code: str = "") -> None:
    pn = (purchase_no or "").strip()
    if not pn:
        return

    def _run() -> None:
        try:
            from database import SessionLocal
            from station_snapshot_service import safe_touch_station_snap

            db2 = SessionLocal()
            try:
                safe_touch_station_snap(
                    db2,
                    purchase_no=pn,
                    model_code=(model_code or "").strip(),
                    debounce=True,
                )
                db2.commit()
            except Exception:
                db2.rollback()
                logger.exception(
                    "async station snap failed pn=%s", pn
                )
            finally:
                db2.close()
        except Exception:
            logger.exception("async station snap bootstrap failed pn=%s", pn)

    try:
        threading.Thread(
            target=_run, name=f"station-snap:{pn[:24]}", daemon=True
        ).start()
    except Exception:
        logger.exception("spawn station snap thread failed pn=%s", pn)
