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
    STATION_POST_SOLDER,
    STATION_PRE_OVEN,
    STATION_PREP,
    STATION_SMT,
    VALID_STATIONS,
    check_aoi_pass,
    check_ict_effective_pass,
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


def _normalize_process_barcode(raw: str) -> str:
    """规范工序条码；恩玖常见缺前导 0 的 15 位残码自动补全。"""
    code = norm_barcode(raw)
    if code.isdigit() and len(code) == 15:
        padded = "0" + code
        if is_enjiu_barcode(padded):
            return padded
    return code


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
    """是否像「条码打印登记」板码（含多扫/少扫一位的变形）。"""
    import re

    if parse_print_barcode(code):
        return True
    t = re.sub(r"\s+", "", (code or "").strip().upper())
    if len(t) < 16:
        return False
    # 字母开头 + 足够长数字尾（标准约 PCBA+日6+流水4；多一位仍落此形态）
    return bool(re.fullmatch(r"[A-Z][A-Z0-9]*\d{10,18}(?:-[A-Z0-9]+)?", t))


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
    pn = _order_key_for_work_order(db, hit.work_order)
    wo = (hit.work_order or "").strip()
    # 打印表里的工单号对不上销售单时，料号只对应一张未结案订单就记到那张单
    if not pn or pn.upper() == wo.upper():
        alt = _unique_open_purchase_for_pcba(db, hit.pcba)
        if alt:
            pn = alt
    return pn, hit.pcba, hit.customer


def _unique_open_purchase_for_pcba(db: Session, pcba: str) -> str:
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
        STATION_POST_SOLDER: 5,
        STATION_ICT: 6,
        STATION_BURN: 7,
        STATION_ATE: 8,
        STATION_COATING: 9,
        STATION_ASSY: 10,
        STATION_ASSY_FCT: 11,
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


def _payload(row: ProcessScanRecord, *, status: str, message: str) -> dict[str, Any]:
    return {
        "status": status,
        "message": message,
        "station": row.station,
        "station_label": _station_label(row.station),
        "barcode": row.barcode,
        "purchase_no": row.purchase_no,
        "model_code": row.model_code,
        "scanned_at": row.scanned_at.isoformat(sep=" ", timespec="seconds") if row.scanned_at else None,
        "operator": row.operator,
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
) -> dict[str, Any]:
    """过站结果附带下一步：维修 / 下一站 / 成品入库。"""
    from urllib.parse import quote

    from mrs_route_exec import canonical_w, enabled_steps, ensure_mo_route_steps

    out = dict(payload)
    pn = (purchase_no or out.get("purchase_no") or "").strip()
    q = quote(pn) if pn else quote((barcode or "").strip())
    q_suffix = f"&q={q}" if q else ""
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
    out["mo_no"] = (getattr(mo, "mo_no", None) or out.get("mo_no") or "") or ""
    out["next_station"] = ""
    out["next_path"] = ""
    out["fail_station"] = (fail_station or "").strip()
    out["fail_station_label"] = _station_label(out["fail_station"]) if out["fail_station"] else ""
    out["ready_for_fg"] = False
    if repair_id:
        out["repair_id"] = repair_id

    st = (station or "").upper()
    if kind == "fail":
        out["fail_station"] = st
        out["fail_station_label"] = _station_label(st)
        out["next_station"] = "W40"
        out["next_path"] = f"/production/stations?station=W40{q_suffix}{so_suffix}"
        if repair_id:
            bc = quote((barcode or "").strip()) if (barcode or "").strip() else ""
            out["repair_path"] = (
                f"/production/repairs?ticket_id={int(repair_id)}"
                + (f"&barcode={bc}" if bc else "")
                + so_suffix
            )
        return out
    if kind == "repair_w40" or st == "W40":
        out["next_station"] = "W41"
        out["next_path"] = f"/production/stations?station=W41{q_suffix}{so_suffix}"
        return out
    if kind == "repair_w41" or st == "W41":
        fs = out["fail_station"]
        if fs:
            out["next_station"] = fs
            out["next_path"] = f"/production/stations?station={fs}{q_suffix}{so_suffix}"
        return out

    if not mo:
        return out
    route = ensure_mo_route_steps(mo)
    steps = enabled_steps(route)
    cur = canonical_w(station).upper()
    idxs = [i for i, s in enumerate(steps) if str(s.get("route_no") or "").upper() == cur]
    if not idxs:
        return out
    i = idxs[0]
    if i + 1 < len(steps):
        nxt = steps[i + 1]["route_no"]
        out["next_station"] = nxt
        out["next_path"] = f"/production/stations?station={nxt}{q_suffix}{so_suffix}"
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
    """已扫判定：W 站与旧站码互认（W10 ↔ plugin）。"""
    from mrs_route_exec import canonical_w, legacy_aliases_for_w, normalize_station_code

    code = (barcode or "").strip()
    st = normalize_station_code(station)
    if not code or not st:
        return None
    w = canonical_w(st)
    aliases = {st, st.lower(), st.upper()}
    if str(w).upper().startswith("W"):
        aliases.add(w)
        aliases.add(w.lower())
        aliases.update(legacy_aliases_for_w(w))
    return (
        db.query(ProcessScanRecord)
        .filter(ProcessScanRecord.barcode == code, ProcessScanRecord.station.in_(list(aliases)))
        .order_by(ProcessScanRecord.id.desc())
        .first()
    )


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



