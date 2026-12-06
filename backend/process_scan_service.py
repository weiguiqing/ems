"""产线工序扫码卡控：按机型工序对照（SMT-AOI / 插件 / 后焊 / ICT / 三防）。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from board_gate import (
    STATION_ASSY,
    STATION_ASSY_FCT,
    STATION_ATE,
    STATION_BURN,
    STATION_COATING,
    STATION_ICT,
    STATION_LABELS,
    STATION_PLUGIN,
    STATION_POST_OVEN,
    STATION_POST_SOLDER,
    STATION_PRE_OVEN,
    STATION_PREP,
    STATION_SMT,
    VALID_STATIONS,
    check_aoi_pass,
    check_ict_effective_pass,
    check_post_oven_pass,
    check_pre_oven_aoi_pass,
    existing_scan,
    has_station,
    is_enjiu_context,
    is_pass,
    norm_barcode,
    resolve_customer_id,
)
from laser_service import find_laser_batch_for_barcode
from models import ErpSalesOrder, ProcessScanRecord, ProductionOrder, SrmOrder
from pcba_barcode import is_enjiu_barcode, parse_pcba_barcode
from process_route_service import resolve_scan_gate_steps
from barcode_print_index import PrintHit, iter_print_batches, lookup_print_barcode, parse_print_barcode
from timeutil import now_shanghai


def _normalize_process_barcode(raw: str) -> str:
    """规范工序条码；恩玖常见缺前导 0 的 15 位残码自动补全。

    注意：本厂板码也常为 15 位纯数字（如 000040004940113）。
    一律「补 0 变 16 位」会误伤板码，导致对不上条码打印登记。
    仅当 15 位残码本身不以 0 开头（像扫枪丢掉恩玖 16 位前的 0）时才补。
    """
    code = norm_barcode(raw)
    if code.isdigit() and len(code) == 15 and not code.startswith("0"):
        padded = "0" + code
        if is_enjiu_barcode(padded):
            return padded
    return code


def _same_so_family(a: str, b: str) -> bool:
    """同系列分单（如 100CGDD…19562-1 / -2）视为同一板流转族。"""
    try:
        from aoi_match_service import same_po_family

        return same_po_family(a, b)
    except Exception:
        x, y = (a or "").strip(), (b or "").strip()
        return bool(x and y and x == y)


def _load_so_mrs_route(
    db: Session, so_no: str, material_code: str = ""
) -> Optional[dict[str, Any]]:
    """闸门路线：只认机型工艺流程图（so_no 仅用于解析客户内部码）。"""
    n = (so_no or "").strip()
    mc = (material_code or "").strip()
    if not mc:
        return None
    try:
        from model_process_flow_service import resolve_flow_mrs_route
        from mrs_route_exec import enabled_steps

        mrs = resolve_flow_mrs_route(db, model_code=mc, so_no=n)
        if mrs and enabled_steps(mrs):
            return mrs
    except Exception:
        return None
    return None


def _family_so_nos(db: Session, so_no: str) -> list[str]:
    start = (so_no or "").strip()
    if not start:
        return []
    try:
        from aoi_match_service import po_family

        base = po_family(start) or start
    except Exception:
        base = start.rsplit("-", 1)[0] if "-" in start else start
    rows = (
        db.query(ErpSalesOrder.so_no)
        .filter(
            or_(
                ErpSalesOrder.so_no == base,
                ErpSalesOrder.so_no == start,
                ErpSalesOrder.so_no.like(base + "-%"),
            )
        )
        .all()
    )
    nos = sorted(
        {(r[0] or "").strip() for r in rows if (r[0] or "").strip()},
        key=lambda x: (len(x), x),
    )
    return nos or [start]


def _route_covers_station(route: Optional[dict[str, Any]], station: str) -> bool:
    from mrs_route_exec import enabled_steps, normalize_station_code
    from plant_station import to_plant_station

    if not route:
        return False
    cur = to_plant_station(station) or normalize_station_code(station)
    for s in enabled_steps(route):
        rn = to_plant_station(str(s.get("route_no") or "")) or normalize_station_code(
            str(s.get("route_no") or "")
        )
        if rn == cur or (rn or "").upper() == (cur or "").upper():
            return True
    return False


def _ordered_enabled_route(route: dict[str, Any]) -> dict[str, Any]:
    """保留本单已勾选站及工程 seq（只卡上一道）；不增不减勾选项。

    组装单上的「包装」常在组装后（成品包装），不得排到组装前误卡。
    """
    from mrs_route_exec import enabled_steps
    from plant_station import PLANT_STATION_LABELS, to_plant_station

    # 按本单 seq 排序，避免全局序把「组装后包装」提到组装前
    raw = []
    for s in route.get("steps") or []:
        if not isinstance(s, dict) or s.get("enabled") is False:
            continue
        rn = to_plant_station(str(s.get("route_no") or "")) or str(s.get("route_no") or "")
        if not rn:
            continue
        raw.append(s)
    raw.sort(key=lambda s: int(s.get("seq") or 0))
    steps: list[dict[str, Any]] = []
    seen: set[str] = set()
    for s in raw:
        rn = to_plant_station(str(s.get("route_no") or "")) or str(s.get("route_no") or "")
        if rn in seen:
            continue
        seen.add(rn)
        row = dict(s)
        row["route_no"] = rn
        row["route_name"] = (s.get("route_name") or "").strip() or PLANT_STATION_LABELS.get(
            rn, rn
        )
        row["enabled"] = True
        steps.append(row)
    for i, s in enumerate(steps, start=1):
        s["seq"] = i
    if not steps:
        # 兜底：仍用 enabled_steps（含全局序）
        for s in enabled_steps(route):
            rn = to_plant_station(str(s.get("route_no") or "")) or str(s.get("route_no") or "")
            if not rn or rn in seen:
                continue
            seen.add(rn)
            row = dict(s)
            row["route_no"] = rn
            row["enabled"] = True
            steps.append(row)
        for i, s in enumerate(steps, start=1):
            s["seq"] = i
    return {"version": 1, "source": "so_enabled", "steps": steps}


def _merge_family_route(
    db: Session, so_no: str, station: str, material_code: str = ""
) -> tuple[Optional[dict[str, Any]], str]:
    """取「含当前站」的那张销售单工序卡（同系列分单里找），按料号行工序卡控。

    未勾包装就不卡包装；未勾 ATE 就不卡 ATE。不把兄弟单其它工序并进来强卡。
    """
    start = (so_no or "").strip()
    if not start:
        return None, ""
    mc = (material_code or "").strip()

    # 本单含当前站 → 用本单（按料号）
    own = _load_so_mrs_route(db, start, mc)
    if _route_covers_station(own, station) and own is not None:
        return _ordered_enabled_route(own), start

    # 否则在同系列分单中找含当前站的卡（仍只用那一张单该料号的勾选）
    for n in _family_so_nos(db, start):
        if n == start:
            continue
        route = _load_so_mrs_route(db, n, mc)
        if _route_covers_station(route, station) and route is not None:
            return _ordered_enabled_route(route), n

    if own is not None:
        return _ordered_enabled_route(own), start
    return None, ""


def _is_plausible_process_barcode(code: str, *, enjiu_ctx: bool) -> bool:
    """拒绝扫枪截断残码（如 063、26310010），避免同一块板被记成多条。"""
    from barcode_quality import is_plausible_aoi_barcode

    t = (code or "").strip()
    if not t:
        return False
    if is_enjiu_barcode(t):
        return True
    if parse_pcba_barcode(t):
        return True
    if enjiu_ctx or t.isdigit():
        # 恩玖工单/纯数字：必须完整 16 位
        return False
    # 与 SMT/AOI 同一套形态规则（含拒绝缺前缀的亿兰科残码）
    return is_plausible_aoi_barcode(t)


def _looks_like_board_print_code(code: str) -> bool:
    """是否像「条码打印登记」板码（含截断/粘连/缺前缀残码）。

    真码例：GL-2611180189-00026-A10；旧规则不认中间连字符，导致残码绕过「未登记」拦截。
    """
    import re

    if parse_print_barcode(code):
        return True
    t = re.sub(r"\s+", "", (code or "").strip().upper())
    if not t:
        return False
    # 双码粘连（扫枪连扫未切）
    if len(t) >= 30 and re.search(r"[A-Z]{1,4}-?\d{6,}.*[A-Z]{1,4}-?\d{6,}", t):
        return True
    # 标准/近标准：前缀 + 日流水 + 可选料号后缀
    if re.fullmatch(r"[A-Z]{1,4}-?\d{6,12}(?:-[A-Z0-9]+){0,3}", t) and len(t) >= 12:
        return True
    # 缺前缀残段但仍带料号尾（如 2611180796-00026-A10、L-261118…）
    if re.fullmatch(r"[A-Z]?-?\d{6,12}(?:-[A-Z0-9]+){1,3}", t) and len(t) >= 14:
        return True
    # 明显残段：以料号尾结尾但过短，或 GL- 未扫全
    if re.search(r"-000\d{2}-A\d+$", t) and len(t) < 22:
        return True
    if t.startswith("GL-") and len(t) < 20:
        return True
    return False


def _order_has_print_ranges(db: Session, purchase_no: str) -> bool:
    pn = (purchase_no or "").strip()
    if not pn:
        return False
    try:
        from barcode_print_service import load_bind_ranges_by_purchase

        return bool(load_bind_ranges_by_purchase(db, [pn]).get(pn) or [])
    except Exception:
        return False


def resolve_required_scan_mode(
    db: Session,
    *,
    purchase_no: str = "",
    model_code: str = "",
    station: str = "",
) -> str | None:
    """机型工艺流程图设定的单码/绑料强制：single/bind；未维护则 None（可自由切）。"""
    plant_in = (station or "").strip()
    mk = (model_code or "").strip()
    if not plant_in or not mk:
        return None
    try:
        from model_process_flow_service import resolve_flow_scan_mode

        mode = resolve_flow_scan_mode(
            db,
            model_code=mk,
            station=plant_in,
            so_no=(purchase_no or "").strip(),
        )
        if mode:
            return mode
    except Exception:
        return None
    return None


def _order_qty_for_scan(
    db: Session,
    purchase_no: str,
    model_code: str = "",
    *,
    line_key: str = "",
    batch_pur_qty: float | None = None,
) -> int:
    """本单本料号应扫上限：本行数量（line_key/打印数量）> 销售行 > 加工单 > 打印区间。"""
    pn = (purchase_no or "").strip()
    if not pn:
        return 0
    mk = (model_code or "").strip()
    lk = (line_key or "").strip()
    # 同料多行：优先本行数量，禁止拿整料号合计当上限
    if lk or (batch_pur_qty is not None and float(batch_pur_qty) > 1e-9):
        try:
            from engineering_service import normalize_code
            from models import SrmOrder

            want = normalize_code(mk) if mk else ""
            q = db.query(SrmOrder).filter(SrmOrder.purchase_no == pn)
            if lk:
                row = q.filter(SrmOrder.line_key == lk).first()
                if row:
                    return int(round(float(row.batch_pur_qty or 0)))
            if batch_pur_qty is not None and float(batch_pur_qty) > 1e-9:
                return int(round(float(batch_pur_qty)))
            if want:
                rows = [
                    o
                    for o in q.all()
                    if normalize_code(o.product_goods_no or "") == want
                ]
                if len(rows) == 1:
                    return int(round(float(rows[0].batch_pur_qty or 0)))
        except Exception:
            pass
    try:
        from models import ErpSalesOrderLine

        so = (
            db.query(ErpSalesOrder)
            .filter(ErpSalesOrder.so_no == pn)
            .order_by(ErpSalesOrder.id.desc())
            .first()
        )
        if so:
            q = db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.so_id == so.id)
            if mk:
                from engineering_service import normalize_code

                want = normalize_code(mk)
                lines = [
                    ln
                    for ln in q.all()
                    if normalize_code(ln.material_code or "") == want
                ]
            else:
                lines = q.all()
            # 同料多销售行：取最大单行，禁止两行相加
            if lines:
                return int(max(float(ln.qty or 0) for ln in lines))
    except Exception:
        pass
    try:
        mq = db.query(ProductionOrder).filter(ProductionOrder.source_so_no == pn)
        if mk:
            from engineering_service import normalize_code

            want = normalize_code(mk)
            mos = [
                m
                for m in mq.all()
                if normalize_code(getattr(m, "material_code", None) or "") == want
            ]
        else:
            mos = mq.all()
        total = int(sum(float(m.qty or 0) for m in mos))
        if total > 0:
            # 同料号多张加工单时取最大单张数量，避免把两张 2000 加成 4000
            if mk and mos:
                return int(max(float(m.qty or 0) for m in mos))
            return total
    except Exception:
        pass
    try:
        from barcode_print_service import expand_bind_range_codes, load_bind_ranges_by_purchase

        ranges = load_bind_ranges_by_purchase(db, [pn]).get(pn) or []
        if ranges:
            return len(expand_bind_range_codes(ranges, model_code=mk, limit=100000))
    except Exception:
        pass
    return 0


def _station_done_distinct(
    db: Session,
    purchase_no: str,
    station: str,
    model_code: str = "",
    *,
    line_key: str = "",
    batch_pur_qty: float | None = None,
) -> int:
    """本单本站已扫板码去重数（与右上角「本站已扫」一致）。

    同料多行时按打印区间批次过滤，与订单进度列表同一口径。
    """
    from engineering_service import normalize_code
    from mrs_route_exec import normalize_station_code, station_scan_aliases

    pn = (purchase_no or "").strip()
    st = normalize_station_code(station)
    if not pn or not st:
        return 0
    aliases = list(station_scan_aliases(st) or [st])
    q = db.query(ProcessScanRecord.barcode).filter(
        ProcessScanRecord.station.in_(aliases),
    )
    mk = (model_code or "").strip()
    if mk:
        want = normalize_code(mk)
        q = q.filter(
            or_(
                ProcessScanRecord.model_code == mk,
                ProcessScanRecord.model_code == want,
                ProcessScanRecord.model_code.ilike(want),
            )
        )
    batch_ids = None
    if (line_key or "").strip() or (
        batch_pur_qty is not None and float(batch_pur_qty) > 1e-9
    ):
        try:
            from device_board_archive import resolve_line_laser_batch_ids

            batch_ids = resolve_line_laser_batch_ids(
                db,
                purchase_no=pn,
                model_code=mk,
                line_key=line_key,
                batch_pur_qty=batch_pur_qty,
            )
        except Exception:
            batch_ids = None
    if batch_ids is not None:
        if not batch_ids:
            return 0
        q = q.filter(ProcessScanRecord.laser_batch_id.in_(batch_ids))
    else:
        try:
            from device_board_archive import _purchase_family_keys

            fam = list(_purchase_family_keys(pn) or [pn])
        except Exception:
            fam = [pn]
        q = q.filter(
            or_(
                ProcessScanRecord.purchase_no.in_(fam),
                ProcessScanRecord.purchase_no.like(f"{pn}-%"),
            )
        )
    return int(q.distinct().count() or 0)


def _order_key_for_work_order(db: Session, work_order: str) -> str:
    """打印记录里的工单号对到生产进度用的订单号。对不上就用工单号本身。"""
    wo = (work_order or "").strip()
    if not wo:
        return ""
    so = (
        db.query(ErpSalesOrder)
        .filter((ErpSalesOrder.so_no == wo) | (ErpSalesOrder.external_po_no == wo))
        .order_by(ErpSalesOrder.id.desc())
        .first()
    )
    if so:
        mo = (
            db.query(ProductionOrder)
            .filter(
                ProductionOrder.source_so_id == so.id,
                ~ProductionOrder.status.in_(["void", "draft"]),
            )
            .order_by(ProductionOrder.id.desc())
            .first()
        )
        if mo:
            from board_progress import _order_context

            key = (_order_context(db, mo)[0] or "").strip()
            if key:
                return key
        return (so.so_no or wo).strip()
    srm = (
        db.query(SrmOrder)
        .filter((SrmOrder.purchase_no == wo) | (SrmOrder.workorder_no == wo))
        .order_by(SrmOrder.id.desc())
        .first()
    )
    if srm and (srm.purchase_no or "").strip():
        return srm.purchase_no.strip()
    mo = (
        db.query(ProductionOrder)
        .filter(ProductionOrder.source_so_no == wo, ~ProductionOrder.status.in_(["void", "draft"]))
        .order_by(ProductionOrder.id.desc())
        .first()
    )
    if mo and (mo.source_so_no or "").strip():
        return mo.source_so_no.strip()
    return wo


def _apply_print_hit(db: Session, hit: PrintHit) -> tuple[str, str, str]:
    """打印命中 → (认单单号, 料号, 客户)。只跟打印工单映射，禁止按料号兜底挂到别的未结案单。"""
    wo = (hit.work_order or "").strip()
    pn = (_order_key_for_work_order(db, wo) or "").strip() if wo else ""
    if not pn:
        pn = wo
    return pn, hit.pcba, hit.customer


def _unique_open_purchase_for_pcba(db: Session, pcba: str) -> str:
    """仅用于「本单打印批次列表」展示兜底；过站认单禁止走这条。"""
    from engineering_service import normalize_code

    code = normalize_code(pcba)
    if not code:
        return ""
    found: list[str] = []
    rows = db.query(SrmOrder).filter(SrmOrder.is_completed.is_(False)).all()
    for row in rows:
        if normalize_code(row.product_goods_no) != code:
            continue
        pn = (row.purchase_no or "").strip()
        if pn and pn not in found:
            found.append(pn)
    if len(found) == 1:
        return found[0]
    return ""


def _selected_matches_print(
    db: Session,
    selected_pn: str,
    print_pn: str,
    print_order_no: str = "",
) -> bool:
    """当前选中订单是否与打印登记单号一致（含工单↔采购单映射、同族分单）。"""
    sel = (selected_pn or "").strip()
    if not sel:
        return True
    cands = {(print_pn or "").strip(), (print_order_no or "").strip()}
    cands.discard("")
    if not cands:
        return False
    if sel in cands:
        return True
    sel_mapped = (_order_key_for_work_order(db, sel) or "").strip()
    for c in list(cands):
        if _same_so_family(sel, c):
            return True
        mapped = (_order_key_for_work_order(db, c) or "").strip()
        if mapped and (mapped == sel or _same_so_family(sel, mapped)):
            return True
        if sel_mapped and (sel_mapped == c or sel_mapped == mapped or _same_so_family(sel_mapped, c)):
            return True
    return False


def _print_code(pcba: str, day: str, seq: int, suffix: str) -> str:
    tail = f"{day}{seq:04d}" + (f"-{suffix}" if suffix else "")
    return f"{pcba} {tail}"


def order_print_codes(
    db: Session,
    *,
    purchase_no: str,
    product_code: str = "",
    workorder_no: str = "",
    q: str = "",
    max_batches: int | None = 300,
) -> dict[str, Any]:
    """这张订单在条码打印记录里的编码批次，并可查一张板属于哪张单。"""
    pn = (purchase_no or "").strip()
    keys = {k.strip().upper() for k in (pn, workorder_no) if (k or "").strip()}
    so = (
        db.query(ErpSalesOrder)
        .filter((ErpSalesOrder.so_no == pn) | (ErpSalesOrder.external_po_no == pn))
        .order_by(ErpSalesOrder.id.desc())
        .first()
    )
    if so:
        if (so.so_no or "").strip():
            keys.add(so.so_no.strip().upper())
        if (so.external_po_no or "").strip():
            keys.add(so.external_po_no.strip().upper())
    mapped: dict[str, str] = {}
    unique_pcba: dict[str, str] = {}
    product = (product_code or "").strip().upper()

    def order_of(wo: str) -> str:
        if wo not in mapped:
            mapped[wo] = (_order_key_for_work_order(db, wo) or "").strip()
        return mapped[wo]

    def unique_order(pcba: str) -> str:
        key = (pcba or "").strip()
        if key not in unique_pcba:
            unique_pcba[key] = (_unique_open_purchase_for_pcba(db, key) or "").strip()
        return unique_pcba[key]

    def direct(wo: str, pcba: str) -> bool:
        if not wo:
            return False
        if wo.upper() in keys:
            return True
        if product and (pcba or "").strip().upper() != product:
            return False
        return order_of(wo).upper() in keys

    raw = list(iter_print_batches())
    chosen = [row for row in raw if direct(row[3], row[4])]
    if not chosen and product:
        # 打印工单号对不上销售单时，只取这张料号最新一批，不把以前的打印批次算进这张单
        latest_day = ""
        pending = []
        for row in raw:
            pcba = row[4]
            if (pcba or "").strip().upper() != product:
                continue
            alt = unique_order(pcba)
            if not alt or alt.upper() not in keys:
                continue
            pending.append(row)
            if row[0] > latest_day:
                latest_day = row[0]
        chosen = [row for row in pending if row[0] == latest_day]

    items = []
    for day, lo, hi, wo, pcba, customer, suffix in chosen:
        qty = hi - lo + 1 if hi >= lo else 0
        items.append(
            {
                "work_order": wo,
                "pcba": pcba,
                "customer": customer,
                "day": day,
                "seq_from": lo,
                "seq_to": hi,
                "suffix": suffix or "",
                "start": _print_code(pcba, day, lo, suffix),
                "end": _print_code(pcba, day, hi, suffix),
                "qty": qty,
            }
        )
    items.sort(key=lambda r: (r["pcba"], r["start"]))
    product = (product_code or "").strip().upper()
    if product:
        same = [r for r in items if (r["pcba"] or "").upper() == product]
        if same:
            items = same
    total = sum(int(r["qty"] or 0) for r in items)

    hit = None
    query = (q or "").strip()
    if query:
        found = lookup_print_barcode(query)
        if not found:
            hit = {
                "barcode": query,
                "belongs": False,
                "message": "条码打印记录里没有这张板",
                "work_order": "",
                "order_no": "",
                "pcba": "",
            }
        else:
            order_no = order_of(found.work_order)
            ok = found.work_order.upper() in keys or order_no.upper() in keys
            hit = {
                "barcode": found.barcode,
                "belongs": ok,
                "message": "属于本单" if ok else f"属于订单 {order_no}",
                "work_order": found.work_order,
                "order_no": order_no,
                "pcba": found.pcba,
            }
            if ok:
                items = [
                    r
                    for r in items
                    if r["work_order"] == found.work_order and r["pcba"] == found.pcba
                ]
    shown = items if max_batches is None else items[:max_batches]
    return {"items": shown, "total_qty": total, "hit": hit}


def _shanghai_yymmdd() -> str:
    try:
        from zoneinfo import ZoneInfo

        now = datetime.now(ZoneInfo("Asia/Shanghai"))
    except Exception:
        now = datetime.now()
    return now.strftime("%y%m%d")


def _print_seq_ceiling(pcba: str, day: str, suffix: str = "") -> int:
    """同料号+日期+后缀已占用的最大流水（打印登记 + 其它加工单已分配）。"""
    want_pcba = (pcba or "").strip().upper()
    want_day = (day or "").strip()
    want_suf = (suffix or "").strip().upper()
    hi = 0
    if not want_pcba or not want_day:
        return hi
    for d, lo, end, _wo, batch_pcba, _cust, batch_suf in iter_print_batches():
        if (d or "") != want_day:
            continue
        if (batch_pcba or "").strip().upper() != want_pcba:
            continue
        if (batch_suf or "").strip().upper() != want_suf:
            continue
        hi = max(hi, int(end or 0), int(lo or 0))
    return hi


def _mo_allocated_seq_ceiling(db: Session, *, pcba: str, day: str, suffix: str, exclude_mo_id: int) -> int:
    want_pcba = (pcba or "").strip().upper()
    want_day = (day or "").strip()
    want_suf = (suffix or "").strip().upper()
    hi = 0
    rows = (
        db.query(ProductionOrder)
        .filter(
            ProductionOrder.code_day == want_day,
            ProductionOrder.code_seq_to > 0,
            ProductionOrder.id != int(exclude_mo_id),
        )
        .all()
    )
    for row in rows:
        if (row.code_pcba or row.material_code or "").strip().upper() != want_pcba:
            continue
        if (row.code_suffix or "").strip().upper() != want_suf:
            continue
        hi = max(hi, int(row.code_seq_to or 0))
    return hi


def ensure_mo_code_allocation(db: Session, mo: ProductionOrder, *, suffix: str = "J") -> dict[str, Any]:
    """按编码规则为加工单分配一批板码（首次分配后固化，供工程导出打印）。

    规则形态：PCBA + 空格 + YYMMDD + 流水4位 + 可选 -后缀（现场多数带 -J）。
    """
    import math

    pcba = (mo.material_code or "").strip()
    if not pcba:
        raise ValueError("加工单没有料号，无法按规则生成编码")
    need = int(math.ceil(float(mo.qty or 0)))
    if need <= 0:
        raise ValueError("加工单数量为 0，无法生成编码")

    want_suf = (suffix or mo.code_suffix or "J").strip().upper() or "J"
    allocated = (
        (mo.code_pcba or "").strip().upper() == pcba.upper()
        and (mo.code_day or "").strip()
        and int(mo.code_seq_from or 0) > 0
        and int(mo.code_seq_to or 0) >= int(mo.code_seq_from or 0)
    )
    if allocated:
        have = int(mo.code_seq_to) - int(mo.code_seq_from) + 1
        # 数量增加：在同日同料号后续号段延长；减少不回缩（可能已导出）
        if need > have:
            day = (mo.code_day or "").strip()
            ceiling = max(
                _print_seq_ceiling(pcba, day, mo.code_suffix or want_suf),
                _mo_allocated_seq_ceiling(
                    db, pcba=pcba, day=day, suffix=mo.code_suffix or want_suf, exclude_mo_id=mo.id
                ),
                int(mo.code_seq_to or 0),
            )
            # 若当前段末已是 ceiling，可直接延长；否则从 ceiling+1 起新开一段（避免撞号）
            if int(mo.code_seq_to or 0) >= ceiling:
                mo.code_seq_to = int(mo.code_seq_from) + need - 1
            else:
                start = ceiling + 1
                mo.code_seq_from = start
                mo.code_seq_to = start + need - 1
            mo.code_suffix = (mo.code_suffix or want_suf).strip().upper() or "J"
            mo.updated_at = datetime.utcnow()
            db.add(mo)
            db.flush()
        return {
            "pcba": mo.code_pcba or pcba,
            "day": mo.code_day,
            "seq_from": int(mo.code_seq_from),
            "seq_to": int(mo.code_seq_to),
            "suffix": mo.code_suffix or want_suf,
            "fresh": False,
        }

    day = _shanghai_yymmdd()
    ceiling = max(
        _print_seq_ceiling(pcba, day, want_suf),
        _mo_allocated_seq_ceiling(db, pcba=pcba, day=day, suffix=want_suf, exclude_mo_id=mo.id),
    )
    start = ceiling + 1
    if start + need - 1 > 9999:
        raise ValueError(f"料号 {pcba} 在 {day} 的流水已接近上限，无法再分配 {need} 张")
    mo.code_pcba = pcba
    mo.code_day = day
    mo.code_seq_from = start
    mo.code_seq_to = start + need - 1
    mo.code_suffix = want_suf
    mo.updated_at = datetime.utcnow()
    db.add(mo)
    db.flush()
    return {
        "pcba": pcba,
        "day": day,
        "seq_from": start,
        "seq_to": start + need - 1,
        "suffix": want_suf,
        "fresh": True,
    }


def expand_mo_rule_codes(db: Session, mo_id: int, *, q: str = "", limit: int = 20000) -> dict[str, Any]:
    """按编码规则生成这张加工单的全部板码（供工程打印），并标当前工序位置。"""
    mo = db.query(ProductionOrder).filter(ProductionOrder.id == int(mo_id)).first()
    if not mo:
        raise ValueError("加工单不存在")
    from board_progress import _order_context

    purchase_no, model, _, _ = _order_context(db, mo)
    order_no = (purchase_no or mo.source_so_no or mo.mo_no or "").strip()
    product = (model or mo.material_code or "").strip()

    alloc = ensure_mo_code_allocation(db, mo)
    pcba = alloc["pcba"]
    day = alloc["day"]
    lo = int(alloc["seq_from"])
    hi = int(alloc["seq_to"])
    suffix = alloc["suffix"]

    station_rank = {
        STATION_PREP: 1,
        STATION_SMT: 2,
        STATION_PLUGIN: 3,
        STATION_PRE_OVEN: 4,
        STATION_POST_OVEN: 5,
        STATION_POST_SOLDER: 6,
        STATION_ICT: 7,
        STATION_BURN: 8,
        STATION_ATE: 9,
        STATION_COATING: 10,
        STATION_ASSY: 11,
        STATION_ASSY_FCT: 12,
    }
    pos_by_code: dict[str, tuple[int, str]] = {}
    if order_no:
        scan_q = db.query(ProcessScanRecord).filter(ProcessScanRecord.purchase_no == order_no)
        if product:
            from engineering_service import normalize_code

            want = normalize_code(product)
            scan_q = scan_q.filter(
                or_(
                    ProcessScanRecord.model_code == product,
                    ProcessScanRecord.model_code == want,
                    ProcessScanRecord.model_code == "",
                    ProcessScanRecord.model_code.is_(None),
                )
            )
        for row in scan_q.all():
            key = norm_barcode(row.barcode) or (row.barcode or "").strip().upper()
            if not key:
                continue
            st = (row.station or "").strip().lower()
            rank = station_rank.get(st, 0)
            if rank <= 0:
                continue
            prev = pos_by_code.get(key)
            if not prev or rank > prev[0]:
                pos_by_code[key] = (rank, st)

    needle = (q or "").strip().upper()
    codes: list[dict[str, str]] = []
    truncated = False
    total = hi - lo + 1 if hi >= lo else 0
    for seq in range(lo, hi + 1):
        code = _print_code(pcba, day, seq, suffix)
        if needle and needle not in code.upper():
            continue
        if len(codes) >= limit:
            truncated = True
            break
        key = norm_barcode(code) or code.strip().upper()
        hit = pos_by_code.get(key)
        if hit:
            station = hit[1]
            station_label = STATION_LABELS.get(station, station)
        else:
            station = ""
            station_label = "未生产"
        codes.append(
            {
                "barcode": code,
                "pcba": pcba,
                "work_order": mo.mo_no or "",
                "station": station,
                "station_label": station_label,
            }
        )
    return {
        "mo_no": mo.mo_no,
        "purchase_no": order_no,
        "pcba": pcba,
        "day": day,
        "seq_from": lo,
        "seq_to": hi,
        "suffix": suffix,
        "rule": f"{pcba} + {day} + 流水4位" + (f" + -{suffix}" if suffix else ""),
        "total_qty": total,
        "truncated": truncated,
        "fresh": bool(alloc.get("fresh")),
        "items": codes,
    }


def _station_label(station: str) -> str:
    try:
        from mrs_route_exec import station_label as mrs_label

        return mrs_label(station)
    except Exception:
        return STATION_LABELS.get(station, station)


def _operator_label_map(db: Session, operators: list[str]) -> dict[str, str]:
    """账号 → 中文名（users.display_name / 人事花名册）；找不到则原样。"""
    from models import HrEmployee, User

    codes = sorted({(o or "").strip() for o in operators if (o or "").strip()})
    if not codes:
        return {}
    out: dict[str, str] = {c: c for c in codes}
    lower_map = {c.lower(): c for c in codes}
    for u in db.query(User).filter(User.username.in_(codes)).all():
        name = (u.display_name or "").strip()
        if name:
            out[u.username] = name
    missing = [c for c in codes if out.get(c) == c]
    if missing:
        for u in (
            db.query(User)
            .filter(func.lower(User.username).in_([m.lower() for m in missing]))
            .all()
        ):
            name = (u.display_name or "").strip()
            if name:
                raw = lower_map.get((u.username or "").lower())
                if raw:
                    out[raw] = name
    still = [c for c in codes if out.get(c) == c]
    if still:
        for emp in db.query(HrEmployee).filter(HrEmployee.employee_no.in_(still)).all():
            name = (emp.name or "").strip()
            if name:
                out[emp.employee_no] = name
    return out


def resolve_operator_label(db: Session, operator: str) -> str:
    raw = (operator or "").strip()
    if not raw:
        return ""
    return _operator_label_map(db, [raw]).get(raw, raw)


def _payload(row: ProcessScanRecord, *, status: str, message: str, db: Session | None = None) -> dict[str, Any]:
    op = row.operator or ""
    if db is not None and op:
        op = resolve_operator_label(db, op)
    return {
        "status": status,
        "message": message,
        "station": row.station,
        "station_label": _station_label(row.station),
        "barcode": row.barcode,
        "purchase_no": row.purchase_no,
        "model_code": row.model_code,
        "scanned_at": row.scanned_at.isoformat(sep=" ", timespec="seconds") if row.scanned_at else None,
        "operator": op,
        "id": row.id,
    }


def _attach_handoff(
    payload: dict[str, Any],
    db: Session,
    *,
    barcode: str,
    station: str,
    purchase_no: str = "",
    mo: Any = None,
    kind: str = "pass",
    fail_station: str = "",
    repair_id: int | None = None,
    model_code: str = "",
    line_key: str = "",
    batch_pur_qty: float | None = None,
) -> dict[str, Any]:
    """过站结果附带下一步：维修 / 下一站 / 成品入库。"""
    from urllib.parse import quote

    from mrs_route_exec import canonical_w, enabled_steps, ensure_mo_route_steps

    out = dict(payload)
    pn = (purchase_no or out.get("purchase_no") or "").strip()
    q = quote(pn) if pn else quote((barcode or "").strip())
    q_suffix = f"&q={q}" if q else ""
    if pn:
        q_suffix += f"&purchase_no={q}"
    so_id = getattr(mo, "source_so_id", None) if mo is not None else None
    if not so_id and pn:
        try:
            from models import ErpSalesOrder

            so = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == pn).first()
            if so:
                so_id = so.id
        except Exception:
            so_id = None
    so_suffix = f"&so_id={int(so_id)}" if so_id else ""
    # 本行绑定：下一站跳转必须锁料号/数量/行键，禁止同料串行
    model = (
        (model_code or "").strip()
        or (out.get("model_code") or "").strip()
        or (getattr(mo, "material_code", None) or "").strip()
    )
    line_bind = ""
    if model:
        line_bind += f"&model={quote(model)}"
    lk = (line_key or "").strip() or (out.get("line_key") or "").strip()
    mq = batch_pur_qty
    if mq is None or float(mq or 0) <= 1e-9:
        try:
            mq = float(getattr(mo, "qty", None) or 0) or None
        except Exception:
            mq = None
    if mq is not None and float(mq) > 1e-9:
        qn = str(int(round(float(mq)))) if abs(float(mq) - round(float(mq))) < 1e-6 else str(mq)
        line_bind += f"&qty={quote(qn)}&batch_pur_qty={quote(qn)}"
        if not lk and pn and model:
            try:
                from engineering_service import normalize_code
                from models import SrmOrder

                mk = normalize_code(model)
                for r in db.query(SrmOrder).filter(SrmOrder.purchase_no == pn).all():
                    if mk and normalize_code(r.product_goods_no or "") != mk:
                        continue
                    if abs(float(r.batch_pur_qty or 0) - float(mq)) < 0.51:
                        lk = (r.line_key or "").strip()
                        break
            except Exception:
                pass
    if lk:
        line_bind += f"&line_key={quote(lk)}"
    bind_suffix = so_suffix + line_bind
    out["mo_no"] = (getattr(mo, "mo_no", None) or out.get("mo_no") or "") or ""
    out["next_station"] = ""
    out["next_path"] = ""
    out["fail_station"] = (fail_station or "").strip()
    out["fail_station_label"] = _station_label(out["fail_station"]) if out["fail_station"] else ""
    out["ready_for_fg"] = False
    if repair_id:
        out["repair_id"] = repair_id

    from plant_station import to_plant_station

    plant = to_plant_station(station) or (station or "").strip().lower()
    st = (station or "").upper()
    if kind == "fail":
        out["fail_station"] = plant or st
        out["fail_station_label"] = _station_label(out["fail_station"])
        out["next_station"] = "repair"
        out["next_path"] = f"/production/stations?station=repair{q_suffix}{bind_suffix}"
        if repair_id:
            bc = quote((barcode or "").strip()) if (barcode or "").strip() else ""
            out["repair_path"] = (
                f"/production/repairs?ticket_id={int(repair_id)}"
                + (f"&barcode={bc}" if bc else "")
                + so_suffix
            )
        return out
    if kind == "repair_w40" or plant == "repair" or st == "W40":
        out["next_station"] = "repair_qa"
        out["next_path"] = f"/production/stations?station=repair_qa{q_suffix}{bind_suffix}"
        return out
    if kind == "repair_w41" or plant == "repair_qa" or st == "W41":
        fs = to_plant_station(out["fail_station"]) or out["fail_station"]
        if fs:
            out["next_station"] = fs
            out["next_path"] = f"/production/stations?station={fs}{q_suffix}{bind_suffix}"
        return out

    if not mo:
        return out
    route = ensure_mo_route_steps(mo)
    steps = enabled_steps(route)
    cur = plant
    idxs = [
        i
        for i, s in enumerate(steps)
        if to_plant_station(str(s.get("route_no") or "")) == cur
        or str(s.get("route_no") or "").upper() == cur.upper()
    ]
    if not idxs:
        return out
    i = idxs[0]
    if i + 1 < len(steps):
        nxt = steps[i + 1]["route_no"]
        out["next_station"] = nxt
        out["next_path"] = f"/production/stations?station={nxt}{q_suffix}{bind_suffix}"
    else:
        out["ready_for_fg"] = True
        mo_no = out["mo_no"] or (mo.mo_no or "")
        out["mo_no"] = mo_no
        from board_progress import _mo_fg_path

        out["next_path"] = _mo_fg_path(mo, db) if mo else (
            f"/production/fg-receipt?q={quote(mo_no)}" if mo_no else "/production/fg-receipt"
        )
    return out


def _existing_scan_compat(db: Session, barcode: str, station: str) -> Optional[ProcessScanRecord]:
    """已扫判定：W 站与旧站码互认（W10 ↔ plugin；W14 ↔ W44 后焊）。"""
    from mrs_route_exec import normalize_station_code, station_scan_aliases

    code = (barcode or "").strip()
    st = normalize_station_code(station)
    if not code or not st:
        return None
    aliases = station_scan_aliases(st)
    if not aliases:
        return None
    return (
        db.query(ProcessScanRecord)
        .filter(ProcessScanRecord.barcode == code, ProcessScanRecord.station.in_(aliases))
        .order_by(ProcessScanRecord.id.desc())
        .first()
    )


def _print_bind_for_barcode(db: Session, barcode: str):
    """命中条码打印登记区间则返回区间行，否则 None。"""
    code = (barcode or "").strip()
    if not code:
        return None
    try:
        from barcode_print_service import find_bind_range_for_barcode

        return find_bind_range_for_barcode(db, code)
    except Exception:
        return None


def _is_print_registered_board(db: Session, barcode: str) -> bool:
    """是否命中条码打印登记区间（激光板码/PCBA）。"""
    return _print_bind_for_barcode(db, barcode) is not None


def _purchase_family_match(want: str, got: str) -> bool:
    """订单号家族互认：母单/子单（PO… 与 PO…-2）。"""
    a = (want or "").strip()
    b = (got or "").strip()
    if not a or not b:
        return True
    if a == b:
        return True
    try:
        from device_board_archive import _purchase_family_keys

        fam = set(_purchase_family_keys(a) or [a])
        return b in fam or any(b.startswith(f"{x}-") or x.startswith(f"{b}-") for x in fam)
    except Exception:
        return a == b or b.startswith(f"{a}-") or a.startswith(f"{b}-")


def _assy_main_sub_role_error(
    db: Session,
    *,
    station: str,
    main_barcode: str = "",
    sub_barcode: str = "",
    purchase_no: str = "",
) -> Optional[str]:
    """组装绑料：主码须为条码打印登记内板码（有订单时还须挂在该单）；副码只按关键字符，不卡打印登记。

    插件/后焊不套此规则。
    """
    from mrs_route_exec import normalize_station_code
    from plant_station import to_plant_station

    st = normalize_station_code(station) or (station or "").strip()
    if to_plant_station(st) != "assy":
        return None
    main = (main_barcode or "").strip()
    pn = (purchase_no or "").strip()
    if main:
        br = _print_bind_for_barcode(db, main)
        if br is None:
            return "主码须为条码打印登记内的板码"
        bind_pn = (getattr(br, "purchase_no", None) or getattr(br, "order_no", None) or "").strip()
        if pn and bind_pn and not _purchase_family_match(pn, bind_pn):
            return f"主码不属于本单打印登记（登记单 {bind_pn}）"
    # 副码：仅关键字符校验（check_bind_sub / record_bind），此处不卡打印登记
    _ = (sub_barcode or "").strip()
    return None


def check_bind_main_barcode(
    db: Session,
    *,
    station: str,
    barcode: str,
    purchase_no: str = "",
) -> dict[str, Any]:
    """绑料锁主码：只查本站不重码，不做三防/ATE 等工序卡控（卡控在齐套过站时）。"""
    code = (barcode or "").strip()
    st = (station or "").strip()
    if not code:
        return {
            "status": "blocked",
            "message": "请扫主码",
            "barcode": code,
            "station": st,
            "station_label": _station_label(st),
        }
    if len(code) < 4:
        return {
            "status": "blocked",
            "message": "主码过短",
            "barcode": code,
            "station": st,
            "station_label": _station_label(st),
        }
    role_err = _assy_main_sub_role_error(
        db, station=st, main_barcode=code, purchase_no=purchase_no
    )
    if role_err:
        return {
            "status": "blocked",
            "message": role_err,
            "barcode": code,
            "station": st,
            "station_label": _station_label(st),
        }
    existing = _existing_scan_compat(db, code, st)
    if existing:
        return {
            "status": "already_scanned",
            "message": "该主码本站已扫过，不能再绑",
            "barcode": code,
            "station": st,
            "station_label": _station_label(st),
            "purchase_no": (existing.purchase_no or purchase_no or "").strip() or None,
            "model_code": (existing.model_code or "").strip() or None,
        }
    return {
        "status": "ok",
        "message": "可以绑定",
        "barcode": code,
        "station": st,
        "station_label": _station_label(st),
        "purchase_no": (purchase_no or "").strip() or None,
    }


def _assert_prev_for_barcode(
    db: Session,
    *,
    barcode: str,
    station: str,
    purchase_no_hint: str = "",
) -> Optional[str]:
    """按条码自身认单/分单合并路线，只卡上一道启用站。None=放行。"""
    from mrs_route_exec import assert_route_order, ensure_mo_route_steps, resolve_mo_for_barcode

    code = (barcode or "").strip()
    if not code:
        return "副码不能为空"
    pn = ""
    mc = ""
    try:
        from barcode_print_service import lookup_barcode

        pr = lookup_barcode(db, code)
        if pr.get("ok"):
            pn = (pr.get("purchase_no") or pr.get("order_no") or "").strip()
            mc = (pr.get("pcba_code") or pr.get("model_code") or "").strip()
    except Exception:
        pass
    if not pn:
        pn = (purchase_no_hint or "").strip()
    route = None
    account = pn
    # 优先加工单/料号行工序，避免整单并集误卡
    mo = resolve_mo_for_barcode(db, barcode=code, purchase_no=pn, material_code=mc)
    if mo:
        route = ensure_mo_route_steps(mo)
    if route is None and pn:
        fam_route, fam_so = _merge_family_route(db, pn, station, material_code=mc)
        if fam_route is not None:
            route = fam_route
            account = fam_so or pn
        else:
            route = _load_so_mrs_route(db, pn, mc)
    if route is None:
        return None
    return assert_route_order(
        db,
        barcode=code,
        station=station,
        route=route,
        purchase_no=account or pn,
        model_code=mc,
    )


def check_bind_sub_barcode(
    db: Session,
    *,
    station: str,
    barcode: str,
    rule: str = "",
    purchase_no: str = "",
    main_barcode: str = "",
) -> dict[str, Any]:
    """绑料扫副码：关键字符校验；工序卡控仅插件/后焊。

    组装绑料：只做绑定动作，不卡副码上一道是否已过。
    """
    from mrs_route_exec import normalize_station_code
    from plant_station import to_plant_station

    code = (barcode or "").strip()
    st = normalize_station_code(station) or (station or "").strip()
    key = (rule or "").strip()
    main = (main_barcode or "").strip()
    if not code:
        return {
            "status": "blocked",
            "message": "请扫副码",
            "barcode": code,
            "station": st,
            "station_label": _station_label(st),
        }
    if key:
        if " " in key or "\t" in key:
            return {
                "status": "blocked",
                "message": "关键字符不能含空格",
                "barcode": code,
                "station": st,
                "station_label": _station_label(st),
            }
        if key not in code:
            return {
                "status": "blocked",
                "message": "不一致",
                "barcode": code,
                "station": st,
                "station_label": _station_label(st),
            }
    if main and code == main:
        return {
            "status": "blocked",
            "message": "副码不能与主码相同",
            "barcode": code,
            "station": st,
            "station_label": _station_label(st),
        }
    # 组装绑料：不卡副码工序顺序，只做绑定
    if to_plant_station(st) == "assy":
        return {
            "status": "ok",
            "message": "pass",
            "barcode": code,
            "station": st,
            "station_label": _station_label(st),
            "purchase_no": (purchase_no or "").strip() or None,
        }
    # 插件/后焊：副码仍卡上一道
    order_err = _assert_prev_for_barcode(
        db,
        barcode=code,
        station=st,
        purchase_no_hint=purchase_no,
    )
    if order_err:
        return {
            "status": "blocked",
            "message": order_err,
            "barcode": code,
            "station": st,
            "station_label": _station_label(st),
        }
    return {
        "status": "ok",
        "message": "pass",
        "barcode": code,
        "station": st,
        "station_label": _station_label(st),
        "purchase_no": (purchase_no or "").strip() or None,
    }


def _unique_order_model(db: Session, purchase_no: str) -> str | None:
    """采购单仅一行机型时返回该料号；多机型返回 None（避免串单）。"""
    pn = (purchase_no or "").strip()
    if not pn:
        return None
    rows = (
        db.query(SrmOrder.product_goods_no)
        .filter(SrmOrder.purchase_no == pn)
        .distinct()
        .all()
    )
    codes = sorted({(r[0] or "").strip() for r in rows if (r[0] or "").strip()})
    if len(codes) == 1:
        return codes[0]
    return None


def _infer_model_on_purchase(db: Session, purchase_no: str, barcode: str) -> str | None:
    """条码在该 PO 订单行中唯一命中时返回料号（回补/兜底）。

    支持：恩玖物料段解析、亿兰科 YLK-xxxxA 贴码推断。
    """
    from pcba_barcode import parse_enjiu_barcode
    from smt_scan_service import _guess_model_from_barcode

    pn = (purchase_no or "").strip()
    if not pn:
        return None
    rows = (
        db.query(SrmOrder.product_goods_no)
        .filter(SrmOrder.purchase_no == pn)
        .distinct()
        .all()
    )
    goods_list = [(r[0] or "").strip() for r in rows if (r[0] or "").strip()]
    if not goods_list:
        return None

    def _match_goods(candidate: str) -> list[str]:
        cu = (candidate or "").strip().upper()
        if not cu:
            return []
        hits = []
        for g in goods_list:
            gu = g.upper()
            suffix = cu.split("-")[-1] if "-" in cu else cu
            if gu == cu or gu.endswith(suffix) or cu in gu.replace("-", ""):
                hits.append(g)
        return sorted(set(hits))

    parsed = parse_enjiu_barcode(barcode)
    material = (parsed.get("material_no") if parsed else "") or ""
    material = material.strip()
    if material:
        hits = _match_goods(material)
        if len(hits) == 1:
            return hits[0]

    guessed = _guess_model_from_barcode(barcode)
    if guessed:
        hits = _match_goods(guessed)
        if len(hits) == 1:
            return hits[0]
        if hits:
            # 多命中极少见；优先精确全等
            for g in hits:
                if g.upper() == guessed.upper():
                    return g
            return hits[0]
        # 条码明确含机型后缀且 PO 上应有对应行时，仍写入推断值便于列表归集
        return guessed
    return None



def _infer_model_from_board_barcode(code: str) -> str | None:
    """资材板码「B14140405 2611110128-J」→ 成品编码 B14140405。

    贴码未挂上时若机型也解析不出，会掉进最严默认并误报「未测插件AOI」。
    """
    text = (code or "").strip()
    if not text:
        return None
    head = text.split()[0].strip()
    if len(head) >= 8 and head[0].upper() == "B" and head[1:].isdigit():
        return head.upper()
    return None


def _resolve_model_for_gate(
    db: Session,
    *,
    code: str,
    purchase_no: str,
    model_code: str,
    batch,
    prior_pn: str | None,
    print_pn: str = "",
    print_model: str = "",
) -> tuple[str | None, str | None, str | None]:
    """返回 (model_code, purchase_no_hint, customer_id) 供工序对照卡控。"""
    selected_pn = (purchase_no or "").strip() or None
    laser_pn = (batch.purchase_no if batch else None) or None
    # 打印登记单号必须参与：否则无手选订单时落到最严默认（误开三防）
    pn = prior_pn or laser_pn or selected_pn or ((print_pn or "").strip() or None)
    hint = (model_code or "").strip() or (print_model or "").strip() or None
    resolved = hint
    if not resolved and pn:
        resolved = _unique_order_model(db, pn)
    if not resolved and pn:
        resolved = _infer_model_on_purchase(db, pn, code)
    if not resolved and batch and (batch.model_code or "").strip():
        resolved = (batch.model_code or "").strip()
    if not resolved:
        resolved = _infer_model_from_board_barcode(code)
    cid = None
    if batch and (batch.customer_id or "").strip():
        cid = (batch.customer_id or "").strip()
    if not cid and pn:
        order = db.query(SrmOrder.customer_id).filter(SrmOrder.purchase_no == pn).first()
        if order and order[0]:
            cid = str(order[0]).strip()
    if not cid:
        cid = resolve_customer_id(db, barcode=code, purchase_no=pn or "")
    return resolved, pn, cid


def _ate_passed(db: Session, barcode: str) -> bool:
    from ate_sync import _norm_aging_phase
    from models import AteBoardResult

    code = norm_barcode(barcode) or (barcode or "").strip()
    if not code:
        return False
    if has_station(db, code, STATION_ATE):
        return True
    # 板级 ATE 闸：不计组装「老化前/老化后」行
    for row in db.query(AteBoardResult).filter(AteBoardResult.barcode == code).all():
        if _norm_aging_phase(row.program_name):
            continue
        if is_pass(row.result):
            return True
    return False


# 扫码路线顺序（与待做列表一致）。中间没勾的工序跳过，只卡上一道已勾的。
_SCAN_ROUTE_CHAIN = (
    "smt",
    "prep",
    "insert",
    "pre_oven_aoi",
    "post_oven",
    "post_solder",
    "test",
    "burn",
    "ate",
    "conformal",
    "assy",
    "assy_fct",
)

_STATION_ROUTE_KEY = {
    STATION_PREP: "prep",
    STATION_SMT: "smt",
    STATION_PLUGIN: "insert",
    STATION_PRE_OVEN: "pre_oven_aoi",
    STATION_POST_OVEN: "post_oven",
    STATION_POST_SOLDER: "post_solder",
    STATION_ICT: "test",
    STATION_BURN: "burn",
    STATION_ATE: "ate",
    STATION_COATING: "conformal",
    STATION_ASSY: "assy",
    STATION_ASSY_FCT: "assy_fct",
}

def _route_key_label_map() -> dict[str, str]:
    """旧菜单链键 → 中文；本厂站名跟 plant_station，避免再抄一份。"""
    from plant_station import PLANT_STATION_LABELS

    return {
        "prep": PLANT_STATION_LABELS.get("prep", "成型"),
        "smt": PLANT_STATION_LABELS.get("smt", "SMT AOI"),
        "insert": PLANT_STATION_LABELS.get("plugin", "插件"),
        "pre_oven_aoi": PLANT_STATION_LABELS.get("pre_oven", "插件AOI"),
        "post_oven": PLANT_STATION_LABELS.get("post_oven", "炉后AOI"),
        "post_solder": PLANT_STATION_LABELS.get("post_solder", "后焊"),
        "test": PLANT_STATION_LABELS.get("ict", "ICT"),
        "burn": PLANT_STATION_LABELS.get("burn", "烧录"),
        "ate": PLANT_STATION_LABELS.get("ate", "ATE"),
        "conformal": PLANT_STATION_LABELS.get("coating", "涂覆"),
        "assy": PLANT_STATION_LABELS.get("assy", "组装"),
        "assy_fct": PLANT_STATION_LABELS.get("assy_fct", "整测"),
    }


_ROUTE_KEY_LABEL = _route_key_label_map()


def _previous_route_key(steps: dict, menu_key: str) -> str | None:
    """当前工序在路线里的上一道（已勾选的）。"""
    if menu_key not in _SCAN_ROUTE_CHAIN:
        return None
    idx = _SCAN_ROUTE_CHAIN.index(menu_key)
    earlier = [key for key in _SCAN_ROUTE_CHAIN[:idx] if _route_on(steps, key)]
    return earlier[-1] if earlier else None


def _route_step_gate(
    db: Session,
    barcode: str,
    route_key: str,
    *,
    purchase_no: str = "",
    model_code: str = "",
) -> dict[str, Any]:
    """上一道是否已合格。ok=False 时 message 可直接播报。"""
    label = _ROUTE_KEY_LABEL.get(route_key, route_key)
    if route_key == "prep":
        try:
            from station_manual_confirm_service import is_prep_done_for_barcode

            if is_prep_done_for_barcode(
                db,
                barcode,
                purchase_no=purchase_no,
                model_code=model_code,
            ):
                return {"ok": True}
        except Exception:
            if has_station(db, barcode, STATION_PREP):
                return {"ok": True}
        return {"ok": False, "message": f"{label}还未确认完成"}
    if route_key == "smt":
        aoi = check_aoi_pass(db, barcode)
        if aoi["ok"]:
            return {"ok": True, "aoi_result": aoi.get("aoi_result")}
        return {
            "ok": False,
            "message": aoi.get("message") or f"{label}还没合格",
            "aoi_result": aoi.get("aoi_result"),
        }
    if route_key == "insert":
        if has_station(db, barcode, STATION_PLUGIN):
            return {"ok": True}
        return {"ok": False, "message": f"{label}还没扫"}
    if route_key == "pre_oven_aoi":
        pre = check_pre_oven_aoi_pass(db, barcode)
        if pre["ok"]:
            return {"ok": True, "pre_oven_aoi_result": pre.get("pre_oven_aoi_result")}
        out: dict[str, Any] = {
            "ok": False,
            "message": pre.get("message") or f"{label}还没合格",
            "pre_oven_aoi_result": pre.get("pre_oven_aoi_result"),
        }
        if pre.get("pre_oven_confirm_required"):
            out["pre_oven_confirm_required"] = True
            out["pre_oven_fail_reason"] = pre.get("pre_oven_fail_reason") or ""
            out["pre_oven_fail_items"] = pre.get("pre_oven_fail_items") or []
        return out
    if route_key == "post_oven":
        po = check_post_oven_pass(db, barcode)
        if po.get("ok"):
            return {"ok": True, "post_oven_aoi_result": po.get("post_oven_aoi_result")}
        return {
            "ok": False,
            "message": po.get("message") or f"{label}还没合格",
            "post_oven_aoi_result": po.get("post_oven_aoi_result"),
        }
    if route_key == "post_solder":
        if has_station(db, barcode, STATION_POST_SOLDER):
            return {"ok": True}
        return {"ok": False, "message": f"{label}还没扫"}
    if route_key == "test":
        ict = check_ict_effective_pass(db, barcode)
        if ict["ok"]:
            return {"ok": True, "ict_result": ict.get("ict_result")}
        return {
            "ok": False,
            "message": ict.get("message") or f"{label}还没合格",
            "ict_result": ict.get("ict_result"),
        }
    if route_key == "burn":
        if has_station(db, barcode, STATION_BURN):
            return {"ok": True}
        return {"ok": False, "message": f"{label}还没扫"}
    if route_key == "ate":
        if _ate_passed(db, barcode):
            return {"ok": True}
        return {"ok": False, "message": f"{label}还没合格"}
    if route_key == "conformal":
        if has_station(db, barcode, STATION_COATING):
            return {"ok": True}
        return {"ok": False, "message": f"{label}还没扫"}
    if route_key == "assy":
        if has_station(db, barcode, STATION_ASSY):
            return {"ok": True}
        return {"ok": False, "message": f"{label}还没扫"}
    if route_key == "assy_fct":
        if has_station(db, barcode, STATION_ASSY_FCT):
            return {"ok": True}
        return {"ok": False, "message": f"{label}还没扫"}
    # 未知站不得默认放行（曾导致 post_oven 漏卡）
    return {"ok": False, "message": f"未识别工序「{label}」，请联系工程"}


def scan_process(
    db: Session,
    *,
    station: str,
    barcode: str,
    operator: str = "",
    purchase_no: str = "",
    model_code: str = "",
    material_lot: str = "",
    material_code: str = "",
    material_lots: list[str] | None = None,
    material_lot_rules: list[str] | None = None,
    result: str = "pass",
    line_key: str = "",
    batch_pur_qty: float | None = None,
) -> dict[str, Any]:
    from mrs_route_exec import (
        assert_route_order,
        canonical_store_station,
        canonical_w,
        enabled_steps,
        ensure_mo_route_steps,
        is_mrs_route_station,
        normalize_station_code,
        resolve_mo_for_barcode,
    )
    from mrs_shopfloor_service import (
        open_repair_ticket,
        record_bind,
        station_is_repair,
        station_needs_bind,
        touch_repair_on_station,
    )
    from plant_station import is_process_scan_station, to_plant_station

    station = normalize_station_code(station)
    is_w = is_mrs_route_station(station)
    is_repair = station_is_repair(station)
    # 写库：本厂站码；SMT 面别保留 smt_t/smt_b（闸门仍折 smt）
    store_station = canonical_store_station(station) or station
    result_norm = (result or "pass").strip().lower()
    if result_norm in ("ok", "pass", "合格"):
        result_norm = "pass"
    elif result_norm in ("fail", "ng", "不良", "fail"):
        result_norm = "fail"
    else:
        result_norm = "pass"

    # 成型改为订单行人工确认，禁止扫码过站
    if to_plant_station(station) == STATION_PREP or store_station == STATION_PREP:
        return {
            "status": "blocked",
            "message": "成型不支持扫码，请在订单进度列人工确认完成/未完成",
            "barcode": (barcode or "").strip(),
            "station": station,
            "station_label": _station_label(station),
        }

    if not is_process_scan_station(station) and not is_w and not is_repair:
        return {
            "status": "blocked",
            "message": f"未知工位：{station}",
            "barcode": barcode,
            "station": station,
            "station_label": _station_label(station),
        }

    code = _normalize_process_barcode(barcode)
    if not code:
        return {
            "status": "blocked",
            "message": "条码不能为空",
            "barcode": "",
            "station": station,
            "station_label": _station_label(station),
        }

    # 认单：一切以「条码打印登记」为准；对不上一律拒扫（与是否选中订单无关）
    print_hit = lookup_print_barcode(code)
    print_pn = ""
    print_order_no = ""
    print_model = ""
    print_customer = ""
    print_found = False
    from barcode_print_service import lookup_barcode as lookup_db_print

    selected_pn = (purchase_no or "").strip() or None
    db_print = lookup_db_print(db, code)
    if db_print.get("ok"):
        print_found = True
        print_order_no = (db_print.get("order_no") or "").strip()
        print_pn = (db_print.get("purchase_no") or "").strip() or print_order_no
        if print_pn and print_pn == print_order_no and print_order_no:
            mapped = (_order_key_for_work_order(db, print_order_no) or "").strip()
            if mapped:
                print_pn = mapped
        print_model = (db_print.get("pcba_code") or db_print.get("model_code") or "").strip()
        print_customer = (db_print.get("machine_code") or "").strip()
    elif print_hit:
        print_found = True
        code = print_hit.barcode
        print_order_no = (print_hit.work_order or "").strip()
        print_pn, print_model, print_customer = _apply_print_hit(db, print_hit)

    board_like = _looks_like_board_print_code(code) and not parse_pcba_barcode(code)
    # 形似板码但打印库无登记 → 拒（多扫/少扫/未打印）
    if not print_found and board_like:
        return {
            "status": "blocked",
            "message": "条码不在打印登记范围内，请核对是否多扫、少扫或未打印",
            "barcode": code,
            "station": station,
            "station_label": _station_label(station),
        }
    # 选中本单且本单有打印登记：非恩玖/非可解析客码也必须命中打印
    if (
        not print_found
        and selected_pn
        and not is_repair
        and not parse_pcba_barcode(code)
        and not is_enjiu_barcode(code)
        and _order_has_print_ranges(db, selected_pn)
    ):
        return {
            "status": "blocked",
            "message": "条码不在本单打印登记范围内，请核对是否多扫、少扫或扫错单",
            "barcode": code,
            "station": station,
            "station_label": _station_label(station),
            "purchase_no": selected_pn,
        }

    enjiu_ctx = is_enjiu_context(db, barcode=code, purchase_no=purchase_no or print_pn)
    if not print_found and not _is_plausible_process_barcode(code, enjiu_ctx=enjiu_ctx):
        return {
            "status": "blocked",
            "message": "条码过短或不完整，请重新扫描完整条码",
            "barcode": code,
            "station": station,
            "station_label": _station_label(station),
        }

    # 机型/订单硬卡必须先于「已扫过」：错机型再扫时要提示串机型，而不是已扫过
    batch = find_laser_batch_for_barcode(db, code)
    laser_pn = (batch.purchase_no if batch else None) or None

    # 打印登记单号 ≠ 当前选中 → 硬拒（同料号不同 PO 不得串扫）
    if print_found and selected_pn and not _selected_matches_print(
        db, selected_pn, print_pn, print_order_no
    ):
        show = print_pn or print_order_no or "?"
        return {
            "status": "blocked",
            "message": f"该板打印登记属于订单 {show}，当前选中 {selected_pn}，不能扫入",
            "barcode": code,
            "station": station,
            "station_label": _station_label(station),
            "purchase_no": print_pn or print_order_no or None,
            "model_code": print_model or None,
        }

    # 已有上游工序挂单时：禁止扫到别的订单；打印为准时可在正确单上继续过站
    prior = (
        db.query(ProcessScanRecord)
        .filter(
            ProcessScanRecord.barcode == code,
            ProcessScanRecord.purchase_no.isnot(None),
            ProcessScanRecord.purchase_no != "",
        )
        .order_by(ProcessScanRecord.scanned_at.asc())
        .first()
    )
    prior_pn = (prior.purchase_no or "").strip() if prior else None
    print_ok_for_selected = bool(
        print_found
        and selected_pn
        and _selected_matches_print(db, selected_pn, print_pn, print_order_no)
    )
    if (
        selected_pn
        and prior_pn
        and selected_pn != prior_pn
        and not _same_so_family(selected_pn, prior_pn)
        and not print_ok_for_selected
    ):
        return {
            "status": "blocked",
            "message": f"该板属于订单 {prior_pn}，当前选中 {selected_pn}，请切换到正确订单再扫",
            "barcode": code,
            "station": station,
            "station_label": _station_label(station),
            "purchase_no": prior_pn,
        }
    if (
        selected_pn
        and laser_pn
        and selected_pn != laser_pn
        and not _same_so_family(selected_pn, str(laser_pn))
        and not prior_pn
        and not print_ok_for_selected
    ):
        return {
            "status": "blocked",
            "message": f"该板镭雕登记为 {laser_pn}，当前选中 {selected_pn}，请切换到正确订单再扫",
            "barcode": code,
            "station": station,
            "station_label": _station_label(station),
            "purchase_no": laser_pn,
        }

    # 选中机型与条码/镭雕机型硬卡（菲利斯等条码可解析时；不影响无法判定的板）
    from engineering_service import normalize_code
    from scan_line_guard import selection_mismatch_message

    sel_model = (model_code or "").strip()
    model_mismatch = selection_mismatch_message(
        selected_purchase_no="",  # 订单号已在上方按镭雕/上游工序处理
        selected_model_code=sel_model,
        barcode=code,
        laser_batch=batch,
    )
    if model_mismatch:
        return {
            "status": "blocked",
            "message": model_mismatch,
            "barcode": code,
            "station": station,
            "station_label": _station_label(station),
            "purchase_no": laser_pn or selected_pn,
        }

    existing = _existing_scan_compat(db, code, station)
    if existing and not is_repair:
        # 条码/镭雕无法判定时，仍用历史扫码机型/订单兜底防串单
        ex_pn = (existing.purchase_no or "").strip()
        ex_model = (existing.model_code or "").strip()
        if selected_pn and ex_pn and selected_pn != ex_pn:
            return {
                "status": "blocked",
                "message": f"该板属于订单 {ex_pn}，当前选中 {selected_pn}，请切换到正确订单再扫",
                "barcode": code,
                "station": station,
                "station_label": _station_label(station),
                "purchase_no": ex_pn,
                "model_code": ex_model or None,
            }
        if sel_model and ex_model and normalize_code(sel_model) != normalize_code(ex_model):
            return {
                "status": "blocked",
                "message": (
                    f"此板机型为 {ex_model}，当前订单行为 {sel_model}，"
                    f"请切换到正确机型订单再扫"
                ),
                "barcode": code,
                "station": station,
                "station_label": _station_label(station),
                "purchase_no": ex_pn or selected_pn,
                "model_code": ex_model,
            }
        return _payload(existing, status="already_scanned", message="已扫过")

    # 本站已扫满订单数量：禁止再过新板（已扫过仍走上方 already_scanned）
    if selected_pn and not is_repair and result_norm == "pass":
        cap_model = (sel_model or print_model or "").strip()
        cap = _order_qty_for_scan(
            db,
            selected_pn,
            cap_model,
            line_key=line_key,
            batch_pur_qty=batch_pur_qty,
        )
        if cap > 0:
            done_n = _station_done_distinct(
                db,
                selected_pn,
                station,
                cap_model,
                line_key=line_key,
                batch_pur_qty=batch_pur_qty,
            )
            if done_n >= cap:
                return {
                    "status": "blocked",
                    "message": f"本站已扫满 {done_n}/{cap}，不能再过站",
                    "barcode": code,
                    "station": station,
                    "station_label": _station_label(station),
                    "purchase_no": selected_pn,
                    "model_code": cap_model or None,
                }

    # 机型工艺流程图顺序卡控（已维护才强制）；维修站走维修单约束；挂单以打印为准
    mo = resolve_mo_for_barcode(
        db,
        barcode=code,
        purchase_no=(print_pn or prior_pn or laser_pn or selected_pn or ""),
        material_code=(sel_model or print_model or ""),
    )

    # 不良：开维修单，不过站（不写 pass 记录）；先解析 MO 以便维修深链带 so_id
    if result_norm == "fail" and not is_repair:
        fail_pn = print_pn or prior_pn or laser_pn or selected_pn or ""
        ticket = open_repair_ticket(
            db,
            barcode=code,
            fail_station=station,
            purchase_no=fail_pn,
            model_code=(sel_model or print_model or ""),
            remark=f"工序{_station_label(station)}不良",
            operator=(operator or "").strip(),
        )
        return _attach_handoff(
            {
                "status": "ok",
                "message": f"已送维修（单号 {ticket.id}），请到返工维修站处理",
                "barcode": code,
                "station": station,
                "station_label": _station_label(station),
                "purchase_no": fail_pn,
                "repair_id": ticket.id,
                "repair_status": ticket.status,
            },
            db,
            barcode=code,
            station=station,
            purchase_no=fail_pn,
            mo=mo,
            kind="fail",
            repair_id=ticket.id,
            model_code=(sel_model or print_model or model_code or ""),
            line_key=line_key,
            batch_pur_qty=batch_pur_qty,
        )
    # 认路：只认机型工艺流程图（SO/MO 仅用来解析客户内部码+料号）
    gate_pn = (print_pn or prior_pn or laser_pn or selected_pn or "").strip()
    gate_mc = (sel_model or print_model or "").strip()
    if mo and not gate_mc:
        gate_mc = (getattr(mo, "material_code", None) or "").strip()
    route = None
    if mo is not None:
        route = ensure_mo_route_steps(mo)
    # ensure 未拿到启用站时，再用订单号+料号直接查流程图（避免无 MO / 内部码歧义放行）
    if not enabled_steps(route) and gate_mc:
        try:
            from model_process_flow_service import resolve_flow_mrs_route

            route = resolve_flow_mrs_route(
                db,
                model_code=gate_mc,
                so_no=gate_pn or (selected_pn or ""),
            ) or route
        except Exception:
            pass
    if not enabled_steps(route) and gate_pn and gate_mc:
        route = _load_so_mrs_route(db, gate_pn, gate_mc) or route
    if not enabled_steps(route) and not is_repair and gate_pn and gate_mc:
        fam_route, fam_so = _merge_family_route(db, gate_pn, station, material_code=gate_mc)
        if fam_route is not None and enabled_steps(fam_route):
            route = fam_route
            if fam_so:
                gate_pn = fam_so

    try:
        from plant_station import to_plant_station as _to_plant

        _plant_st = _to_plant(station)
    except Exception:
        _plant_st = (station or "").strip().lower()
    _main_sub_bind = _plant_st in ("assy", "plugin", "post_solder")
    _st_label = _station_label(station)
    _bind_lots_preview = [(x or "").strip() for x in (material_lots or []) if (x or "").strip()]

    # 主码工序闸门：无论单码/绑料都要卡（图里没有后焊就不能过后焊）
    if (mo is not None or is_repair or enabled_steps(route)) and not (
        _main_sub_bind and _bind_lots_preview and _plant_st == "assy" and not is_repair
    ):
        # 组装绑料：主码不卡工序顺序，只做绑定；其它站（含后焊）一律卡
        order_err = assert_route_order(
            db,
            barcode=code,
            station=station,
            route=route,
            purchase_no=gate_pn,
            model_code=gate_mc,
        )
        if order_err:
            return {
                "status": "blocked",
                "message": order_err,
                "barcode": code,
                "station": station,
                "station_label": _station_label(station),
                "purchase_no": gate_pn or None,
                "model_code": gate_mc or None,
            }

    # 绑料过站：插件/后焊再按副码卡上一道
    if _main_sub_bind and _bind_lots_preview and not is_repair and _plant_st != "assy":
        for i, lot in enumerate(_bind_lots_preview):
            order_err = _assert_prev_for_barcode(
                db,
                barcode=lot,
                station=station,
                purchase_no_hint=gate_pn or (selected_pn or ""),
            )
            if order_err:
                return {
                    "status": "blocked",
                    "message": f"副码 {i + 1}：{order_err}",
                    "barcode": code,
                    "station": station,
                    "station_label": _st_label,
                    "purchase_no": gate_pn or None,
                    "model_code": gate_mc or None,
                    "need_bind": True,
                }

    # 绑料：强制绑料站必须有批次
    # 组装 / 插件 / 后焊：工程可强制单码或绑料；未设定时仍可选单码或传副码绑料

    _eng_scan_mode = None
    if _main_sub_bind and not is_repair:
        _eng_scan_mode = resolve_required_scan_mode(
            db,
            purchase_no=gate_pn or (selected_pn or ""),
            model_code=gate_mc or (sel_model or print_model or ""),
            station=station,
        )
        _has_lots = bool(
            [(x or "").strip() for x in (material_lots or []) if (x or "").strip()]
            or (material_lot or "").strip()
        )
        if _eng_scan_mode == "bind" and not _has_lots:
            return {
                "status": "blocked",
                "message": f"工程设定本站须绑料过站，请扫主码+副码（{_st_label}）",
                "barcode": code,
                "station": station,
                "station_label": _st_label,
                "purchase_no": gate_pn or None,
                "model_code": gate_mc or None,
                "need_bind": True,
                "required_scan_mode": "bind",
            }
        if _eng_scan_mode == "single" and _has_lots:
            return {
                "status": "blocked",
                "message": f"工程设定本站须单码过站，请勿扫副码（{_st_label}）",
                "barcode": code,
                "station": station,
                "station_label": _st_label,
                "purchase_no": gate_pn or None,
                "model_code": gate_mc or None,
                "required_scan_mode": "single",
            }

    bind_pairs: list[tuple[str, str]] = []
    multi_bind = bool(material_lots)
    if multi_bind:
        lots_in = [(x or "").strip() for x in (material_lots or [])]
        rules_in = [(x or "").strip() for x in (material_lot_rules or [])]
        if not lots_in or any(not x for x in lots_in):
            return {
                "status": "blocked",
                "message": (
                    f"{_st_label}请扫齐全部副码"
                    if _main_sub_bind
                    else "绑定模式请扫齐全部物料序列号"
                ),
                "barcode": code,
                "station": station,
                "station_label": _st_label,
                "need_bind": True,
            }
        if len(rules_in) != len(lots_in):
            return {
                "status": "blocked",
                "message": (
                    f"副码数与关键字符数不一致（副码 {len(lots_in)} / 关键字符 {len(rules_in)}）"
                    if _main_sub_bind
                    else f"物料数与关键字数不一致（物料 {len(lots_in)} / 关键字 {len(rules_in)}）"
                ),
                "barcode": code,
                "station": station,
                "station_label": _st_label,
                "need_bind": True,
            }
        if any(not r for r in rules_in):
            return {
                "status": "blocked",
                "message": (
                    "每个副码都必须手输关键字符"
                    if _main_sub_bind
                    else "每个物料都必须手输各自的校验关键字"
                ),
                "barcode": code,
                "station": station,
                "station_label": _st_label,
                "need_bind": True,
            }
        if any((" " in r or "\t" in r) for r in rules_in):
            return {
                "status": "blocked",
                "message": "关键字符不能含空格" if _main_sub_bind else "校验关键字不能含空格",
                "barcode": code,
                "station": station,
                "station_label": _st_label,
                "need_bind": True,
            }
        if len(set(lots_in)) != len(lots_in):
            return {
                "status": "blocked",
                "message": "本批副码不能重复" if _main_sub_bind else "本批物料序列号不能重复",
                "barcode": code,
                "station": station,
                "station_label": _st_label,
                "need_bind": True,
            }
        bind_pairs = list(zip(lots_in, rules_in))
    else:
        one_lot = (material_lot or "").strip()
        if one_lot:
            bind_pairs.append((one_lot, ""))

    bind_lots = [p[0] for p in bind_pairs]
    if station_needs_bind(station) or bind_pairs:
        if station_needs_bind(station) and not bind_pairs:
            return {
                "status": "blocked",
                "message": "绑料站请先扫物料批次，再扫板码",
                "barcode": code,
                "station": station,
                "station_label": _st_label,
                "need_bind": True,
            }
        bind_pn = print_pn or prior_pn or laser_pn or selected_pn or ""
        bind_model = sel_model or print_model or ""
        bind_mo = mo.mo_no if mo else ""
        bind_op = (operator or "").strip()
        bind_code = (material_code or "").strip()
        # 组装：主码须属本单打印登记；副码只按关键字符
        role_err = _assy_main_sub_role_error(
            db, station=station, main_barcode=code, purchase_no=bind_pn
        )
        if role_err:
            return {
                "status": "blocked",
                "message": role_err,
                "barcode": code,
                "station": station,
                "station_label": _st_label,
                "need_bind": True,
            }
        # 主码+副码：每条副码对应关键字符（须包含）+ 全局唯一
        for i, (lot, rule) in enumerate(bind_pairs):
            try:
                record_bind(
                    db,
                    barcode=code,
                    station=station,
                    material_lot=lot,
                    material_code=bind_code if i == 0 else "",
                    purchase_no=bind_pn,
                    mo_no=bind_mo,
                    model_code=bind_model,
                    operator=bind_op,
                    require_unique_lot=multi_bind,
                    lot_rule=rule if multi_bind else "",
                )
            except ValueError as e:
                msg = str(e)
                if multi_bind:
                    if _main_sub_bind and "未包含校验关键字" in msg:
                        msg = "不一致"
                    elif _main_sub_bind and "已绑定过" in msg:
                        msg = msg.replace("物料序列号", "副码")
                        msg = f"副码 {i + 1}：{msg}"
                    else:
                        prefix = "副码" if _main_sub_bind else "物料"
                        msg = f"{prefix} {i + 1}：{msg}"
                return {
                    "status": "blocked",
                    "message": msg,
                    "barcode": code,
                    "station": station,
                    "station_label": _st_label,
                    "need_bind": True,
                }

    repair_ticket = None
    if is_repair:
        try:
            repair_ticket = touch_repair_on_station(
                db, barcode=code, station=station, operator=(operator or "").strip()
            )
        except ValueError as e:
            return {
                "status": "blocked",
                "message": str(e),
                "barcode": code,
                "station": station,
                "station_label": _station_label(station),
                "purchase_no": print_pn or prior_pn or laser_pn or selected_pn,
            }

    gate_model, gate_pn_hint, gate_cid = _resolve_model_for_gate(
        db,
        code=code,
        purchase_no=purchase_no,
        model_code=model_code,
        batch=batch,
        prior_pn=prior_pn,
        print_pn=print_pn,
        print_model=print_model,
    )
    # —— 卡控 ——
    # 顺序只信上方 assert_route_order（机型工艺流程图）。
    # 不再跑旧菜单链（订单工艺 / 工序对照 / 最严默认）。

    if station == STATION_ASSY_FCT:
        if not has_station(db, code, STATION_ASSY):
            return {
                "status": "blocked",
                "message": "组装还没扫，不能整机测试",
                "barcode": code,
                "station": station,
                "station_label": STATION_LABELS[station],
            }

    # 分单站用兄弟单号记账（组装记 -2）；否则打印/上游优先
    pn = gate_pn or print_pn or prior_pn or laser_pn or selected_pn
    cid = batch.customer_id if batch else None
    laser_batch_id = batch.id if batch else None

    # 机型：选中行传入 > 单机型 PO 兜底 > 恩玖条码在该 PO 唯一匹配 > 镭雕机型
    hint = (model_code or "").strip() or None
    resolved_model = hint or (print_model or None)
    if not resolved_model and pn:
        resolved_model = _unique_order_model(db, pn)
    if not resolved_model and pn:
        resolved_model = _infer_model_on_purchase(db, pn, code)
    if not resolved_model and batch and (batch.model_code or "").strip():
        resolved_model = (batch.model_code or "").strip()

    if not cid:
        cid = resolve_customer_id(db, barcode=code, purchase_no=pn or "")
    if pn and not cid:
        order = db.query(SrmOrder).filter(SrmOrder.purchase_no == pn).first()
        if order:
            cid = (order.customer_id or "").strip() or None
    if not cid and print_customer:
        cid = print_customer

    # 过站时间 = 扫码当下北京时间（只记编码在本工序被扫到的时刻）
    now = now_shanghai()
    op = (operator or "").strip() or None
    # 旧菜单链 steps / 静默补插件过站已废弃；顺序只认上方机型流程图闸门。
    plugin_backfilled = False

    row = ProcessScanRecord(
        barcode=code,
        station=store_station,
        purchase_no=pn,
        customer_id=cid,
        laser_batch_id=laser_batch_id,
        model_code=resolved_model,
        operator=op,
        scanned_at=now,
    )
    try:
        from order_barcode_lookup import enrich_row_sales_line

        line_hit = enrich_row_sales_line(db, row, code)
        if line_hit.get("line_resolved") and (line_hit.get("purchase_no") or "").strip():
            # 销售行解析成功时以打印号段归类为准（同料多行）
            pn = (row.purchase_no or pn or "").strip() or pn
            if row.laser_batch_id and not laser_batch_id:
                laser_batch_id = row.laser_batch_id
            if (row.model_code or "").strip() and not (resolved_model or "").strip():
                resolved_model = (row.model_code or "").strip()
                row.model_code = resolved_model
    except Exception:
        pass
    if is_repair:
        existing_repair = _existing_scan_compat(db, code, station)
        if existing_repair:
            from plant_station import to_plant_station as _tp

            plant_r = _tp(station)
            msg = f"{_station_label(station)}已记录"
            if plant_r == "repair_qa":
                msg = "维修QA完成，请回SMT AOI复测"
            elif plant_r == "repair":
                msg = "已进入维修，修完请扫维修QA"
            kind = (
                "repair_w41"
                if plant_r == "repair_qa"
                else "repair_w40"
                if plant_r == "repair"
                else "pass"
            )
            fail_st = (repair_ticket.fail_station if repair_ticket else "") or ""
            return _attach_handoff(
                _payload(existing_repair, status="ok", message=msg),
                db,
                barcode=code,
                station=station,
                purchase_no=pn or "",
                mo=mo,
                kind=kind,
                fail_station=fail_st,
                model_code=(model_code or sel_model or print_model or ""),
                line_key=line_key,
                batch_pur_qty=batch_pur_qty,
            )
    db.add(row)
    db.flush()
    # 人工过 AOI(smt)：同步解除 AOI 待修（机台结果可能仍是旧 FAIL）
    try:
        from plant_station import to_plant_station
        from mrs_shopfloor_service import clear_aoi_fail_after_release

        if to_plant_station(station) == "smt" and not is_repair:
            clear_aoi_fail_after_release(db, code, reason="smt_pass")
    except Exception:
        pass
    msg = f"{_station_label(station)}扫码成功"
    if bind_lots:
        if _main_sub_bind:
            msg = (
                f"{msg}（已绑副码 {bind_lots[0]}）"
                if len(bind_lots) == 1
                else f"{msg}（已绑 {len(bind_lots)} 个副码）"
            )
        elif len(bind_lots) == 1:
            msg = f"{msg}（已绑料 {bind_lots[0]}）"
        else:
            msg = f"{msg}（已绑料 {len(bind_lots)} 条）"
    from plant_station import to_plant_station as _to_plant

    plant_now = _to_plant(station)
    if is_repair and plant_now == "repair_qa":
        msg = "维修QA完成，请回SMT AOI复测"
    elif is_repair and plant_now == "repair":
        msg = "已进入维修，修完请扫维修QA"
    if pn:
        msg = f"{msg}，订单 {pn}"
    if plugin_backfilled:
        msg = "后焊扫码成功（已补记插件）" + (f"，订单 {pn}" if pn else "")
    kind = "pass"
    fail_st = ""
    if is_repair and plant_now == "repair_qa":
        kind = "repair_w41"
        fail_st = (repair_ticket.fail_station if repair_ticket else "") or ""
    elif is_repair and plant_now == "repair":
        kind = "repair_w40"
    try:
        from stuck_snapshot_service import safe_touch_stuck

        safe_touch_stuck(
            db,
            mo=mo,
            purchase_no=pn or "",
            model_code=(getattr(mo, "material_code", None) or model_code or ""),
        )
    except Exception:
        pass
    return _attach_handoff(
        _payload(row, status="ok", message=msg),
        db,
        barcode=code,
        station=station,
        purchase_no=pn or "",
        mo=mo,
        kind=kind,
        fail_station=fail_st,
        model_code=(model_code or getattr(row, "model_code", None) or ""),
        line_key=line_key,
        batch_pur_qty=batch_pur_qty,
    )


def rematch_process_scans_to_laser(
    db: Session,
    limit: int = 20000,
    *,
    after_id: int = 0,
) -> dict[str, int]:
    """按条码打印区间重挂工序扫码（订单号/料号/批次）。

    口径：条码落在哪段打印登记 → 该段的 purchase_no + laser_batch_id + 料号。
    同料多行靠不同打印数量/区间区分，禁止整单首行料号误写。
    """
    from barcode_print_service import (
        find_bind_range_for_barcode,
        find_laser_batch_via_print_bind,
    )

    q = db.query(ProcessScanRecord).order_by(ProcessScanRecord.id.asc())
    if after_id > 0:
        q = q.filter(ProcessScanRecord.id > int(after_id))
    rows = q.limit(limit).all()
    fixed = 0
    scanned = 0
    last_id = int(after_id or 0)
    for row in rows:
        scanned += 1
        last_id = int(row.id or last_id)
        code = (row.barcode or "").strip()
        if not code:
            continue
        br = None
        try:
            br = find_bind_range_for_barcode(db, code)
        except Exception:
            br = None
        batch = None
        pn = ""
        model = ""
        if br is not None:
            pn = (br.purchase_no or br.order_no or "").strip()
            model = (br.pcba_code or br.model_code or "").strip()
            if br.laser_batch_id:
                from models import LaserBatch

                batch = (
                    db.query(LaserBatch)
                    .filter(LaserBatch.id == int(br.laser_batch_id))
                    .first()
                )
            if batch is None:
                try:
                    batch = find_laser_batch_via_print_bind(db, code)
                except Exception:
                    batch = None
        if batch is None and br is None:
            batch = find_laser_batch_for_barcode(db, code)
        if not batch and not br:
            continue
        changed = False
        want_pn = pn or (batch.purchase_no if batch else "") or ""
        want_pn = (want_pn or "").strip()
        if want_pn and (row.purchase_no or "").strip() != want_pn:
            row.purchase_no = want_pn
            changed = True
        if batch is not None:
            if row.laser_batch_id != batch.id:
                row.laser_batch_id = batch.id
                changed = True
            if batch.customer_id and row.customer_id != batch.customer_id:
                row.customer_id = batch.customer_id
                changed = True
            if not model:
                model = (batch.model_code or "").strip()
        if model and (row.model_code or "").strip() != model:
            row.model_code = model
            changed = True
        if changed:
            fixed += 1
    if fixed:
        db.flush()
    return {"scanned": scanned, "fixed": fixed, "last_id": last_id}


def backfill_process_scan_model_codes(
    db: Session, limit: int = 50000, *, rematch_laser: bool = True
) -> dict[str, int]:
    """补全缺机型的工序扫码：可选先贴码/镭雕，再「采购单仅一机型」，再 AOI/ICT 条码机型。"""
    from models import AoiBoardResult, IctBoardResult

    laser: dict[str, int] = {"scanned": 0, "fixed": 0}
    if rematch_laser:
        laser = rematch_process_scans_to_laser(db, limit=limit)
    rows = (
        db.query(ProcessScanRecord)
        .filter(
            ProcessScanRecord.purchase_no.isnot(None),
            ProcessScanRecord.purchase_no != "",
            or_(ProcessScanRecord.model_code.is_(None), ProcessScanRecord.model_code == ""),
        )
        .order_by(ProcessScanRecord.id.desc())
        .limit(limit)
        .all()
    )
    model_cache: dict[str, str | None] = {}
    filled = 0
    filled_from_board = 0
    scanned = 0
    skipped_multi = 0
    for row in rows:
        scanned += 1
        pn = (row.purchase_no or "").strip()
        if not pn:
            continue
        if pn not in model_cache:
            model_cache[pn] = _unique_order_model(db, pn)
        model = model_cache[pn]
        if not model:
            # 多机型 PO：恩玖条码唯一匹配 → AOI/ICT 条码机型
            code = (row.barcode or "").strip()
            if code:
                model = _infer_model_on_purchase(db, pn, code)
            if not model and code:
                aoi = (
                    db.query(AoiBoardResult.model_code)
                    .filter(AoiBoardResult.barcode == code)
                    .first()
                )
                if aoi and (aoi[0] or "").strip():
                    model = (aoi[0] or "").strip()
                else:
                    ict = (
                        db.query(IctBoardResult.model_code)
                        .filter(IctBoardResult.barcode == code)
                        .first()
                    )
                    if ict and (ict[0] or "").strip():
                        model = (ict[0] or "").strip()
            if not model:
                skipped_multi += 1
                continue
            filled_from_board += 1
        row.model_code = model
        filled += 1
    if filled:
        db.flush()
    return {
        "laser_scanned": int(laser.get("scanned") or 0),
        "laser_fixed": int(laser.get("fixed") or 0),
        "order_scanned": scanned,
        "order_filled": filled,
        "order_filled_from_board": filled_from_board,
        "order_skipped_multi_model": skipped_multi,
    }


_SCAN_COUNT_KEYS = (
    STATION_PREP,
    STATION_SMT,
    STATION_PLUGIN,
    STATION_PRE_OVEN,
    STATION_POST_OVEN,
    STATION_POST_SOLDER,
    STATION_ICT,
    STATION_BURN,
    STATION_ATE,
    "coating_load",
    STATION_COATING,
    "qa",
    "packing",
    STATION_ASSY,
    STATION_ASSY_FCT,
    "assy_aging",
)

# 不良维修单只并入人工工序列；SMT/炉前/ICT/ATE 已有设备数，且订单 AOI 会再叠 smt，避免把 W07 不良算进 AOI
_FAIL_COUNT_STATIONS = frozenset(
    {
        STATION_PREP,
        STATION_PLUGIN,
        STATION_POST_SOLDER,
        STATION_BURN,
        "coating_load",
        STATION_COATING,
        "qa",
        "packing",
        STATION_ASSY,
        STATION_ASSY_FCT,
        "assy_aging",
    }
)


def _count_station_key(station: str) -> str:
    """计数桶键：归一本厂码（W10/plugin→plugin），订单进度 plugin_qty 等才能对上。

    smt_t / smt_b 保留面别，供 AOI-T / AOI-B 人工补差。
    """
    from plant_station import normalize_station_code, to_plant_station

    raw = normalize_station_code(station)
    if raw in ("smt_t", "smt_b"):
        return raw
    plant = to_plant_station(station)
    if not plant:
        return ""
    # 整机/栈板包装并入 packing 桶 → 订单进度「整机包装」列（包装扫码入箱另计）
    if plant in ("assy_pack", "assy_pallet", "pallet_pack"):
        return "packing"
    if plant in _SCAN_COUNT_KEYS:
        return plant
    # 闸门旧键 insert/test/conformal 等已在 to_plant 处理；兜底
    aliases = {
        "insert": "plugin",
        "test": "ict",
        "conformal": "coating",
        "pre_oven_aoi": "pre_oven",
    }
    return aliases.get(plant, plant)


def _add_fail_ticket_counts_by_purchase(
    db: Session,
    purchase_nos: list[str],
    out: dict[str, dict[str, int]],
) -> None:
    """把工序判不良（维修单）并入整单计数；同板已有合格过站则不再加，避免修完重过双计。"""
    from models import BoardRepairTicket

    if not purchase_nos:
        return
    passed: set[tuple[str, str, str]] = set()
    for pn, station, barcode in (
        db.query(ProcessScanRecord.purchase_no, ProcessScanRecord.station, ProcessScanRecord.barcode)
        .filter(ProcessScanRecord.purchase_no.in_(purchase_nos))
        .all()
    ):
        pk = (pn or "").strip()
        code = (barcode or "").strip()
        sk = _count_station_key(station)
        if pk and code and sk in _SCAN_COUNT_KEYS:
            passed.add((pk, sk, code))
    seen_fail: set[tuple[str, str, str]] = set()
    for pn, fail_station, barcode in (
        db.query(BoardRepairTicket.purchase_no, BoardRepairTicket.fail_station, BoardRepairTicket.barcode)
        .filter(BoardRepairTicket.purchase_no.in_(purchase_nos))
        .all()
    ):
        pk = (pn or "").strip()
        code = (barcode or "").strip()
        sk = _count_station_key(fail_station or "")
        if not pk or not code or sk not in _FAIL_COUNT_STATIONS:
            continue
        key = (pk, sk, code)
        if key in passed or key in seen_fail:
            continue
        seen_fail.add(key)
        bucket = out.setdefault(pk, {k: 0 for k in _SCAN_COUNT_KEYS})
        bucket[sk] = int(bucket.get(sk, 0) or 0) + 1


def _add_fail_ticket_counts_by_purchase_model(
    db: Session,
    purchase_nos: list[str],
    out: dict[tuple[str, str], dict[str, int]],
) -> None:
    """把工序判不良并入 (采购单, 机型) 计数；同板已合格过站不加。"""
    from engineering_service import normalize_code
    from models import BoardRepairTicket

    if not purchase_nos:
        return
    empty = {k: 0 for k in _SCAN_COUNT_KEYS}
    passed: set[tuple[str, str, str, str]] = set()
    for pn, model_code, station, barcode in (
        db.query(
            ProcessScanRecord.purchase_no,
            ProcessScanRecord.model_code,
            ProcessScanRecord.station,
            ProcessScanRecord.barcode,
        )
        .filter(ProcessScanRecord.purchase_no.in_(purchase_nos))
        .all()
    ):
        pk = (pn or "").strip()
        mk = normalize_code(model_code)
        code = (barcode or "").strip()
        sk = _count_station_key(station)
        if pk and mk and code and sk in _SCAN_COUNT_KEYS:
            passed.add((pk, mk, sk, code))
    seen_fail: set[tuple[str, str, str, str]] = set()
    for pn, model_code, fail_station, barcode in (
        db.query(
            BoardRepairTicket.purchase_no,
            BoardRepairTicket.model_code,
            BoardRepairTicket.fail_station,
            BoardRepairTicket.barcode,
        )
        .filter(BoardRepairTicket.purchase_no.in_(purchase_nos))
        .all()
    ):
        pk = (pn or "").strip()
        mk = normalize_code(model_code)
        code = (barcode or "").strip()
        sk = _count_station_key(fail_station or "")
        if not pk or not mk or not code or sk not in _FAIL_COUNT_STATIONS:
            continue
        key = (pk, mk, sk, code)
        if key in passed or key in seen_fail:
            continue
        seen_fail.add(key)
        bucket = out.setdefault((pk, mk), dict(empty))
        bucket[sk] = int(bucket.get(sk, 0) or 0) + 1


def counts_by_purchase(db: Session, purchase_nos: list[str]) -> dict[str, dict[str, int]]:
    """purchase_no -> {plugin, post_solder, coating}（整单合计，勿用于多机型行展示）。

    合格过站 + 本站判不良（维修单）；同板不双计。W 站与旧站码合并计数。
    """
    out: dict[str, dict[str, int]] = {}
    if not purchase_nos:
        return out
    rows = (
        db.query(ProcessScanRecord.purchase_no, ProcessScanRecord.station, func.count(ProcessScanRecord.id))
        .filter(ProcessScanRecord.purchase_no.in_(purchase_nos))
        .group_by(ProcessScanRecord.purchase_no, ProcessScanRecord.station)
        .all()
    )
    for pn, station, n in rows:
        key = (pn or "").strip()
        if not key:
            continue
        bucket = out.setdefault(key, {k: 0 for k in _SCAN_COUNT_KEYS})
        sk = _count_station_key(station)
        if sk in bucket:
            bucket[sk] = int(bucket.get(sk, 0) or 0) + int(n or 0)
    _add_fail_ticket_counts_by_purchase(db, purchase_nos, out)
    return out


def _delivery_qty_by_purchase_model(
    db: Session, purchase_nos: list[str]
) -> dict[tuple[str, str], int]:
    """(purchase_no, model_norm) -> max(交货, 收货)。保留供其它统计使用；列表工序/AOI/ICT 不再用此虚加。"""
    from engineering_service import normalize_code

    out: dict[tuple[str, str], int] = {}
    if not purchase_nos:
        return out
    rows = (
        db.query(
            SrmOrder.purchase_no,
            SrmOrder.product_goods_no,
            SrmOrder.delivery_qty,
            SrmOrder.receive_qty,
        )
        .filter(SrmOrder.purchase_no.in_(purchase_nos))
        .all()
    )
    for pn, model_code, delivery_qty, receive_qty in rows:
        pk = (pn or "").strip()
        mk = normalize_code(model_code)
        if not pk or not mk:
            continue
        try:
            deliv = int(float(delivery_qty or 0))
        except (TypeError, ValueError):
            deliv = 0
        try:
            recv = int(float(receive_qty or 0))
        except (TypeError, ValueError):
            recv = 0
        qty = max(deliv, recv)
        if qty <= 0:
            continue
        key = (pk, mk)
        out[key] = int(out.get(key, 0)) + qty
    return out


def counts_by_purchase_model(
    db: Session, purchase_nos: list[str]
) -> dict[tuple[str, str], dict[str, int]]:
    """(purchase_no, model_norm) -> {plugin, post_solder, coating}

    合格过站 + 本站判不良（维修单）；同板不双计。W 站与旧站码合并（W10 计入 plugin）。
    """
    from engineering_service import normalize_code

    out: dict[tuple[str, str], dict[str, int]] = {}
    if not purchase_nos:
        return out
    rows = (
        db.query(
            ProcessScanRecord.purchase_no,
            ProcessScanRecord.model_code,
            ProcessScanRecord.station,
            func.count(ProcessScanRecord.id),
        )
        .filter(ProcessScanRecord.purchase_no.in_(purchase_nos))
        .group_by(ProcessScanRecord.purchase_no, ProcessScanRecord.model_code, ProcessScanRecord.station)
        .all()
    )
    empty = {k: 0 for k in _SCAN_COUNT_KEYS}
    for pn, model_code, station, n in rows:
        pk = (pn or "").strip()
        mk = normalize_code(model_code)
        if not pk or not mk:
            continue
        bucket = out.setdefault((pk, mk), dict(empty))
        sk = _count_station_key(station)
        if sk in bucket:
            bucket[sk] = int(bucket.get(sk, 0) or 0) + int(n or 0)
    # 后焊手工数：扣掉历史「机台炉后→后焊」写入，避免与炉后AOI 双计
    try:
        from sqlalchemy import or_

        machine_rows = (
            db.query(
                ProcessScanRecord.purchase_no,
                ProcessScanRecord.model_code,
                func.count(ProcessScanRecord.id),
            )
            .filter(
                ProcessScanRecord.purchase_no.in_(purchase_nos),
                ProcessScanRecord.station.in_((STATION_POST_SOLDER, "W14", "W44")),
                or_(
                    ProcessScanRecord.operator.like("post-oven-aoi:%"),
                    ProcessScanRecord.operator.like("post-oven:%"),
                ),
            )
            .group_by(ProcessScanRecord.purchase_no, ProcessScanRecord.model_code)
            .all()
        )
        for pn, model_code, n in machine_rows:
            pk = (pn or "").strip()
            mk = normalize_code(model_code)
            if not pk or not mk:
                continue
            bucket = out.setdefault((pk, mk), dict(empty))
            bucket[STATION_POST_SOLDER] = max(
                0, int(bucket.get(STATION_POST_SOLDER, 0) or 0) - int(n or 0)
            )
    except Exception:
        pass
    _add_fail_ticket_counts_by_purchase_model(db, purchase_nos, out)
    return out


def list_scans_for_purchase(
    db: Session,
    purchase_no: str,
    *,
    station: str = "",
    keyword: str = "",
    model_code: str = "",
    line_key: str = "",
    batch_pur_qty: float | None = None,
    limit: int = 3000,
) -> dict[str, Any]:
    from engineering_service import normalize_code
    from mrs_route_exec import normalize_station_code, station_scan_aliases

    from sqlalchemy import or_

    pn = (purchase_no or "").strip()
    q = db.query(ProcessScanRecord)
    st = normalize_station_code(station)
    if st:
        aliases = station_scan_aliases(st)
        if aliases:
            q = q.filter(ProcessScanRecord.station.in_(list(aliases)))
    # 机型过滤（本站已扫按料号计数）；勿把料号塞进 keyword（keyword 仅搜板码）
    mk = normalize_code(model_code or "")
    if mk:
        q = q.filter(
            or_(
                ProcessScanRecord.model_code == mk,
                ProcessScanRecord.model_code == (model_code or "").strip(),
                ProcessScanRecord.model_code.ilike(mk),
            )
        )
    # 同料多行：按打印区间批次对齐订单进度列，禁止整单合计串行
    batch_ids = None
    lk = (line_key or "").strip()
    if lk or (batch_pur_qty is not None and float(batch_pur_qty) > 1e-9):
        try:
            from device_board_archive import resolve_line_laser_batch_ids

            batch_ids = resolve_line_laser_batch_ids(
                db,
                purchase_no=pn,
                model_code=mk or (model_code or ""),
                line_key=lk,
                batch_pur_qty=batch_pur_qty,
            )
        except Exception:
            batch_ids = None
    if batch_ids is not None:
        if not batch_ids:
            return {
                "purchase_no": pn,
                "station": st,
                "model_code": mk or (model_code or ""),
                "line_key": lk,
                "batch_pur_qty": batch_pur_qty,
                "total": 0,
                "total_distinct": 0,
                "items": [],
            }
        # 批次已锁本行；扫码可能挂在母/子单号（PO…-1），不再按精确 purchase_no 过滤
        q = q.filter(ProcessScanRecord.laser_batch_id.in_(batch_ids))
    else:
        # 未拆行：母单与子单互认，避免 PO…-1 扫码被母单列表漏掉
        try:
            from device_board_archive import _purchase_family_keys

            fam = list(_purchase_family_keys(pn) or [pn])
        except Exception:
            fam = [pn]
        q = q.filter(
            or_(
                ProcessScanRecord.purchase_no.in_(fam),
                ProcessScanRecord.purchase_no.like(f"{pn}-%"),
            )
        )
        # 同料多行 / 一单多机型却没带行参：禁止整单或整料号合计
        try:
            from models import SrmOrder

            po_rows = db.query(SrmOrder).filter(SrmOrder.purchase_no == pn).all()
            if not mk:
                model_keys = {
                    normalize_code(o.product_goods_no or "")
                    for o in po_rows
                    if normalize_code(o.product_goods_no or "")
                }
                if len(model_keys) > 1:
                    return {
                        "purchase_no": pn,
                        "station": st,
                        "model_code": "",
                        "line_key": lk,
                        "batch_pur_qty": batch_pur_qty,
                        "total": 0,
                        "total_distinct": 0,
                        "items": [],
                        "need_line": True,
                        "message": "一单多机型请带 model_code，同料多行再带 line_key 或 batch_pur_qty",
                    }
            else:
                same = [
                    o
                    for o in po_rows
                    if normalize_code(o.product_goods_no or "") == mk
                ]
                qty_set = {
                    int(round(float(o.batch_pur_qty or 0)))
                    for o in same
                    if float(o.batch_pur_qty or 0) > 1e-9
                }
                if len(same) > 1 or len(qty_set) > 1:
                    return {
                        "purchase_no": pn,
                        "station": st,
                        "model_code": mk,
                        "line_key": lk,
                        "batch_pur_qty": batch_pur_qty,
                        "total": 0,
                        "total_distinct": 0,
                        "items": [],
                        "need_line": True,
                        "message": "同料多行请带 line_key 或 batch_pur_qty",
                    }
        except Exception:
            pass
    kw = (keyword or "").strip().upper()
    if kw:
        q = q.filter(ProcessScanRecord.barcode.like(f"%{kw}%"))
    total = q.count()
    # 右上角「本站已扫」按板码去重，避免同板重复记录把套数撑爆
    total_distinct = (
        q.with_entities(ProcessScanRecord.barcode).distinct().count()
        if total
        else 0
    )
    rows = q.order_by(ProcessScanRecord.scanned_at.desc(), ProcessScanRecord.id.desc()).limit(limit).all()
    op_map = _operator_label_map(db, [r.operator or "" for r in rows])
    return {
        "purchase_no": pn,
        "station": st,
        "model_code": mk or (model_code or ""),
        "line_key": lk,
        "batch_pur_qty": batch_pur_qty,
        "total": total,
        "total_distinct": total_distinct,
        "items": [
            {
                "id": r.id,
                "barcode": r.barcode,
                "station": r.station,
                "station_label": _station_label(r.station),
                "model_code": r.model_code,
                "operator": op_map.get((r.operator or "").strip(), r.operator or ""),
                "scanned_at": r.scanned_at.isoformat(sep=" ", timespec="seconds") if r.scanned_at else None,
                "ori_result": (getattr(r, "ori_result", None) or None),
                "manual_result": (getattr(r, "manual_result", None) or None),
                "final_result": (getattr(r, "final_result", None) or None),
            }
            for r in rows
        ],
    }


def list_recent_scans(db: Session, station: str, limit: int = 200) -> list[dict]:
    """本站最近记录：合格过站 + 本站判不良送修（维修单）。"""
    from mrs_route_exec import is_mrs_route_station, normalize_station_code, station_scan_aliases
    from models import BoardRepairTicket
    from plant_station import is_process_scan_station

    st = normalize_station_code(station)
    if not is_process_scan_station(st) and not is_mrs_route_station(st):
        return []
    aliases = station_scan_aliases(st)
    if not aliases:
        return []
    rows = (
        db.query(ProcessScanRecord)
        .filter(ProcessScanRecord.station.in_(list(aliases)))
        .order_by(ProcessScanRecord.id.desc())
        .limit(limit)
        .all()
    )
    op_map = _operator_label_map(db, [r.operator or "" for r in rows])
    items: list[dict] = [
        {
            "barcode": r.barcode,
            "purchase_no": r.purchase_no or "",
            "model_code": r.model_code or "",
            "operator": op_map.get((r.operator or "").strip(), r.operator or ""),
            "scanned_at": r.scanned_at.isoformat(sep=" ", timespec="seconds") if r.scanned_at else "",
            "result": "pass",
            "result_label": "合格",
            "repair_id": None,
            "repair_status": "",
        }
        for r in rows
    ]
    # 不良不过站：并入本站开出的维修单，便于插件/工序页「已扫」看见
    fail_aliases = {a for a in aliases if a}
    tickets = (
        db.query(BoardRepairTicket)
        .filter(BoardRepairTicket.fail_station.in_(list(fail_aliases)))
        .order_by(BoardRepairTicket.id.desc())
        .limit(limit)
        .all()
    )
    ticket_ops = _operator_label_map(db, [t.opened_by or "" for t in tickets])
    for t in tickets:
        st_status = (t.status or "").strip()
        if st_status == "closed":
            label = "不良(已修完)"
        elif st_status == "repairing":
            label = "不良(维修中)"
        else:
            label = "不良→维修"
        opened = (t.opened_by or "").strip()
        items.append(
            {
                "barcode": t.barcode or "",
                "purchase_no": t.purchase_no or "",
                "model_code": t.model_code or "",
                "operator": ticket_ops.get(opened, opened),
                "scanned_at": t.opened_at.isoformat(sep=" ", timespec="seconds") if t.opened_at else "",
                "result": "fail",
                "result_label": label,
                "repair_id": int(t.id),
                "repair_status": st_status,
            }
        )
    items.sort(key=lambda x: x.get("scanned_at") or "", reverse=True)
    return items[:limit]


def _steps_cached(db: Session, model_code: str, cache: dict, *, so_no: str = "") -> dict:
    key = ((model_code or "").strip(), (so_no or "").strip())
    if key not in cache:
        gate = resolve_scan_gate_steps(db, model_code=model_code or "", so_no=so_no or "")
        cache[key] = gate.get("steps") or {}
    return cache[key]


def _list_waiting_w_route(db: Session, route_no: str, limit: int = 200) -> list[dict]:
    """W 站待做：已领料且当前卡在该 W 站的加工单（按套数差额）。"""
    from board_progress import progress_for_mo
    from mrs_route_exec import ensure_mo_route_steps, normalize_station_code

    want = normalize_station_code(route_no).upper()
    mos = (
        db.query(ProductionOrder)
        .filter(~ProductionOrder.status.in_(["void", "draft", "closed", "fg_done"]))
        .filter(ProductionOrder.issued_sets > 0)
        .order_by(ProductionOrder.id.desc())
        .limit(200)
        .all()
    )
    out: list[dict] = []
    for mo in mos:
        ensure_mo_route_steps(mo)
        info = progress_for_mo(db, mo)
        if (info.get("stuck_station") or "").upper() != want:
            continue
        wait = max(0, int(float(mo.qty or 0) - float(mo.fg_qty or 0)))
        # 用卡点差额近似：目标 - 当前站已过
        for step in info.get("steps") or []:
            if (step.get("station") or "").upper() == want:
                wait = max(0, int(float(mo.qty or 0) - int(step.get("qty") or 0)))
                break
        if wait <= 0:
            continue
        out.append(
            {
                "barcode": "",
                "purchase_no": info.get("purchase_no") or mo.source_so_no or "",
                "model_code": mo.material_code or "",
                "mo_no": mo.mo_no or "",
                "wait_qty": wait,
                "so_id": int(mo.source_so_id) if mo.source_so_id else None,
                "hint": "未登记板码清单，扫实物板码即可过站",
            }
        )
        if len(out) >= limit:
            break
    return out


def list_waiting_boards(db: Session, station: str, limit: int = 200) -> list[dict]:
    """上一道已过、这一道还没做的板。中间没勾的工序会跳过。"""
    from mrs_route_exec import is_mrs_route_station, normalize_station_code

    st = normalize_station_code(station)
    if is_mrs_route_station(st):
        return _list_waiting_w_route(db, st, limit)
    menu_key = {
        "prep": "prep",
        "smt": "smt",
        "plugin": "insert",
        "pre_oven": "pre_oven_aoi",
        "post_oven": "post_oven",
        "post_solder": "post_solder",
        "ict": "test",
        "burn": "burn",
        "ate": "ate",
        "coating": "conformal",
        "assy": "assy",
        "assy_fct": "assy_fct",
    }.get(st)
    chain = (
        "prep",
        "smt",
        "insert",
        "pre_oven_aoi",
        "post_oven",
        "post_solder",
        "test",
        "burn",
        "ate",
        "conformal",
        "assy",
        "assy_fct",
    )
    if not menu_key or menu_key not in chain:
        return []
    idx = chain.index(menu_key)
    passed = {key: _passed_boards(db, key) for key in chain[: idx + 1]} if idx else {}
    done = {item["barcode"] for item in passed.get(menu_key, [])}
    cache: dict = {}
    out: list[dict] = []
    seen: set[str] = set()
    for prev in reversed(chain[:idx]):
        for item in passed.get(prev, []):
            code = item["barcode"]
            if not code or code in done or code in seen or len(out) >= limit:
                continue
            steps = _steps_cached(
                db,
                item.get("model_code") or "",
                cache,
                so_no=item.get("purchase_no") or "",
            )
            enabled = [key for key in chain if _route_on(steps, key)]
            if menu_key not in enabled:
                continue
            earlier = [key for key in enabled if chain.index(key) < idx]
            if not earlier or earlier[-1] != prev:
                continue
            seen.add(code)
            out.append(item)
    _append_issued_first(db, menu_key, chain, out, limit)
    _enrich_waiting_with_mo(db, out)
    return out


def _enrich_waiting_with_mo(db: Session, items: list[dict]) -> None:
    """待做板码行补加工单号：按订单(+料号)批量反查在制加工单，不改扫码路径。"""
    from engineering_service import normalize_code
    from models import ProductionOrder

    need = [
        it
        for it in items
        if isinstance(it, dict)
        and not (it.get("mo_no") or "").strip()
        and (it.get("purchase_no") or "").strip()
    ]
    if not need:
        return
    pns = sorted({(it.get("purchase_no") or "").strip() for it in need})
    mos = (
        db.query(ProductionOrder)
        .filter(ProductionOrder.source_so_no.in_(pns))
        .filter(~ProductionOrder.status.in_(["void", "draft", "closed", "fg_done"]))
        .order_by(ProductionOrder.id.desc())
        .all()
    )
    by_pn: dict[str, list] = {}
    for mo in mos:
        pn = (mo.source_so_no or "").strip()
        if pn:
            by_pn.setdefault(pn, []).append(mo)
    for it in need:
        pn = (it.get("purchase_no") or "").strip()
        cands = by_pn.get(pn) or []
        if not cands:
            continue
        mk = normalize_code(it.get("model_code") or "")
        hit = None
        if mk:
            for mo in cands:
                if normalize_code(mo.material_code or "") == mk:
                    hit = mo
                    break
        hit = hit or cands[0]
        it["mo_no"] = (hit.mo_no or "").strip()
        if getattr(hit, "source_so_id", None) and not it.get("so_id"):
            try:
                it["so_id"] = int(hit.source_so_id)
            except (TypeError, ValueError):
                pass


def _append_issued_first(db: Session, menu_key: str, chain: tuple, out: list[dict], limit: int) -> None:
    """已领料的加工单：上一道合格数还没在这一道做完的，列在待做。第一道以上一环节的已领套数为准。

    计数必须批量 load_device_count_maps：逐单 _counts 会把后焊待做拖到数秒，卡住产线连扫。
    """
    from engineering_service import normalize_code
    from models import ProductionOrder

    from board_progress import _order_context, counts_for_line, load_device_count_maps

    # 面板只需几十行；扫太多加工单只会拖慢 /waiting（批量计数后冷启动约亚秒～2s）
    mos = (
        db.query(ProductionOrder)
        .filter(~ProductionOrder.status.in_(["void", "draft", "closed", "fg_done"]))
        .filter(ProductionOrder.issued_sets > 0)
        .order_by(ProductionOrder.id.desc())
        .limit(48)
        .all()
    )
    count_of = {
        "prep": "prep",
        "smt": "aoi",
        "insert": "plugin",
        "pre_oven_aoi": "pre_oven",
        "post_oven": "post_oven",
        "post_solder": "post_solder",
        "test": "ict",
        "burn": "burn",
        "ate": "ate",
        "conformal": "coating",
        "assy": "assy",
        "assy_fct": "assy_fct",
    }
    contexts: list[tuple[Any, str, str, str, str]] = []
    for mo in mos:
        purchase_no, model, category, customer_id = _order_context(db, mo)
        contexts.append((mo, purchase_no, model, category, customer_id))
    maps = load_device_count_maps(db, [pn for _, pn, *_ in contexts if (pn or "").strip()])
    gate_cache: dict[tuple[str, str, str], dict] = {}
    for mo, purchase_no, model, category, customer_id in contexts:
        if len(out) >= limit:
            return
        gate_key = (
            (model or "").strip(),
            (customer_id or "").strip(),
            (purchase_no or getattr(mo, "source_so_no", "") or "").strip(),
        )
        if gate_key not in gate_cache:
            gate_cache[gate_key] = resolve_scan_gate_steps(
                db,
                model_code=model,
                customer_id=customer_id,
                so_id=getattr(mo, "source_so_id", None),
                so_no=purchase_no or getattr(mo, "source_so_no", "") or "",
            )
        gate = gate_cache[gate_key]
        steps = dict(gate.get("steps") or {})
        if category == "finished":
            steps["assy"] = True
            steps["assy_fct"] = True
        enabled = [key for key in chain if _route_on(steps, key)]
        if menu_key not in enabled:
            continue
        pn = (purchase_no or "").strip()
        mk = normalize_code(model)
        counts = counts_for_line(pn, model, maps)
        upstream = min(float(mo.issued_sets or 0), float(mo.qty or 0))
        for key in enabled:
            done = int(counts.get(count_of.get(key, key), 0) or 0)
            if key == menu_key:
                listed = 0
                for item in out:
                    if not item.get("barcode"):
                        continue
                    if (item.get("purchase_no") or "").strip() != pn:
                        continue
                    im = normalize_code(item.get("model_code") or "")
                    if im and mk and im != mk:
                        continue
                    listed += 1
                wait = int(round(min(upstream, float(mo.issued_sets or 0)) - done - listed))
                if wait <= 0:
                    break
                if any(item.get("mo_no") == mo.mo_no for item in out):
                    break
                out.append(
                    {
                        "barcode": "",
                        "purchase_no": pn,
                        "model_code": model,
                        "mo_no": mo.mo_no or "",
                        "issued_sets": float(mo.issued_sets or 0),
                        "wait_qty": wait,
                    }
                )
                break
            upstream = done
            if upstream <= 0:
                break


def _route_on(steps: dict, key: str) -> bool:
    if key == "ate":
        # ATE 与 ICT(test) 分离；烧录常与 ATE 同段，有其一即算本环开启
        return bool(steps.get("ate") or steps.get("burn"))
    if key == "conformal":
        return bool((steps.get("conformal") or {}).get("enabled"))
    if key == "pre_oven_aoi":
        return bool(steps.get("pre_oven_aoi") or steps.get("pre_oven"))
    if key == "post_oven":
        return bool(steps.get("post_oven") or steps.get("post_oven_aoi"))
    if key == "post_solder":
        return bool(steps.get("post_solder") or steps.get("post_oven_label"))
    return bool(steps.get(key))


def _passed_boards(db: Session, key: str, limit: int = 800) -> list[dict]:
    scan_station = {
        "prep": STATION_PREP,
        "smt": STATION_SMT,
        "insert": STATION_PLUGIN,
        "pre_oven_aoi": STATION_PRE_OVEN,
        "post_oven": STATION_POST_OVEN,
        "post_solder": STATION_POST_SOLDER,
        "test": STATION_ICT,
        "burn": STATION_BURN,
        "ate": STATION_ATE,
        "conformal": STATION_COATING,
        "assy": STATION_ASSY,
        "assy_fct": STATION_ASSY_FCT,
    }.get(key)
    found: dict[str, dict] = {}
    if scan_station:
        rows = (
            db.query(ProcessScanRecord)
            .filter(ProcessScanRecord.station == scan_station)
            .order_by(ProcessScanRecord.id.desc())
            .limit(limit)
            .all()
        )
        for r in rows:
            code = (r.barcode or "").strip()
            if not code or code in found:
                continue
            found[code] = {
                "barcode": code,
                "purchase_no": r.purchase_no or "",
                "model_code": r.model_code or "",
            }
    model = {
        "smt": "AoiBoardResult",
        "pre_oven_aoi": "PreOvenAoiBoardResult",
        "test": "IctBoardResult",
        "ate": "AteBoardResult",
    }.get(key)
    if model:
        from models import AoiBoardResult, AteBoardResult, IctBoardResult, PreOvenAoiBoardResult

        table = {
            "AoiBoardResult": AoiBoardResult,
            "PreOvenAoiBoardResult": PreOvenAoiBoardResult,
            "IctBoardResult": IctBoardResult,
            "AteBoardResult": AteBoardResult,
        }[model]
        rows = db.query(table).order_by(table.id.desc()).limit(limit).all()
        for row in rows:
            if not is_pass(getattr(row, "result", "")):
                continue
            code = (getattr(row, "barcode", "") or "").strip()
            if not code or code in found:
                continue
            found[code] = {
                "barcode": code,
                "purchase_no": getattr(row, "purchase_no", "") or "",
                "model_code": getattr(row, "model_code", "") or getattr(row, "part_no", "") or "",
            }
    return list(found.values())


def list_pending_station_barcodes(
    db: Session,
    station: str,
    *,
    purchase_no: str = "",
    model_code: str = "",
    line_key: str = "",
    batch_pur_qty: float | None = None,
    limit: int = 5000,
) -> dict[str, Any]:
    """本站尚未过站的板码（按订单展开，供过站页展示/导出）。

    不进连扫热路径：仅在选单/导出时调用。
    候选来源：贴码打印区间；若无区间则用本单任意工序已出现过的板码。
    同料多行：line_key / batch_pur_qty 锁本行打印段，禁止 234/729 混列。
    """
    from engineering_service import normalize_code
    from mrs_route_exec import normalize_station_code, station_scan_aliases

    st = normalize_station_code(station)
    pn = (purchase_no or "").strip()
    mk = normalize_code(model_code or "")
    lk = (line_key or "").strip()
    lim = max(1, min(int(limit or 5000), 20000))
    if not pn:
        # 无订单：退回待做里已有板码的行（轻量）
        rows = [it for it in list_waiting_boards(db, st, limit=min(lim, 500)) if (it.get("barcode") or "").strip()]
        return {
            "purchase_no": "",
            "station": st,
            "model_code": mk,
            "total": len(rows),
            "done_count": 0,
            "items": rows[:lim],
        }

    line_batch_ids: list[int] | None = None
    if lk or (batch_pur_qty is not None and float(batch_pur_qty) > 1e-9):
        try:
            from device_board_archive import resolve_line_laser_batch_ids

            line_batch_ids = resolve_line_laser_batch_ids(
                db,
                purchase_no=pn,
                model_code=mk or (model_code or ""),
                line_key=lk,
                batch_pur_qty=batch_pur_qty,
            )
        except Exception:
            line_batch_ids = None

    aliases = station_scan_aliases(st) or [st]
    done_q = db.query(
        ProcessScanRecord.barcode,
        ProcessScanRecord.model_code,
        ProcessScanRecord.laser_batch_id,
    ).filter(
        ProcessScanRecord.station.in_(list(aliases)),
    )
    if line_batch_ids is not None:
        if not line_batch_ids:
            return {
                "purchase_no": pn,
                "station": st,
                "model_code": mk,
                "line_key": lk,
                "batch_pur_qty": batch_pur_qty,
                "total": 0,
                "done_count": 0,
                "items": [],
            }
        done_q = done_q.filter(ProcessScanRecord.laser_batch_id.in_(line_batch_ids))
    else:
        done_q = done_q.filter(ProcessScanRecord.purchase_no == pn)
    done: set[str] = set()
    for bc, mc, _bid in done_q.all():
        code = (bc or "").strip()
        if not code:
            continue
        if mk and normalize_code(mc or "") and normalize_code(mc or "") != mk:
            continue
        done.add(code)
    done_count = len(done)

    candidates: list[str] = []
    try:
        from barcode_print_service import expand_bind_range_codes, load_bind_ranges_by_purchase

        ranges = load_bind_ranges_by_purchase(db, [pn]).get(pn) or []
        if line_batch_ids is not None and ranges:
            id_set = {int(x) for x in line_batch_ids}
            ranges = [
                r
                for r in ranges
                if int(getattr(r, "laser_batch_id", 0) or 0) in id_set
            ]
        if ranges:
            candidates = expand_bind_range_codes(
                ranges, model_code=mk or model_code or "", limit=20000
            )
    except Exception:
        candidates = []

    if not candidates:
        # 无打印区间：用本单其它工序已扫板码作候选（上站过了本站没过的）
        other = (
            db.query(ProcessScanRecord.barcode, ProcessScanRecord.model_code)
            .filter(ProcessScanRecord.purchase_no == pn)
            .order_by(ProcessScanRecord.id.desc())
            .limit(20000)
            .all()
        )
        seen: set[str] = set()
        for bc, mc in other:
            code = (bc or "").strip()
            if not code or code in seen:
                continue
            if mk and normalize_code(mc or "") and normalize_code(mc or "") != mk:
                continue
            seen.add(code)
            candidates.append(code)

    # 加工单号：按订单(+料号)反查
    mo_no = ""
    so_id = None
    model_out = (model_code or "").strip()
    try:
        from models import ProductionOrder

        mos = (
            db.query(ProductionOrder)
            .filter(ProductionOrder.source_so_no == pn)
            .filter(~ProductionOrder.status.in_(["void", "draft"]))
            .order_by(ProductionOrder.id.desc())
            .all()
        )
        hit = None
        want_qty = (
            float(batch_pur_qty)
            if batch_pur_qty is not None and float(batch_pur_qty) > 1e-9
            else None
        )
        if want_qty is not None:
            for mo in mos:
                if mk and normalize_code(mo.material_code or "") != mk:
                    continue
                if abs(float(mo.qty or 0) - want_qty) < 0.51:
                    hit = mo
                    break
        if hit is None and mk:
            for mo in mos:
                if normalize_code(mo.material_code or "") == mk:
                    hit = mo
                    break
        hit = hit or (mos[0] if mos else None)
        if hit:
            mo_no = (hit.mo_no or "").strip()
            so_id = int(hit.source_so_id) if getattr(hit, "source_so_id", None) else None
            if not model_out:
                model_out = (hit.material_code or "").strip()
    except Exception:
        pass

    # 本料号工艺不含本站时不展示待过，避免涂覆/后焊页列出无法过站的板码
    route_ok = True
    try:
        from mrs_route_exec import enabled_steps, ensure_mo_route_steps
        from plant_station import to_plant_station

        if mo_no:
            from models import ProductionOrder as _PO

            mo_row = db.query(_PO).filter(_PO.mo_no == mo_no).first()
            if mo_row is not None:
                route = ensure_mo_route_steps(mo_row, db)
                ens = {
                    to_plant_station(str(s.get("route_no") or ""))
                    or str(s.get("route_no") or "").strip().lower()
                    for s in enabled_steps(route)
                }
                cur = to_plant_station(st) or st
                route_ok = bool(cur and cur in ens)
    except Exception:
        route_ok = True

    items: list[dict] = []
    if route_ok:
        for code in candidates:
            if code in done:
                continue
            items.append(
                {
                    "barcode": code,
                    "purchase_no": pn,
                    "model_code": model_out,
                    "mo_no": mo_no,
                    "so_id": so_id,
                    "wait_qty": 1,
                }
            )
            if len(items) >= lim:
                break

    return {
        "purchase_no": pn,
        "station": st,
        "model_code": model_out,
        "mo_no": mo_no,
        "total": len(items),
        "done_count": done_count,
        "candidate_count": len(candidates),
        "route_has_station": route_ok,
        "items": items,
    }
