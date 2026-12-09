"""品质板码追溯：序列号 → 生产日（首次有效过站）→ 同日同工单/同线明细。"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any, Optional

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from board_gate import STATION_LABELS, norm_barcode
from models import ProcessScanRecord, ProductionOrder
from order_barcode_lookup import lookup_order_by_barcode

_FAIL_RESULTS = frozenset({"FAIL", "FAILED", "NG", "NOK", "REJECT", "BAD"})
_PASS_RESULTS = frozenset({"PASS", "OK", "SUCCESS", "GOOD", "PASSING"})
_EXPORT_LIMIT = 20000


def batch_trace_barcodes(*_args, **_kwargs) -> list[dict]:
    return []


def batch_trace_summary(*_args, **_kwargs) -> dict[str, Any]:
    return {"total": 0, "items": [], "stations": [], "summary": "请使用板码追溯生产日查询"}


def lookup_barcode_trace(db: Session, barcode: str) -> dict[str, Any]:
    """兼容旧接口：转发为生产日追溯摘要（不含同行列表）。"""
    try:
        data = trace_production_day(db, barcode, scope="order", include_items=False)
    except ValueError as e:
        return {
            "barcode": (barcode or "").strip(),
            "barcode_norm": norm_barcode(barcode or "") or (barcode or "").strip(),
            "found": False,
            "summary": str(e),
            "local_inbound": [],
            "legacy_packing": [],
            "legacy_in_local_scans": [],
            "process_scans": [],
        }
    return {
        "barcode": data.get("barcode") or "",
        "barcode_norm": data.get("barcode") or "",
        "found": bool(data.get("found")),
        "summary": data.get("summary") or "",
        "match_mode": "exact" if data.get("found") else "none",
        "local_inbound": [],
        "legacy_packing": [],
        "legacy_in_local_scans": [],
        "process_scans": list(data.get("process_scans") or []),
        "production_day": data,
    }


def search_batch_trace_options(*_args, **_kwargs) -> list[dict]:
    return []


def _day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min)
    end = start + timedelta(days=1)
    return start, end


def _is_valid_pass_result(final_result: Optional[str]) -> bool:
    fr = (final_result or "").strip().upper()
    if not fr:
        return True
    if fr in _FAIL_RESULTS:
        return False
    if fr in _PASS_RESULTS:
        return True
    return True


def _valid_pass_filter():
    """SQL 侧排除明确 FAIL；空值视为有效过站。"""
    fr = func.upper(func.trim(func.coalesce(ProcessScanRecord.final_result, "")))
    return ~fr.in_(list(_FAIL_RESULTS))


def _station_label(station: str) -> str:
    st = (station or "").strip()
    return STATION_LABELS.get(st, st) if st else ""


def _fmt_dt(v: Optional[datetime]) -> Optional[str]:
    if not v:
        return None
    try:
        return v.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return str(v)


def _as_day(v: datetime) -> date:
    return v.date() if isinstance(v, datetime) else date.today()


def _barcode_candidates(raw: str) -> list[str]:
    text = (raw or "").strip()
    out: list[str] = []
    seen: set[str] = set()

    def add(v: str) -> None:
        s = (v or "").strip()
        if not s:
            return
        key = s.upper()
        if key in seen:
            return
        seen.add(key)
        out.append(s)

    add(text)
    add(norm_barcode(text) or "")
    add(text.upper())
    try:
        from barcode_print_service import normalize_barcode

        add(normalize_barcode(text))
    except Exception:
        pass
    return out


def _first_valid_scan(db: Session, barcode: str) -> Optional[ProcessScanRecord]:
    cands = _barcode_candidates(barcode)
    if not cands:
        return None
    upper = [c.upper() for c in cands]
    row = (
        db.query(ProcessScanRecord)
        .filter(func.upper(func.trim(ProcessScanRecord.barcode)).in_(upper))
        .filter(_valid_pass_filter())
        .order_by(ProcessScanRecord.scanned_at.asc(), ProcessScanRecord.id.asc())
        .first()
    )
    return row


def _append_device_test_scans(
    db: Session, upper: list[str], out: list[dict[str, Any]]
) -> None:
    """ATE/AOI/ICT 机测结果并入本板时间线（无工序扫码时也能查到）。"""
    specs: list[tuple[str, str, str, Any, Any]] = []
    try:
        from models import AteBoardResult, AoiBoardResult, IctBoardResult

        specs = [
            ("ate", "ATE测试", AteBoardResult, AteBoardResult.tested_at, AteBoardResult.id),
            ("aoi", "AOI", AoiBoardResult, AoiBoardResult.tested_at, AoiBoardResult.id),
            ("ict", "ICT", IctBoardResult, IctBoardResult.tested_at, IctBoardResult.id),
        ]
    except Exception:
        try:
            from models import AteBoardResult

            specs = [
                ("ate", "ATE测试", AteBoardResult, AteBoardResult.tested_at, AteBoardResult.id),
            ]
        except Exception:
            return

    for source, label, model, time_col, id_col in specs:
        try:
            q = db.query(model).filter(func.upper(func.trim(model.barcode)).in_(upper))
            if time_col is not None:
                q = q.order_by(time_col.asc().nullslast(), id_col.asc())
            else:
                q = q.order_by(id_col.asc())
            rows = q.limit(100).all()
        except Exception:
            continue
        for r in rows:
            fr = (getattr(r, "result", None) or getattr(r, "final_result", None) or "").strip()
            at = (
                getattr(r, "tested_at", None)
                or getattr(r, "end_time", None)
                or getattr(r, "synced_at", None)
            )
            prog = (getattr(r, "program_name", None) or "").strip()
            station_label = f"{label}" + (f"·{prog}" if prog else "")
            op = (
                getattr(r, "operator", None)
                or getattr(r, "operator_name", None)
                or getattr(r, "operator_no", None)
                or ""
            )
            out.append(
                {
                    "id": int(getattr(r, "id", 0) or 0),
                    "barcode": (getattr(r, "barcode", None) or "").strip(),
                    "station": source,
                    "station_label": station_label,
                    "purchase_no": (getattr(r, "purchase_no", None) or getattr(r, "work_order_no", None) or "").strip()
                    or None,
                    "model_code": (getattr(r, "part_no", None) or getattr(r, "model_code", None) or "").strip()
                    or None,
                    "customer_id": (getattr(r, "customer_id", None) or "").strip() or None,
                    "operator": (op or "").strip() or None,
                    "scanned_at": _fmt_dt(at if isinstance(at, datetime) else None),
                    "ori_result": fr or None,
                    "manual_result": None,
                    "final_result": fr or None,
                    "result_label": fr or "—",
                    "source": source,
                }
            )


def _first_device_test_at(
    db: Session, barcode: str
) -> tuple[Optional[datetime], str, str, str, str, str]:
    """无工序过站时，用最早机测时间作生产日线索。返回 (at, station, operator, pn, model, source)."""
    cands = _barcode_candidates(barcode)
    if not cands:
        return None, "", "", "", "", ""
    upper = [c.upper() for c in cands]
    best: Optional[tuple[datetime, str, str, str, str, str]] = None
    try:
        from models import AteBoardResult

        rows = (
            db.query(AteBoardResult)
            .filter(func.upper(func.trim(AteBoardResult.barcode)).in_(upper))
            .order_by(AteBoardResult.tested_at.asc().nullslast(), AteBoardResult.id.asc())
            .limit(5)
            .all()
        )
        for r in rows:
            at = r.tested_at or r.synced_at
            if not isinstance(at, datetime):
                continue
            prog = (r.program_name or "").strip()
            st = f"ATE测试" + (f"·{prog}" if prog else "")
            cand = (
                at,
                st,
                (r.operator or "").strip(),
                (r.purchase_no or r.work_order_no or "").strip(),
                (r.part_no or "").strip(),
                "ate",
            )
            if best is None or at < best[0]:
                best = cand
    except Exception:
        pass
    if not best:
        return None, "", "", "", "", ""
    return best


def _list_process_scans(db: Session, barcode: str, *, limit: int = 500) -> list[dict[str, Any]]:
    """本板全部过站/机测实绩（含 FAIL），按时间升序。只读，不写扫码表。"""
    cands = _barcode_candidates(barcode)
    if not cands:
        return []
    upper = [c.upper() for c in cands]
    rows = (
        db.query(ProcessScanRecord)
        .filter(func.upper(func.trim(ProcessScanRecord.barcode)).in_(upper))
        .order_by(ProcessScanRecord.scanned_at.asc(), ProcessScanRecord.id.asc())
        .limit(max(1, min(int(limit or 500), 2000)))
        .all()
    )
    out: list[dict[str, Any]] = []
    seen_ids: set[int] = set()
    for r in rows:
        rid = int(r.id)
        if rid in seen_ids:
            continue
        seen_ids.add(rid)
        fr = (getattr(r, "final_result", None) or "").strip()
        out.append(
            {
                "id": rid,
                "barcode": (r.barcode or "").strip(),
                "station": (r.station or "").strip(),
                "station_label": _station_label(r.station or ""),
                "purchase_no": (r.purchase_no or "").strip() or None,
                "model_code": (r.model_code or "").strip() or None,
                "customer_id": (r.customer_id or "").strip() or None,
                "operator": (r.operator or "").strip() or None,
                "scanned_at": _fmt_dt(r.scanned_at),
                "ori_result": (getattr(r, "ori_result", None) or "").strip() or None,
                "manual_result": (getattr(r, "manual_result", None) or "").strip() or None,
                "final_result": fr or None,
                "result_label": fr or "—",
                "source": "process_scan",
            }
        )
    # 包装入箱在 order_scans，也算终端过站实绩，附在末尾（若有）
    try:
        from models import OrderScan

        packs = (
            db.query(OrderScan)
            .filter(func.upper(func.trim(OrderScan.barcode)).in_(upper))
            .order_by(OrderScan.scanned_at.asc(), OrderScan.id.asc())
            .limit(20)
            .all()
        )
        for p in packs:
            st = (p.status or "").strip().lower()
            status_label = {
                "pending": "已入箱待发",
                "shipped": "已发货",
                "inbound": "包装入库",
            }.get(st, st or "包装")
            out.append(
                {
                    "id": int(p.id),
                    "barcode": (p.barcode or "").strip(),
                    "station": "packing",
                    "station_label": "包装入库",
                    "purchase_no": (p.purchase_no or "").strip() or None,
                    "model_code": None,
                    "customer_id": None,
                    "operator": (p.operator or "").strip() or None,
                    "scanned_at": _fmt_dt(p.scanned_at),
                    "ori_result": None,
                    "manual_result": None,
                    "final_result": st or None,
                    "result_label": status_label,
                    "source": "order_scan",
                }
            )
    except Exception:
        pass
    _append_device_test_scans(db, upper, out)
    out.sort(key=lambda x: (x.get("scanned_at") or "", int(x.get("id") or 0)))
    return out


def _resolve_work_line(db: Session, purchase_no: str, model_code: str = "") -> str:
    pn = (purchase_no or "").strip()
    if not pn:
        return ""
    q = db.query(ProductionOrder).filter(
        or_(
            ProductionOrder.source_so_no == pn,
            ProductionOrder.mo_no == pn,
            ProductionOrder.source_plan_no == pn,
        )
    )
    mc = (model_code or "").strip()
    rows = q.order_by(ProductionOrder.id.desc()).limit(40).all()
    if mc:
        matched = [
            r
            for r in rows
            if (r.material_code or "").strip().upper() == mc.upper()
            or (r.code_pcba or "").strip().upper() == mc.upper()
        ]
        if matched:
            rows = matched
    for r in rows:
        line = (
            (r.work_line_smt or "").strip()
            or (r.work_line or "").strip()
            or (r.work_line_dip or "").strip()
        )
        if line:
            return line
    return ""


def _purchase_nos_on_line(db: Session, work_line: str) -> list[str]:
    line = (work_line or "").strip()
    if not line:
        return []
    keys = {line, line.upper()}
    # 兼容 HZ/SMT-L01 与 SMT-L01
    if "/" in line:
        keys.add(line.split("/")[-1])
        keys.add(line.split("/")[-1].upper())
    rows = (
        db.query(ProductionOrder.source_so_no, ProductionOrder.mo_no)
        .filter(
            or_(
                ProductionOrder.work_line_smt.in_(list(keys)),
                ProductionOrder.work_line.in_(list(keys)),
                ProductionOrder.work_line_dip.in_(list(keys)),
            )
        )
        .limit(5000)
        .all()
    )
    out: list[str] = []
    seen: set[str] = set()
    for so, mo in rows:
        for v in (so, mo):
            s = (v or "").strip()
            if s and s not in seen:
                seen.add(s)
                out.append(s)
    return out


def _peer_rows(
    db: Session,
    *,
    purchase_nos: list[str],
    day: date,
    limit: int = _EXPORT_LIMIT,
) -> list[dict[str, Any]]:
    pns = [p.strip() for p in purchase_nos if (p or "").strip()]
    if not pns:
        return []
    start, end = _day_bounds(day)

    # 先收窄到窗口内有过站的板码，再算首次过站是否落在当日（避免全表 group）
    window_barcodes = (
        db.query(ProcessScanRecord.barcode)
        .filter(
            ProcessScanRecord.purchase_no.in_(pns),
            ProcessScanRecord.scanned_at >= start,
            ProcessScanRecord.scanned_at < end,
            _valid_pass_filter(),
        )
        .distinct()
        .all()
    )
    codes = [(r[0] or "").strip() for r in window_barcodes if (r[0] or "").strip()]
    if not codes:
        return []

    first_rows = (
        db.query(
            ProcessScanRecord.barcode,
            func.min(ProcessScanRecord.scanned_at).label("first_at"),
        )
        .filter(
            ProcessScanRecord.barcode.in_(codes),
            ProcessScanRecord.purchase_no.in_(pns),
            _valid_pass_filter(),
        )
        .group_by(ProcessScanRecord.barcode)
        .having(
            and_(
                func.min(ProcessScanRecord.scanned_at) >= start,
                func.min(ProcessScanRecord.scanned_at) < end,
            )
        )
        .order_by(func.min(ProcessScanRecord.scanned_at).asc())
        .limit(limit)
        .all()
    )
    if not first_rows:
        return []

    want = {((r.barcode or "").strip()): r.first_at for r in first_rows if (r.barcode or "").strip()}
    detail_map: dict[str, ProcessScanRecord] = {}
    if want:
        cand_rows = (
            db.query(ProcessScanRecord)
            .filter(
                ProcessScanRecord.barcode.in_(list(want.keys())),
                ProcessScanRecord.purchase_no.in_(pns),
                ProcessScanRecord.scanned_at >= start,
                ProcessScanRecord.scanned_at < end,
                _valid_pass_filter(),
            )
            .order_by(ProcessScanRecord.scanned_at.asc(), ProcessScanRecord.id.asc())
            .all()
        )
        for row in cand_rows:
            bc = (row.barcode or "").strip()
            if not bc or bc in detail_map:
                continue
            first_at = want.get(bc)
            if first_at and row.scanned_at == first_at:
                detail_map[bc] = row

    items: list[dict[str, Any]] = []
    for bc, first_at in sorted(want.items(), key=lambda x: (x[1] or datetime.min, x[0])):
        row = detail_map.get(bc)
        items.append(
            {
                "barcode": bc,
                "purchase_no": (row.purchase_no if row else "") or "",
                "model_code": (row.model_code if row else "") or "",
                "first_station": (row.station if row else "") or "",
                "first_station_label": _station_label(row.station if row else ""),
                "first_operator": (row.operator if row else "") or "",
                "first_pass_at": _fmt_dt(first_at),
                "production_day": day.isoformat(),
            }
        )
    return items


def trace_production_day(
    db: Session,
    barcode: str,
    *,
    scope: str = "order",
    include_items: bool = True,
    limit: int = _EXPORT_LIMIT,
) -> dict[str, Any]:
    """
    scope=order：同日同工单；scope=line：同日同线。
    生产日 = 该序列号首次有效过站日期。
    """
    raw = (barcode or "").strip()
    if len(raw) < 4:
        raise ValueError("序列号过短")

    scope_key = (scope or "board").strip().lower()
    if scope_key not in ("board", "order", "line"):
        raise ValueError("scope 仅支持 board / order / line")

    order_hit = lookup_order_by_barcode(db, raw)
    resolved = (order_hit.get("barcode") or raw).strip()
    purchase_no = (order_hit.get("purchase_no") or "").strip()
    model_code = (order_hit.get("model_code") or "").strip()

    first = _first_valid_scan(db, resolved) or _first_valid_scan(db, raw)
    day_source = "process_scan"
    first_at: Optional[datetime] = None
    first_station = ""
    first_operator = ""

    if first:
        resolved = (first.barcode or resolved).strip()
        first_at = first.scanned_at
        first_station = (first.station or "").strip()
        first_operator = (first.operator or "").strip()
        if not purchase_no:
            purchase_no = (first.purchase_no or "").strip()
        if not model_code:
            model_code = (first.model_code or "").strip()
    else:
        # 无工序过站：先用 ATE/机测时间，再退打印/镭雕推定
        day_source = "estimated"
        ate_at, ate_st, ate_op, ate_pn, ate_mc, ate_src = _first_device_test_at(db, resolved)
        if ate_at is None and raw.upper() != resolved.upper():
            ate_at, ate_st, ate_op, ate_pn, ate_mc, ate_src = _first_device_test_at(db, raw)
        if ate_at is not None:
            first_at = ate_at
            first_station = ate_st
            first_operator = ate_op
            day_source = ate_src or "ate"
            if not purchase_no:
                purchase_no = ate_pn
            if not model_code:
                model_code = ate_mc
    if first_at is None:
        # 兜底：打印时间 / 镭雕日（推定）
        day_source = "estimated"
        try:
            from barcode_print_service import lookup_barcode
            from models import BarcodePrintRecord

            pr = lookup_barcode(db, resolved) or lookup_barcode(db, raw)
            if pr and pr.get("ok"):
                rid = pr.get("print_record_id")
                if rid:
                    rec = (
                        db.query(BarcodePrintRecord)
                        .filter(BarcodePrintRecord.id == int(rid))
                        .first()
                    )
                    if rec and isinstance(rec.printed_at, datetime):
                        first_at = rec.printed_at
                        day_source = "print"
                if not purchase_no:
                    purchase_no = (pr.get("purchase_no") or pr.get("order_no") or "").strip()
                if not model_code:
                    model_code = (pr.get("model_code") or pr.get("pcba_code") or "").strip()
        except Exception:
            pass
        if first_at is None:
            try:
                from laser_service import find_laser_batch_for_barcode

                batch = find_laser_batch_for_barcode(db, resolved) or find_laser_batch_for_barcode(
                    db, raw
                )
                if batch and (getattr(batch, "laser_date", None) or ""):
                    ld = str(batch.laser_date).strip()
                    # YYMMDD
                    if len(ld) == 6 and ld.isdigit():
                        first_at = datetime(2000 + int(ld[0:2]), int(ld[2:4]), int(ld[4:6]))
                        day_source = "laser"
                    elif len(ld) == 8 and ld.isdigit():
                        first_at = datetime(int(ld[0:4]), int(ld[4:6]), int(ld[6:8]))
                        day_source = "laser"
                if batch and not purchase_no:
                    purchase_no = (batch.purchase_no or "").strip()
            except Exception:
                pass

    if first_at is None:
        raise ValueError("未找到该序列号的过站/机测/打印记录，无法判定生产日")

    prod_day = _as_day(first_at)
    work_line = _resolve_work_line(db, purchase_no, model_code)

    purchase_nos: list[str] = []
    if scope_key == "board":
        scope_label = "仅本板"
        purchase_nos = [purchase_no] if purchase_no else []
    elif scope_key == "line":
        if not work_line:
            raise ValueError("该序列号对应工单未排线体，无法按同日同线展开")
        purchase_nos = _purchase_nos_on_line(db, work_line)
        if purchase_no and purchase_no not in purchase_nos:
            purchase_nos.append(purchase_no)
        scope_label = f"同日同线（{work_line}）"
    else:
        if not purchase_no:
            raise ValueError("未能解析工单号，无法按同日同工单展开")
        purchase_nos = [purchase_no]
        scope_label = "同日同工单"

    day_source_label = {
        "process_scan": "首次有效过站",
        "ate": "ATE机测",
        "aoi": "AOI",
        "ict": "ICT",
        "print": "打印时间（推定）",
        "laser": "镭雕日期（推定）",
        "estimated": "推定",
    }.get(day_source, day_source)

    # 仅「真实工序过站日」才允许展开同行；机测/推定日不圈同行，避免空表误导
    can_list_peers = day_source == "process_scan" and scope_key in ("order", "line")
    peers_note = ""
    items: list[dict[str, Any]] = []
    if include_items and can_list_peers:
        items = _peer_rows(db, purchase_nos=purchase_nos, day=prod_day, limit=limit)
        if not items:
            peers_note = "该生产日在所选范围内未找到首次过站同行序列号"
    elif include_items and scope_key == "board":
        peers_note = "当前为「仅本板」：只看本序列号过站/机测，不展开同行。"
    elif include_items and not can_list_peers:
        peers_note = (
            f"时间来源为「{day_source_label}」，无工序过站实绩，不能按过站展开同行明细。"
            "本板机测/摘要仍可查看；待工序过站后再导出同行。"
        )

    target = {
        "barcode": resolved,
        "purchase_no": purchase_no,
        "model_code": model_code,
        "work_line": work_line,
        "production_day": prod_day.isoformat(),
        "first_pass_at": _fmt_dt(first_at),
        "first_station": first_station,
        "first_station_label": first_station
        if first_station.startswith(("ATE", "AOI", "ICT"))
        else _station_label(first_station),
        "first_operator": first_operator,
        "day_source": day_source,
        "day_source_label": day_source_label,
        "order_source": (order_hit.get("source") or "") if order_hit.get("ok") else "",
        "can_list_peers": can_list_peers,
    }

    process_scans = _list_process_scans(db, resolved)
    if not process_scans and raw.upper() != resolved.upper():
        process_scans = _list_process_scans(db, raw)

    if can_list_peers:
        summary = (
            f"{resolved} 生产日 {prod_day.isoformat()}（{day_source_label}），"
            f"本板过站 {len(process_scans)} 条，{scope_label}共 {len(items)} 块"
        )
    else:
        summary = (
            f"{resolved} 生产日 {prod_day.isoformat()}（{day_source_label}），"
            f"本板过站 {len(process_scans)} 条"
            + ("，不可展开同行" if not can_list_peers else "")
        )

    return {
        "found": True,
        "barcode": resolved,
        "query_barcode": raw,
        "scope": scope_key,
        "scope_label": scope_label,
        "summary": summary,
        "target": target,
        "can_list_peers": can_list_peers,
        "peers_note": peers_note,
        "total": len(items),
        "items": items,
        "process_scans": process_scans,
        "process_scan_count": len(process_scans),
    }


def build_production_day_xlsx(data: dict[str, Any]) -> bytes:
    from io import BytesIO

    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "同日序列号"
    target = data.get("target") or {}
    ws.append(
        [
            "查询序列号",
            "生产日",
            "范围",
            "工单号",
            "机型",
            "线体",
            "首站",
            "首站时间",
            "时间来源",
        ]
    )
    ws.append(
        [
            data.get("barcode") or "",
            target.get("production_day") or "",
            data.get("scope_label") or "",
            target.get("purchase_no") or "",
            target.get("model_code") or "",
            target.get("work_line") or "",
            target.get("first_station_label") or target.get("first_station") or "",
            target.get("first_pass_at") or "",
            target.get("day_source_label") or "",
        ]
    )
    ws.append([])
    ws.append(
        [
            "序列号",
            "工单号",
            "机型",
            "生产日",
            "首次过站时间",
            "首站",
            "操作员",
        ]
    )
    for row in data.get("items") or []:
        ws.append(
            [
                row.get("barcode") or "",
                row.get("purchase_no") or "",
                row.get("model_code") or "",
                row.get("production_day") or "",
                row.get("first_pass_at") or "",
                row.get("first_station_label") or row.get("first_station") or "",
                row.get("first_operator") or "",
            ]
        )
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()
