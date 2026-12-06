"""按板扫码判断订单卡在哪一道，以及成品最多能入多少。"""
from __future__ import annotations

from urllib.parse import quote

from sqlalchemy.orm import Session

from models import (
    DeliveryNote,
    ErpSalesOrder,
    FgReceipt,
    ProdMaterialDoc,
    ProductionOrder,
    SalesIssue,
    SoFinanceRecon,
    SrmOrder,
)
from process_route_service import resolve_scan_gate_steps


def _purchase_distinct_materials(db: Session, purchase_no: str) -> set[str]:
    """同一销售单下有几个不同料号（加工单 + 订单行）。多料号时禁止空机型扫码整单摊算。"""
    from engineering_service import normalize_code

    pn = (purchase_no or "").strip()
    mats: set[str] = set()
    if not pn:
        return mats
    for (mc,) in (
        db.query(ProductionOrder.material_code)
        .filter(
            ProductionOrder.source_so_no == pn,
            ~ProductionOrder.status.in_(["void", "draft"]),
        )
        .distinct()
        .all()
    ):
        n = normalize_code(mc)
        if n:
            mats.add(n)
    for (mc,) in (
        db.query(SrmOrder.product_goods_no)
        .filter(SrmOrder.purchase_no == pn)
        .distinct()
        .all()
    ):
        n = normalize_code(mc)
        if n:
            mats.add(n)
    return mats


# 卡点证据：hard=机台硬门禁不可被后站跳过；manual=人工确认不推水位；soft=可被后站实过推过
_HARD_GATE_STATIONS = frozenset(
    {"smt", "smt_t", "smt_b", "pre_oven", "post_oven", "ict", "ate"}
)
_MANUAL_GATE_STATIONS = frozenset({"prep"})


def _station_gate(station: str, *, kind: str = "") -> str:
    """站 → gate：hard | manual | soft。"""
    st = (station or "").strip().lower()
    k = (kind or "").strip().lower()
    if k == "manual" or st in _MANUAL_GATE_STATIONS:
        return "manual"
    if k in {"aoi", "pre_oven", "post_oven", "scan_ict", "ate"} or st in _HARD_GATE_STATIONS:
        return "hard"
    return "soft"


def _pick_stuck_by_waterline(enabled: list[dict], target: float) -> dict | None:
    """按水位线取当前卡点。

    - 人工站（成型）有量不推水位，避免「成型确认」跳过前面的 SMT AOI
    - 机台硬门禁（AOI/ICT/ATE）未满时不可被后面任意站跳过
    - 软过站：后面已有实过（非人工）时，前面未满软站仍可视为已过，避免误卡首站
    """
    if not enabled:
        return None
    tgt = float(target or 0)

    def _incomplete(s: dict) -> bool:
        return float(s.get("qty") or 0) + 1e-6 < tgt

    def _gate_of(s: dict) -> str:
        g = (s.get("gate") or "").strip().lower()
        if g in {"hard", "manual", "soft"}:
            return g
        return _station_gate(str(s.get("station") or ""), kind=str(s.get("kind") or ""))

    # 水位「已开工」只认非人工实过（机台/扫码）
    last_push = -1
    for i, s in enumerate(enabled):
        if _gate_of(s) == "manual":
            continue
        if float(s.get("qty") or 0) > 1e-6:
            last_push = i

    candidate: dict | None = None
    cand_idx = -1
    if last_push >= 0:
        cur = enabled[last_push]
        if _incomplete(cur):
            candidate, cand_idx = cur, last_push
        else:
            for j in range(last_push + 1, len(enabled)):
                if _incomplete(enabled[j]):
                    candidate, cand_idx = enabled[j], j
                    break
    else:
        for j, s in enumerate(enabled):
            if _incomplete(s):
                candidate, cand_idx = s, j
                break

    if candidate is None:
        return None

    # 硬门禁：候选之前（含）若有未满硬站，卡在最早那一道
    end = cand_idx if cand_idx >= 0 else len(enabled) - 1
    for j in range(0, end + 1):
        s = enabled[j]
        if _gate_of(s) == "hard" and _incomplete(s):
            return s
    return candidate


def _ship_stuck(db: Session, mo: ProductionOrder) -> tuple[str, str]:
    """入库之后：待出库 / 待发货 / 待对账。返回 (path, stuck_label)。"""
    if float(mo.fg_qty or 0) <= 1e-6 and mo.status not in ("fg_done", "closed"):
        return "", ""
    raw_q = (mo.source_so_no or mo.mo_no or "").strip()
    if mo.source_so_id:
        try:
            so = db.get(ErpSalesOrder, int(mo.source_so_id))
            if so:
                raw_q = (getattr(so, "external_po_no", None) or so.so_no or raw_q or "").strip()
        except Exception:
            pass
    q = quote(raw_q)
    fgs = (
        db.query(FgReceipt)
        .filter(FgReceipt.mo_id == mo.id, FgReceipt.status == "posted")
        .order_by(FgReceipt.id.desc())
        .limit(50)
        .all()
    )
    if not fgs and mo.status not in ("fg_done", "closed"):
        return "", ""

    def _so_part() -> str:
        return f"so_id={int(mo.source_so_id)}" if mo.source_so_id else ""

    def _issues_path(issue_id: int | None = None, *, pack: bool = False) -> str:
        base = "/shipping/issues"
        parts: list[str] = []
        if issue_id:
            parts.append(f"id={int(issue_id)}")
        if q:
            parts.append(f"q={q}")
        so_p = _so_part()
        if so_p:
            parts.append(so_p)
        if pack:
            parts.append("pack=1")
        return f"{base}?{'&'.join(parts)}" if parts else base

    def _deli_path(deli_id: int | None = None, *, q_raw: str = "") -> str:
        base = "/shipping/deliveries"
        parts: list[str] = []
        if deli_id:
            parts.append(f"id={int(deli_id)}")
        dq = quote((q_raw or raw_q).strip()) if (q_raw or raw_q) else ""
        if dq:
            parts.append(f"q={dq}")
        so_p = _so_part()
        if so_p:
            parts.append(so_p)
        return f"{base}?{'&'.join(parts)}" if parts else base

    def _recon_path(so_no: str = "") -> str:
        parts: list[str] = []
        if so_no:
            parts.append(f"so_no={quote(so_no)}")
        so_p = _so_part()
        if so_p:
            parts.append(so_p)
        return f"/finance/so-recon?{'&'.join(parts)}" if parts else "/finance/so-recon"

    open_issue: SalesIssue | None = None
    for fg in fgs:
        issue = (
            db.query(SalesIssue)
            .filter(SalesIssue.source_fg_receipt_id == fg.id, SalesIssue.status != "void")
            .order_by(SalesIssue.id.desc())
            .first()
        )
        if not issue:
            return (_issues_path(), "可出库")
        if issue.status == "draft":
            open_issue = issue
            break
        if issue.status == "posted" and open_issue is None:
            open_issue = issue
    if open_issue and open_issue.status == "draft":
        return (_issues_path(open_issue.id), "待审出库")
    if open_issue and open_issue.status == "posted":
        deli = (
            db.query(DeliveryNote)
            .filter(DeliveryNote.issue_id == open_issue.id, DeliveryNote.status != "void")
            .order_by(DeliveryNote.id.desc())
            .first()
        )
        if not deli:
            from models import SalesIssueBarcode

            has_pack = (
                db.query(SalesIssueBarcode.id)
                .filter(SalesIssueBarcode.issue_id == int(open_issue.id))
                .first()
                is not None
            )
            # 已审出库：无打包条码先打包，否则去生成发货
            if not has_pack:
                return (_issues_path(open_issue.id, pack=True), "待打包")
            return (_issues_path(open_issue.id), "待发货")
        if deli.status == "draft":
            return (_deli_path(deli.id, q_raw=deli.delivery_no or open_issue.issue_no or raw_q), "待审发货")
        if deli.status == "confirmed":
            so_no = (open_issue.so_no or mo.source_so_no or "").strip()
            closed = None
            if mo.source_so_id:
                closed = (
                    db.query(SoFinanceRecon.id)
                    .filter(SoFinanceRecon.so_id == int(mo.source_so_id), SoFinanceRecon.status == "closed")
                    .first()
                )
            if not closed and so_no:
                closed = (
                    db.query(SoFinanceRecon.id)
                    .filter(SoFinanceRecon.so_no == so_no, SoFinanceRecon.status == "closed")
                    .first()
                )
            if closed:
                return ("", "")
            return (_recon_path(so_no), "待对账")
    if (mo.status in ("fg_done", "closed") or float(mo.fg_qty or 0) > 1e-6) and not fgs:
        return (_issues_path(), "可出库")
    return "", ""