def _resolve_model_for_gate(
    db: Session,
    *,
    code: str,
    purchase_no: str,
    model_code: str,
    batch,
    prior_pn: str | None,
) -> tuple[str | None, str | None, str | None]:
    """返回 (model_code, purchase_no_hint, customer_id) 供工序对照卡控。"""
    selected_pn = (purchase_no or "").strip() or None
    laser_pn = (batch.purchase_no if batch else None) or None
    pn = prior_pn or laser_pn or selected_pn
    hint = (model_code or "").strip() or None
    resolved = hint
    if not resolved and pn:
        resolved = _unique_order_model(db, pn)
    if not resolved and pn:
        resolved = _infer_model_on_purchase(db, pn, code)
    if not resolved and batch and (batch.model_code or "").strip():
        resolved = (batch.model_code or "").strip()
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
    from models import AteBoardResult

    code = norm_barcode(barcode) or (barcode or "").strip()
    if not code:
        return False
    if has_station(db, code, STATION_ATE):
        return True
    row = db.query(AteBoardResult).filter(AteBoardResult.barcode == code).first()
    return bool(row and is_pass(row.result))


# 扫码路线顺序（与待做列表一致）。中间没勾的工序跳过，只卡上一道已勾的。
_SCAN_ROUTE_CHAIN = (
    "prep",
    "smt",
    "insert",
    "pre_oven_aoi",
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
    STATION_POST_SOLDER: "post_solder",
    STATION_ICT: "test",
    STATION_BURN: "burn",
    STATION_ATE: "ate",
    STATION_COATING: "conformal",
    STATION_ASSY: "assy",
    STATION_ASSY_FCT: "assy_fct",
}

_ROUTE_KEY_LABEL = {
    "prep": "预加工",
    "smt": "SMT-AOI",
    "insert": "插件",
    "pre_oven_aoi": "炉前AOI",
    "post_solder": "后焊",
    "test": "ICT",
    "burn": "烧录",
    "ate": "ATE",
    "conformal": "三防",
    "assy": "组装",
    "assy_fct": "整机测试",
}


def _previous_route_key(steps: dict, menu_key: str) -> str | None:
    """当前工序在路线里的上一道（已勾选的）。"""
    if menu_key not in _SCAN_ROUTE_CHAIN:
        return None
    idx = _SCAN_ROUTE_CHAIN.index(menu_key)
    earlier = [key for key in _SCAN_ROUTE_CHAIN[:idx] if _route_on(steps, key)]
    return earlier[-1] if earlier else None


