"""板码 → 订单进度查询。

认单规则（最优）：
1. 有条码打印登记时，一律以打印记录的订单为准（与过站挂单冲突也跟打印）。
2. 已扫过站的板码仍可查；先尽量用打印认单，打印没有再兜底过站/镭雕/AOI/维修。
3. 连扫粘连码等由打印区间匹配兼容，不拿过站 purchase_no 盖过打印。
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from board_gate import norm_barcode
from models import AoiBoardResult, ProcessScanRecord, SrmOrder


def _barcode_variants(raw: str) -> list[str]:
    """同一板码的常见写法，供打印区间匹配。"""
    from barcode_print_service import normalize_barcode

    seen: set[str] = set()
    out: list[str] = []

    def add(v: str) -> None:
        t = (v or "").strip()
        if not t:
            return
        key = t.upper()
        if key in seen:
            return
        seen.add(key)
        out.append(t)

    add(raw)
    add(normalize_barcode(raw))
    add(norm_barcode(raw) or "")
    add((raw or "").replace("_", " "))
    add((raw or "").replace(" ", ""))
    # 拼板后缀 _1 / -1
    import re

    bare = re.sub(r"[_\s-]+\d{1,2}$", "", (raw or "").strip())
    add(bare)
    add(normalize_barcode(bare))
    return out


def _print_lookup_any(db: Session, barcode: str) -> dict[str, Any] | None:
    """打印登记认单：多写法尝试，命中即返回。"""
    from barcode_print_service import lookup_barcode as print_lookup

    last: dict[str, Any] | None = None
    for cand in _barcode_variants(barcode):
        try:
            pr = print_lookup(db, cand)
        except Exception:
            continue
        last = pr
        if pr.get("ok"):
            pn = (pr.get("purchase_no") or pr.get("order_no") or "").strip()
            if pn:
                return pr
    return last if (last and last.get("ok")) else None


def lookup_order_by_barcode(db: Session, barcode: str) -> dict[str, Any]:
    raw = (barcode or "").strip()
    code = norm_barcode(raw) or raw.strip().upper()
    if not code:
        return {"ok": False, "barcode": "", "message": "条码不能为空"}

    # 直接扫销售/采购单号
    if _looks_like_order_no(code):
        hit = _find_srm_by_purchase(db, code)
        if hit:
            return _ok(
                db,
                barcode=code,
                purchase_no=(hit.purchase_no or "").strip(),
                model_code=(hit.product_goods_no or "").strip(),
                source="order_no",
            )
        ensured = _ensure_progress_by_po(db, code)
        if ensured:
            return _ok(
                db,
                barcode=code,
                purchase_no=ensured["purchase_no"],
                model_code=ensured.get("model_code") or "",
                source="sales_order",
            )
        print_po = _find_print_po(db, code)
        if print_po:
            return _ok(
                db,
                barcode=code,
                purchase_no=print_po["purchase_no"],
                model_code=print_po.get("model_code") or "",
                source="barcode_print_po",
            )

    # 1) 条码打印登记（权威）
    pr = _print_lookup_any(db, raw) or _print_lookup_any(db, code)
    if pr and pr.get("ok"):
        pn = (pr.get("purchase_no") or pr.get("order_no") or "").strip()
        if pn:
            _ensure_progress_by_po(db, pn)
            return _ok(
                db,
                barcode=(pr.get("barcode") or code),
                purchase_no=pn,
                # 打印区间 model_code 常被写成品名；料号以 pcba_code 为准
                model_code=(pr.get("pcba_code") or pr.get("model_code") or "").strip(),
                source="barcode_print",
                print_hit=pr,
            )

    # 2) 已扫过站：用过站条码再走打印认单；仅打印没有时才用过站挂单兜底
    scan = None
    for cand in _barcode_variants(raw) + _barcode_variants(code):
        scan = (
            db.query(ProcessScanRecord)
            .filter(func.upper(func.trim(ProcessScanRecord.barcode)) == cand.upper())
            .order_by(ProcessScanRecord.id.desc())
            .first()
        )
        if scan:
            break
    if scan and (scan.barcode or "").strip():
        scan_code = (scan.barcode or "").strip()
        pr2 = _print_lookup_any(db, scan_code)
        if pr2 and pr2.get("ok"):
            pn = (pr2.get("purchase_no") or pr2.get("order_no") or "").strip()
            if pn:
                _ensure_progress_by_po(db, pn)
                return _ok(
                    db,
                    barcode=scan_code,
                    purchase_no=pn,
                    model_code=(pr2.get("pcba_code") or pr2.get("model_code") or "").strip(),
                    source="barcode_print",
                    print_hit=pr2,
                )
        if (scan.purchase_no or "").strip():
            pn = scan.purchase_no.strip()
            _ensure_progress_by_po(db, pn)
            return _ok(
                db,
                barcode=scan_code,
                purchase_no=pn,
                model_code=(scan.model_code or "").strip(),
                source="process_scan",
            )

    # 3) 镭雕批次（仍先尝试打印）
    try:
        from laser_service import find_laser_batch_for_barcode

        batch = find_laser_batch_for_barcode(db, code)
        if batch and (batch.purchase_no or "").strip():
            # 镭雕挂单前再试打印（避免镭雕桥接单号旧于打印）
            pr3 = _print_lookup_any(db, code)
            if pr3 and pr3.get("ok"):
                pn = (pr3.get("purchase_no") or pr3.get("order_no") or "").strip()
                if pn:
                    _ensure_progress_by_po(db, pn)
                    return _ok(
                        db,
                        barcode=code,
                        purchase_no=pn,
                        model_code=(pr3.get("pcba_code") or pr3.get("model_code") or "").strip(),
                        source="barcode_print",
                        print_hit=pr3,
                    )
            pn = batch.purchase_no.strip()
            _ensure_progress_by_po(db, pn)
            return _ok(
                db,
                barcode=code,
                purchase_no=pn,
                model_code=(getattr(batch, "model_code", None) or "").strip(),
                source="laser",
            )
    except Exception:
        pass

    # 4) AOI
    aoi = (
        db.query(AoiBoardResult)
        .filter(func.upper(func.trim(AoiBoardResult.barcode)) == code.upper())
        .order_by(AoiBoardResult.id.desc())
        .first()
    )
    if aoi:
        pr4 = _print_lookup_any(db, (aoi.barcode or code))
        if pr4 and pr4.get("ok"):
            pn = (pr4.get("purchase_no") or pr4.get("order_no") or "").strip()
            if pn:
                _ensure_progress_by_po(db, pn)
                return _ok(
                    db,
                    barcode=(aoi.barcode or code),
                    purchase_no=pn,
                    model_code=(pr4.get("pcba_code") or pr4.get("model_code") or "").strip(),
                    source="barcode_print",
                    print_hit=pr4,
                )
        pn = (aoi.purchase_no or "").strip() or (getattr(aoi, "prod_no", None) or "").strip()
        if pn:
            try:
                from aoi_match_service import is_placeholder_prod_no

                if is_placeholder_prod_no(pn):
                    pn = ""
            except Exception:
                pass
        if pn:
            _ensure_progress_by_po(db, pn)
            return _ok(
                db,
                barcode=code,
                purchase_no=pn,
                model_code=(aoi.model_code or "").strip(),
                source="aoi",
            )

    # 5) 维修单挂靠
    try:
        from models import BoardRepairTicket

        ticket = (
            db.query(BoardRepairTicket)
            .filter(
                func.upper(func.trim(BoardRepairTicket.barcode)) == code.upper(),
                BoardRepairTicket.purchase_no.isnot(None),
                BoardRepairTicket.purchase_no != "",
            )
            .order_by(BoardRepairTicket.id.desc())
            .first()
        )
        if ticket and (ticket.purchase_no or "").strip():
            pr5 = _print_lookup_any(db, (ticket.barcode or code))
            if pr5 and pr5.get("ok"):
                pn = (pr5.get("purchase_no") or pr5.get("order_no") or "").strip()
                if pn:
                    _ensure_progress_by_po(db, pn)
                    return _ok(
                        db,
                        barcode=(ticket.barcode or code),
                        purchase_no=pn,
                        model_code=(pr5.get("pcba_code") or pr5.get("model_code") or "").strip(),
                        source="barcode_print",
                        print_hit=pr5,
                    )
            pn = ticket.purchase_no.strip()
            _ensure_progress_by_po(db, pn)
            return _ok(
                db,
                barcode=code,
                purchase_no=pn,
                model_code=(ticket.model_code or "").strip(),
                source="repair_ticket",
            )
    except Exception:
        pass

    return {"ok": False, "barcode": code, "message": "未找到该板码对应订单"}


def _looks_like_order_no(code: str) -> bool:
    t = (code or "").strip().upper()
    if not t or len(t) < 4:
        return False
    # 板码常带空格/下划线拼板号，不当订单号
    if " " in t or "_" in t or len(t) > 40:
        return False
    prefixes = (
        "SHX",
        "SH-",
        "SO",
        "PO",
        "WO",
        "WW",
        "ZHNY",
        "ZHNX",
        "ZHNW",
        "ZHY",
        "CG",
        "MO",
        "BL",
    )
    if t.startswith(prefixes):
        return True
    if t[:1].isalpha() and any(ch.isdigit() for ch in t) and 4 <= len(t) <= 24:
        return True
    if t.isdigit() and 6 <= len(t) <= 16:
        return True
    return False


def _find_print_po(db: Session, purchase_no: str) -> dict[str, Any] | None:
    pn = (purchase_no or "").strip()
    if not pn:
        return None
    try:
        from models import BarcodeBindRange

        row = (
            db.query(BarcodeBindRange)
            .filter(
                (BarcodeBindRange.purchase_no == pn)
                | (BarcodeBindRange.order_no == pn)
                | (func.upper(BarcodeBindRange.purchase_no) == pn.upper())
            )
            .order_by(BarcodeBindRange.id.desc())
            .first()
        )
        if not row:
            return None
        return {
            "purchase_no": (row.purchase_no or row.order_no or pn).strip(),
            "model_code": (row.pcba_code or row.model_code or "").strip(),
        }
    except Exception:
        return None


def _find_srm_by_purchase(db: Session, code: str) -> SrmOrder | None:
    return (
        db.query(SrmOrder)
        .filter(
            (SrmOrder.purchase_no == code)
            | (SrmOrder.workorder_no == code)
            | (func.upper(SrmOrder.purchase_no) == code.upper())
        )
        .order_by(SrmOrder.id.desc())
        .first()
    )


def _progress_count(db: Session, purchase_no: str) -> int:
    pn = (purchase_no or "").strip()
    if not pn:
        return 0
    return (
        db.query(SrmOrder)
        .filter(
            (SrmOrder.purchase_no == pn)
            | (func.upper(SrmOrder.purchase_no) == pn.upper())
        )
        .count()
    )


def _ensure_progress_by_po(db: Session, purchase_no: str) -> dict[str, Any] | None:
    """若销售单已存在则投影到订单进度；返回规范单号。"""
    pn = (purchase_no or "").strip()
    if not pn:
        return None
    if _progress_count(db, pn) > 0:
        hit = _find_srm_by_purchase(db, pn)
        return {
            "purchase_no": (hit.purchase_no if hit else pn).strip(),
            "model_code": (hit.product_goods_no if hit else "") or "",
            "so_id": None,
        }
    try:
        from models import ErpSalesOrder

        so = (
            db.query(ErpSalesOrder)
            .filter(
                (ErpSalesOrder.so_no == pn)
                | (ErpSalesOrder.external_po_no == pn)
                | (func.upper(ErpSalesOrder.so_no) == pn.upper())
                | (func.upper(ErpSalesOrder.external_po_no) == pn.upper())
            )
            .order_by(ErpSalesOrder.id.desc())
            .first()
        )
        if not so:
            return None
        from progress_bridge_service import ensure_progress_for_so

        rows = ensure_progress_for_so(db, so) or []
        db.commit()
        first = rows[0] if rows else _find_srm_by_purchase(db, pn)
        canon = ""
        if first is not None:
            canon = (getattr(first, "purchase_no", None) or "").strip()
        if not canon:
            canon = (so.external_po_no or so.so_no or pn).strip()
        model = ""
        if first is not None:
            model = (getattr(first, "product_goods_no", None) or "").strip()
        return {"purchase_no": canon, "model_code": model, "so_id": int(so.id)}
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        return None


def _batch_qty_from_print(pr: dict[str, Any] | None) -> float | None:
    """打印区间批量 = seq_to - seq_from + 1；同单同料多行靠它区分。"""
    if not pr:
        return None
    try:
        q = float(pr.get("qty") or 0)
        if q > 1e-9:
            return round(q, 4)
    except Exception:
        pass
    try:
        sf = int(pr.get("seq_from") or 0)
        st = int(pr.get("seq_to") or 0)
        if st >= sf and (st > 0 or sf > 0):
            return float(st - sf + 1)
    except Exception:
        pass
    return None


def _resolve_progress_line(
    db: Session,
    *,
    purchase_no: str,
    model_code: str = "",
    batch_qty: float | None = None,
) -> SrmOrder | None:
    """同单同料多行时按订单数量（=打印区间批量）锁唯一进度行。"""
    from engineering_service import normalize_code

    pn = (purchase_no or "").strip()
    if not pn:
        return None
    rows = (
        db.query(SrmOrder)
        .filter(
            (SrmOrder.purchase_no == pn)
            | (func.upper(func.trim(SrmOrder.purchase_no)) == pn.upper())
        )
        .order_by(SrmOrder.id.asc())
        .all()
    )
    if not rows:
        return None
    want = normalize_code(model_code or "")
    if want:
        rows = [r for r in rows if normalize_code(r.product_goods_no or "") == want]
        if not rows:
            return None
    if batch_qty is not None and float(batch_qty) > 1e-9:
        exact = [
            r
            for r in rows
            if abs(float(r.batch_pur_qty or 0) - float(batch_qty)) <= 1e-6
        ]
        if exact:
            return exact[0]
        # 数量对不上：不乱猜其它行
        return None
    if len(rows) == 1:
        return rows[0]
    return None


def _ok(
    db: Session,
    *,
    barcode: str,
    purchase_no: str,
    model_code: str = "",
    source: str = "",
    batch_qty: float | None = None,
    print_hit: dict[str, Any] | None = None,
) -> dict[str, Any]:
    pn = (purchase_no or "").strip()
    mc = (model_code or "").strip()
    qty = batch_qty if batch_qty is not None else _batch_qty_from_print(print_hit)
    line = _resolve_progress_line(db, purchase_no=pn, model_code=mc, batch_qty=qty)
    n = _progress_count(db, pn)
    line_key = (line.line_key or "").strip() if line else ""
    line_qty = float(line.batch_pur_qty or 0) if line else None
    if line and qty:
        msg = f"订单 {pn} · {mc or (line.product_goods_no or '')} · 数量 {int(qty) if float(qty).is_integer() else qty}"
    elif n > 0:
        msg = f"订单 {pn}" + (f" · {mc}" if mc else "")
        if qty and not line:
            msg += f"（打印批量 {int(qty) if float(qty).is_integer() else qty}，进度无对应数量行）"
    elif source.startswith("barcode_print"):
        msg = f"打印登记命中 {pn}，但订单进度中尚无此单（未建销售单或未同步到全链路）"
    else:
        msg = f"命中 {pn}（来源 {source or '未知'}），订单进度中暂无此单"
    out: dict[str, Any] = {
        "ok": True,
        "barcode": barcode,
        "purchase_no": pn,
        "model_code": mc or ((line.product_goods_no or "").strip() if line else ""),
        "source": source,
        "has_progress": n > 0,
        "progress_count": n,
        "message": msg,
    }
    if qty is not None and float(qty) > 1e-9:
        out["batch_pur_qty"] = float(qty)
    if line_key:
        out["line_key"] = line_key
        sid = _so_line_id_from_line_key(line_key)
        if sid:
            out["so_line_id"] = sid
    if line_qty is not None and line_qty > 1e-9:
        out["matched_qty"] = line_qty
    out["line_resolved"] = bool(line_key)
    return out


def _so_line_id_from_line_key(line_key: str) -> int | None:
    """ems_so|{so_id}|{line_id} → line_id。"""
    parts = [(p or "").strip() for p in (line_key or "").split("|")]
    if len(parts) < 3:
        return None
    if parts[0] not in ("ems_so", "ems"):
        return None
    try:
        n = int(parts[-1])
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def resolve_barcode_to_sales_line(db: Session, barcode: str) -> dict[str, Any]:
    """板码 → 销售行（订单号+料号+数量/line_key）。

    凡有条码的写库/列表应优先走此入口，与订单进度同料多行口径一致。
    """
    from barcode_print_service import (
        find_bind_range_for_barcode,
        find_laser_batch_via_print_bind,
        normalize_barcode,
    )
    from device_board_archive import (
        _bind_ranges_for_orders,
        _order_line_groups,
        assign_laser_batch_ids_to_lines,
        expand_laser_batch_aliases,
    )
    from engineering_service import normalize_code

    raw = (barcode or "").strip()
    code = normalize_barcode(raw) or raw
    if not code:
        return {
            "ok": False,
            "barcode": "",
            "message": "条码不能为空",
            "line_resolved": False,
        }

    pn = ""
    mk = ""
    range_qty = 0.0
    laser_batch_id: int | None = None
    source = ""

    br = find_bind_range_for_barcode(db, code)
    if br is None:
        for cand in _barcode_variants(raw):
            if cand == code:
                continue
            br = find_bind_range_for_barcode(db, cand)
            if br is not None:
                break
    if br is not None:
        pn = (br.purchase_no or br.order_no or "").strip()
        mk = normalize_code(br.pcba_code or br.model_code or "")
        try:
            range_qty = float(max(0, int(br.seq_to or 0) - int(br.seq_from or 0) + 1))
        except (TypeError, ValueError):
            range_qty = 0.0
        if br.laser_batch_id:
            laser_batch_id = int(br.laser_batch_id)
        else:
            try:
                lb = find_laser_batch_via_print_bind(db, code)
                if lb is not None:
                    laser_batch_id = int(lb.id)
            except Exception:
                pass
        source = "barcode_print"
    else:
        try:
            from laser_service import find_laser_batch_for_barcode

            lb = find_laser_batch_for_barcode(db, code)
        except Exception:
            lb = None
        if lb is not None:
            pn = (lb.purchase_no or "").strip()
            mk = normalize_code(lb.model_code or "")
            laser_batch_id = int(lb.id)
            try:
                range_qty = float(max(0, int(lb.seq_to or 0) - int(lb.seq_from or 0) + 1))
            except (TypeError, ValueError):
                range_qty = 0.0
            source = "laser_batch"

    if not pn:
        return {
            "ok": False,
            "barcode": code,
            "message": "未匹配到打印/批次号段",
            "line_resolved": False,
        }

    siblings = (
        db.query(SrmOrder)
        .filter(
            (SrmOrder.purchase_no == pn)
            | (func.upper(func.trim(SrmOrder.purchase_no)) == pn.upper())
        )
        .order_by(SrmOrder.id.asc())
        .all()
    )
    if mk:
        filtered = [o for o in siblings if normalize_code(o.product_goods_no or "") == mk]
        if filtered:
            siblings = filtered
        else:
            # 料号对不上时仍保留同单，避免整单丢行
            pass

    base = {
        "ok": True,
        "barcode": code,
        "purchase_no": pn,
        "model_code": mk
        or (
            normalize_code(siblings[0].product_goods_no or "") if siblings else ""
        ),
        "batch_pur_qty": float(range_qty) if range_qty > 1e-9 else None,
        "range_qty": float(range_qty) if range_qty > 1e-9 else None,
        "line_key": "",
        "so_line_id": None,
        "laser_batch_id": laser_batch_id,
        "source": source,
        "line_resolved": False,
        "message": "",
    }
    if not siblings:
        base["message"] = "有号段但无进度行"
        return base

    if len(siblings) == 1:
        o = siblings[0]
        lk = (o.line_key or "").strip()
        base["line_key"] = lk
        base["so_line_id"] = _so_line_id_from_line_key(lk)
        base["batch_pur_qty"] = float(o.batch_pur_qty or range_qty or 0) or None
        base["model_code"] = normalize_code(o.product_goods_no or "") or base["model_code"]
        base["line_resolved"] = bool(lk)
        base["message"] = "" if lk else "进度行缺少 line_key"
        return base

    mk_use = normalize_code(base["model_code"] or "")
    lines = _order_line_groups(siblings).get((pn, mk_use)) or []
    if not lines:
        lines = [
            ((o.line_key or "").strip(), float(o.batch_pur_qty or 0))
            for o in siblings
            if (o.line_key or "").strip()
        ]
    if not lines:
        base["message"] = "同料多行但无可用 line_key"
        return base

    chosen_lk = ""
    chosen_qty = 0.0

    if laser_batch_id and lines:
        raw = _bind_ranges_for_orders(db, siblings).get((pn, mk_use)) or []
        batches: list[tuple[int, float]] = []
        seen: set[int] = set()
        for bid, rq, _bpn in raw:
            ib = int(bid)
            if ib in seen:
                continue
            seen.add(ib)
            batches.append((ib, float(rq)))
        by_line = assign_laser_batch_ids_to_lines(lines, batches)
        alias = set()
        try:
            alias = set(expand_laser_batch_aliases(db, [int(laser_batch_id)]))
        except Exception:
            alias = {int(laser_batch_id)}
        for lk, ids in by_line.items():
            if alias.intersection({int(x) for x in (ids or [])}):
                chosen_lk = lk
                chosen_qty = float(next((q for k, q in lines if k == lk), range_qty or 0))
                break

    if not chosen_lk and range_qty > 1e-9 and lines:
        best = min(lines, key=lambda x: abs(float(x[1]) - float(range_qty)))
        if abs(float(best[1]) - float(range_qty)) <= max(50.0, abs(float(range_qty)) * 0.08):
            chosen_lk, chosen_qty = best[0], float(best[1])

    if not chosen_lk and len(lines) == 1:
        chosen_lk, chosen_qty = lines[0][0], float(lines[0][1])

    if not chosen_lk:
        # 与旧逻辑对齐：精确数量匹配
        line = _resolve_progress_line(
            db, purchase_no=pn, model_code=mk_use, batch_qty=range_qty or None
        )
        if line is not None:
            chosen_lk = (line.line_key or "").strip()
            chosen_qty = float(line.batch_pur_qty or range_qty or 0)

    if chosen_lk:
        base["line_key"] = chosen_lk
        base["so_line_id"] = _so_line_id_from_line_key(chosen_lk)
        base["batch_pur_qty"] = float(chosen_qty or range_qty or 0) or base.get("batch_pur_qty")
        base["line_resolved"] = True
        base["message"] = ""
    else:
        base["message"] = "同料多行未能唯一对齐到销售行"
    return base


def apply_resolved_sales_line(
    row: Any,
    resolved: dict[str, Any] | None,
    *,
    overwrite_purchase: bool = False,
) -> bool:
    """把 resolve_barcode_to_sales_line 结果写到记录行（有列才写）。

    返回是否写入了 line_key。
    """
    if not resolved or not resolved.get("ok"):
        return False
    wrote_lk = False
    pn = (resolved.get("purchase_no") or "").strip()
    if pn and hasattr(row, "purchase_no"):
        cur = (getattr(row, "purchase_no", None) or "").strip()
        if overwrite_purchase or not cur:
            row.purchase_no = pn
    lk = (resolved.get("line_key") or "").strip()
    if lk and hasattr(row, "line_key"):
        row.line_key = lk
        wrote_lk = True
    bid = resolved.get("laser_batch_id")
    if bid is not None and hasattr(row, "laser_batch_id"):
        try:
            ib = int(bid)
        except (TypeError, ValueError):
            ib = 0
        if ib and (overwrite_purchase or not getattr(row, "laser_batch_id", None)):
            row.laser_batch_id = ib
    mc = (resolved.get("model_code") or "").strip()
    if mc and hasattr(row, "model_code"):
        cur_mc = (getattr(row, "model_code", None) or "").strip()
        if overwrite_purchase or not cur_mc:
            row.model_code = mc
    if mc and hasattr(row, "part_no"):
        cur_part = (getattr(row, "part_no", None) or "").strip()
        if overwrite_purchase or not cur_part:
            row.part_no = mc
    return wrote_lk


def enrich_row_sales_line(db: Session, row: Any, barcode: str = "", *, overwrite_purchase: bool = False) -> dict[str, Any]:
    """解析板码并回写销售行字段；供工序/维修/设备挂单复用。"""
    code = (barcode or getattr(row, "barcode", None) or "").strip()
    if not code:
        return {"ok": False, "line_resolved": False, "message": "无条码"}
    resolved = resolve_barcode_to_sales_line(db, code)
    apply_resolved_sales_line(row, resolved, overwrite_purchase=overwrite_purchase)
    return resolved