# route_key, 显示名, 计数种类, 左边菜单 station
_CHAIN = (
    ("prep", "成型", "manual", "prep"),
    ("smt", "SMT AOI", "aoi", "smt"),
    ("insert", "插件", "scan", "plugin"),
    ("pre_oven_aoi", "插件AOI", "pre_oven", "pre_oven"),
    ("post_oven", "炉后AOI", "post_oven", "post_oven"),
    ("post_solder", "后焊", "scan", "post_solder"),
    ("test", "ICT", "scan_ict", "ict"),
    ("burn", "烧录", "scan", "burn"),
    ("ate", "ATE", "ate", "ate"),
    ("conformal", "三防", "scan", "coating"),
    ("assy", "组装", "scan", "assy"),
    ("assy_fct", "整机测试", "scan", "assy_fct"),
)

_SCAN_STATION = {
    "insert": "plugin",
    "post_solder": "post_solder",
    "burn": "burn",
    "conformal": "coating",
    "assy": "assy",
    "assy_fct": "assy_fct",
}


def _enabled(steps: dict, key: str) -> bool:
    if key == "ate":
        return bool(steps.get("test"))
    if key == "conformal":
        return bool((steps.get("conformal") or {}).get("enabled"))
    if key == "pre_oven_aoi":
        return bool(steps.get("pre_oven_aoi") or steps.get("pre_oven"))
    if key == "post_oven":
        return bool(steps.get("post_oven") or steps.get("post_oven_aoi"))
    if key == "post_solder":
        return bool(steps.get("post_solder") or steps.get("post_oven_label"))
    return bool(steps.get(key))


def _looks_like_bogus_device_model(model: str) -> bool:
    """机台常把时间戳/拼板号误写入 model_code，不能当正式料号拆分。"""
    t = (model or "").strip()
    if not t:
        return True
    # YYYYMMDDHHMMSS / 纯长数字时间戳
    if t.isdigit() and len(t) >= 12:
        return True
    # 形如 20261114111406_1 的条码前缀
    head = t.split("_", 1)[0]
    if head.isdigit() and len(head) >= 12 and head.startswith("20"):
        return True
    return False


def _sum_po(
    counter: dict,
    purchase_no: str,
    model: str,
    *,
    po_fallback: bool = False,
    sibling_models: set[str] | None = None,
) -> int:
    """按采购单 + 机型合计设备板数。

    只认精确采购单号。机台写入的「行号后缀」变体（如 PO80-xxx-4）须在
    counts_by_purchase_model 里先折叠到进度单号；已拆成独立销售单的
    ``母单-3`` 等不会再并进母单。
    - 进度行有机型：优先同机型
    - po_fallback=True：机型对不上时改挂整单合计（采集机型解析偏差时进度仍能显示）
    - sibling_models：同采购单下进度行料号集合；仅 1 个料号时按订单号整单挂
      （AOI 程序名机型常与 ERP 料号两套编码，如 03020254 vs 40001-00024）
    - 进度行无机型且无 fallback：只计同样无机型的采集
    """
    from engineering_service import normalize_code

    pn = (purchase_no or "").strip()
    if not pn or not counter:
        return 0
    mk = normalize_code(model)
    siblings = {normalize_code(x) for x in (sibling_models or set()) if normalize_code(x)}

    def _po_match(p: str) -> bool:
        return bool(p) and (p or "").strip() == pn

    def _sum_po_all() -> int:
        # 有的采集会同时写「按机型」与「整单空机型」两套键；回退整单时不能相加，否则 3+3=6
        model_sum = sum(
            int(n or 0)
            for (p, m), n in counter.items()
            if _po_match(p) and (m or "").strip()
        )
        if model_sum:
            return model_sum
        return int(counter.get((pn, ""), 0) or 0)

    if mk:
        n = sum(
            int(x or 0)
            for (p, m), x in counter.items()
            if _po_match(p) and (m or "") == mk
        )
        if n > 0:
            return n
        if po_fallback:
            # 同单只有一个进度料号：按订单号整单挂（用户规则）
            if len(siblings) <= 1:
                return _sum_po_all()
            # 多料号：机型对不上时绝不整单回退，否则会出现三行同挂 349、远超行数量
            # （AOI 程序名/时间戳机型被滤空后，旧逻辑仍 _sum_po_all 导致串行）
            return 0
        return 0
    if po_fallback:
        return int(counter.get((pn, ""), 0) or 0) or _sum_po_all()
    return sum(
        int(n or 0)
        for (p, m), n in counter.items()
        if _po_match(p) and not (m or "").strip()
    )


def _merge_manual_scans(
    out: dict[str, int],
    bucket: dict[str, int],
    *,
    extras: dict[str, int] | None = None,
) -> None:
    """手工扫码并进测试机计数。smt→aoi 等只加「机台没有的条码」，避免双计。"""
    onto = {
        "smt": "aoi",
        "pre_oven": "pre_oven",
        "ict": "ict",
        "ate": "ate",
        "assy_fct": "assy_fct",
    }
    use = extras if extras is not None else bucket
    for key, num in (use or {}).items():
        if key not in onto and extras is not None:
            continue
        n = int(num or 0)
        dest = onto.get(key)
        if dest:
            out[dest] = int(out.get(dest) or 0) + n
        elif extras is None:
            out[key] = n
    # 非设备工序仍用全量 bucket（插件/后焊等）
    if extras is not None and bucket:
        for key, num in bucket.items():
            if key in onto:
                continue
            out[key] = int(num or 0)