def _route_step_gate(db: Session, barcode: str, route_key: str) -> dict[str, Any]:
    """上一道是否已合格。ok=False 时 message 可直接播报。"""
    label = _ROUTE_KEY_LABEL.get(route_key, route_key)
    if route_key == "prep":
        if has_station(db, barcode, STATION_PREP):
            return {"ok": True}
        return {"ok": False, "message": f"{label}还没扫"}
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
    return {"ok": True}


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
) -> dict[str, Any]:
    from mrs_route_exec import (
        assert_route_order,
        canonical_w,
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

    station = normalize_station_code(station)
    is_w = is_mrs_route_station(station)
    is_repair = station_is_repair(station)
    # 写库统一 canonical W（旧站码仍参与下方闸门判断）
    store_station = canonical_w(station) or station
    result_norm = (result or "pass").strip().lower()
    if result_norm in ("ok", "pass", "合格"):
        result_norm = "pass"
    elif result_norm in ("fail", "ng", "不良", "fail"):
        result_norm = "fail"
    else:
        result_norm = "pass"

    if station not in VALID_STATIONS and not is_w and not is_repair:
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

    # 认单：EMS「条码打印登记」库表优先于共享盘 Excel 索引（页面删除/补录即时生效）
    print_hit = lookup_print_barcode(code)
    print_pn = ""
    print_model = ""
    print_customer = ""
    from barcode_print_service import lookup_barcode as lookup_db_print

    db_print = lookup_db_print(db, code)
    if db_print.get("ok"):
        print_pn = (db_print.get("purchase_no") or db_print.get("order_no") or "").strip()
        print_model = (db_print.get("pcba_code") or db_print.get("model_code") or "").strip()
        print_customer = (db_print.get("machine_code") or "").strip()
    elif print_hit:
        code = print_hit.barcode
        print_pn, print_model, print_customer = _apply_print_hit(db, print_hit)
    elif _looks_like_board_print_code(code) and not parse_pcba_barcode(code):
        # 含多扫/少扫一位：形似板码但不在打印登记区间 → 拒绝（以前仅无订单时才拦）
        return {
            "status": "blocked",
            "message": "条码不在打印登记范围内，请核对是否多扫或少扫",
            "barcode": code,
            "station": station,
            "station_label": _station_label(station),
        }

    enjiu_ctx = is_enjiu_context(db, barcode=code, purchase_no=purchase_no or print_pn)
    if not print_hit and not _is_plausible_process_barcode(code, enjiu_ctx=enjiu_ctx):
        return {
            "status": "blocked",
            "message": "条码过短或不完整，请重新扫描完整条码",
            "barcode": code,
            "station": station,
            "station_label": _station_label(station),
        }

    # 机型/订单硬卡必须先于「已扫过」：错机型再扫时要提示串机型，而不是已扫过
    batch = find_laser_batch_for_barcode(db, code)
    selected_pn = (purchase_no or "").strip() or None
    laser_pn = (batch.purchase_no if batch else None) or None
    if print_pn and selected_pn and selected_pn != print_pn:
        return {
            "status": "blocked",
            "message": f"该板属于订单 {print_pn}，当前选中 {selected_pn}",
            "barcode": code,
            "station": station,
            "station_label": _station_label(station),
            "purchase_no": print_pn,
            "model_code": print_model or None,
        }

    # 已有上游工序挂单时：禁止扫到别的订单（同料号多 PO 时易串单）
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
    if print_pn and prior_pn and print_pn != prior_pn:
        return {
            "status": "blocked",
            "message": f"该板打印记录属于订单 {print_pn}，之前记在 {prior_pn}",
            "barcode": code,
            "station": station,
            "station_label": _station_label(station),
            "purchase_no": print_pn,
            "model_code": print_model or None,
        }
    if selected_pn and prior_pn and selected_pn != prior_pn:
        return {
            "status": "blocked",
            "message": f"该板属于订单 {prior_pn}，当前选中 {selected_pn}，请切换到正确订单再扫",
            "barcode": code,
            "station": station,
            "station_label": _station_label(station),
            "purchase_no": prior_pn,
        }
    if selected_pn and laser_pn and selected_pn != laser_pn and not prior_pn:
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

    # MRS 工艺路线顺序卡控（有加工单路线时强制）；维修站走维修单约束
    mo = resolve_mo_for_barcode(
        db,
        barcode=code,
        purchase_no=(selected_pn or prior_pn or laser_pn or print_pn or ""),
        material_code=(sel_model or print_model or ""),
    )

    # 不良：开维修单，不过站（不写 pass 记录）；先解析 MO 以便维修深链带 so_id
    if result_norm == "fail" and not is_repair:
        fail_pn = selected_pn or prior_pn or laser_pn or print_pn or ""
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
        )
    if mo or is_repair:
        route = ensure_mo_route_steps(mo) if mo else None
        order_err = assert_route_order(db, barcode=code, station=station, route=route)
        if order_err:
            return {
                "status": "blocked",
                "message": order_err,
                "barcode": code,
                "station": station,
                "station_label": _station_label(station),
                "purchase_no": selected_pn or prior_pn or laser_pn or print_pn,
            }

    # 绑料：强制绑料站必须有批次；插件等站可主动传多条物料序列号（一物料一关键字）
    bind_pairs: list[tuple[str, str]] = []
    multi_bind = bool(material_lots)
    if multi_bind:
        lots_in = [(x or "").strip() for x in (material_lots or [])]
        rules_in = [(x or "").strip() for x in (material_lot_rules or [])]
        if not lots_in or any(not x for x in lots_in):
            return {
                "status": "blocked",
                "message": "绑定模式请扫齐全部物料序列号",
                "barcode": code,
                "station": station,
                "station_label": _station_label(station),
                "need_bind": True,
            }
        if len(rules_in) != len(lots_in):
            return {
                "status": "blocked",
                "message": f"物料数与关键字数不一致（物料 {len(lots_in)} / 关键字 {len(rules_in)}）",
                "barcode": code,
                "station": station,
                "station_label": _station_label(station),
                "need_bind": True,
            }
        if any(not r for r in rules_in):
            return {
                "status": "blocked",
                "message": "每个物料都必须手输各自的校验关键字",
                "barcode": code,
                "station": station,
                "station_label": _station_label(station),
                "need_bind": True,
            }
        if len(set(lots_in)) != len(lots_in):
            return {
                "status": "blocked",
                "message": "本批物料序列号不能重复",
                "barcode": code,
                "station": station,
                "station_label": _station_label(station),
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
                "station_label": _station_label(station),
                "need_bind": True,
            }
        bind_pn = selected_pn or prior_pn or laser_pn or print_pn or ""
        bind_model = sel_model or print_model or ""
        bind_mo = mo.mo_no if mo else ""
        bind_op = (operator or "").strip()
        bind_code = (material_code or "").strip()
        # 插件绑定：每条序列号对应该条关键字（须包含）+ 全局唯一；SMT 批次可复用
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
                    msg = f"物料 {i + 1}：{msg}"
                return {
                    "status": "blocked",
                    "message": msg,
                    "barcode": code,
                    "station": station,
                    "station_label": _station_label(station),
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
                "purchase_no": selected_pn or prior_pn or laser_pn or print_pn,
            }

    gate_model, _, gate_cid = _resolve_model_for_gate(
        db,
        code=code,
        purchase_no=purchase_no,
        model_code=model_code,
        batch=batch,
        prior_pn=prior_pn,
    )
    gate = resolve_scan_gate_steps(
        db,
        model_code=gate_model or "",
        customer_id=gate_cid or "",
        so_no=(purchase_no or prior_pn or laser_pn or "").strip(),
    )
    steps = gate.get("steps") or {}
    require_post_solder = bool(steps.get("post_solder")) or bool(steps.get("post_oven_label"))
    require_plugin = bool(steps.get("insert"))
    require_ict = bool(steps.get("test"))
    menu_key = _STATION_ROUTE_KEY.get(station, "")

    # —— 卡控：按路线只卡上一道已勾工序（预加工/SMT/炉前/ICT/ATE 与插件后焊同一套）——
    # W 站已由加工单 route_steps 卡控，跳过旧菜单链。
    # 三防 / 组装 / 整机另有特殊规则，不走「上一道=ATE」这种待做链推断。
    if (not is_w) and menu_key and station not in (STATION_COATING, STATION_ASSY, STATION_ASSY_FCT):
        prev = _previous_route_key(steps, menu_key)
        if prev:
            prev_gate = _route_step_gate(db, code, prev)
            if not prev_gate.get("ok"):
                blocked: dict[str, Any] = {
                    "status": "blocked",
                    "message": prev_gate.get("message")
                    or f"{_ROUTE_KEY_LABEL.get(prev, prev)}还没过",
                    "barcode": code,
                    "station": station,
                    "station_label": _station_label(station),
                }
                for key in (
                    "aoi_result",
                    "pre_oven_aoi_result",
                    "ict_result",
                    "pre_oven_confirm_required",
                    "pre_oven_fail_reason",
                    "pre_oven_fail_items",
                ):
                    if key in prev_gate:
                        blocked[key] = prev_gate[key]
                return blocked

    if (not is_w) and station == STATION_COATING:
        # 按工序对照卡前置：勾了后焊才卡后焊；未勾后焊但勾了插件则卡插件
        if require_post_solder:
            if not has_station(db, code, STATION_POST_SOLDER):
                return {
                    "status": "blocked",
                    "message": "未过后焊工序",
                    "barcode": code,
                    "station": station,
                    "station_label": STATION_LABELS[station],
                }
        elif require_plugin:
            if not has_station(db, code, STATION_PLUGIN):
                return {
                    "status": "blocked",
                    "message": "未过插件工序",
                    "barcode": code,
                    "station": station,
                    "station_label": STATION_LABELS[station],
                }
        if require_ict:
            ict = check_ict_effective_pass(db, code)
            if not ict["ok"] and ict.get("reason") == "no_ict":
                from ict_sync import try_sync_ict_for_barcode

                sync = try_sync_ict_for_barcode(db, code, timeout_sec=8.0)
                if sync.get("synced"):
                    db.flush()
                    ict = check_ict_effective_pass(db, code)
            if not ict["ok"]:
                return {
                    "status": "blocked",
                    "message": ict["message"],
                    "barcode": code,
                    "station": station,
                    "station_label": STATION_LABELS[station],
                    "ict_result": ict.get("ict_result"),
                }

    elif station == STATION_ASSY:
        conf = steps.get("conformal") or {}
        if conf.get("enabled"):
            if not has_station(db, code, STATION_COATING):
                return {
                    "status": "blocked",
                    "message": "三防还没扫，不能组装",
                    "barcode": code,
                    "station": station,
                    "station_label": STATION_LABELS[station],
                }
        elif not _ate_passed(db, code):
            return {
                "status": "blocked",
                "message": "ATE还没合格，不能组装",
                "barcode": code,
                "station": station,
                "station_label": STATION_LABELS[station],
            }

    elif station == STATION_ASSY_FCT:
        if not has_station(db, code, STATION_ASSY):
            return {
                "status": "blocked",
                "message": "组装还没扫，不能整机测试",
                "barcode": code,
                "station": station,
                "station_label": STATION_LABELS[station],
            }

    # 打印记录认单优先；没有记录时才跟上游工序、镭雕或手选订单
    pn = print_pn or prior_pn or laser_pn or selected_pn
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

    now = datetime.utcnow()
    op = (operator or "").strip() or None
    plugin_backfilled = False
    if (
        station == STATION_POST_SOLDER
        and bool(steps.get("post_oven_label"))
        and not has_station(db, code, STATION_PLUGIN)
    ):
        db.add(
            ProcessScanRecord(
                barcode=code,
                station=canonical_w(STATION_PLUGIN) or STATION_PLUGIN,
                purchase_no=pn,
                customer_id=cid,
                laser_batch_id=laser_batch_id,
                model_code=resolved_model,
                operator=op,
                scanned_at=now,
            )
        )
        db.flush()
        plugin_backfilled = True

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
    if is_repair:
        existing_repair = _existing_scan_compat(db, code, station)
        if existing_repair:
            msg = f"{_station_label(station)}已记录"
            if station.upper() == "W41":
                msg = "维修QA完成，可回原工序重测"
            elif station.upper() == "W40":
                msg = "已进入维修，修完请扫维修QA"
            kind = "repair_w41" if station.upper() == "W41" else "repair_w40" if station.upper() == "W40" else "pass"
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
            )
    db.add(row)
    db.flush()
    msg = f"{_station_label(station)}扫码成功"
    if bind_lots:
        if len(bind_lots) == 1:
            msg = f"{msg}（已绑料 {bind_lots[0]}）"
        else:
            msg = f"{msg}（已绑料 {len(bind_lots)} 条）"
    if is_repair and station.upper() == "W41":
        msg = "维修QA完成，可回原工序重测"
    elif is_repair and station.upper() == "W40":
        msg = "已进入维修，修完请扫维修QA"
    if pn:
        msg = f"{msg}，订单 {pn}"
    if plugin_backfilled:
        msg = "后焊扫码成功（已补记插件）" + (f"，订单 {pn}" if pn else "")
    kind = "pass"
    fail_st = ""
    if is_repair and station.upper() == "W41":
        kind = "repair_w41"
        fail_st = (repair_ticket.fail_station if repair_ticket else "") or ""
    elif is_repair and station.upper() == "W40":
        kind = "repair_w40"
    return _attach_handoff(
        _payload(row, status="ok", message=msg),
        db,
        barcode=code,
        station=station,
        purchase_no=pn or "",
        mo=mo,
        kind=kind,
        fail_station=fail_st,
    )


