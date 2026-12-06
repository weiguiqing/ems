"""PMC 生产指挥台：全单池 + 线体排程 + 下达 + 日达成率。"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Any, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from models import (
    ErpSalesOrder,
    ErpSalesOrderLine,
    PmcScheduleTask,
    ProcessScanRecord,
    ProductionOrder,
    ProductionPlan,
    ProductionPlanLine,
)
from mrs_master_service import find_line
from production_service import create_mo_from_plan

TZ = ZoneInfo("Asia/Shanghai")

_EMPTY_KIT = {
    "mc_kit_status": "",
    "mc_kit_status_label": "未运算",
    "shortage_count": 0,
    "material_lock_status": "none",
    "material_lock_status_label": "未锁",
    "material_lock_no": "",
    "material_lock_id": None,
    "locked": False,
}


def _kit_to_material_status(kit_st: str) -> str:
    st = (kit_st or "").strip().lower()
    if st == "ready":
        return "ready"
    if st == "partial":
        return "partial"
    if st in ("shortage", "short", "unbound"):
        return "shortage"
    return "unknown"


def _num_or_none(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _clean_uph(v: Any) -> float | None:
    """标产展示：去掉 Excel 公式浮点尾巴；接近整数则取整。"""
    n = _num_or_none(v)
    if n is None:
        return None
    r1 = round(n, 1)
    if abs(r1 - round(r1)) < 1e-9:
        return float(int(round(r1)))
    return r1


def suggest_std_uph_for_material(
    db: Session,
    *,
    material_code: str,
    customer_code: str = "",
) -> dict[str, Any]:
    """带出标产：优先工程标准工时（仅 DIP）；其次指挥台历史；再次旧排产板。同客户优先。"""
    from engineering_service import normalize_code

    code = normalize_code(material_code)
    cust = (customer_code or "").strip().upper()
    empty = {
        "material_code": code,
        "smt_std_uph": None,
        "smt_std_uph_t": None,
        "smt_std_uph_b": None,
        "dip_std_uph": None,
        "assy_std_uph": None,
        "total_heads": None,
        "smt_line_no": "",
        "dip_line_no": "",
        "source": "",
    }
    if not code:
        return empty

    out = dict(empty)
    source_bits: list[str] = []

    # 1) 工程标准工时：产能表是插件/后焊段 → 只带 DIP 标产 + 人数，不填 SMT
    try:
        from std_work_hour_service import lookup_for_pmc

        std = lookup_for_pmc(db, material_code=code, customer_code=cust)
        upc = _clean_uph(std.get("upc_per_hour"))
        heads = _num_or_none(std.get("total_heads"))
        if upc is not None:
            out["dip_std_uph"] = upc
            if heads is not None:
                # 人数取整展示
                out["total_heads"] = float(int(round(heads)))
            ln = str(std.get("line_body") or "").strip()
            if ln:
                out["dip_line_no"] = ln
            source_bits.append("eng_std_work_hour")
    except Exception:
        pass

    def _norm_mat(v: Any) -> str:
        return normalize_code(v)

    def _pick_stage(stage: str) -> PmcScheduleTask | None:
        q = (
            db.query(PmcScheduleTask)
            .filter(
                PmcScheduleTask.stage == stage,
                or_(
                    PmcScheduleTask.std_uph.isnot(None),
                    PmcScheduleTask.std_uph_t.isnot(None),
                    PmcScheduleTask.std_uph_b.isnot(None),
                ),
            )
            .order_by(PmcScheduleTask.id.desc())
            .limit(200)
        )
        rows = [r for r in q.all() if _norm_mat(r.material_code) == code]
        if not rows:
            return None
        if cust:
            for r in rows:
                if (r.customer_code or "").strip().upper() == cust:
                    return r
        return rows[0]

    smt = _pick_stage("smt")
    dip = _pick_stage("dip")

    # 2) 指挥台历史：仅补空；SMT T/B 历史可覆盖单值 T（更精确）
    if smt is not None:
        t = _num_or_none(getattr(smt, "std_uph_t", None))
        b = _num_or_none(getattr(smt, "std_uph_b", None))
        u = _num_or_none(smt.std_uph)
        if t is None and b is None and u is not None:
            t = u
        if t is not None or b is not None:
            if out["smt_std_uph_t"] is None and t is not None:
                out["smt_std_uph_t"] = t
            if out["smt_std_uph_b"] is None and b is not None:
                out["smt_std_uph_b"] = b
            out["smt_std_uph"] = effective_std_uph(
                std_uph_t=out["smt_std_uph_t"],
                std_uph_b=out["smt_std_uph_b"],
                std_uph=out.get("smt_std_uph"),
            )
            source_bits.append("pmc_smt")
        if not out["smt_line_no"]:
            out["smt_line_no"] = (smt.line_no or "").strip()

    if dip is not None:
        du = _num_or_none(dip.std_uph)
        if out["dip_std_uph"] is None and du is not None:
            out["dip_std_uph"] = du
            source_bits.append("pmc_dip")
        if not out["dip_line_no"]:
            out["dip_line_no"] = (dip.line_no or "").strip()

    # 3) 旧排产板兜底
    if out["smt_std_uph_t"] is None and out["dip_std_uph"] is None:
        try:
            from models import ProductionSchedule

            legacy = (
                db.query(ProductionSchedule)
                .filter(
                    ProductionSchedule.std_uph.isnot(None),
                    ProductionSchedule.std_uph > 0,
                )
                .order_by(ProductionSchedule.id.desc())
                .limit(300)
                .all()
            )
            hit_smt = next(
                (
                    r
                    for r in legacy
                    if _norm_mat(r.model_code) == code
                    and (r.line_type or "").strip().lower() in ("smt", "贴片", "")
                ),
                None,
            )
            hit_dip = next(
                (
                    r
                    for r in legacy
                    if _norm_mat(r.model_code) == code
                    and (r.line_type or "").strip().lower() in ("dip", "插件")
                ),
                None,
            )
            if hit_smt is None and hit_dip is None:
                hit_any = next((r for r in legacy if _norm_mat(r.model_code) == code), None)
                if hit_any is not None:
                    lt = (hit_any.line_type or "").strip().lower()
                    if lt in ("dip", "插件"):
                        hit_dip = hit_any
                    else:
                        hit_smt = hit_any
            if hit_smt is not None:
                u = _num_or_none(hit_smt.std_uph)
                out["smt_std_uph_t"] = u
                out["smt_std_uph"] = u
                out["smt_line_no"] = (hit_smt.line_name or hit_smt.line_key or "").strip()
                source_bits.append("legacy_smt")
            if hit_dip is not None:
                out["dip_std_uph"] = _num_or_none(hit_dip.std_uph)
                out["dip_line_no"] = (hit_dip.line_name or hit_dip.line_key or "").strip()
                source_bits.append("legacy_dip")
        except Exception:
            pass

    out["source"] = "+".join(source_bits)
    return out


def effective_std_uph(
    *,
    std_uph_t: float | None = None,
    std_uph_b: float | None = None,
    std_uph: float | None = None,
) -> float | None:
    """SMT 双面 → 整板有效标产；双面都填时按串联工时调和：1/(1/T+1/B)。"""
    t = _num_or_none(std_uph_t)
    b = _num_or_none(std_uph_b)
    if t and b:
        return round(1.0 / (1.0 / t + 1.0 / b), 2)
    if t:
        return t
    if b:
        return b
    return _num_or_none(std_uph)


def _kit_fields_from_info(info: dict | None) -> dict:
    if not info:
        return dict(_EMPTY_KIT)
    locked = (info.get("material_lock_status") or "") == "posted"
    kit_st = str(info.get("mc_kit_status") or "").strip().lower()
    label = (info.get("mc_kit_status_label") or "").strip()
    # 欠料醒目标签：统一用短文案，便于看板一眼识别
    if kit_st in ("shortage", "short"):
        label = "欠料"
    elif kit_st == "partial":
        label = label if label in ("部分齐", "欠料") else "部分齐"
    elif not label:
        label = "齐套" if locked else "未运算"
    return {
        "mc_kit_status": info.get("mc_kit_status") or "",
        "mc_kit_status_label": label,
        "shortage_count": int(info.get("shortage_count") or 0),
        "material_lock_status": info.get("material_lock_status") or ("posted" if locked else "none"),
        "material_lock_status_label": info.get("material_lock_status_label")
        or ("已锁料" if locked else "未锁"),
        "material_lock_no": info.get("material_lock_no") or "",
        "material_lock_id": info.get("material_lock_id"),
        "locked": locked,
        "kit_shortage": kit_st in ("partial", "shortage", "short")
        or int(info.get("shortage_count") or 0) > 0,
    }


def _attach_kit_lock(db: Session, items: list[dict], *, line_key: str = "so_line_id") -> None:
    """就地写入齐套/锁料字段（按销售订单行）。"""
    if not items:
        return
    so_ids = sorted(
        {
            int(it["so_id"])
            for it in items
            if it.get("so_id")
        }
    )
    by_line: dict[int, dict] = {}
    if so_ids:
        from mc_kitting_lock import mc_kit_column_status_by_line

        by_line = mc_kit_column_status_by_line(db, so_ids)
    for it in items:
        lid = int(it.get(line_key) or 0)
        fields = _kit_fields_from_info(by_line.get(lid) if lid else None)
        it.update(fields)
        # 已锁则用齐套结论覆盖看板「齐料」展示
        if fields["locked"] and fields.get("mc_kit_status"):
            it["material_status"] = _kit_to_material_status(str(fields["mc_kit_status"]))


_MO_RELEASED_STATUSES = frozenset(
    {"released", "issuing", "in_process", "qa", "fg_done", "closed"}
)
_TASK_RELEASED_STATUSES = frozenset({"released", "running", "done"})


def _attach_release_info(db: Session, items: list[dict]) -> None:
    """待排池：是否已下达 + 计划号（优先排产计划号，否则加工单号）。"""
    if not items:
        return
    for it in items:
        it.setdefault("released", False)
        it.setdefault("plan_no", "")
        it.setdefault("mo_id", None)
        it.setdefault("mo_no", "")

    line_ids = sorted({int(it["so_line_id"]) for it in items if it.get("so_line_id")})
    so_ids = sorted({int(it["so_id"]) for it in items if it.get("so_id")})
    if not line_ids and not so_ids:
        return

    by_line: dict[int, dict] = {}
    mo_ids: set[int] = set()
    if line_ids:
        for t in (
            db.query(PmcScheduleTask)
            .filter(
                PmcScheduleTask.so_line_id.in_(line_ids),
                PmcScheduleTask.mo_id.isnot(None),
            )
            .all()
        ):
            lid = int(t.so_line_id or 0)
            if not lid:
                continue
            released = (t.status or "") in _TASK_RELEASED_STATUSES or bool(t.mo_id)
            cur = by_line.get(lid)
            if cur and cur.get("released") and not released:
                continue
            mid = int(t.mo_id) if t.mo_id else None
            if mid:
                mo_ids.add(mid)
            by_line[lid] = {
                "released": released,
                "mo_id": mid,
                "mo_no": (t.mo_no or "").strip(),
                "plan_no": (t.mo_no or "").strip(),
            }

    by_so_mat: dict[tuple[int, str], dict] = {}
    mo_by_id: dict[int, ProductionOrder] = {}
    if so_ids:
        for mo in (
            db.query(ProductionOrder)
            .filter(
                ProductionOrder.source_so_id.in_(so_ids),
                ProductionOrder.status != "void",
            )
            .all()
        ):
            mo_by_id[int(mo.id)] = mo
            sid = int(mo.source_so_id or 0)
            code = (mo.material_code or "").strip()
            if not sid or not code:
                continue
            key = (sid, code)
            st = (mo.status or "").strip()
            released = st in _MO_RELEASED_STATUSES
            plan_no = (mo.source_plan_no or "").strip() or (mo.mo_no or "").strip()
            cur = by_so_mat.get(key)
            if cur and cur.get("released") and not released:
                continue
            by_so_mat[key] = {
                "released": released,
                "mo_id": mo.id,
                "mo_no": (mo.mo_no or "").strip(),
                "plan_no": plan_no,
            }

    missing = [mid for mid in mo_ids if mid not in mo_by_id]
    if missing:
        for mo in db.query(ProductionOrder).filter(ProductionOrder.id.in_(missing)).all():
            mo_by_id[int(mo.id)] = mo

    for it in items:
        lid = int(it.get("so_line_id") or 0)
        sid = int(it.get("so_id") or 0)
        code = (it.get("material_code") or "").strip()
        hit = by_line.get(lid) if lid else None
        alt = by_so_mat.get((sid, code)) if sid and code else None
        if not hit:
            hit = alt
        elif alt:
            if alt.get("released") and not hit.get("released"):
                hit = alt
            elif not hit.get("plan_no"):
                hit = {
                    **hit,
                    "mo_no": hit.get("mo_no") or alt.get("mo_no") or "",
                    "plan_no": alt.get("plan_no") or hit.get("mo_no") or "",
                    "released": bool(hit.get("released") or alt.get("released")),
                    "mo_id": hit.get("mo_id") or alt.get("mo_id"),
                }
        if not hit:
            continue
        mid = hit.get("mo_id")
        mo = mo_by_id.get(int(mid)) if mid else None
        if mo:
            plan_no = (mo.source_plan_no or "").strip() or (mo.mo_no or "").strip()
            hit = {
                **hit,
                "mo_no": (mo.mo_no or "").strip() or hit.get("mo_no") or "",
                "plan_no": plan_no or hit.get("plan_no") or "",
                "released": bool(
                    hit.get("released") or ((mo.status or "").strip() in _MO_RELEASED_STATUSES)
                ),
            }
        it["released"] = bool(hit.get("released"))
        it["mo_id"] = hit.get("mo_id")
        it["mo_no"] = hit.get("mo_no") or ""
        it["plan_no"] = hit.get("plan_no") or hit.get("mo_no") or ""


def line_lock_info(db: Session, so_id: int | None, so_line_id: int | None) -> dict:
    if not so_id or not so_line_id:
        return dict(_EMPTY_KIT)
    from mc_kitting_lock import mc_kit_column_status_by_line

    by_line = mc_kit_column_status_by_line(db, [int(so_id)])
    return _kit_fields_from_info(by_line.get(int(so_line_id)))


def ensure_so_line_locked(db: Session, *, so_id: int, so_line_id: int, operator: str) -> dict:
    """机型行未锁则软锁占库；已锁则刷新齐套快照后再返回（下达前自动再运算）。"""
    from fastapi import HTTPException

    from mc_kitting_lock import lock_and_deduct_so_materials, refresh_kit_locks_after_inbound

    cur = line_lock_info(db, so_id, so_line_id)
    if cur.get("locked"):
        try:
            refresh_kit_locks_after_inbound(
                db,
                so_ids=[int(so_id)],
                operator=(operator or "").strip() or "下达运算",
            )
            cur = line_lock_info(db, so_id, so_line_id)
        except Exception:
            pass
        return {
            "already_locked": True,
            "lock_no": cur.get("material_lock_no") or "",
            "lock_id": cur.get("material_lock_id"),
            "partial": (cur.get("mc_kit_status") or "") in ("partial", "shortage", "short")
            or int(cur.get("shortage_count") or 0) > 0,
            "mc_kit_status": cur.get("mc_kit_status") or "",
            "mc_kit_status_label": cur.get("mc_kit_status_label") or "",
            "shortage_count": cur.get("shortage_count") or 0,
            "status_label": cur.get("material_lock_status_label") or "已锁料",
        }
    try:
        result = lock_and_deduct_so_materials(
            db,
            int(so_id),
            operator,
            so_line_ids=[int(so_line_id)],
            line_priority=[int(so_line_id)],
        )
    except HTTPException as exc:
        detail = exc.detail
        raise ValueError(detail if isinstance(detail, str) else str(detail)) from exc
    return {
        "already_locked": False,
        "lock_no": result.get("lock_no") or "",
        "lock_id": result.get("lock_id"),
        "partial": bool(result.get("partial")),
        "mc_kit_status": result.get("mc_kit_status") or "",
        "mc_kit_status_label": result.get("mc_kit_status_label") or "",
        "shortage_count": int(result.get("shortage_count") or result.get("short_count") or 0),
        "status_label": result.get("status_label") or "已锁料",
        "short_items": result.get("short_items") or [],
    }


def lock_so_line(db: Session, *, so_id: int, so_line_id: int, operator: str) -> dict:
    return ensure_so_line_locked(db, so_id=so_id, so_line_id=so_line_id, operator=operator)


def unlock_so_line(db: Session, *, so_id: int, so_line_id: int, operator: str) -> dict:
    from fastapi import HTTPException

    from mc_kitting_lock import unlock_and_restore_so_materials

    try:
        return unlock_and_restore_so_materials(
            db,
            int(so_id),
            operator,
            so_line_ids=[int(so_line_id)],
        )
    except HTTPException as exc:
        detail = exc.detail
        raise ValueError(detail if isinstance(detail, str) else str(detail)) from exc


def _looks_garbled(text: str) -> bool:
    """PowerShell/错误编码常把中文写成 ?。"""
    s = (text or "").strip()
    if not s:
        return True
    return "?" in s or "\ufffd" in s


def _resolve_line_name(line_no: str, line_name: str = "") -> tuple[str, str]:
    """用线体主数据纠正编号/名称；名称乱码时回退正式名。"""
    no = (line_no or "").strip()
    name = (line_name or "").strip()
    hit = find_line(no) if no else None
    if hit:
        no = (hit.get("line_no") or no).strip() or no
        official = (hit.get("line_name") or "").strip()
        if official and (_looks_garbled(name) or not name):
            name = official
        elif not name:
            name = no
    elif _looks_garbled(name):
        name = no
    elif not name:
        name = no
    return no, name

PRODUCIBLE_SO_STATUSES = ("confirmed", "planning", "executing", "partial_shipped")
STAGES = ("smt", "dip", "test", "coating", "assy")

TASK_STATUS_LABELS = {
    "pool": "待排",
    "scheduled": "已排",
    "released": "已下达",
    "running": "生产中",
    "done": "完工",
    "hold": "暂停",
}

STAGE_LABELS = {
    "smt": "SMT",
    "dip": "DIP",
    "test": "测试",
    "coating": "三防",
    "assy": "组装",
}


def _today() -> str:
    return datetime.now(TZ).date().isoformat()


def _day_range(day: str) -> tuple[datetime, datetime]:
    d = date.fromisoformat((day or _today())[:10])
    start = datetime(d.year, d.month, d.day, tzinfo=TZ).astimezone(TZ).replace(tzinfo=None)
    # store naive local for DB comparisons if scanned_at is naive local; else use UTC
    # ProcessScanRecord typically uses naive server local — use China day window as naive
    start_naive = datetime(d.year, d.month, d.day)
    end_naive = start_naive + timedelta(days=1)
    return start_naive, end_naive


def parse_day_qty(raw: str | None) -> dict[str, float]:
    text = (raw or "").strip()
    if not text.startswith("{"):
        return {}
    try:
        data = json.loads(text)
    except Exception:
        return {}
    out: dict[str, float] = {}
    if not isinstance(data, dict):
        return out
    for k, v in data.items():
        key = str(k).strip()
        try:
            n = float(v)
        except (TypeError, ValueError):
            continue
        if key and n > 0:
            out[key] = n
    return out


def encode_day_qty(day_qty: dict[str, Any] | None) -> str:
    cleaned: dict[str, float] = {}
    for k, v in (day_qty or {}).items():
        key = str(k or "").strip()
        try:
            n = float(v)
        except (TypeError, ValueError):
            continue
        if key and n > 0:
            cleaned[key] = n
    return json.dumps(cleaned, ensure_ascii=False, sort_keys=True) if cleaned else ""


def _process_text(line: ErpSalesOrderLine, so: ErpSalesOrder) -> str:
    raw = (line.major_process_json or "").strip()
    if raw.startswith("["):
        try:
            arr = json.loads(raw)
            if isinstance(arr, list) and arr:
                return "（" + "-".join(str(x) for x in arr) + "）"
        except Exception:
            pass
    eng = (getattr(so, "eng_process_json", None) or "").strip()
    if eng.startswith("["):
        try:
            arr = json.loads(eng)
            if isinstance(arr, list) and arr:
                return "（" + "-".join(str(x) for x in arr) + "）"
        except Exception:
            pass
    return "（SMT-DIP-测试-三防）"


def _task_to_dict(row: PmcScheduleTask, *, actual_today: float = 0, plan_today: float = 0) -> dict:
    day_qty = parse_day_qty(row.day_qty_json)
    plan_sum = round(sum(day_qty.values()), 4)
    rate = None
    if plan_today > 0:
        rate = round(actual_today / plan_today * 100, 1)
    line_no, line_name = _resolve_line_name(row.line_no or "", row.line_name or "")
    return {
        "id": row.id,
        "status": row.status,
        "status_label": TASK_STATUS_LABELS.get(row.status, row.status),
        "stage": row.stage,
        "stage_label": STAGE_LABELS.get(row.stage, row.stage),
        "sort_order": row.sort_order,
        "so_id": row.so_id,
        "so_line_id": row.so_line_id,
        "so_no": row.so_no,
        "external_po_no": row.external_po_no,
        "customer_code": row.customer_code,
        "customer_name": row.customer_name,
        "material_code": row.material_code,
        "material_name": row.material_name,
        "process_text": row.process_text,
        "order_qty": row.order_qty or 0,
        "due_date": row.due_date or "",
        "pick_date": row.pick_date or "",
        "line_no": line_no,
        "line_name": line_name,
        "std_uph": row.std_uph,
        "std_uph_t": getattr(row, "std_uph_t", None),
        "std_uph_b": getattr(row, "std_uph_b", None),
        "hourly_plan": round(float(row.std_uph or 0), 2) if row.std_uph else None,
        "dispatch_ok": row.dispatch_ok or "",
        "material_status": row.material_status or "unknown",
        "day_qty": day_qty,
        "day_qty_sum": plan_sum,
        "plan_today": plan_today,
        "actual_today": actual_today,
        "achieve_rate": rate,
        "mo_id": row.mo_id,
        "mo_no": row.mo_no or "",
        "remark": row.remark or "",
        "updated_by": row.updated_by or "",
        "updated_at": row.updated_at,
    }


def _purchase_keys(task: PmcScheduleTask) -> set[str]:
    keys = set()
    for v in (task.so_no, task.external_po_no):
        s = (v or "").strip()
        if s:
            keys.add(s)
    return keys


def _actuals_map(
    db: Session,
    day: str,
    keys: list[tuple[str, str]],
) -> dict[tuple[str, str], float]:
    """(purchase_no, model_code) → 当日过站条数。"""
    if not keys:
        return {}
    pns = sorted({p for p, _ in keys if p})
    if not pns:
        return {}
    start, end = _day_range(day)
    rows = (
        db.query(ProcessScanRecord.purchase_no, ProcessScanRecord.model_code)
        .filter(
            ProcessScanRecord.purchase_no.in_(pns),
            ProcessScanRecord.scanned_at >= start,
            ProcessScanRecord.scanned_at < end,
        )
        .all()
    )
    out: dict[tuple[str, str], float] = {}
    want = {(p, (m or "").strip()) for p, m in keys}
    for pn, mc in rows:
        key = ((pn or "").strip(), (mc or "").strip())
        if key not in want and (key[0], "") not in {(p, "") for p, _ in want}:
            # still count if purchase matches and model empty on either side
            matched = False
            for wp, wm in want:
                if wp == key[0] and (not wm or not key[1] or wm == key[1]):
                    matched = True
                    key = (wp, wm or key[1])
                    break
            if not matched:
                continue
        out[key] = out.get(key, 0) + 1
    return out


def list_pool(db: Session, *, q: str = "", limit: int = 500) -> list[dict]:
    """待排：可生产销售单行，且该行尚未挂 SMT 或 DIP 任一线（或无任务）。

    纯插件只挂 DIP、纯贴片只挂 SMT，都算出池。
    仅 status∈PRODUCIBLE（工程确认及以后）；库管王同步的 pending_eng 不得入池。
    分批工程确认时只收已核行。
    """
    from sales_service import eng_confirmed_line_id_set

    q = (q or "").strip()
    query = (
        db.query(ErpSalesOrderLine, ErpSalesOrder)
        .join(ErpSalesOrder, ErpSalesOrder.id == ErpSalesOrderLine.so_id)
        .filter(ErpSalesOrder.status.in_(PRODUCIBLE_SO_STATUSES))
        .filter(ErpSalesOrderLine.qty > 0)
    )
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(
                ErpSalesOrder.so_no.ilike(like),
                ErpSalesOrder.external_po_no.ilike(like),
                ErpSalesOrder.customer_code.ilike(like),
                ErpSalesOrder.customer_name.ilike(like),
                ErpSalesOrderLine.material_code.ilike(like),
                ErpSalesOrderLine.material_name.ilike(like),
                ErpSalesOrderLine.customer_wo_no.ilike(like),
                ErpSalesOrderLine.remark.ilike(like),
            )
        )
    rows = query.order_by(ErpSalesOrder.delivery_date.asc(), ErpSalesOrder.id.desc()).limit(limit * 3).all()

    # 已挂 SMT 或 DIP 任一线，算出池（支持纯插件 / 纯贴片）
    scheduled_line_ids = {
        int(r[0])
        for r in db.query(PmcScheduleTask.so_line_id)
        .filter(
            PmcScheduleTask.so_line_id.isnot(None),
            PmcScheduleTask.stage.in_(("smt", "dip")),
            PmcScheduleTask.status.in_(("scheduled", "released", "running", "done", "hold")),
            PmcScheduleTask.line_no != "",
        )
        .all()
        if r[0]
    }

    out: list[dict] = []
    eng_line_cache: dict[int, set[int] | None] = {}
    for line, so in rows:
        if int(line.id) in scheduled_line_ids:
            continue
        sid = int(so.id)
        if sid not in eng_line_cache:
            eng_line_cache[sid] = eng_confirmed_line_id_set(so)
        conf_ids = eng_line_cache[sid]
        if conf_ids is not None and int(line.id) not in conf_ids:
            continue
        due = (line.due_date or "").strip() or (so.delivery_date or "").strip()
        from sales_service import resolve_customer_wo_no

        out.append(
            {
                "so_id": so.id,
                "so_line_id": line.id,
                "so_no": so.so_no,
                "external_po_no": so.external_po_no or "",
                "customer_wo_no": resolve_customer_wo_no(
                    customer_wo_no=getattr(line, "customer_wo_no", None),
                    remark=line.remark or "",
                ),
                "customer_code": so.customer_code or "",
                "customer_name": so.customer_name or "",
                "material_code": line.material_code or "",
                "material_name": line.material_name or "",
                "process_text": _process_text(line, so),
                "order_qty": float(line.qty or 0),
                "due_date": due,
                "so_status": so.status,
                "bom_model_id": line.bom_model_id,
            }
        )
        if len(out) >= limit:
            break
    _attach_kit_lock(db, out)
    _attach_release_info(db, out)
    return out


def list_board(
    db: Session,
    *,
    stage: str = "smt",
    day: str = "",
    q: str = "",
    release: str = "",
) -> dict:
    stage = (stage or "smt").strip().lower()
    if stage not in STAGES:
        stage = "smt"
    day = (day or _today())[:10]
    q = (q or "").strip()
    # release: unreleased=未下达(已排/暂停) | released=已下达(含生产中/完工/欠料下达) | 空=全部
    release = (release or "").strip().lower()
    if release in ("unreleased", "pending", "not_released"):
        status_in = ("scheduled", "hold")
    elif release in ("released", "done"):
        status_in = ("released", "running", "done")
    else:
        status_in = ("scheduled", "released", "running", "hold", "done")

    query = db.query(PmcScheduleTask).filter(
        PmcScheduleTask.stage == stage,
        PmcScheduleTask.status.in_(status_in),
        PmcScheduleTask.line_no != "",
    )
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(
                PmcScheduleTask.so_no.ilike(like),
                PmcScheduleTask.external_po_no.ilike(like),
                PmcScheduleTask.customer_code.ilike(like),
                PmcScheduleTask.material_code.ilike(like),
                PmcScheduleTask.line_no.ilike(like),
                PmcScheduleTask.line_name.ilike(like),
            )
        )
    tasks = query.order_by(PmcScheduleTask.line_no.asc(), PmcScheduleTask.sort_order.asc(), PmcScheduleTask.id.asc()).all()

    keys: list[tuple[str, str]] = []
    for t in tasks:
        for pn in _purchase_keys(t):
            keys.append((pn, (t.material_code or "").strip()))
    actuals = _actuals_map(db, day, keys)

    items = []
    plan_total = 0.0
    actual_total = 0.0
    for t in tasks:
        day_qty = parse_day_qty(t.day_qty_json)
        plan_today = float(day_qty.get(day) or 0)
        actual_today = 0.0
        for pn in _purchase_keys(t):
            actual_today += float(actuals.get((pn, (t.material_code or "").strip()), 0) or 0)
        plan_total += plan_today
        actual_total += actual_today
        items.append(_task_to_dict(t, actual_today=actual_today, plan_today=plan_today))

    _attach_peer_lines(db, items)
    _attach_kit_lock(db, items)
    # 已排日计划（有 day_qty）的往上；同组内仍按线体 / 原顺序
    items.sort(
        key=lambda x: (
            0 if float(x.get("day_qty_sum") or 0) > 1e-9 else 1,
            str(x.get("line_no") or ""),
            int(x.get("sort_order") or 0),
            int(x.get("id") or 0),
        )
    )
    locked_n = sum(1 for x in items if x.get("locked"))
    rate = round(actual_total / plan_total * 100, 1) if plan_total > 0 else None
    return {
        "day": day,
        "stage": stage,
        "stage_label": STAGE_LABELS.get(stage, stage),
        "kpi": {
            "task_count": len(items),
            "plan_today": plan_total,
            "actual_today": actual_total,
            "achieve_rate": rate,
            "released_count": sum(1 for x in items if x["status"] in ("released", "running", "done")),
            "hold_count": sum(1 for x in items if x["status"] == "hold"),
            "locked_count": locked_n,
        },
        "items": items,
        "status_labels": TASK_STATUS_LABELS,
        "stage_labels": STAGE_LABELS,
    }


def _upsert_task_from_line(
    db: Session,
    *,
    so: ErpSalesOrder,
    line: ErpSalesOrderLine,
    stage: str,
) -> PmcScheduleTask:
    row = (
        db.query(PmcScheduleTask)
        .filter(PmcScheduleTask.so_line_id == line.id, PmcScheduleTask.stage == stage)
        .first()
    )
    due = (line.due_date or "").strip() or (so.delivery_date or "").strip()
    if not row:
        row = PmcScheduleTask(
            status="pool",
            stage=stage,
            so_id=so.id,
            so_line_id=line.id,
        )
        db.add(row)
    row.so_no = so.so_no or ""
    row.external_po_no = so.external_po_no or ""
    row.customer_code = so.customer_code or ""
    row.customer_name = so.customer_name or ""
    row.material_code = line.material_code or ""
    row.material_name = line.material_name or ""
    row.process_text = _process_text(line, so)
    row.order_qty = float(line.qty or 0)
    row.due_date = due
    return row


def assign_smt_and_dip(
    db: Session,
    *,
    so_line_id: int,
    smt_line_no: str,
    dip_line_no: str,
    smt_line_name: str = "",
    dip_line_name: str = "",
    assy_line_no: str = "",
    assy_line_name: str = "",
    pick_date: str = "",
    smt_std_uph: float | None = None,
    smt_std_uph_t: float | None = None,
    smt_std_uph_b: float | None = None,
    dip_std_uph: float | None = None,
    assy_std_uph: float | None = None,
    day: str = "",
    smt_day_qty: float | None = None,
    dip_day_qty: float | None = None,
    assy_day_qty: float | None = None,
    operator: str = "",
) -> dict[str, PmcScheduleTask]:
    """挂线：SMT / DIP / 组装 可组合，也可只挂一段。

    纯插件不贴片：只填 DIP；纯贴片：只填 SMT；整机组装：填组装线。至少填一段。
    SMT 可分 T/B 面标产；只填 smt_std_uph 时仍兼容旧单值。
    """
    smt_no = (smt_line_no or "").strip()
    dip_no = (dip_line_no or "").strip()
    assy_no = (assy_line_no or "").strip()
    if not smt_no and not dip_no and not assy_no:
        raise ValueError("请至少指定 SMT / DIP / 组装 线体")
    out: dict[str, PmcScheduleTask] = {}
    if smt_no:
        out["smt"] = assign_to_line(
            db,
            so_line_id=so_line_id,
            stage="smt",
            line_no=smt_no,
            line_name=smt_line_name,
            pick_date=pick_date,
            std_uph=smt_std_uph,
            std_uph_t=smt_std_uph_t,
            std_uph_b=smt_std_uph_b,
            day=day,
            day_qty=smt_day_qty,
            operator=operator,
        )
    if dip_no:
        out["dip"] = assign_to_line(
            db,
            so_line_id=so_line_id,
            stage="dip",
            line_no=dip_no,
            line_name=dip_line_name,
            pick_date=pick_date,
            std_uph=dip_std_uph,
            day=day,
            day_qty=dip_day_qty,
            operator=operator,
        )
    if assy_no:
        out["assy"] = assign_to_line(
            db,
            so_line_id=so_line_id,
            stage="assy",
            line_no=assy_no,
            line_name=assy_line_name,
            pick_date=pick_date,
            std_uph=assy_std_uph,
            day=day,
            day_qty=assy_day_qty,
            operator=operator,
        )
    return out


def assign_to_line(
    db: Session,
    *,
    so_line_id: int,
    stage: str,
    line_no: str,
    line_name: str = "",
    pick_date: str = "",
    std_uph: float | None = None,
    std_uph_t: float | None = None,
    std_uph_b: float | None = None,
    day: str = "",
    day_qty: float | None = None,
    operator: str = "",
) -> PmcScheduleTask:
    stage = (stage or "smt").strip().lower()
    if stage not in STAGES:
        raise ValueError("工序段无效")
    line_no = (line_no or "").strip()
    if not line_no:
        raise ValueError("请指定线体")
    line = db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.id == so_line_id).first()
    if not line:
        raise ValueError("销售订单行不存在")
    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == line.so_id).first()
    if not so:
        raise ValueError("销售订单不存在")
    if so.status not in PRODUCIBLE_SO_STATUSES:
        raise ValueError(f"订单状态 {so.status} 不可排产")

    task = _upsert_task_from_line(db, so=so, line=line, stage=stage)
    task.line_no, task.line_name = _resolve_line_name(line_no, line_name)
    task.pick_date = (pick_date or "").strip() or _today()
    if stage == "smt" and (std_uph_t is not None or std_uph_b is not None or std_uph is not None):
        if std_uph_t is not None:
            task.std_uph_t = _num_or_none(std_uph_t)
        if std_uph_b is not None:
            task.std_uph_b = _num_or_none(std_uph_b)
        # 仅填旧单值、未拆 T/B：落到 T，便于后续编辑补 B
        if std_uph is not None and std_uph_t is None and std_uph_b is None:
            task.std_uph_t = _num_or_none(std_uph)
            task.std_uph_b = None
        task.std_uph = effective_std_uph(
            std_uph_t=getattr(task, "std_uph_t", None),
            std_uph_b=getattr(task, "std_uph_b", None),
            std_uph=std_uph,
        )
    elif std_uph is not None:
        task.std_uph = _num_or_none(std_uph)
    task.status = "scheduled" if task.status in ("pool", "scheduled") else task.status
    task.updated_by = operator
    task.updated_at = datetime.utcnow()

    if day_qty is not None:
        d = (day or _today())[:10]
        cur = parse_day_qty(task.day_qty_json)
        n = float(day_qty or 0)
        if n > 0:
            cur[d] = n
        else:
            cur.pop(d, None)
        task.day_qty_json = encode_day_qty(cur)

    # 齐料带出：有 BOM 则按订单量算齐套状态
    try:
        bom_id = getattr(line, "bom_model_id", None)
        if bom_id and float(task.order_qty or 0) > 0:
            from engineering_service import compute_kitting

            kit = compute_kitting(db, int(bom_id), float(task.order_qty))
            task.material_status = kit.get("material_status") or task.material_status or "unknown"
        else:
            task.material_status = task.material_status or "unknown"
    except Exception:
        pass

    db.flush()
    return task


def _attach_peer_lines(db: Session, items: list[dict]) -> None:
    """看板行附带对端工序（SMT↔DIP）任务线体，便于编辑弹窗同时改。"""
    if not items:
        return
    line_ids = sorted({int(x.get("so_line_id") or 0) for x in items if int(x.get("so_line_id") or 0) > 0})
    if not line_ids:
        for x in items:
            x.setdefault("peer_task_id", None)
            x.setdefault("peer_stage", "")
            x.setdefault("peer_line_no", "")
            x.setdefault("peer_line_name", "")
            x.setdefault("smt_line_no", x.get("line_no") if x.get("stage") == "smt" else "")
            x.setdefault("dip_line_no", x.get("line_no") if x.get("stage") == "dip" else "")
            x.setdefault("smt_line_name", x.get("line_name") if x.get("stage") == "smt" else "")
            x.setdefault("dip_line_name", x.get("line_name") if x.get("stage") == "dip" else "")
        return
    peers = (
        db.query(PmcScheduleTask)
        .filter(PmcScheduleTask.so_line_id.in_(line_ids))
        .all()
    )
    by_line: dict[int, list[PmcScheduleTask]] = {}
    for p in peers:
        by_line.setdefault(int(p.so_line_id or 0), []).append(p)
    for x in items:
        sid = int(x.get("so_line_id") or 0)
        stage = str(x.get("stage") or "")
        smt_no = smt_name = dip_no = dip_name = ""
        peer_id = None
        peer_stage = ""
        peer_no = peer_name = ""
        for p in by_line.get(sid, []):
            pno, pname = _resolve_line_name(p.line_no or "", p.line_name or "")
            if p.stage == "smt":
                smt_no, smt_name = pno, pname
            elif p.stage == "dip":
                dip_no, dip_name = pno, pname
            if p.stage != stage and int(p.id or 0) != int(x.get("id") or 0):
                peer_id = int(p.id)
                peer_stage = str(p.stage or "")
                peer_no, peer_name = pno, pname
        if stage == "smt" and not smt_no:
            smt_no = str(x.get("line_no") or "")
            smt_name = str(x.get("line_name") or "")
        if stage == "dip" and not dip_no:
            dip_no = str(x.get("line_no") or "")
            dip_name = str(x.get("line_name") or "")
        x["peer_task_id"] = peer_id
        x["peer_stage"] = peer_stage
        x["peer_line_no"] = peer_no
        x["peer_line_name"] = peer_name
        x["smt_line_no"] = smt_no
        x["smt_line_name"] = smt_name
        x["dip_line_no"] = dip_no
        x["dip_line_name"] = dip_name


def _sync_mo_work_lines(
    db: Session,
    row: PmcScheduleTask,
    *,
    smt: str = "",
    dip: str = "",
) -> None:
    """改线体后同步加工单 SMT/DIP 线（已下达场景）。"""
    mo_ids = {int(row.mo_id or 0)}
    if row.so_line_id:
        for sib in (
            db.query(PmcScheduleTask)
            .filter(PmcScheduleTask.so_line_id == int(row.so_line_id))
            .all()
        ):
            if sib.mo_id:
                mo_ids.add(int(sib.mo_id))
    mo_ids.discard(0)
    if not mo_ids:
        return
    for mo in db.query(ProductionOrder).filter(ProductionOrder.id.in_(sorted(mo_ids))).all():
        if mo.status == "void":
            continue
        if smt:
            mo.work_line_smt = smt
            mo.work_line = smt
        if dip:
            mo.work_line_dip = dip


def update_task(db: Session, task_id: int, data: dict, operator: str) -> PmcScheduleTask:
    row = db.query(PmcScheduleTask).filter(PmcScheduleTask.id == task_id).first()
    if not row:
        raise ValueError("排程任务不存在")
    for key in (
        "pick_date",
        "due_date",
        "dispatch_ok",
        "process_text",
        "remark",
        "material_status",
        "status",
    ):
        if key in data and data[key] is not None:
            setattr(row, key, data[key])

    # 成对改线：smt_line_no / dip_line_no（优先于单字段 line_no）
    has_pair = "smt_line_no" in data or "dip_line_no" in data
    smt_synced = ""
    dip_synced = ""
    if has_pair:
        siblings = []
        if row.so_line_id:
            siblings = (
                db.query(PmcScheduleTask)
                .filter(PmcScheduleTask.so_line_id == int(row.so_line_id))
                .all()
            )
        by_stage = {str(s.stage or ""): s for s in siblings}
        by_stage[str(row.stage or "")] = row

        if "smt_line_no" in data and data.get("smt_line_no") is not None:
            sno = str(data.get("smt_line_no") or "").strip()
            sname = str(data.get("smt_line_name") or "").strip()
            sno, sname = _resolve_line_name(sno, sname)
            smt_row = by_stage.get("smt")
            if smt_row:
                smt_row.line_no, smt_row.line_name = sno, sname
                if sno and smt_row.status == "pool":
                    smt_row.status = "scheduled"
                smt_row.updated_by = operator
                smt_row.updated_at = datetime.utcnow()
            elif sno and row.stage == "smt":
                row.line_no, row.line_name = sno, sname
            smt_synced = sno

        if "dip_line_no" in data and data.get("dip_line_no") is not None:
            dno = str(data.get("dip_line_no") or "").strip()
            dname = str(data.get("dip_line_name") or "").strip()
            dno, dname = _resolve_line_name(dno, dname)
            dip_row = by_stage.get("dip")
            if dip_row:
                dip_row.line_no, dip_row.line_name = dno, dname
                if dno and dip_row.status == "pool":
                    dip_row.status = "scheduled"
                dip_row.updated_by = operator
                dip_row.updated_at = datetime.utcnow()
            elif dno and row.stage == "dip":
                row.line_no, row.line_name = dno, dname
            dip_synced = dno

        if smt_synced or dip_synced:
            _sync_mo_work_lines(db, row, smt=smt_synced, dip=dip_synced)
    elif "line_no" in data or "line_name" in data:
        no = data.get("line_no") if data.get("line_no") is not None else row.line_no
        name = data.get("line_name") if data.get("line_name") is not None else row.line_name
        row.line_no, row.line_name = _resolve_line_name(str(no or ""), str(name or ""))
        if row.stage == "smt":
            _sync_mo_work_lines(db, row, smt=row.line_no or "")
        elif row.stage == "dip":
            _sync_mo_work_lines(db, row, dip=row.line_no or "")

    touch_uph = any(k in data for k in ("std_uph", "std_uph_t", "std_uph_b"))
    if touch_uph:
        if "std_uph_t" in data:
            row.std_uph_t = _num_or_none(data.get("std_uph_t"))
        if "std_uph_b" in data:
            row.std_uph_b = _num_or_none(data.get("std_uph_b"))
        if "std_uph" in data and "std_uph_t" not in data and "std_uph_b" not in data:
            # 旧编辑只改综合标产
            row.std_uph = _num_or_none(data.get("std_uph"))
        else:
            legacy = data.get("std_uph") if "std_uph" in data else row.std_uph
            row.std_uph = effective_std_uph(
                std_uph_t=getattr(row, "std_uph_t", None),
                std_uph_b=getattr(row, "std_uph_b", None),
                std_uph=legacy,
            )
    if "order_qty" in data and data["order_qty"] is not None:
        row.order_qty = float(data["order_qty"])
    if "day_qty" in data and data.get("day_qty") is not None:
        row.day_qty_json = encode_day_qty(data.get("day_qty") or {})
    if "sort_order" in data and data["sort_order"] is not None:
        row.sort_order = int(data["sort_order"])
    row.updated_by = operator
    row.updated_at = datetime.utcnow()
    return row


def bump_task_front(db: Session, task_id: int, operator: str) -> PmcScheduleTask:
    """加急置顶：同线体内排到最前（sort_order 最小），看板「有计划」区内会顶到上面。"""
    row = db.query(PmcScheduleTask).filter(PmcScheduleTask.id == task_id).first()
    if not row:
        raise ValueError("排程任务不存在")
    line = (row.line_no or "").strip()
    if not line:
        raise ValueError("未挂线，无法置顶；请先挂线再加急")
    peers = (
        db.query(PmcScheduleTask)
        .filter(
            PmcScheduleTask.stage == row.stage,
            PmcScheduleTask.line_no == line,
            PmcScheduleTask.status.in_(("scheduled", "released", "running", "hold", "done")),
            PmcScheduleTask.id != row.id,
        )
        .all()
    )
    min_so = min((int(p.sort_order or 0) for p in peers), default=0)
    row.sort_order = min_so - 1
    row.updated_by = operator
    row.updated_at = datetime.utcnow()
    return row


def move_task_order(db: Session, task_id: int, direction: str, operator: str) -> PmcScheduleTask:
    """同线体内上移/下移一位（按 sort_order 交换）。"""
    row = db.query(PmcScheduleTask).filter(PmcScheduleTask.id == task_id).first()
    if not row:
        raise ValueError("排程任务不存在")
    line = (row.line_no or "").strip()
    if not line:
        raise ValueError("未挂线，无法调整顺序")
    peers = (
        db.query(PmcScheduleTask)
        .filter(
            PmcScheduleTask.stage == row.stage,
            PmcScheduleTask.line_no == line,
            PmcScheduleTask.status.in_(("scheduled", "released", "running", "hold", "done")),
        )
        .order_by(PmcScheduleTask.sort_order.asc(), PmcScheduleTask.id.asc())
        .all()
    )
    ids = [p.id for p in peers]
    try:
        idx = ids.index(row.id)
    except ValueError as exc:
        raise ValueError("任务不在当前线体队列") from exc
    d = (direction or "").strip().lower()
    if d in ("up", "front", "prev", "上", "上移"):
        if idx <= 0:
            return row
        other = peers[idx - 1]
    elif d in ("down", "back", "next", "下", "下移"):
        if idx >= len(peers) - 1:
            return row
        other = peers[idx + 1]
    else:
        raise ValueError("direction 须为 up / down")
    a, b = int(row.sort_order or 0), int(other.sort_order or 0)
    if a == b:
        # 同值时强制拉开，保证交换后顺序变化
        row.sort_order, other.sort_order = a - 1, a
    else:
        row.sort_order, other.sort_order = b, a
    now = datetime.utcnow()
    row.updated_by = operator
    row.updated_at = now
    other.updated_by = operator
    other.updated_at = now
    return row


def reorder_line_tasks(
    db: Session,
    ordered_ids: list[int],
    operator: str,
) -> list[PmcScheduleTask]:
    """同线体拖拽排序：按传入 id 顺序重写 sort_order；未出现在列表中的同线任务顺延到后。"""
    ids = [int(x) for x in (ordered_ids or []) if int(x or 0) > 0]
    if len(ids) < 2:
        raise ValueError("至少两条才能调整顺序")
    # 去重且保序
    seen: set[int] = set()
    uniq: list[int] = []
    for tid in ids:
        if tid in seen:
            continue
        seen.add(tid)
        uniq.append(tid)
    rows = (
        db.query(PmcScheduleTask)
        .filter(PmcScheduleTask.id.in_(uniq))
        .all()
    )
    by_id = {int(r.id): r for r in rows}
    missing = [tid for tid in uniq if tid not in by_id]
    if missing:
        raise ValueError(f"任务不存在: {missing[0]}")
    first = by_id[uniq[0]]
    line = (first.line_no or "").strip()
    stage = (first.stage or "").strip().lower()
    if not line:
        raise ValueError("未挂线，无法调整顺序")
    for tid in uniq:
        r = by_id[tid]
        if (r.line_no or "").strip() != line or (r.stage or "").strip().lower() != stage:
            raise ValueError("只能在同一线体内拖拽排序")
        if (r.status or "") not in ("scheduled", "released", "running", "hold", "done"):
            raise ValueError("仅排产中的任务可调整顺序")
    peers = (
        db.query(PmcScheduleTask)
        .filter(
            PmcScheduleTask.stage == stage,
            PmcScheduleTask.line_no == line,
            PmcScheduleTask.status.in_(("scheduled", "released", "running", "hold", "done")),
        )
        .order_by(PmcScheduleTask.sort_order.asc(), PmcScheduleTask.id.asc())
        .all()
    )
    rest = [p for p in peers if int(p.id) not in seen]
    final_rows = [by_id[tid] for tid in uniq] + rest
    now = datetime.utcnow()
    for i, r in enumerate(final_rows, start=1):
        r.sort_order = i * 10
        r.updated_by = operator
        r.updated_at = now
    return final_rows


def set_task_day_qty(db: Session, task_id: int, day: str, qty: float, operator: str) -> PmcScheduleTask:
    row = db.query(PmcScheduleTask).filter(PmcScheduleTask.id == task_id).first()
    if not row:
        raise ValueError("排程任务不存在")
    day_key = (day or "").strip()[:10]
    if len(day_key) < 10:
        raise ValueError("日期须为 YYYY-MM-DD")
    cur = parse_day_qty(row.day_qty_json)
    n = float(qty or 0)
    if n > 0:
        cur[day_key] = n
    else:
        cur.pop(day_key, None)
    row.day_qty_json = encode_day_qty(cur)
    if row.status == "pool" and row.line_no:
        row.status = "scheduled"
    row.updated_by = operator
    row.updated_at = datetime.utcnow()
    return row


def _issue_docs_payload(mo: ProductionOrder) -> list[dict]:
    docs = getattr(mo, "_synced_issue_docs", None) or []
    out: list[dict] = []
    for d in docs:
        out.append(
            {
                "id": int(getattr(d, "id", 0) or 0),
                "doc_no": str(getattr(d, "doc_no", "") or ""),
            }
        )
    return [x for x in out if x["id"] > 0]


def _find_plan_lines_for_so_line(
    db: Session,
    *,
    so_id: int,
    so_line_id: int,
    material_code: str,
) -> list[tuple[ProductionPlanLine, ProductionPlan]]:
    """优先按销售行 id 找计划行；无行 id 的历史数据才按同料+数量回落。"""
    from engineering_service import normalize_code

    code = normalize_code(material_code or "")
    sid = int(so_id or 0)
    lid = int(so_line_id or 0)
    if not code or sid <= 0:
        return []
    rows = (
        db.query(ProductionPlanLine, ProductionPlan)
        .join(ProductionPlan, ProductionPlan.id == ProductionPlanLine.plan_id)
        .filter(
            ProductionPlanLine.source_so_id == sid,
            ProductionPlan.status.in_(("draft", "confirmed", "released")),
        )
        .order_by(ProductionPlan.id.desc(), ProductionPlanLine.id.desc())
        .all()
    )
    by_line: list[tuple[ProductionPlanLine, ProductionPlan]] = []
    by_mat_unbound: list[tuple[ProductionPlanLine, ProductionPlan]] = []
    line_qty = None
    if lid > 0:
        so_ln = db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.id == lid).first()
        if so_ln:
            line_qty = float(so_ln.qty or 0)
    for ln, plan in rows:
        if normalize_code(ln.material_code or "") != code:
            continue
        plid = int(getattr(ln, "source_so_line_id", None) or 0)
        if lid > 0 and plid == lid:
            by_line.append((ln, plan))
        elif plid <= 0:
            # 历史无行 id：仅当数量与本销售行一致才可复用，禁止 500 行吃到 510 计划
            if line_qty is None or abs(float(ln.qty or 0) - float(line_qty)) <= 1e-6:
                by_mat_unbound.append((ln, plan))
        # plid 指向其它销售行 → 绝不复用
    return by_line or by_mat_unbound


def _find_plan_lines_for_so_material(
    db: Session, *, so_id: int, material_code: str
) -> list[tuple[ProductionPlanLine, ProductionPlan]]:
    """兼容旧调用：按料号列计划行（不按销售行过滤）。"""
    from engineering_service import normalize_code

    code = normalize_code(material_code or "")
    if not code or not so_id:
        return []
    rows = (
        db.query(ProductionPlanLine, ProductionPlan)
        .join(ProductionPlan, ProductionPlan.id == ProductionPlanLine.plan_id)
        .filter(
            ProductionPlanLine.source_so_id == int(so_id),
            ProductionPlan.status.in_(("draft", "confirmed", "released")),
        )
        .order_by(ProductionPlan.id.desc(), ProductionPlanLine.id.desc())
        .all()
    )
    out: list[tuple[ProductionPlanLine, ProductionPlan]] = []
    for ln, plan in rows:
        if normalize_code(ln.material_code or "") == code:
            out.append((ln, plan))
    return out


def _active_mo_for_plan_line(db: Session, plan_line_id: int) -> ProductionOrder | None:
    return (
        db.query(ProductionOrder)
        .filter(
            ProductionOrder.source_plan_line_id == int(plan_line_id),
            ProductionOrder.status != "void",
        )
        .order_by(ProductionOrder.id.desc())
        .first()
    )


def _ensure_confirmed_plan_line_for_release(
    db: Session,
    *,
    so_id: int,
    so_line_id: int,
    material_code: str,
    operator: str,
) -> tuple[ProductionPlan, ProductionPlanLine, ProductionOrder | None]:
    """指挥台下达：按销售行复用/自动建排产计划行并确认，同料多行各自一张。"""
    from planning_service import create_production_from_so, set_production_plan_status

    matched = _find_plan_lines_for_so_line(
        db, so_id=so_id, so_line_id=so_line_id, material_code=material_code
    )
    for ln, plan in matched:
        mo = _active_mo_for_plan_line(db, int(ln.id))
        if mo:
            continue
        if (plan.status or "") == "draft":
            set_production_plan_status(db, int(plan.id), "confirmed")
            db.refresh(plan)
        # 回填历史计划行的销售行 id
        if so_line_id and not getattr(ln, "source_so_line_id", None):
            ln.source_so_line_id = int(so_line_id)
        return plan, ln, None
    for ln, plan in matched:
        mo = _active_mo_for_plan_line(db, int(ln.id))
        if mo:
            if so_line_id and not getattr(ln, "source_so_line_id", None):
                ln.source_so_line_id = int(so_line_id)
            if so_line_id and not getattr(mo, "source_so_line_id", None):
                mo.source_so_line_id = int(so_line_id)
            return plan, ln, mo

    # 齐套下达才走到这里：建计划要求已锁料且齐套（按本销售行）
    plan = create_production_from_so(
        db,
        so_id=int(so_id),
        lines=[{"so_line_id": int(so_line_id)}],
        user=operator or "",
        remark="PMC指挥台齐套下达自动建计划",
        require_ready=True,
    )
    set_production_plan_status(db, int(plan.id), "confirmed")
    ln = (
        db.query(ProductionPlanLine)
        .filter(
            ProductionPlanLine.plan_id == int(plan.id),
            ProductionPlanLine.source_so_line_id == int(so_line_id),
        )
        .order_by(ProductionPlanLine.sort_order, ProductionPlanLine.id)
        .first()
    )
    if not ln:
        ln = (
            db.query(ProductionPlanLine)
            .filter(ProductionPlanLine.plan_id == int(plan.id))
            .order_by(ProductionPlanLine.sort_order, ProductionPlanLine.id)
            .first()
        )
    if not ln:
        raise ValueError("自动建计划后无明细行，无法下达")
    if so_line_id and not getattr(ln, "source_so_line_id", None):
        ln.source_so_line_id = int(so_line_id)
    return plan, ln, None


def _bind_task_to_mo(
    db: Session,
    task: PmcScheduleTask,
    mo: ProductionOrder,
    *,
    operator: str,
    smt: str = "",
    dip: str = "",
) -> None:
    if smt:
        mo.work_line_smt = smt
        mo.work_line = smt
    if dip:
        mo.work_line_dip = dip
    task.mo_id = mo.id
    task.mo_no = mo.mo_no
    task.status = "released"
    task.dispatch_ok = task.dispatch_ok or "OK"
    task.updated_by = operator
    task.updated_at = datetime.utcnow()


def release_task(db: Session, task_id: int, operator: str) -> dict:
    """下达：自动运算/锁料 → 齐套建排产+加工单+发料草稿；欠料只进 MC 工作台。"""
    from mc_workbench_service import is_shortage_release, notify_shortage_on_release

    row = db.query(PmcScheduleTask).filter(PmcScheduleTask.id == task_id).first()
    if not row:
        raise ValueError("排程任务不存在")
    if not (row.line_no or "").strip():
        raise ValueError("请先指定线体再下达")
    if not (row.material_code or "").strip() or float(row.order_qty or 0) <= 0:
        raise ValueError("料号与数量无效")
    if not row.so_id or not row.so_line_id:
        raise ValueError("缺少销售订单行，无法锁料下达")

    lock_info = ensure_so_line_locked(
        db,
        so_id=int(row.so_id),
        so_line_id=int(row.so_line_id),
        operator=operator,
    )
    if lock_info.get("mc_kit_status"):
        row.material_status = _kit_to_material_status(str(lock_info["mc_kit_status"]))
    shortage = is_shortage_release(lock_info)

    def _pack(
        task_dict: dict,
        *,
        mo_id: int = 0,
        mo_no: str = "",
        created: bool = False,
        plan: ProductionPlan | None = None,
        issue_docs: list[dict] | None = None,
    ) -> dict:
        _attach_kit_lock(db, [task_dict])
        plan_id = int(plan.id) if plan else None
        plan_no = (plan.plan_no if plan else "") or ""
        mc_notice = None
        if shortage:
            try:
                mc_notice = notify_shortage_on_release(
                    db,
                    task=row,
                    mo_id=mo_id or None,
                    mo_no=mo_no or "",
                    plan_id=plan_id,
                    plan_no=plan_no,
                    lock_info=lock_info,
                    operator=operator,
                )
            except Exception:
                # 欠料通知失败不挡下达
                mc_notice = None
        return {
            "task": task_dict,
            "mo_id": mo_id or None,
            "mo_no": mo_no or "",
            "created": created,
            "lock": lock_info,
            "kit_partial": bool(shortage),
            "plan_id": plan_id,
            "plan_no": plan_no,
            "issue_docs": issue_docs or [],
            "mc_notice": mc_notice,
        }

    def _mark_shortage_released(task: PmcScheduleTask) -> None:
        task.status = "released"
        task.dispatch_ok = (task.dispatch_ok or "").strip() or "SHORT"
        task.updated_by = operator
        task.updated_at = datetime.utcnow()

    smt = (row.line_no if row.stage == "smt" else "") or ""
    dip = (row.line_no if row.stage == "dip" else "") or ""
    siblings = (
        db.query(PmcScheduleTask)
        .filter(
            PmcScheduleTask.so_line_id == row.so_line_id,
            PmcScheduleTask.id != row.id,
        )
        .all()
    )
    for sib in siblings:
        ln = (sib.line_no or "").strip()
        if not ln:
            continue
        if sib.stage == "smt" and not smt:
            smt = ln
        elif sib.stage == "dip" and not dip:
            dip = ln

    if row.mo_id:
        mo = db.query(ProductionOrder).filter(ProductionOrder.id == row.mo_id).first()
        if mo and mo.status != "void":
            _bind_task_to_mo(db, row, mo, operator=operator, smt=smt, dip=dip)
            plan = None
            if mo.source_plan_id:
                plan = db.query(ProductionPlan).filter(ProductionPlan.id == mo.source_plan_id).first()
            return _pack(
                _task_to_dict(row),
                mo_id=mo.id,
                mo_no=mo.mo_no,
                created=False,
                plan=plan,
            )
        # 加工单已删/作废：清悬空引用，允许重新建单
        row.mo_id = None
        row.mo_no = ""

    sibling_with_mo = next((s for s in siblings if s.mo_id), None)
    if sibling_with_mo and sibling_with_mo.mo_id:
        mo = db.query(ProductionOrder).filter(ProductionOrder.id == sibling_with_mo.mo_id).first()
        if mo and mo.status != "void":
            _bind_task_to_mo(db, row, mo, operator=operator, smt=smt, dip=dip)
            plan = None
            if mo.source_plan_id:
                plan = db.query(ProductionPlan).filter(ProductionPlan.id == mo.source_plan_id).first()
            return _pack(
                _task_to_dict(row),
                mo_id=mo.id,
                mo_no=mo.mo_no,
                created=False,
                plan=plan,
            )
        # 兄弟任务也挂着已删加工单：一并清掉，避免绑不上新单
        sibling_with_mo.mo_id = None
        sibling_with_mo.mo_no = ""
        for sib in siblings:
            if sib.mo_id and not db.query(ProductionOrder).filter(
                ProductionOrder.id == int(sib.mo_id),
                ProductionOrder.status != "void",
            ).first():
                sib.mo_id = None
                sib.mo_no = ""

    # 欠料：只通知 MC，不建排产计划 / 加工单 / 发料（备料）草稿
    if shortage:
        _mark_shortage_released(row)
        for sib in siblings:
            if sib.mo_id:
                continue
            if (sib.status or "").strip() in ("released", "running", "done"):
                continue
            _mark_shortage_released(sib)
        return _pack(_task_to_dict(row), mo_id=0, mo_no="", created=False)

    plan, plan_line, existing_mo = _ensure_confirmed_plan_line_for_release(
        db,
        so_id=int(row.so_id),
        so_line_id=int(row.so_line_id),
        material_code=str(row.material_code or ""),
        operator=operator,
    )
    if existing_mo:
        _bind_task_to_mo(db, row, existing_mo, operator=operator, smt=smt, dip=dip)
        for sib in siblings:
            if not sib.mo_id:
                _bind_task_to_mo(
                    db,
                    sib,
                    existing_mo,
                    operator=operator,
                    smt=smt if sib.stage == "smt" else "",
                    dip=dip if sib.stage == "dip" else "",
                )
        return _pack(
            _task_to_dict(row),
            mo_id=existing_mo.id,
            mo_no=existing_mo.mo_no,
            created=False,
            plan=plan,
        )

    mos = create_mo_from_plan(
        db,
        int(plan.id),
        line_id=int(plan_line.id),
        work_line_smt=smt,
        work_line_dip=dip,
        work_line=smt or dip,
        user=operator,
    )
    if not mos:
        raise ValueError("下推加工单失败")
    mo = mos[0]
    issue_docs = _issue_docs_payload(mo)
    _bind_task_to_mo(db, row, mo, operator=operator, smt=smt, dip=dip)
    for sib in siblings:
        if not sib.mo_id:
            _bind_task_to_mo(
                db,
                sib,
                mo,
                operator=operator,
                smt=smt if sib.stage == "smt" else "",
                dip=dip if sib.stage == "dip" else "",
            )
    return _pack(
        _task_to_dict(row),
        mo_id=mo.id,
        mo_no=mo.mo_no,
        created=True,
        plan=plan,
        issue_docs=issue_docs,
    )


def unassign_task(db: Session, task_id: int, operator: str) -> PmcScheduleTask:
    row = db.query(PmcScheduleTask).filter(PmcScheduleTask.id == task_id).first()
    if not row:
        raise ValueError("排程任务不存在")
    if row.status in ("released", "running", "done") and row.mo_id:
        raise ValueError("已下达任务不可直接撤回线体，请先在加工单作废或暂停")
    row.line_no = ""
    row.line_name = ""
    row.status = "pool"
    row.updated_by = operator
    row.updated_at = datetime.utcnow()
    return row


def line_load_from_items(items: list[dict]) -> list[dict]:
    """按线体汇总当日计划量与任务数（负荷）。"""
    by_line: dict[str, dict] = {}
    for it in items:
        ln = (it.get("line_no") or "").strip() or "未挂线"
        slot = by_line.setdefault(
            ln,
            {
                "line_no": ln,
                "line_name": it.get("line_name") or ln,
                "task_count": 0,
                "plan_today": 0.0,
                "actual_today": 0.0,
                "std_uph_sum": 0.0,
                "uph_count": 0,
            },
        )
        slot["task_count"] += 1
        slot["plan_today"] += float(it.get("plan_today") or 0)
        slot["actual_today"] += float(it.get("actual_today") or 0)
        if it.get("std_uph"):
            slot["std_uph_sum"] += float(it["std_uph"])
            slot["uph_count"] += 1
    out = []
    for slot in by_line.values():
        plan = slot["plan_today"]
        actual = slot["actual_today"]
        avg_uph = round(slot["std_uph_sum"] / slot["uph_count"], 1) if slot["uph_count"] else None
        # 假设 10 小时可用产能；超 100% 视为过载
        capacity = (avg_uph or 0) * 10 if avg_uph else None
        load_pct = round(plan / capacity * 100, 1) if capacity and capacity > 0 else None
        out.append(
            {
                "line_no": slot["line_no"],
                "line_name": slot["line_name"],
                "task_count": slot["task_count"],
                "plan_today": plan,
                "actual_today": actual,
                "achieve_rate": round(actual / plan * 100, 1) if plan > 0 else None,
                "avg_uph": avg_uph,
                "load_pct": load_pct,
                "overloaded": bool(load_pct is not None and load_pct > 100),
            }
        )
    out.sort(key=lambda x: x["line_no"])
    return out


def dashboard_kpi(db: Session, day: str = "") -> dict:
    day = (day or _today())[:10]
    board_smt = list_board(db, stage="smt", day=day)
    board_dip = list_board(db, stage="dip", day=day)
    board_assy = list_board(db, stage="assy", day=day)
    # 待排近似：可生产行 − 已挂 SMT/DIP/组装 任一线的行
    scheduled_n = (
        db.query(func.count(func.distinct(PmcScheduleTask.so_line_id)))
        .filter(
            PmcScheduleTask.so_line_id.isnot(None),
            PmcScheduleTask.stage.in_(("smt", "dip", "assy")),
            PmcScheduleTask.status.in_(("scheduled", "released", "running", "done", "hold")),
            PmcScheduleTask.line_no != "",
        )
        .scalar()
        or 0
    )
    producible_n = (
        db.query(func.count(ErpSalesOrderLine.id))
        .join(ErpSalesOrder, ErpSalesOrder.id == ErpSalesOrderLine.so_id)
        .filter(ErpSalesOrder.status.in_(PRODUCIBLE_SO_STATUSES))
        .filter(ErpSalesOrderLine.qty > 0)
        .scalar()
        or 0
    )
    pool_n = max(0, int(producible_n) - int(scheduled_n))
    return {
        "day": day,
        "pool_count": pool_n,
        "smt": board_smt["kpi"],
        "dip": board_dip["kpi"],
        "assy": board_assy["kpi"],
        "smt_load": line_load_from_items(board_smt["items"]),
        "dip_load": line_load_from_items(board_dip["items"]),
        "assy_load": line_load_from_items(board_assy["items"]),
    }