def _manual_device_extras_by_purchase_model(
    db: Session, purchase_nos: list[str]
) -> dict[tuple[str, str], dict[str, int]]:
    """工序人工扫码里、对应机台表尚无该条码的数量。

    例：机台 AOI 已有 56，其中 2 片又人工扫了 W07 → 订单进度应仍为 56，不是 58。
    smt_t / smt_b：按面与机台该面去重后补进 AOI-T / AOI-B。
    """
    from barcode_print_service import barcode_in_bind_ranges, load_bind_ranges_by_purchase
    from device_board_archive import classify_aoi_tb_side
    from engineering_service import normalize_code
    from models import AoiBoardResult, IctBoardResult, ProcessScanRecord
    from process_scan_service import _count_station_key
    from sqlalchemy import bindparam, func, text

    out: dict[tuple[str, str], dict[str, int]] = {}
    pns = [p for p in {(p or "").strip() for p in purchase_nos} if p]
    if not pns:
        return out
    # ATE：有正式打印区间时，人工扫码也只认区间内条码，避免旧批次/错挂抬进度
    ate_ranges_by_pn = load_bind_ranges_by_purchase(db, pns)

    rows = (
        db.query(
            ProcessScanRecord.purchase_no,
            ProcessScanRecord.model_code,
            ProcessScanRecord.station,
            ProcessScanRecord.barcode,
        )
        .filter(ProcessScanRecord.purchase_no.in_(pns))
        .all()
    )
    # 只查本批人工扫过的条码是否已在机台表，避免全表扫
    codes = sorted({(b or "").strip().upper() for _pn, _m, _st, b in rows if (b or "").strip()})
    device_codes: dict[str, set[str]] = {
        "smt": set(),
        "smt_t": set(),
        "smt_b": set(),
        "ict": set(),
        "pre_oven": set(),
        "post_oven": set(),
        "ate": set(),
        "assy_fct": set(),
    }
    try:
        from ate_sync import _finished_purchase_nos

        finished_pns = _finished_purchase_nos(db, pns)
    except Exception:
        finished_pns = set()

    def _add_archive(table: str, bucket: str, chunk: list[str]) -> None:
        try:
            stmt = text(
                f"SELECT upper(trim(barcode)) FROM {table} WHERE upper(trim(barcode)) IN :cs"
            ).bindparams(bindparam("cs", expanding=True))
            for (bc,) in db.execute(stmt, {"cs": chunk}):
                if bc:
                    device_codes[bucket].add(bc)
        except Exception:
            pass

    def _add_aoi_sides(table: str, chunk: list[str]) -> None:
        try:
            stmt = text(
                f"SELECT upper(trim(barcode)), side FROM {table} "
                f"WHERE upper(trim(barcode)) IN :cs"
            ).bindparams(bindparam("cs", expanding=True))
            for bc, side in db.execute(stmt, {"cs": chunk}):
                if not bc:
                    continue
                device_codes["smt"].add(bc)
                tb = classify_aoi_tb_side(side) or "T"
                if tb == "B":
                    device_codes["smt_b"].add(bc)
                else:
                    device_codes["smt_t"].add(bc)
        except Exception:
            pass

    if codes:
        for i in range(0, len(codes), 500):
            chunk = codes[i : i + 500]
            for bc, side in (
                db.query(
                    func.upper(func.trim(AoiBoardResult.barcode)),
                    AoiBoardResult.side,
                )
                .filter(func.upper(func.trim(AoiBoardResult.barcode)).in_(chunk))
                .all()
            ):
                if not bc:
                    continue
                device_codes["smt"].add(bc)
                tb = classify_aoi_tb_side(side) or "T"
                if tb == "B":
                    device_codes["smt_b"].add(bc)
                else:
                    device_codes["smt_t"].add(bc)
            _add_aoi_sides("aoi_board_results_archive", chunk)
            for (bc,) in (
                db.query(func.upper(func.trim(IctBoardResult.barcode)))
                .filter(func.upper(func.trim(IctBoardResult.barcode)).in_(chunk))
                .all()
            ):
                if bc:
                    device_codes["ict"].add(bc)
            _add_archive("ict_board_results_archive", "ict", chunk)
            try:
                from models import PreOvenAoiBoardResult

                for (bc,) in (
                    db.query(func.upper(func.trim(PreOvenAoiBoardResult.barcode)))
                    .filter(func.upper(func.trim(PreOvenAoiBoardResult.barcode)).in_(chunk))
                    .all()
                ):
                    if bc:
                        device_codes["pre_oven"].add(bc)
            except Exception:
                pass
            try:
                from models import PostOvenAoiBoardResult

                for (bc,) in (
                    db.query(func.upper(func.trim(PostOvenAoiBoardResult.barcode)))
                    .filter(func.upper(func.trim(PostOvenAoiBoardResult.barcode)).in_(chunk))
                    .all()
                ):
                    if bc:
                        device_codes["post_oven"].add(bc)
            except Exception:
                pass
            try:
                from models import AteBoardResult

                # 成品订单机台结果 → 整测；单板 → ATE（防人工扫码与机台双计）
                for bc, ate_pn in (
                    db.query(
                        func.upper(func.trim(AteBoardResult.barcode)),
                        AteBoardResult.purchase_no,
                    )
                    .filter(func.upper(func.trim(AteBoardResult.barcode)).in_(chunk))
                    .all()
                ):
                    if not bc:
                        continue
                    if (ate_pn or "").strip() in finished_pns:
                        device_codes["assy_fct"].add(bc)
                    else:
                        device_codes["ate"].add(bc)
            except Exception:
                pass

    seen: set[tuple[str, str, str, str]] = set()
    for pn, model_code, station, barcode in rows:
        pk = (pn or "").strip()
        mk = normalize_code(model_code)
        code = (barcode or "").strip().upper()
        sk = _count_station_key(station or "")
        if not pk or not mk or not code or sk not in device_codes:
            continue
        if code in device_codes[sk]:
            continue
        if sk == "ate":
            ranges = ate_ranges_by_pn.get(pk) or []
            if ranges and not barcode_in_bind_ranges(code, ranges, pcba_code=mk):
                if not barcode_in_bind_ranges(code, ranges):
                    continue
        key = (pk, mk, sk, code)
        if key in seen:
            continue
        seen.add(key)
        bucket = out.setdefault(
            (pk, mk),
            {"smt": 0, "smt_t": 0, "smt_b": 0, "pre_oven": 0, "post_oven": 0, "ict": 0, "ate": 0},
        )
        bucket[sk] = int(bucket.get(sk, 0) or 0) + 1
    return out


def _counts(db: Session, purchase_no: str, model: str) -> dict[str, int]:
    maps = load_device_count_maps(db, [purchase_no])
    return counts_for_line(purchase_no, model, maps)


# 列表设备汇总短缓存：同页采购单集合 45s 内复用，降低静默/翻页重复重算
_DEVICE_COUNT_CACHE: dict[str, tuple[float, dict[str, dict]]] = {}
_DEVICE_COUNT_TTL_SEC = 45.0
_DEVICE_COUNT_CACHE_MAX = 48


def invalidate_device_count_maps_cache() -> None:
    _DEVICE_COUNT_CACHE.clear()


def load_device_count_maps(db: Session, purchase_nos: list[str]) -> dict[str, dict]:
    """一次拉齐列表/卡点共用的 AOI/ICT/炉前/ATE/工序扫码计数。"""
    import time

    from aoi_collector_service import counts_by_purchase_model as post_oven_counts
    from ate_sync import aging_counts_by_purchase_model as aging_counts
    from ate_sync import counts_by_purchase_model as ate_counts
    from ate_sync import fct_counts_by_purchase_model as fct_counts
    from device_board_archive import counts_by_purchase_model as device_counts
    from pre_oven_aoi_sync import counts_by_purchase_model as pre_oven_counts
    from process_scan_service import counts_by_purchase_model as scan_counts

    pns = [p for p in {(p or "").strip() for p in purchase_nos} if p]
    empty: dict[str, dict] = {
        "aoi": {},
        "aoi_t": {},
        "aoi_b": {},
        "ict": {},
        "pre_oven": {},
        "post_oven": {},
        "ate": {},
        "assy_fct": {},
        "assy_aging": {},
        "process": {},
        "process_extra": {},
        "prep_done": {},
    }
    if not pns:
        return empty
    cache_key = "\0".join(sorted(pns))
    now = time.monotonic()
    hit = _DEVICE_COUNT_CACHE.get(cache_key)
    if hit and now - hit[0] < _DEVICE_COUNT_TTL_SEC:
        return hit[1]
    out = {
        "aoi": device_counts(db, pns, kind="aoi") or {},
        "aoi_t": {},
        "aoi_b": {},
        "ict": device_counts(db, pns, kind="ict") or {},
        "pre_oven": {},
        "post_oven": {},
        "ate": {},
        "assy_fct": {},
        "assy_aging": {},
        "process": scan_counts(db, pns) or {},
        "process_extra": {},
        "prep_done": {},
    }
    try:
        out["prep_done"] = _prep_done_by_purchase_model(db, pns) or {}
    except Exception:
        out["prep_done"] = {}
    try:
        from device_board_archive import aoi_tb_counts_by_purchase_model

        tb = aoi_tb_counts_by_purchase_model(db, pns) or {}
        out["aoi_t"] = tb.get("T") or {}
        out["aoi_b"] = tb.get("B") or {}
    except Exception:
        out["aoi_t"] = {}
        out["aoi_b"] = {}
    try:
        out["pre_oven"] = pre_oven_counts(db, pns) or {}
    except Exception:
        out["pre_oven"] = {}
    try:
        out["post_oven"] = post_oven_counts(db, pns) or {}
    except Exception:
        out["post_oven"] = {}
    try:
        out["ate"] = ate_counts(db, pns) or {}
    except Exception:
        out["ate"] = {}
    try:
        out["assy_fct"] = fct_counts(db, pns) or {}
    except Exception:
        out["assy_fct"] = {}
    try:
        out["assy_aging"] = aging_counts(db, pns) or {}
    except Exception:
        out["assy_aging"] = {}
    try:
        out["process_extra"] = _manual_device_extras_by_purchase_model(db, pns) or {}
    except Exception:
        out["process_extra"] = {}
    _DEVICE_COUNT_CACHE[cache_key] = (now, out)
    if len(_DEVICE_COUNT_CACHE) > _DEVICE_COUNT_CACHE_MAX:
        # 丢掉最旧若干条，避免长驻膨胀
        oldest = sorted(_DEVICE_COUNT_CACHE.items(), key=lambda kv: kv[1][0])
        for k, _ in oldest[: max(1, len(oldest) - _DEVICE_COUNT_CACHE_MAX)]:
            _DEVICE_COUNT_CACHE.pop(k, None)
    return out