def rematch_process_scans_to_laser(db: Session, limit: int = 20000) -> dict[str, int]:
    """按条码重挂工序扫码的采购单/机型（纠正历史「同 PO 首行料号」误写）。"""
    rows = (
        db.query(ProcessScanRecord)
        .order_by(ProcessScanRecord.id.desc())
        .limit(limit)
        .all()
    )
    fixed = 0
    scanned = 0
    for row in rows:
        scanned += 1
        batch = find_laser_batch_for_barcode(db, row.barcode)
        if not batch:
            continue
        changed = False
        if row.purchase_no != batch.purchase_no:
            row.purchase_no = batch.purchase_no
            changed = True
        if row.customer_id != batch.customer_id:
            row.customer_id = batch.customer_id
            changed = True
        if row.laser_batch_id != batch.id:
            row.laser_batch_id = batch.id
            changed = True
        if batch.model_code and row.model_code != batch.model_code:
            row.model_code = batch.model_code
            changed = True
        if changed:
            fixed += 1
    if fixed:
        db.flush()
    return {"scanned": scanned, "fixed": fixed}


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
    STATION_POST_SOLDER,
    STATION_ICT,
    STATION_BURN,
    STATION_ATE,
    STATION_COATING,
    STATION_ASSY,
    STATION_ASSY_FCT,
)


