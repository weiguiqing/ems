"""PMC 今日生产汇总 API（只读查询，不碰扫码热路径）。"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from database import get_db
from system_auth import AuthPrincipal, require_system_auth

router = APIRouter(
    prefix="/api/pmc-today",
    tags=["pmc-today"],
    dependencies=[Depends(require_system_auth)],
)

# 短缓存：同筛选 20s 内复用，压住反复点刷新 / 多开页签
_SUMMARY_TTL_SEC = 20.0
_summary_cache_lock = threading.Lock()
_summary_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def _summary_cache_get(key: str) -> dict[str, Any] | None:
    now = time.monotonic()
    with _summary_cache_lock:
        hit = _summary_cache.get(key)
        if not hit:
            return None
        ts, payload = hit
        if now - ts > _SUMMARY_TTL_SEC:
            _summary_cache.pop(key, None)
            return None
        return payload


def _summary_cache_set(key: str, payload: dict[str, Any]) -> None:
    now = time.monotonic()
    with _summary_cache_lock:
        if len(_summary_cache) > 64:
            # 简单淘汰过期项
            dead = [k for k, (ts, _) in _summary_cache.items() if now - ts > _SUMMARY_TTL_SEC]
            for k in dead:
                _summary_cache.pop(k, None)
            if len(_summary_cache) > 64:
                _summary_cache.clear()
        _summary_cache[key] = (now, payload)

_STATION_LABELS = {
    "aoi_t": "AOI-T",
    "aoi_b": "AOI-B",
    "prep": "成型",
    "plugin": "插件",
    "pre_oven": "插件AOI",
    "post_oven": "炉后AOI",
    "post_solder": "后焊",
    "ict": "ICT",
    "burn": "烧录",
    "ate": "ATE",
    "coating_load": "涂覆上板",
    "coating": "涂覆",
    "qa": "QA",
    "packing": "包装",
    "assy": "组装",
    "assy_fct": "组装ATE测试",
    "assy_aging": "组装老化",
    "repair": "维修",
    "repair_qa": "维修QA",
}

def _require_planner(principal: AuthPrincipal) -> None:
    if principal.role in ("admin", "planner", "pmc"):
        return
    if principal.has_page(
        "plan-pmc-today",
        "plan-pmc-clearance",
        "plan-pmc-schedule",
        "plan-pmc-pool",
        "prd-plan",
        "prd-order-track",
        "orders-list",
    ):
        return
    raise HTTPException(status_code=403, detail="无 PMC 今日生产权限")


def _fmt_dt(v: datetime | None) -> str:
    if not v:
        return ""
    try:
        return v.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return str(v)[:19]


def _classify_pf(result: str | None) -> str:
    s = (result or "").strip().upper()
    if s in ("PASS", "OK", "合格", "通过", "PASSED", "PASSSED"):
        return "PASS"
    if s in ("FAIL", "FALL", "NG", "STOP", "不合格", "失败", "不通过", "FAILED", "FAILLED"):
        return "FAIL"
    return (result or "").strip().upper() or "UNKNOWN"


def _model_match(db_val: str | None, want: str) -> bool:
    w = (want or "").strip()
    if not w:
        return True
    raw = (db_val or "").strip()
    if not raw:
        return True
    if raw.upper() == w.upper():
        return True
    try:
        from aoi_match_service import models_compatible

        return bool(models_compatible(raw, w))
    except Exception:
        return False


def _append_item(
    items: list[dict],
    *,
    barcode: str,
    result: str,
    at: datetime | None,
    source: str,
    model_code: str = "",
    machine: str = "",
    extra: str = "",
    row_id: int | None = None,
) -> None:
    items.append(
        {
            "id": row_id,
            "barcode": barcode or "",
            "result": result or "",
            "tested_at": _fmt_dt(at),
            "source": source,
            "model_code": model_code or "",
            "machine": machine or "",
            "extra": extra or "",
        }
    )


@router.get("/summary")
def today_production_summary(
    keyword: str = "",
    # 今日生产按现场过站汇总：默认不要求已下达/未完工，避免 DIP 等在扫却被筛掉
    completed: str = Query("all", pattern="^(all|incomplete|completed)$"),
    srm_status: str = "",
    date_from: str = "",
    date_to: str = "",
    date_field: str = Query("purchase", pattern="^(purchase|expect)$"),
    receive_filter: str = Query("all", pattern="^(all|unreceived|received|undelivered)$"),
    customer_id: str = "",
    controlled: str = Query("all", pattern="^(all|yes|no)$"),
    incomplete_only: bool = False,
    new_only: bool = False,
    biz_kind: str = Query("all", pattern="^(all|processing|expense)$"),
    workorder_filter: str = Query(
        "all",
        pattern="^(all|has|missing)$",
        description="今日生产默认 all=含未下达；has=仅已下达加工单",
    ),
    device_data: str = Query(
        "all",
        pattern="^(all|has_ate|no_ate|has_ict|no_ict|has_aoi|no_aoi)$",
    ),
    so_id: Optional[int] = Query(None),
    day: str = Query("", description="锚定日 YYYY-MM-DD，默认中国时区当天"),
    days: int = Query(1, ge=1, le=31, description="汇总窗口天数，默认今天"),
    limit: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """今天生产做了什么：按订单×工序数量，并拆良品/不良。

    快路径：短缓存 + lean 汇总（跳过投影清扫 / 全量序列化 / matched count）。
    """
    _require_planner(principal)
    from routers.orders import build_progress_summary

    cache_key = hashlib.sha1(
        json.dumps(
            {
                "keyword": (keyword or "").strip(),
                "completed": completed,
                "srm_status": srm_status,
                "date_from": date_from,
                "date_to": date_to,
                "date_field": date_field,
                "receive_filter": receive_filter,
                "customer_id": customer_id,
                "controlled": controlled,
                "incomplete_only": bool(incomplete_only),
                "new_only": bool(new_only),
                "biz_kind": biz_kind,
                "workorder_filter": workorder_filter,
                "device_data": device_data,
                "so_id": int(so_id or 0),
                "day": (day or "").strip()[:10],
                "days": int(days),
                "limit": int(limit),
            },
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()
    cached = _summary_cache_get(cache_key)
    if cached is not None:
        out = dict(cached)
        out["cache"] = "hit"
        return out

    payload = build_progress_summary(
        db,
        keyword=keyword,
        completed=completed,
        srm_status=srm_status,
        date_from=date_from,
        date_to=date_to,
        date_field=date_field,
        receive_filter=receive_filter,
        customer_id=customer_id,
        controlled=controlled,
        incomplete_only=incomplete_only,
        new_only=new_only,
        biz_kind=biz_kind,
        workorder_filter=workorder_filter,
        device_data=device_data,
        so_id=so_id,
        purchase_no="",
        model_code="",
        day=day,
        days=days,
        limit=limit,
        skip_prune=True,
        lean=True,
        skip_matched_count=True,
    )
    if isinstance(payload, dict):
        payload["source"] = "pmc-today"
        payload["title"] = "今日生产"
        payload["cache"] = "miss"
        _summary_cache_set(cache_key, payload)
    return payload


@router.get("/detail")
def today_production_detail(
    purchase_no: str = Query(..., min_length=1, description="采购单号"),
    station: str = Query(..., min_length=1, description="工序键：aoi_t/plugin/ate…"),
    model_code: str = Query("", description="料号（可选，兼容匹配）"),
    line_key: str = Query("", description="销售行键（同单同料按数量归类）"),
    batch_pur_qty: float | None = Query(None, description="打印批量/行数量，辅助对齐"),
    day: str = Query("", description="锚定日 YYYY-MM-DD，默认今天"),
    days: int = Query(1, ge=1, le=31),
    result: str = Query("", description="PASS / FAIL / 空=全部"),
    limit: int = Query(500, ge=1, le=2000),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """今日某订单×工序明细（只读；与汇总同窗口）。"""
    _require_planner(principal)
    from routers.orders import _china_day_window

    pn = (purchase_no or "").strip()
    st = (station or "").strip().lower()
    if st in ("smt_t", "aoi-t"):
        st = "aoi_t"
    elif st in ("smt_b", "aoi-b"):
        st = "aoi_b"
    elif st in ("pre_oven_aoi",):
        st = "pre_oven"
    elif st in ("post_oven_aoi",):
        st = "post_oven"
    if st not in _STATION_LABELS:
        raise HTTPException(status_code=400, detail=f"不支持的工序: {station}")

    day_start, day_end, day_from, day_to, days_n = _china_day_window(day, days)
    want_model = (model_code or "").strip()
    want_line_key = (line_key or "").strip()
    want_batch_ids: set[int] | None = None
    if want_line_key or batch_pur_qty is not None:
        try:
            from device_board_archive import resolve_line_laser_batch_ids

            ids = resolve_line_laser_batch_ids(
                db,
                purchase_no=pn,
                model_code=want_model,
                line_key=want_line_key,
                batch_pur_qty=batch_pur_qty,
            )
            if ids is not None:
                want_batch_ids = {int(x) for x in ids if x}
        except Exception:
            want_batch_ids = None
    want_result = (result or "").strip().upper()
    items: list[dict] = []

    def _keep_line(row) -> bool:
        if not want_line_key and want_batch_ids is None:
            return True
        rk = (getattr(row, "line_key", None) or "").strip()
        if want_line_key and rk == want_line_key:
            return True
        bid = getattr(row, "laser_batch_id", None)
        if want_batch_ids is not None and bid is not None and int(bid) in want_batch_ids:
            return True
        if want_line_key and not rk and want_batch_ids is None:
            # 尚未回填 line_key 且无法解析批次时，暂不剔除以免空白
            return True
        if want_line_key and not rk and want_batch_ids is not None:
            return bid is not None and int(bid) in want_batch_ids
        return not want_line_key

    def _keep_result(raw: str | None) -> bool:
        if not want_result:
            return True
        return _classify_pf(raw) == want_result or (raw or "").strip().upper() == want_result

    # —— 成型确认 ——
    if st == "prep":
        from models import StationManualConfirm

        rows = (
            db.query(StationManualConfirm)
            .filter(
                StationManualConfirm.purchase_no == pn,
                StationManualConfirm.station == "prep",
                StationManualConfirm.status == "done",
                StationManualConfirm.confirmed_at >= day_start,
                StationManualConfirm.confirmed_at < day_end,
            )
            .order_by(StationManualConfirm.confirmed_at.desc())
            .limit(limit)
            .all()
        )
        for r in rows:
            if not _model_match(r.model_code, want_model):
                continue
            if not _keep_result("PASS"):
                continue
            _append_item(
                items,
                barcode=r.line_key or "",
                result="PASS",
                at=r.confirmed_at,
                source="成型确认",
                model_code=r.model_code or "",
                machine=r.confirmed_by or "",
                extra=r.remark or "",
                row_id=r.id,
            )

    # —— 工序扫码 + 同窗维修单不良 ——
    # 注意：assy_aging / assy_fct 机台明细在下方 ATE 分支，勿在此截获
    elif st in ("plugin", "post_solder", "burn", "coating", "coating_load", "qa", "packing", "assy"):
        from models import BoardRepairTicket, ProcessScanRecord

        aliases = {st}
        if st == "plugin":
            aliases.add("insert")
        rows = (
            db.query(ProcessScanRecord)
            .filter(
                ProcessScanRecord.purchase_no == pn,
                ProcessScanRecord.station.in_(list(aliases)),
                ProcessScanRecord.scanned_at >= day_start,
                ProcessScanRecord.scanned_at < day_end,
            )
            .order_by(ProcessScanRecord.scanned_at.desc())
            .limit(limit)
            .all()
        )
        for r in rows:
            if not _model_match(r.model_code, want_model):
                continue
            if not _keep_line(r):
                continue
            rf = _classify_pf(r.final_result or r.manual_result or r.ori_result or "PASS")
            if rf == "UNKNOWN":
                rf = "PASS"
            if not _keep_result(rf):
                continue
            _append_item(
                items,
                barcode=r.barcode or "",
                result=rf,
                at=r.scanned_at,
                source="工序扫码",
                model_code=r.model_code or "",
                machine=r.operator or "",
                row_id=r.id,
            )
        # 不良维修单（人工工序）
        if want_result in ("", "FAIL"):
            tickets = (
                db.query(BoardRepairTicket)
                .filter(
                    BoardRepairTicket.purchase_no == pn,
                    BoardRepairTicket.fail_station.in_(list(aliases)),
                    BoardRepairTicket.opened_at >= day_start,
                    BoardRepairTicket.opened_at < day_end,
                )
                .order_by(BoardRepairTicket.opened_at.desc())
                .limit(limit)
                .all()
            )
            seen = {(x.get("barcode") or "").strip() for x in items if (x.get("result") or "") == "FAIL"}
            for t in tickets:
                if not _model_match(t.model_code, want_model):
                    continue
                if not _keep_line(t):
                    continue
                code = (t.barcode or "").strip()
                if code and code in seen:
                    continue
                if code:
                    seen.add(code)
                _append_item(
                    items,
                    barcode=code,
                    result="FAIL",
                    at=t.opened_at,
                    source="维修单",
                    model_code=t.model_code or "",
                    machine=t.opened_by or "",
                    extra=(t.defect_symptom or t.remark or "")[:200],
                    row_id=t.id,
                )

    # —— SMT AOI ——
    elif st in ("aoi_t", "aoi_b"):
        from device_board_archive import classify_aoi_tb_side
        from models import AoiBoardResult

        ts = func.coalesce(AoiBoardResult.tested_at, AoiBoardResult.synced_at)
        rows = (
            db.query(AoiBoardResult)
            .filter(
                AoiBoardResult.purchase_no == pn,
                ts >= day_start,
                ts < day_end,
            )
            .order_by(ts.desc())
            .limit(min(limit * 3, 3000))
            .all()
        )
        want_side = "T" if st == "aoi_t" else "B"
        for r in rows:
            if not _model_match(r.model_code, want_model):
                continue
            if not _keep_line(r):
                continue
            tb = classify_aoi_tb_side(getattr(r, "side", None)) or "T"
            if tb != want_side:
                continue
            rf = _classify_pf(r.result)
            if not _keep_result(rf):
                continue
            at = r.tested_at or r.synced_at
            _append_item(
                items,
                barcode=r.barcode or "",
                result=rf if rf in ("PASS", "FAIL") else (r.result or "UNKNOWN"),
                at=at,
                source="SMT-AOI",
                model_code=r.model_code or "",
                machine=(r.machine or r.line_name or "") if hasattr(r, "machine") else "",
                extra=f"{want_side}面",
                row_id=r.id,
            )
            if len(items) >= limit:
                break
        # 人工补扫 AOI 面别也并入明细
        if len(items) < limit:
            from models import ProcessScanRecord

            face_st = "smt_t" if st == "aoi_t" else "smt_b"
            scans = (
                db.query(ProcessScanRecord)
                .filter(
                    ProcessScanRecord.purchase_no == pn,
                    ProcessScanRecord.station == face_st,
                    ProcessScanRecord.scanned_at >= day_start,
                    ProcessScanRecord.scanned_at < day_end,
                )
                .order_by(ProcessScanRecord.scanned_at.desc())
                .limit(limit)
                .all()
            )
            seen = {(x.get("barcode") or "").strip() for x in items}
            for r in scans:
                if not _model_match(r.model_code, want_model):
                    continue
                if not _keep_line(r):
                    continue
                code = (r.barcode or "").strip()
                if code and code in seen:
                    continue
                rf = _classify_pf(r.final_result or r.manual_result or r.ori_result or "PASS")
                if rf == "UNKNOWN":
                    rf = "PASS"
                if not _keep_result(rf):
                    continue
                if code:
                    seen.add(code)
                _append_item(
                    items,
                    barcode=code,
                    result=rf,
                    at=r.scanned_at,
                    source="工序扫码",
                    model_code=r.model_code or "",
                    machine=r.operator or "",
                    extra=f"{want_side}面",
                    row_id=r.id,
                )
                if len(items) >= limit:
                    break

    # —— 插件 AOI / 炉后 AOI / ICT ——
    elif st in ("pre_oven", "post_oven", "ict"):
        from models import IctBoardResult, PostOvenAoiBoardResult, PreOvenAoiBoardResult

        model = {
            "pre_oven": PreOvenAoiBoardResult,
            "post_oven": PostOvenAoiBoardResult,
            "ict": IctBoardResult,
        }[st]
        src = {"pre_oven": "插件AOI", "post_oven": "炉后AOI", "ict": "ICT"}[st]
        ts = func.coalesce(model.tested_at, model.synced_at) if hasattr(model, "synced_at") else model.tested_at
        rows = (
            db.query(model)
            .filter(model.purchase_no == pn, ts >= day_start, ts < day_end)
            .order_by(ts.desc())
            .limit(min(limit * 2, 2000))
            .all()
        )
        for r in rows:
            mc = getattr(r, "model_code", None) or ""
            if not _model_match(mc, want_model):
                continue
            if not _keep_line(r):
                continue
            rf = _classify_pf(r.result)
            if not _keep_result(rf):
                continue
            at = r.tested_at or getattr(r, "synced_at", None)
            machine = ""
            for attr in ("machine", "machine_id", "ict_id", "line_name"):
                if getattr(r, attr, None):
                    machine = str(getattr(r, attr) or "")
                    break
            _append_item(
                items,
                barcode=r.barcode or "",
                result=rf if rf in ("PASS", "FAIL") else (r.result or "UNKNOWN"),
                at=at,
                source=src,
                model_code=mc,
                machine=machine,
                row_id=r.id,
            )
            if len(items) >= limit:
                break

    # —— ATE / 组装ATE测试(老化前+成品整测) / 组装老化(老化后) ——
    elif st in ("ate", "assy_fct", "assy_aging"):
        from ate_sync import _finished_purchase_nos, _norm_aging_phase
        from models import AteBoardResult

        finished = pn in _finished_purchase_nos(db, [pn])
        ts = func.coalesce(AteBoardResult.tested_at, AteBoardResult.synced_at)
        qy = db.query(AteBoardResult).filter(
            AteBoardResult.purchase_no == pn,
            ts >= day_start,
            ts < day_end,
        )
        if want_model:
            qy = qy.filter(
                or_(
                    AteBoardResult.part_no.is_(None),
                    AteBoardResult.part_no == "",
                    AteBoardResult.part_no == want_model,
                )
            )
        rows = qy.order_by(ts.desc()).limit(min(limit * 4, 4000)).all()
        for r in rows:
            if want_model and not _model_match(r.part_no, want_model):
                continue
            if not _keep_line(r):
                continue
            phase = _norm_aging_phase(getattr(r, "program_name", None) or "")
            if st == "ate":
                # 单板 ATE：排除老化前/后
                if phase:
                    continue
                if finished:
                    continue
                src = "ATE"
            elif st == "assy_fct":
                # 老化前 → 组装ATE；非老化的成品整测仍归此列
                if phase == "老化后":
                    continue
                if phase != "老化前" and not finished:
                    continue
                src = "老化前" if phase == "老化前" else "组装ATE测试"
            else:
                if phase != "老化后":
                    continue
                src = "组装老化"
            rf = _classify_pf(r.result)
            if not _keep_result(rf):
                continue
            at = r.tested_at or r.synced_at
            _append_item(
                items,
                barcode=r.barcode or "",
                result=rf if rf in ("PASS", "FAIL") else (r.result or "UNKNOWN"),
                at=at,
                source=src,
                model_code=r.part_no or "",
                machine=r.machine_id or "",
                extra=r.program_name or "",
                row_id=r.id,
            )
            if len(items) >= limit:
                break

        # 人工工序扫码补齐（机台已在 AteBoardResult；此前 assy_aging 被工序分支截走导致明细恒为 0）
        if st in ("assy_fct", "assy_aging") and len(items) < limit:
            from models import BoardRepairTicket, ProcessScanRecord

            seen_bc = {(x.get("barcode") or "").strip() for x in items}
            scan_rows = (
                db.query(ProcessScanRecord)
                .filter(
                    ProcessScanRecord.purchase_no == pn,
                    ProcessScanRecord.station == st,
                    ProcessScanRecord.scanned_at >= day_start,
                    ProcessScanRecord.scanned_at < day_end,
                )
                .order_by(ProcessScanRecord.scanned_at.desc())
                .limit(limit)
                .all()
            )
            for r in scan_rows:
                if not _model_match(r.model_code, want_model):
                    continue
                if not _keep_line(r):
                    continue
                code = (r.barcode or "").strip()
                if code and code in seen_bc:
                    continue
                rf = _classify_pf(r.final_result or r.manual_result or r.ori_result or "PASS")
                if rf == "UNKNOWN":
                    rf = "PASS"
                if not _keep_result(rf):
                    continue
                if code:
                    seen_bc.add(code)
                _append_item(
                    items,
                    barcode=code,
                    result=rf,
                    at=r.scanned_at,
                    source="工序扫码",
                    model_code=r.model_code or "",
                    machine=r.operator or "",
                    row_id=r.id,
                )
                if len(items) >= limit:
                    break
            if want_result in ("", "FAIL") and len(items) < limit:
                tickets = (
                    db.query(BoardRepairTicket)
                    .filter(
                        BoardRepairTicket.purchase_no == pn,
                        BoardRepairTicket.fail_station == st,
                        BoardRepairTicket.opened_at >= day_start,
                        BoardRepairTicket.opened_at < day_end,
                    )
                    .order_by(BoardRepairTicket.opened_at.desc())
                    .limit(limit)
                    .all()
                )
                fail_seen = {
                    (x.get("barcode") or "").strip()
                    for x in items
                    if (x.get("result") or "") == "FAIL"
                }
                for t in tickets:
                    if not _model_match(t.model_code, want_model):
                        continue
                    if not _keep_line(t):
                        continue
                    code = (t.barcode or "").strip()
                    if code and code in fail_seen:
                        continue
                    if code:
                        fail_seen.add(code)
                    _append_item(
                        items,
                        barcode=code,
                        result="FAIL",
                        at=t.opened_at,
                        source="维修单",
                        model_code=t.model_code or "",
                        machine=t.opened_by or "",
                        row_id=t.id,
                    )
                    if len(items) >= limit:
                        break

    # 排序：时间倒序
    items.sort(key=lambda x: x.get("tested_at") or "", reverse=True)
    truncated = len(items) > limit
    items = items[:limit]
    pass_count = sum(1 for x in items if _classify_pf(x.get("result")) == "PASS")
    fail_count = sum(1 for x in items if _classify_pf(x.get("result")) == "FAIL")
    return {
        "purchase_no": pn,
        "line_key": want_line_key,
        "station": st,
        "station_label": _STATION_LABELS.get(st, st),
        "model_code": want_model,
        "day": day_to,
        "day_from": day_from,
        "day_to": day_to,
        "days": days_n,
        "result_filter": want_result,
        "total": len(items),
        "pass_count": pass_count,
        "fail_count": fail_count,
        "truncated": truncated,
        "items": items,
    }


# SMT 设备侧仍走订单汇总；线体页只聚合人工过站（工序扫码表）
_BY_LINE_SKIP_PLANTS = frozenset(
    {
        "smt_load",
        "spi",
        "smt_bind",
        "smt",
        "aoi_t",
        "aoi_b",
        # 炉前/炉后 AOI 以设备表为准，不进线体人工账号
        "pre_oven",
        "post_oven",
    }
)


def _is_machine_operator(operator: str) -> bool:
    op = (operator or "").strip().lower()
    if not op:
        return False
    return op.startswith("post-oven-aoi:") or op.startswith("post-oven:")

_BY_LINE_STATION_ORDER = (
    "prep",
    "plugin",
    "pre_oven",
    "post_oven",
    "post_solder",
    "ict",
    "burn",
    "ate",
    "coating_load",
    "coating",
    "qa",
    "packing",
    "assy",
    "assy_fct",
    "assy_aging",
    "repair",
    "repair_qa",
)


def _build_operator_work_line_maps(db: Session) -> tuple[dict[str, str], dict[str, dict[str, str]]]:
    """扫码 operator（多为显示名，也可能是工号）→ 线体；并附账号信息。"""
    from models import HrEmployee, User

    op_to_line: dict[str, str] = {}
    op_meta: dict[str, dict[str, str]] = {}

    def _remember(key: str, line: str, *, username: str = "", display_name: str = "", employee_no: str = "") -> None:
        k = (key or "").strip()
        if not k:
            return
        ln = (line or "").strip()
        if ln and k not in op_to_line:
            op_to_line[k] = ln
        meta = op_meta.setdefault(k, {"username": "", "display_name": "", "employee_no": "", "work_line": ""})
        if username and not meta["username"]:
            meta["username"] = username
        if display_name and not meta["display_name"]:
            meta["display_name"] = display_name
        if employee_no and not meta["employee_no"]:
            meta["employee_no"] = employee_no
        if ln and not meta["work_line"]:
            meta["work_line"] = ln

    users = db.query(User).all()
    emps = db.query(HrEmployee).all()
    emp_by_no = {(e.employee_no or "").strip(): e for e in emps if (e.employee_no or "").strip()}
    emp_by_name: dict[str, Any] = {}
    for e in emps:
        nm = (e.name or "").strip()
        if nm and nm not in emp_by_name:
            emp_by_name[nm] = e

    for u in users:
        uname = (u.username or "").strip()
        dname = (u.display_name or "").strip()
        emp = emp_by_no.get(uname)
        if emp is None and dname:
            emp = emp_by_name.get(dname)
        line = ((emp.work_line if emp else None) or "").strip()
        emp_no = ((emp.employee_no if emp else None) or uname or "").strip()
        show = dname or uname
        _remember(uname, line, username=uname, display_name=show, employee_no=emp_no)
        if dname and dname != uname:
            _remember(dname, line, username=uname, display_name=show, employee_no=emp_no)

    for e in emps:
        emp_no = (e.employee_no or "").strip()
        nm = (e.name or "").strip()
        line = (e.work_line or "").strip()
        _remember(emp_no, line, username=emp_no, display_name=nm or emp_no, employee_no=emp_no)
        if nm:
            _remember(nm, line, username=emp_no, display_name=nm, employee_no=emp_no)

    return op_to_line, op_meta


def _normalize_manual_station(station: str) -> str:
    from plant_station import is_smt_face_station, to_plant_station

    raw = (station or "").strip()
    if not raw:
        return ""
    if is_smt_face_station(raw):
        return ""
    plant = to_plant_station(raw)
    if plant in _BY_LINE_SKIP_PLANTS:
        return ""
    # 旧别名
    if plant == "insert":
        plant = "plugin"
    return plant


@router.get("/by-line")
def today_production_by_line(
    keyword: str = "",
    work_line: str = Query("", description="线体筛选，空=全部"),
    day: str = Query("", description="锚定日 YYYY-MM-DD，默认今天"),
    days: int = Query(1, ge=1, le=31),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """非 SMT：按人事线体 → 账号，汇总当日工序扫码 / 成型确认。"""
    _require_planner(principal)
    from models import ProcessScanRecord, StationManualConfirm
    from routers.orders import _china_day_window

    day_start, day_end, day_from, day_to, days_n = _china_day_window(day, days)
    op_to_line, op_meta = _build_operator_work_line_maps(db)

    rows = (
        db.query(
            ProcessScanRecord.operator,
            ProcessScanRecord.station,
            ProcessScanRecord.final_result,
            ProcessScanRecord.manual_result,
            ProcessScanRecord.ori_result,
            func.count(ProcessScanRecord.id),
        )
        .filter(
            ProcessScanRecord.scanned_at >= day_start,
            ProcessScanRecord.scanned_at < day_end,
            ~ProcessScanRecord.operator.like("post-oven-aoi:%"),
            ~ProcessScanRecord.operator.like("post-oven:%"),
        )
        .group_by(
            ProcessScanRecord.operator,
            ProcessScanRecord.station,
            ProcessScanRecord.final_result,
            ProcessScanRecord.manual_result,
            ProcessScanRecord.ori_result,
        )
        .all()
    )

    # line -> operator_key -> {stations, pass, fail, total, meta}
    bucket: dict[str, dict[str, dict[str, Any]]] = {}
    station_totals: dict[str, int] = {}
    pass_total = 0
    fail_total = 0
    scan_total = 0

    want_line = (work_line or "").strip()
    kw = (keyword or "").strip().lower()

    def _ingest(op_raw: str, plant: str, n: int, pf: str) -> None:
        nonlocal pass_total, fail_total, scan_total
        if not plant or n <= 0:
            return
        if _is_machine_operator(op_raw):
            return
        key = (op_raw or "").strip() or "（未记账号）"
        line = op_to_line.get(key, "") or "未分配线体"
        if want_line and line != want_line:
            return
        meta = op_meta.get(key) or {
            "username": "",
            "display_name": key,
            "employee_no": "",
            "work_line": line if line != "未分配线体" else "",
        }
        label = (meta.get("display_name") or key).strip() or key
        uname = (meta.get("username") or "").strip()
        emp_no = (meta.get("employee_no") or "").strip()
        if kw:
            blob = " ".join([line, label, uname, emp_no, key, plant]).lower()
            if kw not in blob:
                return

        line_map = bucket.setdefault(line, {})
        acc = line_map.get(key)
        if acc is None:
            acc = {
                "operator": key,
                "username": uname,
                "display_name": label,
                "employee_no": emp_no,
                "work_line": line if line != "未分配线体" else "",
                "total": 0,
                "pass_total": 0,
                "fail_total": 0,
                "stations": {},
                "station_pass": {},
                "station_fail": {},
            }
            line_map[key] = acc

        acc["total"] += n
        acc["stations"][plant] = int(acc["stations"].get(plant, 0) or 0) + n
        if pf == "FAIL":
            acc["fail_total"] += n
            acc["station_fail"][plant] = int(acc["station_fail"].get(plant, 0) or 0) + n
            fail_total += n
        else:
            acc["pass_total"] += n
            acc["station_pass"][plant] = int(acc["station_pass"].get(plant, 0) or 0) + n
            pass_total += n
        station_totals[plant] = int(station_totals.get(plant, 0) or 0) + n
        scan_total += n

    for operator, station, final_r, manual_r, ori_r, cnt in rows:
        plant = _normalize_manual_station(station or "")
        if not plant:
            continue
        pf = _classify_pf(final_r or manual_r or ori_r or "PASS")
        if pf == "UNKNOWN":
            pf = "PASS"
        _ingest((operator or "").strip(), plant, int(cnt or 0), pf)

    # 成型等人工确认（无条码扫码）
    prep_rows = (
        db.query(
            StationManualConfirm.confirmed_by,
            StationManualConfirm.station,
            func.count(StationManualConfirm.id),
        )
        .filter(
            StationManualConfirm.status == "done",
            StationManualConfirm.confirmed_at.isnot(None),
            StationManualConfirm.confirmed_at >= day_start,
            StationManualConfirm.confirmed_at < day_end,
        )
        .group_by(StationManualConfirm.confirmed_by, StationManualConfirm.station)
        .all()
    )
    for confirmed_by, station, cnt in prep_rows:
        plant = _normalize_manual_station(station or "prep") or "prep"
        if plant in _BY_LINE_SKIP_PLANTS:
            continue
        _ingest((confirmed_by or "").strip(), plant, int(cnt or 0), "PASS")

    # 稳定列顺序：预定义 + 其它出现过的站
    seen_extra = sorted(k for k in station_totals.keys() if k not in _BY_LINE_STATION_ORDER)
    station_cols = [s for s in _BY_LINE_STATION_ORDER if s in station_totals] + seen_extra
    station_defs = [
        {
            "key": s,
            "label": _STATION_LABELS.get(s) or s,
        }
        for s in station_cols
    ]

    lines_out: list[dict[str, Any]] = []
    for line_name, acc_map in bucket.items():
        accounts = list(acc_map.values())
        accounts.sort(key=lambda x: (-int(x.get("total") or 0), str(x.get("display_name") or "")))
        line_total = sum(int(a.get("total") or 0) for a in accounts)
        line_pass = sum(int(a.get("pass_total") or 0) for a in accounts)
        line_fail = sum(int(a.get("fail_total") or 0) for a in accounts)
        line_stations: dict[str, int] = {}
        for a in accounts:
            for sk, sv in (a.get("stations") or {}).items():
                line_stations[sk] = int(line_stations.get(sk, 0) or 0) + int(sv or 0)
        lines_out.append(
            {
                "work_line": line_name,
                "account_count": len(accounts),
                "total": line_total,
                "pass_total": line_pass,
                "fail_total": line_fail,
                "stations": line_stations,
                "accounts": accounts,
            }
        )

    def _line_sort_key(x: dict[str, Any]) -> tuple:
        name = str(x.get("work_line") or "")
        unk = 1 if name == "未分配线体" else 0
        return (unk, -int(x.get("total") or 0), name)

    lines_out.sort(key=_line_sort_key)

    work_lines = [x["work_line"] for x in lines_out if x.get("work_line")]

    return {
        "source": "pmc-today-by-line",
        "title": "今日生产·线体",
        "day": day_to,
        "day_from": day_from,
        "day_to": day_to,
        "days": days_n,
        "scan_total": scan_total,
        "pass_total": pass_total,
        "fail_total": fail_total,
        "line_count": len(lines_out),
        "account_count": sum(int(x.get("account_count") or 0) for x in lines_out),
        "station_totals": station_totals,
        "station_defs": station_defs,
        "work_lines": work_lines,
        "lines": lines_out,
    }