def _prep_done_by_purchase_model(
    db: Session, purchase_nos: list[str]
) -> dict[tuple[str, str], bool]:
    """成型已确认完成的 (采购单, 料号) 集合。"""
    from engineering_service import normalize_code
    from models import SrmOrder, StationManualConfirm
    from station_manual_confirm_service import STATUS_DONE, STATION_PREP

    pns = [p for p in {(p or "").strip() for p in purchase_nos} if p]
    if not pns:
        return {}
    orders = db.query(SrmOrder).filter(SrmOrder.purchase_no.in_(pns)).all()
    if not orders:
        return {}
    by_lk = {o.line_key: o for o in orders if (o.line_key or "").strip()}
    rows = (
        db.query(StationManualConfirm)
        .filter(
            StationManualConfirm.station == STATION_PREP,
            StationManualConfirm.status == STATUS_DONE,
            StationManualConfirm.line_key.in_(list(by_lk.keys())),
        )
        .all()
    )
    out: dict[tuple[str, str], bool] = {}
    for r in rows:
        o = by_lk.get(r.line_key)
        if not o:
            continue
        pn = (o.purchase_no or "").strip()
        mk = normalize_code(o.product_goods_no)
        if pn:
            out[(pn, mk)] = True
    # 无确认但有历史成型扫码 → 也算完成（过渡）
    process_map = {}
    try:
        from process_scan_service import counts_by_purchase_model

        process_map = counts_by_purchase_model(db, pns) or {}
    except Exception:
        process_map = {}
    for (pn, mk), bucket in process_map.items():
        if int((bucket or {}).get("prep") or 0) > 0 and (pn, mk) not in out:
            # 若该行已有确认记录为 pending，不因历史扫码覆盖（有确认记录时以确认表为准）
            out[(pn, mk)] = True
    # 有明确 pending 确认的行要从 done 里拿掉
    pending = (
        db.query(StationManualConfirm)
        .filter(
            StationManualConfirm.station == STATION_PREP,
            StationManualConfirm.status != STATUS_DONE,
            StationManualConfirm.line_key.in_(list(by_lk.keys())),
        )
        .all()
    )
    for r in pending:
        o = by_lk.get(r.line_key)
        if not o:
            continue
        pn = (o.purchase_no or "").strip()
        mk = normalize_code(o.product_goods_no)
        if pn:
            out.pop((pn, mk), None)
    return out


def counts_for_line(purchase_no: str, model: str, maps: dict[str, dict]) -> dict[str, int]:
    """从已加载的 maps 取出单行 (采购单, 机型) 的工序计数。"""
    from engineering_service import normalize_code

    pn = (purchase_no or "").strip()
    if not pn:
        return {}
    mk = normalize_code(model)
    line = (pn, mk)
    aoi_map = maps.get("aoi") or {}
    ict_map = maps.get("ict") or {}
    pre_map = maps.get("pre_oven") or {}
    post_oven_map = maps.get("post_oven") or {}
    ate_map = maps.get("ate") or {}
    fct_map = maps.get("assy_fct") or {}
    process_map = maps.get("process") or {}
    process_extra = maps.get("process_extra") or {}
    out = {
        "aoi": int(_sum_po(aoi_map, pn, mk, po_fallback=True) or 0),
        "ict": int(_sum_po(ict_map, pn, mk, po_fallback=True) or 0),
        "pre_oven": int(_sum_po(pre_map, pn, mk, po_fallback=True) or 0),
        "post_oven": int(_sum_po(post_oven_map, pn, mk, po_fallback=True) or 0),
        "ate": int(_sum_po(ate_map, pn, mk, po_fallback=True) or 0),
        "assy_fct": int(_sum_po(fct_map, pn, mk, po_fallback=True) or 0),
    }
    # 工序扫码按机型；设备类只加机台没有的条码（防双计）
    bucket = process_map.get(line) or {}
    extras = process_extra.get(line) or {}
    if bucket or extras:
        _merge_manual_scans(out, bucket, extras=extras)
    # 成型人工确认注入（maps.prep_done）
    prep_done_map = maps.get("prep_done") or {}
    if prep_done_map.get(line) or prep_done_map.get((pn, "")):
        out["prep"] = max(int(out.get("prep") or 0), 1)
    return out


def _order_context(db: Session, mo: ProductionOrder) -> tuple[str, str, str, str]:
    """进度键：优先销售单 external_po||so_no（唯一订单真相），SRM 行只补客户分区。"""
    so_no = (mo.source_so_no or "").strip()
    model = (mo.material_code or "").strip()
    so = None
    if mo.source_so_id:
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == mo.source_so_id).first()
    if not so and so_no:
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == so_no).first()
    ext = (getattr(so, "external_po_no", None) or "").strip() if so else ""
    purchase_no = ext or (so.so_no if so else "") or so_no
    category = (so.order_category if so else "") or "board"
    customer_id = ""
    if purchase_no:
        hit = (
            db.query(SrmOrder)
            .filter(SrmOrder.purchase_no == purchase_no, SrmOrder.product_goods_no == model)
            .first()
        )
        if not hit:
            hit = db.query(SrmOrder).filter(SrmOrder.purchase_no == purchase_no).first()
        if hit:
            customer_id = (hit.customer_id or "").strip()
    if not customer_id and so:
        code = (so.customer_code or "").strip()
        if code:
            customer_id = f"ems:{(code.split('-', 1)[0] or code).upper()}"
    return purchase_no, model, category, customer_id


def _mo_pick_satisfied(db: Session, mo: ProductionOrder) -> tuple[bool, str]:
    """领料卡点是否已满足。

    部分领料（issued_sets>0 但 BOM 仍有可领）仍算未满足，缺料采购回补后要回到领料。
    已入满/结案/作废视为满足。无 BOM 时退回 issued_sets 判断。
    """
    st = (mo.status or "").strip()
    if st in ("fg_done", "closed", "void"):
        return True, "已领"
    try:
        from production_service import _bom_issue_lines

        rows = _bom_issue_lines(db, mo, mount_group="")
        if rows:
            return False, "领料"
        return True, "已领齐"
    except ValueError as e:
        msg = str(e or "")
        if "线边仓已够" in msg or "没有可领数量" in msg:
            return True, "线边已够"
        if "已领齐" in msg or "已发齐" in msg:
            return True, "已领齐"
        if "未绑定 BOM" in msg or "BOM 无明细" in msg or "无 BOM" in msg:
            if float(getattr(mo, "issued_sets", 0) or 0) > 1e-6:
                return True, "已领"
            return False, "领料"
        return False, "领料"
    except Exception:
        return False, "领料"


def _pick_front_label(mo: ProductionOrder) -> str:
    """领料未齐时的进度文案：已有发料/开工 → 部分发；否则 领料。"""
    issued = float(getattr(mo, "issued_sets", 0) or 0)
    st = (mo.status or "").strip()
    if issued > 1e-6 or st in ("issuing", "in_process", "qa"):
        return "部分发"
    return "领料"


def _resolve_stuck_vs_pick(
    *,
    mo: ProductionOrder,
    mat_ok: bool,
    stuck: dict | None,
    purchase_no: str,
    db: Session,
) -> tuple[str, str, str]:
    """进度卡点：工序已有水位优先显示工序；否则显示领料/部分发。

    避免「状态=生产中、进度却仍卡领料」的不同步。
    返回 (stuck_label, path, stuck_station)。
    """
    if stuck is not None and float(stuck.get("qty") or 0) > 1e-6:
        return (
            str(stuck.get("label") or ""),
            _mo_station_path(mo, stuck.get("station") or "", purchase_no=purchase_no, db=db),
            str(stuck.get("station") or ""),
        )
    if mat_ok and stuck is not None:
        return (
            str(stuck.get("label") or ""),
            _mo_station_path(mo, stuck.get("station") or "", purchase_no=purchase_no, db=db),
            str(stuck.get("station") or ""),
        )
    if not mat_ok and (mo.status or "").strip() not in ("fg_done", "closed"):
        return _pick_front_label(mo), _mo_pick_path(mo, db), ""
    return "", "", ""