def _count_station_key(station: str) -> str:
    """计数桶键：W 站映射回旧站码（W10→plugin），订单进度 plugin_qty 等才能对上。"""
    from mrs_route_exec import canonical_w, legacy_aliases_for_w, normalize_station_code

    st = normalize_station_code(station)
    if not st:
        return ""
    if st in _SCAN_COUNT_KEYS:
        return st
    w = canonical_w(st)
    for leg in legacy_aliases_for_w(w):
        if leg in _SCAN_COUNT_KEYS:
            return leg
    return st


def counts_by_purchase(db: Session, purchase_nos: list[str]) -> dict[str, dict[str, int]]:
    """purchase_no -> {plugin, post_solder, coating}（整单合计，勿用于多机型行展示）。

    仅真实扫码条数；不再用交货/收货虚加。W 站与旧站码合并计数。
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

    仅真实工序扫码条数；不再用交货/收货虚加。W 站与旧站码合并（W10 计入 plugin）。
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
    return out


def list_scans_for_purchase(
    db: Session,
    purchase_no: str,
    *,
    station: str = "",
    keyword: str = "",
    limit: int = 3000,
) -> dict[str, Any]:
    pn = (purchase_no or "").strip()
    q = db.query(ProcessScanRecord).filter(ProcessScanRecord.purchase_no == pn)
    st = (station or "").strip().lower()
    if st in VALID_STATIONS:
        q = q.filter(ProcessScanRecord.station == st)
    kw = (keyword or "").strip().upper()
    if kw:
        q = q.filter(ProcessScanRecord.barcode.like(f"%{kw}%"))
    total = q.count()
    rows = q.order_by(ProcessScanRecord.scanned_at.desc(), ProcessScanRecord.id.desc()).limit(limit).all()
    return {
        "purchase_no": pn,
        "station": st,
        "total": total,
        "items": [
            {
                "id": r.id,
                "barcode": r.barcode,
                "station": r.station,
                "station_label": _station_label(r.station),
                "model_code": r.model_code,
                "operator": r.operator,
                "scanned_at": r.scanned_at.isoformat(sep=" ", timespec="seconds") if r.scanned_at else None,
            }
            for r in rows
        ],
    }


def list_recent_scans(db: Session, station: str, limit: int = 200) -> list[dict]:
    """本站最近记录：合格过站 + 本站判不良送修（维修单）。"""
    from mrs_route_exec import canonical_w, is_mrs_route_station, legacy_aliases_for_w, normalize_station_code
    from models import BoardRepairTicket

    st = normalize_station_code(station)
    if st not in VALID_STATIONS and not is_mrs_route_station(st):
        return []
    w = canonical_w(st)
    aliases = {st, st.lower(), st.upper()}
    if str(w).upper().startswith("W"):
        aliases.add(w)
        aliases.add(w.lower())
        aliases.update(legacy_aliases_for_w(w))
    rows = (
        db.query(ProcessScanRecord)
        .filter(ProcessScanRecord.station.in_(list(aliases)))
        .order_by(ProcessScanRecord.id.desc())
        .limit(limit)
        .all()
    )
    items: list[dict] = [
        {
            "barcode": r.barcode,
            "purchase_no": r.purchase_no or "",
            "model_code": r.model_code or "",
            "operator": r.operator or "",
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
    for t in tickets:
        st_status = (t.status or "").strip()
        if st_status == "closed":
            label = "不良(已修完)"
        elif st_status == "repairing":
            label = "不良(维修中)"
        else:
            label = "不良→维修"
        items.append(
            {
                "barcode": t.barcode or "",
                "purchase_no": t.purchase_no or "",
                "model_code": t.model_code or "",
                "operator": t.opened_by or "",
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
    return out


def _append_issued_first(db: Session, menu_key: str, chain: tuple, out: list[dict], limit: int) -> None:
    """已领料的加工单：上一道合格数还没在这一道做完的，列在待做。第一道以上一环节的已领套数为准。"""
    from engineering_service import normalize_code
    from models import ProductionOrder

    from board_progress import _counts, _order_context

    mos = (
        db.query(ProductionOrder)
        .filter(~ProductionOrder.status.in_(["void", "draft", "closed", "fg_done"]))
        .filter(ProductionOrder.issued_sets > 0)
        .order_by(ProductionOrder.id.desc())
        .limit(200)
        .all()
    )
    count_of = {
        "prep": "prep",
        "smt": "aoi",
        "insert": "plugin",
        "pre_oven_aoi": "pre_oven",
        "post_solder": "post_solder",
        "test": "ict",
        "burn": "burn",
        "ate": "ate",
        "conformal": "coating",
        "assy": "assy",
        "assy_fct": "assy_fct",
    }
    for mo in mos:
        if len(out) >= limit:
            return
        purchase_no, model, category, customer_id = _order_context(db, mo)
        gate = resolve_scan_gate_steps(
            db,
            model_code=model,
            customer_id=customer_id,
            so_id=getattr(mo, "source_so_id", None),
            so_no=purchase_no or getattr(mo, "source_so_no", "") or "",
        )
        steps = dict(gate.get("steps") or {})
        if category == "finished":
            steps["assy"] = True
            steps["assy_fct"] = True
        enabled = [key for key in chain if _route_on(steps, key)]
        if menu_key not in enabled:
            continue
        pn = (purchase_no or "").strip()
        mk = normalize_code(model)
        counts = _counts(db, pn, model)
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
        return bool(steps.get("test"))
    if key == "conformal":
        return bool((steps.get("conformal") or {}).get("enabled"))
    if key == "post_solder":
        return bool(steps.get("post_solder") or steps.get("post_oven_label"))
    return bool(steps.get(key))


def _passed_boards(db: Session, key: str, limit: int = 800) -> list[dict]:
    scan_station = {
        "prep": STATION_PREP,
        "smt": STATION_SMT,
        "insert": STATION_PLUGIN,
        "pre_oven_aoi": STATION_PRE_OVEN,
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