def status_label_from_stuck(
    stuck_label: str,
    *,
    srm_status_name: str = "",
    is_completed: bool = False,
) -> str:
    """订单进度「状态」列：与进度卡点同源，避免生产中/领料互斥。"""
    if is_completed:
        return (srm_status_name or "已结案").strip() or "已结案"
    lab = (stuck_label or "").strip()
    if not lab:
        return (srm_status_name or "进行").strip() or "进行"
    if lab == "领料":
        return "领料中"
    if lab in ("部分发", "发料中", "待领用", "线边已够", "已领齐", "已领"):
        return lab if lab in ("部分发", "发料中", "待领用") else "领料中"
    if lab == "可入库":
        return "待入库"
    if lab in ("待出库", "待发货", "待对账", "已入库", "已结案"):
        return lab
    return "生产中"


def _mo_pick_path(mo: ProductionOrder, db: Session | None = None) -> str:
    """领料卡点：有草稿则直达领料单，否则加工单页打开抽屉。"""
    from urllib.parse import quote

    if db is not None:
        draft = (
            db.query(ProdMaterialDoc)
            .filter(
                ProdMaterialDoc.mo_id == mo.id,
                ProdMaterialDoc.kind == "issue",
                ProdMaterialDoc.status == "draft",
            )
            .order_by(ProdMaterialDoc.id.desc())
            .first()
        )
        if draft:
            parts = [f"id={int(draft.id)}"]
            if mo.source_so_id:
                parts.append(f"so_id={int(mo.source_so_id)}")
            qv = (draft.doc_no or mo.mo_no or "").strip()
            if qv:
                parts.append(f"q={quote(qv)}")
            return "/production/material?" + "&".join(parts)

    # pick=1：只带 mo_id 打开领料窗；不要带 q（否则会改搜索框并触发列表连刷）
    parts = [f"mo_id={int(mo.id)}", "pick=1"]
    if mo.source_so_id:
        parts.append(f"so_id={int(mo.source_so_id)}")
    return "/production/orders?" + "&".join(parts)


def _mo_fg_path(mo: ProductionOrder, db: Session | None = None) -> str:
    """可入库卡点：有草稿 FG 则带 id，并带 so_id 回订单流程。"""
    from urllib.parse import quote

    parts: list[str] = []
    if db is not None:
        draft = (
            db.query(FgReceipt)
            .filter(FgReceipt.mo_id == mo.id, FgReceipt.status == "draft")
            .order_by(FgReceipt.id.desc())
            .first()
        )
        if draft:
            parts.append(f"id={int(draft.id)}")
            if (draft.receipt_no or "").strip():
                parts.append(f"q={quote(draft.receipt_no)}")
            elif (mo.mo_no or "").strip():
                parts.append(f"q={quote(mo.mo_no or '')}")
            if mo.source_so_id:
                parts.append(f"so_id={int(mo.source_so_id)}")
            return "/production/fg-receipt?" + "&".join(parts)
    if (mo.mo_no or "").strip():
        parts.append(f"q={quote(mo.mo_no or '')}")
    if mo.source_so_id:
        parts.append(f"so_id={int(mo.source_so_id)}")
        parts.append("create=1")
    return "/production/fg-receipt" + (("?" + "&".join(parts)) if parts else "")


def _mo_station_path(
    mo: ProductionOrder,
    station: str,
    *,
    purchase_no: str = "",
    db: Session | None = None,
    line_key: str = "",
) -> str:
    """工序卡点：station + 采购单号 + so_id + 料号/数量/行键（扫码页锁本行）。"""
    from urllib.parse import quote

    parts = [f"station={station}"]
    pn = (purchase_no or "").strip()
    if pn:
        parts.append(f"q={quote(pn)}")
        parts.append(f"purchase_no={quote(pn)}")
    if mo.source_so_id:
        parts.append(f"so_id={int(mo.source_so_id)}")
    model = (getattr(mo, "material_code", None) or "").strip()
    if model:
        parts.append(f"model={quote(model)}")
    mq = float(getattr(mo, "qty", None) or 0)
    if mq > 1e-9:
        qn = str(int(round(mq))) if abs(mq - round(mq)) < 1e-6 else str(mq)
        parts.append(f"qty={quote(qn)}")
        parts.append(f"batch_pur_qty={quote(qn)}")
    lk = (line_key or "").strip()
    if not lk and db is not None and pn:
        try:
            from engineering_service import normalize_code
            from models import SrmOrder

            mk = normalize_code(model)
            rows = db.query(SrmOrder).filter(SrmOrder.purchase_no == pn).all()
            hit = None
            if mq > 1e-9:
                for r in rows:
                    if mk and normalize_code(r.product_goods_no or "") != mk:
                        continue
                    if abs(float(r.batch_pur_qty or 0) - mq) < 0.51:
                        hit = r
                        break
            if hit is None and mk:
                for r in rows:
                    if normalize_code(r.product_goods_no or "") == mk:
                        hit = r
                        break
            if hit is not None:
                lk = (hit.line_key or "").strip()
        except Exception:
            lk = ""
    if lk:
        parts.append(f"line_key={quote(lk)}")
    return "/production/stations?" + "&".join(parts)


def _progress_from_parts(
    db: Session,
    *,
    mo: ProductionOrder,
    purchase_no: str,
    model: str,
    category: str,
    steps: dict,
    counts: dict[str, int],
) -> dict:
    """给定工序勾选与计数，产出卡点信息（出货卡点需查库）。"""
    if category == "finished":
        steps = dict(steps or {})
        steps["assy"] = True
        steps["assy_fct"] = True
    target = float(mo.qty or 0)
    enabled = []
    for key, label, kind, station in _CHAIN:
        if not _enabled(steps, key):
            continue
        if kind == "manual":
            # 成型：人工确认完成则按目标数满水位；否则 0（兼容 counts 里注入的 prep）
            if int(counts.get("prep", 0) or 0) > 0:
                qty = int(target) if target > 0 else int(counts.get("prep") or 0)
            else:
                qty = 0
        elif kind == "scan":
            qty = int(counts.get(_SCAN_STATION[key], 0) or 0)
        elif kind == "scan_ict":
            qty = int(counts.get("ict", 0) or 0)
        else:
            qty = int(counts.get(kind, 0) or 0)
        enabled.append(
            {
                "key": key,
                "label": label,
                "qty": qty,
                "station": station,
                "kind": kind,
                "gate": _station_gate(station, kind=kind),
            }
        )
    stuck = _pick_stuck_by_waterline(enabled, target)
    stuck_idx = next((i for i, s in enumerate(enabled) if s is stuck), -1)
    last = enabled[-1] if enabled else None
    ready = int(last["qty"]) if last else int(target)
    from urllib.parse import quote

    qn = quote(purchase_no or "")
    issued = float(mo.issued_sets or 0)
    mat_ok, mat_lab = _mo_pick_satisfied(db, mo)
    prod_started = any(float(s.get("qty") or 0) > 1e-6 for s in enabled)
    pick_current = False
    chain_steps = []
    if not mat_ok and mo.status not in ("fg_done", "closed") and not prod_started:
        chain_steps.append(
            {
                "label": _pick_front_label(mo),
                "station": "",
                "qty": 0,
                "state": "current",
                "path": _mo_pick_path(mo, db),
            }
        )
        pick_current = True
    elif mat_ok and issued <= 1e-6 and mo.status not in ("fg_done", "closed"):
        # 仓库已调入线边、未记 issued_sets：火车厢标「线边已够」已完成，不再卡领料
        chain_steps.append(
            {
                "label": mat_lab or "线边已够",
                "station": "",
                "qty": int(target),
                "state": "done",
                "path": "",
            }
        )
    for i, step in enumerate(enabled):
        if mo.status in ("fg_done", "closed"):
            state = "done"
        elif pick_current:
            state = "wait"
        elif stuck_idx >= 0 and i == stuck_idx:
            state = "current"
        elif stuck_idx >= 0 and i < stuck_idx:
            state = "done"
        elif stuck_idx < 0:
            state = "done"
        elif float(step.get("qty") or 0) + 1e-6 >= target and target > 0:
            # 卡点之后仍可能有人工已确认等满量站，展示为完成（不改变卡点）
            state = "done"
        else:
            state = "wait"
        chain_steps.append(
            {
                "label": step["label"],
                "station": step["station"],
                "qty": step["qty"],
                "state": state,
                "path": _mo_station_path(mo, step["station"], purchase_no=purchase_no, db=db),
            }
        )
    if mo.status in ("fg_done", "closed"):
        inbound_state = "done"
    elif mat_ok and stuck_idx < 0 and not pick_current:
        inbound_state = "current"
    else:
        inbound_state = "wait"
    chain_steps.append(
        {
            "label": "入库",
            "station": "",
            "qty": int(mo.fg_qty or 0),
            "state": inbound_state,
            "path": _mo_fg_path(mo, db),
        }
    )
    path = ""
    stuck_label = ""
    stuck_station = ""
    front_label, front_path, front_station = _resolve_stuck_vs_pick(
        mo=mo, mat_ok=mat_ok, stuck=stuck, purchase_no=purchase_no, db=db
    )
    if front_label:
        stuck_label, path, stuck_station = front_label, front_path, front_station
    elif inbound_state == "current":
        path = _mo_fg_path(mo, db)
        stuck_label = "可入库"
    else:
        ship_path, ship_label = _ship_stuck(db, mo)
        if ship_path:
            path = ship_path
            stuck_label = ship_label
    return {
        "purchase_no": purchase_no,
        "stuck_label": stuck_label,
        "stuck_station": stuck_station,
        "path": path,
        "last_label": last["label"] if last else "",
        "ready_qty": ready if mat_ok else 0,
        "pick_satisfied_label": mat_lab if mat_ok else "",
        "steps": chain_steps,
    }


def _progress_from_w_route(
    db: Session,
    *,
    mo: ProductionOrder,
    purchase_no: str,
    model: str,
    route: dict,
    device_counts: dict[str, int],
) -> dict:
    """加工单绑定了 MRS route_steps 时：按 W 站顺序算卡点。"""
    from urllib.parse import quote

    from mrs_route_exec import (
        canonical_w,
        enabled_steps,
        legacy_aliases_for_w,
    )
    from process_scan_service import counts_by_purchase_model
    from sqlalchemy import func

    from models import ProcessScanRecord
    from engineering_service import normalize_code

    target = float(mo.qty or 0)
    w_steps = enabled_steps(route)
    # 扫码计数（含 W 与旧站别名）：一单多机型必须按料号分开，禁止整单数串到其它料号
    w_counts: dict[str, int] = {}
    pn = (purchase_no or "").strip()
    mk = normalize_code(model)
    if pn:
        rows2 = (
            db.query(
                ProcessScanRecord.station,
                ProcessScanRecord.model_code,
                func.count(ProcessScanRecord.id),
            )
            .filter(ProcessScanRecord.purchase_no == pn)
            .group_by(ProcessScanRecord.station, ProcessScanRecord.model_code)
            .all()
        )
        has_model_splits = any(normalize_code(mc) for _st, mc, _n in rows2)
        # 一单多料号：空 model_code 扫码不得摊到每一个料号行（否则进度全变成同一站）
        multi_mat = len(_purchase_distinct_materials(db, pn)) >= 2
        block_empty_model = bool(mk) and (has_model_splits or multi_mat)
        for st, mc, n in rows2:
            mc_n = normalize_code(mc)
            if mk:
                if mc_n and mc_n != mk:
                    continue
                if not mc_n and block_empty_model:
                    continue
            elif mc_n:
                # 加工单无机型：不计已拆到具体料号的扫码，避免串数
                continue
            from plant_station import to_plant_station

            plant = to_plant_station(st or "")
            if not plant:
                continue
            n_i = int(n or 0)
            w_counts[plant] = int(w_counts.get(plant, 0) or 0) + n_i
        # 本厂桶并入（仅本料号；有料号时绝不整单兜底）
        try:
            if mk:
                bucket = counts_by_purchase_model(db, [pn]).get((pn, mk)) or {}
            else:
                from process_scan_service import counts_by_purchase

                bucket = counts_by_purchase(db, [pn]).get(pn) or {}
            from plant_station import to_plant_station as _to_plant

            for st, n in (bucket or {}).items():
                plant = _to_plant(st)
                if plant:
                    w_counts[plant] = max(int(w_counts.get(plant, 0) or 0), int(n or 0))
        except Exception:
            pass

    # 成型人工确认：完成则按目标数满水位（不依赖扫码）
    if int(device_counts.get("prep", 0) or 0) > 0:
        w_counts["prep"] = max(int(w_counts.get("prep", 0) or 0), int(target) if target > 0 else 1)
    else:
        try:
            from station_manual_confirm_service import is_prep_done_for_line, resolve_line_key

            lk = resolve_line_key(db, purchase_no=purchase_no, model_code=model)
            if is_prep_done_for_line(
                db,
                line_key=lk,
                purchase_no=purchase_no,
                model_code=model,
                scan_prep_qty=int(w_counts.get("prep", 0) or 0),
            ):
                w_counts["prep"] = max(
                    int(w_counts.get("prep", 0) or 0),
                    int(target) if target > 0 else 1,
                )
        except Exception:
            pass

    # 设备合格并入对应本厂站
    device_map = {
        "smt": int(device_counts.get("aoi", 0) or 0),
        "pre_oven": int(device_counts.get("pre_oven", 0) or 0),
        "post_oven": int(device_counts.get("post_oven", 0) or 0),
        "ict": int(device_counts.get("ict", 0) or 0),
        "ate": int(device_counts.get("ate", 0) or 0),
    }
    for no, n in device_map.items():
        if n:
            w_counts[no] = max(int(w_counts.get(no, 0) or 0), n)

    from plant_station import plant_label, to_plant_station

    enabled = []
    for s in w_steps:
        no = to_plant_station(str(s.get("route_no") or "")) or str(s.get("route_no") or "")
        qty = int(w_counts.get(no, 0) or 0)
        # 设备桶兜底
        if no == "smt":
            qty = max(qty, int(device_counts.get("aoi", 0) or 0), int(device_counts.get("smt", 0) or 0))
        elif no == "pre_oven":
            qty = max(qty, int(device_counts.get("pre_oven", 0) or 0))
        elif no == "post_oven":
            qty = max(qty, int(device_counts.get("post_oven", 0) or 0))
        elif no == "ict":
            qty = max(qty, int(device_counts.get("ict", 0) or 0))
        elif no == "ate":
            qty = max(qty, int(device_counts.get("ate", 0) or 0))
        enabled.append(
            {
                "key": no,
                "label": s.get("route_name") or plant_label(no) or no,
                "qty": qty,
                "station": no,
                "gate": _station_gate(no),
            }
        )

    stuck = _pick_stuck_by_waterline(enabled, target)
    stuck_idx = next((i for i, s in enumerate(enabled) if s is stuck), -1)
    last = enabled[-1] if enabled else None
    ready = int(last["qty"]) if last else int(target)
    qn = quote(purchase_no or "")
    issued = float(mo.issued_sets or 0)
    mat_ok, mat_lab = _mo_pick_satisfied(db, mo)
    prod_started = any(float(s.get("qty") or 0) > 1e-6 for s in enabled)
    pick_current = False
    chain_steps = []
    if not mat_ok and mo.status not in ("fg_done", "closed") and not prod_started:
        chain_steps.append(
            {
                "label": _pick_front_label(mo),
                "station": "",
                "qty": 0,
                "state": "current",
                "path": _mo_pick_path(mo, db),
            }
        )
        pick_current = True
    elif mat_ok and issued <= 1e-6 and mo.status not in ("fg_done", "closed"):
        chain_steps.append(
            {
                "label": mat_lab or "线边已够",
                "station": "",
                "qty": int(target),
                "state": "done",
                "path": "",
            }
        )
    for i, step in enumerate(enabled):
        if mo.status in ("fg_done", "closed"):
            state = "done"
        elif pick_current:
            state = "wait"
        elif stuck_idx >= 0 and i == stuck_idx:
            state = "current"
        elif stuck_idx >= 0 and i < stuck_idx:
            state = "done"
        elif stuck_idx < 0:
            state = "done"
        elif float(step.get("qty") or 0) + 1e-6 >= target and target > 0:
            # 卡点之后仍可能有人工已确认等满量站，展示为完成（不改变卡点）
            state = "done"
        else:
            state = "wait"
        chain_steps.append(
            {
                "label": step["label"],
                "station": step["station"],
                "qty": step["qty"],
                "state": state,
                "path": _mo_station_path(mo, step["station"], purchase_no=purchase_no, db=db),
            }
        )
    if mo.status in ("fg_done", "closed"):
        inbound_state = "done"
    elif mat_ok and stuck_idx < 0 and not pick_current:
        inbound_state = "current"
    else:
        inbound_state = "wait"
    chain_steps.append(
        {
            "label": "入库",
            "station": "",
            "qty": int(mo.fg_qty or 0),
            "state": inbound_state,
            "path": _mo_fg_path(mo, db),
        }
    )
    path = ""
    stuck_label = ""
    stuck_station = ""
    front_label, front_path, front_station = _resolve_stuck_vs_pick(
        mo=mo, mat_ok=mat_ok, stuck=stuck, purchase_no=purchase_no, db=db
    )
    if front_label:
        stuck_label, path, stuck_station = front_label, front_path, front_station
    elif inbound_state == "current":
        path = _mo_fg_path(mo, db)
        stuck_label = "可入库"
    else:
        ship_path, ship_label = _ship_stuck(db, mo)
        if ship_path:
            path = ship_path
            stuck_label = ship_label
    return {
        "purchase_no": purchase_no,
        "stuck_label": stuck_label,
        "stuck_station": stuck_station,
        "path": path,
        "last_label": last["label"] if last else "",
        "ready_qty": ready if mat_ok else 0,
        "pick_satisfied_label": mat_lab if mat_ok else "",
        "steps": chain_steps,
    }


def progress_for_mo(
    db: Session,
    mo: ProductionOrder,
    *,
    count_maps: dict[str, dict] | None = None,
) -> dict:
    from mrs_route_exec import ensure_mo_route_steps, loads_route_steps

    purchase_no, model, category, customer_id = _order_context(db, mo)
    if count_maps is not None:
        counts = counts_for_line(purchase_no, model, count_maps)
    else:
        counts = _counts(db, purchase_no, model)

    # 有 MRS 路线快照（或可补默认）时走 W 进度
    route = loads_route_steps(getattr(mo, "route_steps", None))
    if not route or not route.get("steps"):
        # 在制单自动补默认路线，便于现场立刻按 W 看进度
        if mo.status in ("released", "issuing", "in_process", "qa"):
            route = ensure_mo_route_steps(mo)
    if route and route.get("steps"):
        return _progress_from_w_route(
            db,
            mo=mo,
            purchase_no=purchase_no,
            model=model,
            route=route,
            device_counts=counts,
        )

    gate = resolve_scan_gate_steps(
        db,
        model_code=model,
        customer_id=customer_id,
        so_id=getattr(mo, "source_so_id", None),
        so_no=purchase_no or getattr(mo, "source_so_no", "") or "",
    )
    steps = dict(gate.get("steps") or {})
    return _progress_from_parts(
        db,
        mo=mo,
        purchase_no=purchase_no,
        model=model,
        category=category,
        steps=steps,
        counts=counts,
    )


def stuck_index_for_purchases(
    db: Session,
    purchase_nos: list[str],
    *,
    count_maps: dict[str, dict] | None = None,
    limit: int = 120,
    snapshot_only: bool = False,
) -> dict[tuple[str, str], dict]:
    """(采购单号, 料号) → 卡在哪一道。

    Sprint-2：复用列表已拉的设备计数；跳过已结案 MO；未领料不扫机台；默认最多 120 张。
    snapshot_only=True：只读加工单落库 stuck_*，不现算（列表首屏用）。
    """
    from urllib.parse import quote

    from engineering_service import normalize_code

    pns = [p for p in {(p or "").strip() for p in purchase_nos} if p]
    if not pns:
        return {}
    so_rows = (
        db.query(ErpSalesOrder)
        .filter((ErpSalesOrder.so_no.in_(pns)) | (ErpSalesOrder.external_po_no.in_(pns)))
        .all()
    )
    so_by_id = {int(s.id): s for s in so_rows}
    so_ids = list(so_by_id.keys())
    q = db.query(ProductionOrder).filter(
        ~ProductionOrder.status.in_(["void", "draft", "fg_done", "closed"])
    )
    if so_ids:
        q = q.filter(
            (ProductionOrder.source_so_no.in_(pns)) | (ProductionOrder.source_so_id.in_(so_ids))
        )
    else:
        q = q.filter(ProductionOrder.source_so_no.in_(pns))
    # 已按采购单过滤：提高上限，避免一单多机型被截断；同料号多 MO 时只保留最新一张
    cap = max(80, min(max(int(limit or 120), len(pns) * 10), 2000))
    mos = q.order_by(ProductionOrder.id.desc()).limit(cap).all()
    if not mos:
        return {}

    # 首屏只读落库：不要顺带拉全量 AOI/工序 maps
    maps = count_maps
    if maps is None and not snapshot_only:
        maps = load_device_count_maps(db, pns)
    # 预取 SRM 行：采购单 → 客户，避免逐 MO 查
    srm_by_pn: dict[str, SrmOrder] = {}
    for row in (
        db.query(SrmOrder)
        .filter(SrmOrder.purchase_no.in_(pns))
        .order_by(SrmOrder.id.desc())
        .limit(500)
        .all()
    ):
        pn = (row.purchase_no or "").strip()
        if pn and pn not in srm_by_pn:
            srm_by_pn[pn] = row

    from stuck_snapshot_service import refresh_mo_stuck

    out: dict[tuple[str, str], dict] = {}
    dirty = False
    for mo in mos:
        so = so_by_id.get(int(mo.source_so_id or 0)) if mo.source_so_id else None
        so_no = (mo.source_so_no or "").strip()
        if not so and so_no:
            so = next((s for s in so_rows if (s.so_no or "") == so_no), None)
        ext_po = (so.external_po_no if so else "") or ""
        model = (mo.material_code or "").strip()
        hit = srm_by_pn.get(so_no) or srm_by_pn.get(ext_po)
        purchase_no = (hit.purchase_no if hit else "") or ext_po or so_no
        model_norm = normalize_code(model)
        key = (purchase_no, model_norm)
        # id 已倒序：同一 (订单,料号) 先到的是最新加工单，旧单不得覆盖
        if key in out:
            if so_no and (so_no, model_norm) not in out:
                out[(so_no, model_norm)] = out[key]
            continue

        from mo_fusion_service import enrich_stuck_slot

        # 优先读落库卡点；首屏 snapshot_only 绝不现算，避免列表 1～2s 卡死
        has_snap = bool((mo.stuck_label or "").strip()) and mo.stuck_updated_at is not None
        snap_lab = (mo.stuck_label or "").strip()
        mo_st = (mo.status or "").strip()
        # 旧快照「领料」但加工单已开工/生产中 → 强制重算，消掉进度/状态不同步
        desync = snap_lab in ("领料", "部分发") and mo_st in ("in_process", "qa", "issuing")
        if desync and (not snapshot_only or maps is not None):
            slot = refresh_mo_stuck(db, mo, count_maps=maps) or enrich_stuck_slot(
                mo, snap_lab, mo.stuck_path or "", station=mo.stuck_station or ""
            )
            dirty = True
        elif has_snap or snapshot_only:
            show_lab = snap_lab
            if desync and snap_lab == "领料":
                # 首屏无 maps：至少别用「领料」对着「生产中」
                show_lab = "部分发"
            slot = enrich_stuck_slot(
                mo,
                show_lab,
                mo.stuck_path or "",
                station=mo.stuck_station or "",
            )
        else:
            slot = refresh_mo_stuck(db, mo, count_maps=maps) or enrich_stuck_slot(
                mo, "", "", station=""
            )
            dirty = True
        out[key] = slot
        if so_no:
            out[(so_no, model_norm)] = slot
    if dirty:
        try:
            db.commit()
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
    return out


def progress_for_so(db: Session, so: ErpSalesOrder, model_code: str = "") -> dict:
    """无加工单时：按本料号已确认工序预览火车厢（对齐 456：工程定线后即可看工序）。

    多料号必须带 model_code，禁止用整单 eng_process 并集当预览真理。
    过板数为设备/扫码已产生的数；未下达加工单前不做「当前领料」卡点，整条为待执行预览。
    """
    from models import ErpSalesOrderLine
    from mrs_route_exec import enabled_steps, station_label
    from so_eng_process_service import parse_so_mrs_route, parse_so_mrs_route_for_material

    purchase_no = (getattr(so, "external_po_no", None) or so.so_no or "").strip()
    model = (model_code or "").strip()
    route = None
    if model:
        route = parse_so_mrs_route_for_material(db, so, model) or {}
    else:
        line_count = (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.so_id == int(so.id))
            .count()
        )
        if line_count <= 1:
            route = parse_so_mrs_route(so) or {}
            if not model:
                ln0 = (
                    db.query(ErpSalesOrderLine)
                    .filter(ErpSalesOrderLine.so_id == int(so.id))
                    .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
                    .first()
                )
                model = (getattr(ln0, "material_code", None) or "").strip() if ln0 else ""
        else:
            # 多料号无料号上下文：用首个已定工序的料号预览，仍不回落整单并集
            for ln in (
                db.query(ErpSalesOrderLine)
                .filter(ErpSalesOrderLine.so_id == int(so.id))
                .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
                .all()
            ):
                code = (ln.material_code or "").strip()
                if not code:
                    continue
                hit = parse_so_mrs_route_for_material(db, so, code)
                if hit and enabled_steps(hit):
                    route = hit
                    model = code
                    break
            route = route or {}

    w_steps = enabled_steps(route)
    if not w_steps:
        return {
            "purchase_no": purchase_no,
            "stuck_label": "",
            "path": "",
            "steps": [],
        }

    counts = _counts(db, purchase_no, model) if purchase_no else {}
    device_map = {
        "W07": int(counts.get("aoi", 0) or 0),
        "W05": int(counts.get("pre_oven", 0) or 0),
        "W13": int(counts.get("ict", 0) or 0),
        "W16": int(counts.get("ate", 0) or 0),
    }

    so_q = quote(purchase_no or so.so_no or "")
    so_part = f"so_id={int(so.id)}"
    line_bind = f"&model={quote(model)}" if model else ""
    # 无加工单预览：尽量带销售行数量/行键，避免扫码页订单数反推错误
    try:
        from engineering_service import normalize_code

        mk = normalize_code(model)
        srm_rows = (
            db.query(SrmOrder).filter(SrmOrder.purchase_no == (purchase_no or "").strip()).all()
        )
        hit = None
        if mk:
            for r in srm_rows:
                if normalize_code(r.product_goods_no or "") == mk:
                    hit = r
                    break
        hit = hit or (srm_rows[0] if len(srm_rows) == 1 else None)
        if hit is not None:
            bq = float(hit.batch_pur_qty or 0)
            if bq > 1e-9:
                qn = str(int(round(bq))) if abs(bq - round(bq)) < 1e-6 else str(bq)
                line_bind += f"&qty={quote(qn)}&batch_pur_qty={quote(qn)}"
            lk = (hit.line_key or "").strip()
            if lk:
                line_bind += f"&line_key={quote(lk)}"
    except Exception:
        pass
    chain_steps: list[dict] = [
        {
            "label": "领料",
            "station": "",
            "qty": 0,
            "state": "wait",
            "path": f"/planning/pmc-schedule?{so_part}&q={so_q}",
        }
    ]
    for s in w_steps:
        no = (s.get("route_no") or "").upper()
        if not no:
            continue
        qty = int(device_map.get(no, 0) or 0)
        name = (s.get("route_name") or "").strip() or station_label(no) or no
        chain_steps.append(
            {
                "label": name,
                "station": no,
                "qty": qty,
                "state": "wait",
                "path": f"/production/stations?station={quote(no)}&{so_part}&q={so_q}{line_bind}",
            }
        )
    chain_steps.append(
        {
            "label": "入库",
            "station": "",
            "qty": 0,
            "state": "wait",
            "path": f"/production/fg-receipt?{so_part}&q={so_q}",
        }
    )
    return {
        "purchase_no": purchase_no,
        "stuck_label": "待齐套/排产计划",
        "path": f"/planning/mc-kitting?{so_part}&q={so_q}",
        "steps": chain_steps,
    }


def chain_for_query(db: Session, text: str, model_code: str = "") -> dict:
    """按订单号或加工单号给出已勾工序，标出当前这一道。

    有加工单：走 MO.route_steps（与 456 执行态一致）。
    无加工单但工程已定 MRS：回退销售单工程路线预览，避免展开空白。
    model_code：一单多料号时按料号定位加工单，避免展开行共用最新一张 MO 的进度。
    """
    from engineering_service import normalize_code

    key = (text or "").strip()
    want_model = normalize_code(model_code)
    if not key:
        return {"steps": []}
    so: ErpSalesOrder | None = None
    mo = db.query(ProductionOrder).filter(ProductionOrder.mo_no == key, ProductionOrder.status != "void").first()

    def _pick_mo(q):
        rows = q.order_by(ProductionOrder.id.desc()).all()
        if not rows:
            return None
        if want_model:
            for r in rows:
                if normalize_code(getattr(r, "material_code", None) or "") == want_model:
                    return r
        return rows[0]

    if not mo:
        mo = _pick_mo(
            db.query(ProductionOrder).filter(
                ProductionOrder.source_so_no == key,
                ~ProductionOrder.status.in_(["void", "draft"]),
            )
        )
    if not mo:
        so = (
            db.query(ErpSalesOrder)
            .filter((ErpSalesOrder.so_no == key) | (ErpSalesOrder.external_po_no == key))
            .first()
        )
        if so:
            mo = _pick_mo(
                db.query(ProductionOrder).filter(
                    ProductionOrder.source_so_id == so.id,
                    ~ProductionOrder.status.in_(["void", "draft"]),
                )
            )
            if not mo and so.so_no:
                mo = _pick_mo(
                    db.query(ProductionOrder).filter(
                        ProductionOrder.source_so_no == so.so_no,
                        ~ProductionOrder.status.in_(["void", "draft"]),
                    )
                )
    if mo:
        info = progress_for_mo(db, mo)
        return {
            "purchase_no": info.get("purchase_no") or key,
            "mo_no": mo.mo_no or "",
            "steps": info.get("steps") or [],
        }
    if so is None:
        so = (
            db.query(ErpSalesOrder)
            .filter((ErpSalesOrder.so_no == key) | (ErpSalesOrder.external_po_no == key))
            .first()
        )
    if so and bool(getattr(so, "eng_process_confirmed", False)):
        info = progress_for_so(db, so, model_code=model_code or "")
        return {
            "purchase_no": info.get("purchase_no") or key,
            "mo_no": "",
            "steps": info.get("steps") or [],
        }
    return {"purchase_no": key, "mo_no": "", "steps": []}


def assert_scan_inbound(db: Session, mo: ProductionOrder, add_qty: float) -> None:
    """成品入库数量闸：已领套数 / 末站合格，已入基准用已过账入库合计（与 post_fg 一致）。"""
    from production_service import _posted_fg_qty

    issued = float(mo.issued_sets or 0)
    already = float(_posted_fg_qty(db, int(mo.id)) or 0)
    nxt = round(already + float(add_qty or 0), 4)
    if issued + 1e-6 < nxt:
        raise ValueError(f"已领套数 {issued:g}，不能入到 {nxt:g}（已过账入库 {already:g}）")
    info = progress_for_mo(db, mo)
    ready = float(info["ready_qty"] or 0)
    if nxt <= ready + 1e-6:
        return
    if ready <= 1e-6 and info["stuck_label"]:
        raise ValueError(f"卡在{info['stuck_label']}，还没合格，不能入库")
    last = info["last_label"] or "最后一道"
    raise ValueError(f"{last}合格 {ready:g}，不能入到 {nxt:g}")
