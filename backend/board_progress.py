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


def _pick_stuck_by_waterline(enabled: list[dict], target: float) -> dict | None:
    """按水位线取当前卡点：后面站已有过站时，前面未满站视为已过，避免误卡在首站。

    - 有过站：卡在「最远已开工且未满」的站；该站已满则卡下一道未满站
    - 全未开工：卡在第一道未满站（如 AOI）
    """
    if not enabled:
        return None
    tgt = float(target or 0)
    last_started = -1
    for i, s in enumerate(enabled):
        if float(s.get("qty") or 0) > 1e-6:
            last_started = i
    if last_started >= 0:
        cur = enabled[last_started]
        if float(cur.get("qty") or 0) + 1e-6 < tgt:
            return cur
        for s in enabled[last_started + 1 :]:
            if float(s.get("qty") or 0) + 1e-6 < tgt:
                return s
        return None
    return next((s for s in enabled if float(s.get("qty") or 0) + 1e-6 < tgt), None)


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
    ("prep", "预加工", "scan", "prep"),
    ("smt", "SMT-AOI", "aoi", "smt"),
    ("insert", "插件", "scan", "plugin"),
    ("pre_oven_aoi", "炉前AOI", "pre_oven", "pre_oven"),
    ("post_solder", "后焊", "scan", "post_solder"),
    ("test", "ICT", "scan_ict", "ict"),
    ("burn", "烧录", "scan", "burn"),
    ("ate", "ATE", "ate", "ate"),
    ("conformal", "三防", "scan", "coating"),
    ("assy", "组装", "scan", "assy"),
    ("assy_fct", "整机测试", "scan", "assy_fct"),
)

_SCAN_STATION = {
    "prep": "prep",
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
    if key == "post_solder":
        return bool(steps.get("post_solder") or steps.get("post_oven_label"))
    return bool(steps.get(key))


def _sum_po(
    counter: dict,
    purchase_no: str,
    model: str,
    *,
    po_fallback: bool = False,
) -> int:
    """按采购单 + 机型合计设备板数。

    只认精确采购单号。机台写入的「行号后缀」变体（如 PO80-xxx-4）须在
    counts_by_purchase_model 里先折叠到进度单号；已拆成独立销售单的
    ``母单-3`` 等不会再并进母单。
    - 进度行有机型：优先同机型
    - po_fallback=True：机型对不上时改挂整单合计（采集机型解析偏差时进度仍能显示）
    - 进度行无机型且无 fallback：只计同样无机型的采集
    """
    from engineering_service import normalize_code

    pn = (purchase_no or "").strip()
    if not pn or not counter:
        return 0
    mk = normalize_code(model)

    def _po_match(p: str) -> bool:
        return bool(p) and (p or "").strip() == pn

    def _sum_po_all() -> int:
        return sum(int(n or 0) for (p, _m), n in counter.items() if _po_match(p))

    if mk:
        n = sum(
            int(x or 0)
            for (p, m), x in counter.items()
            if _po_match(p) and (m or "") == mk
        )
        if n > 0:
            return n
        if po_fallback:
            # 该单已有按料号拆开的计数时，不再整单兜底（避免一单多机型两行同数）
            has_model_splits = any(
                _po_match(p) and (m or "").strip() for (p, m) in counter.keys()
            )
            if has_model_splits:
                return 0
            # 仅用整单合计键，避免 (pn,model)+(pn,"") 重复累加
            return int(counter.get((pn, ""), 0) or 0)
        return 0
    if po_fallback:
        return int(counter.get((pn, ""), 0) or 0) or _sum_po_all()
    return sum(
        int(n or 0)
        for (p, m), n in counter.items()
        if _po_match(p) and not (m or "").strip()
    )


def _merge_manual_scans(out: dict[str, int], bucket: dict[str, int]) -> None:
    """手工扫码并进测试机计数。smt 记到 aoi，其余同名工序相加，避免盖掉机台数量。"""
    onto = {"smt": "aoi", "pre_oven": "pre_oven", "ict": "ict", "ate": "ate"}
    for key, num in bucket.items():
        n = int(num or 0)
        dest = onto.get(key)
        if dest:
            out[dest] = int(out.get(dest) or 0) + n
        else:
            out[key] = n


def _counts(db: Session, purchase_no: str, model: str) -> dict[str, int]:
    maps = load_device_count_maps(db, [purchase_no])
    return counts_for_line(purchase_no, model, maps)


def load_device_count_maps(db: Session, purchase_nos: list[str]) -> dict[str, dict]:
    """一次拉齐列表/卡点共用的 AOI/ICT/炉前/ATE/工序扫码计数。"""
    from ate_sync import counts_by_purchase_model as ate_counts
    from device_board_archive import counts_by_purchase_model as device_counts
    from pre_oven_aoi_sync import counts_by_purchase_model as pre_oven_counts
    from process_scan_service import counts_by_purchase_model as scan_counts

    pns = [p for p in {(p or "").strip() for p in purchase_nos} if p]
    empty: dict[str, dict] = {
        "aoi": {},
        "ict": {},
        "pre_oven": {},
        "ate": {},
        "process": {},
    }
    if not pns:
        return empty
    out = {
        "aoi": device_counts(db, pns, kind="aoi") or {},
        "ict": device_counts(db, pns, kind="ict") or {},
        "pre_oven": {},
        "ate": {},
        "process": scan_counts(db, pns) or {},
    }
    try:
        out["pre_oven"] = pre_oven_counts(db, pns) or {}
    except Exception:
        out["pre_oven"] = {}
    try:
        out["ate"] = ate_counts(db, pns) or {}
    except Exception:
        out["ate"] = {}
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
    ate_map = maps.get("ate") or {}
    process_map = maps.get("process") or {}
    out = {
        "aoi": int(_sum_po(aoi_map, pn, mk, po_fallback=True) or 0),
        "ict": int(_sum_po(ict_map, pn, mk, po_fallback=True) or 0),
        "pre_oven": int(_sum_po(pre_map, pn, mk, po_fallback=True) or 0),
        "ate": int(_sum_po(ate_map, pn, mk, po_fallback=True) or 0),
    }
    # 工序扫码也按机型精确匹配，避免一单多机型串数
    bucket = process_map.get(line) or {}
    if bucket:
        _merge_manual_scans(out, bucket)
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

    - 已记领料套数 → 已领
    - 主仓无可发且本单线边已够计划 → 线边已够（勿再卡「领料」进 BOM 缺料窗）
    """
    if float(getattr(mo, "issued_sets", 0) or 0) > 1e-6:
        return True, "已领"
    st = (mo.status or "").strip()
    if st in ("fg_done", "closed", "void"):
        return True, "已领"
    try:
        from production_service import _bom_issue_lines

        _bom_issue_lines(db, mo, mount_group="")
        return False, "领料"
    except ValueError as e:
        msg = str(e or "")
        if "线边仓已够" in msg or "没有可领数量" in msg:
            return True, "线边已够"
        if "已领齐" in msg or "已发齐" in msg:
            return True, "已领齐"
        return False, "领料"
    except Exception:
        return False, "领料"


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

    parts = [f"mo_id={int(mo.id)}", f"q={quote(mo.mo_no or '')}"]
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


def _mo_station_path(mo: ProductionOrder, station: str, *, purchase_no: str = "") -> str:
    """工序卡点：station + 采购单号 + so_id。"""
    from urllib.parse import quote

    parts = [f"station={station}"]
    pn = (purchase_no or "").strip()
    if pn:
        parts.append(f"q={quote(pn)}")
    if mo.source_so_id:
        parts.append(f"so_id={int(mo.source_so_id)}")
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
        if kind == "scan":
            qty = int(counts.get(_SCAN_STATION[key], 0) or 0)
        elif kind == "scan_ict":
            qty = int(counts.get("ict", 0) or 0)
        else:
            qty = int(counts.get(kind, 0) or 0)
        enabled.append({"key": key, "label": label, "qty": qty, "station": station})
    stuck = _pick_stuck_by_waterline(enabled, target)
    stuck_idx = next((i for i, s in enumerate(enabled) if s is stuck), -1)
    last = enabled[-1] if enabled else None
    ready = int(last["qty"]) if last else int(target)
    from urllib.parse import quote

    qn = quote(purchase_no or "")
    issued = float(mo.issued_sets or 0)
    mat_ok, mat_lab = _mo_pick_satisfied(db, mo)
    pick_current = False
    chain_steps = []
    if not mat_ok and mo.status not in ("fg_done", "closed"):
        chain_steps.append(
            {
                "label": "领料",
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
        else:
            state = "wait"
        chain_steps.append(
            {
                "label": step["label"],
                "station": step["station"],
                "qty": step["qty"],
                "state": state,
                "path": _mo_station_path(mo, step["station"], purchase_no=purchase_no),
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
    if stuck and mat_ok:
        path = _mo_station_path(mo, stuck["station"], purchase_no=purchase_no)
        stuck_label = stuck["label"]
        stuck_station = stuck["station"]
    elif not mat_ok and mo.status not in ("fg_done", "closed"):
        path = _mo_pick_path(mo, db)
        stuck_label = "领料"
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
            w = canonical_w(st or "")
            if not w:
                continue
            w_counts[w.upper()] = int(w_counts.get(w.upper(), 0) or 0) + int(n or 0)
        # 旧站码桶并入（仅本料号；有料号时绝不整单兜底）
        try:
            if mk:
                bucket = counts_by_purchase_model(db, [pn]).get((pn, mk)) or {}
            else:
                from process_scan_service import counts_by_purchase

                bucket = counts_by_purchase(db, [pn]).get(pn) or {}
            for st, n in (bucket or {}).items():
                w = canonical_w(st)
                if str(w).upper().startswith("W"):
                    key = w.upper()
                    w_counts[key] = max(int(w_counts.get(key, 0) or 0), int(n or 0))
        except Exception:
            pass

    # 设备合格并入对应 W 站
    device_map = {
        "W07": int(device_counts.get("aoi", 0) or 0),
        "W05": int(device_counts.get("pre_oven", 0) or 0),
        "W13": int(device_counts.get("ict", 0) or 0),
        "W16": int(device_counts.get("ate", 0) or 0),
    }
    for no, n in device_map.items():
        if n:
            w_counts[no] = max(int(w_counts.get(no, 0) or 0), n)

    enabled = []
    for s in w_steps:
        no = (s.get("route_no") or "").upper()
        qty = int(w_counts.get(no, 0) or 0)
        # 别名旧站计数再取 max
        for alias in legacy_aliases_for_w(no):
            qty = max(qty, int(w_counts.get(canonical_w(alias).upper(), 0) or 0))
            qty = max(qty, int(device_counts.get(alias, 0) or 0))
        enabled.append(
            {
                "key": no,
                "label": s.get("route_name") or no,
                "qty": qty,
                "station": no,
            }
        )

    stuck = _pick_stuck_by_waterline(enabled, target)
    stuck_idx = next((i for i, s in enumerate(enabled) if s is stuck), -1)
    last = enabled[-1] if enabled else None
    ready = int(last["qty"]) if last else int(target)
    qn = quote(purchase_no or "")
    issued = float(mo.issued_sets or 0)
    mat_ok, mat_lab = _mo_pick_satisfied(db, mo)
    pick_current = False
    chain_steps = []
    if not mat_ok and mo.status not in ("fg_done", "closed"):
        chain_steps.append(
            {
                "label": "领料",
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
        else:
            state = "wait"
        chain_steps.append(
            {
                "label": step["label"],
                "station": step["station"],
                "qty": step["qty"],
                "state": state,
                "path": _mo_station_path(mo, step["station"], purchase_no=purchase_no),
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
    if stuck and mat_ok:
        path = _mo_station_path(mo, stuck["station"], purchase_no=purchase_no)
        stuck_label = stuck["label"]
        stuck_station = stuck["station"]
    elif not mat_ok and mo.status not in ("fg_done", "closed"):
        path = _mo_pick_path(mo, db)
        stuck_label = "领料"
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
) -> dict[tuple[str, str], dict]:
    """(采购单号, 料号) → 卡在哪一道。

    Sprint-2：复用列表已拉的设备计数；跳过已结案 MO；未领料不扫机台；默认最多 120 张。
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

    maps = count_maps if count_maps is not None else load_device_count_maps(db, pns)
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

    out: dict[tuple[str, str], dict] = {}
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

        station = ""
        mat_ok, mat_lab = _mo_pick_satisfied(db, mo)
        if not mat_ok:
            label, path = "领料", _mo_pick_path(mo, db)
        else:
            info = progress_for_mo(db, mo, count_maps=maps)
            if info.get("stuck_label"):
                label, path = info["stuck_label"], info.get("path") or ""
                station = info.get("stuck_station") or ""
            else:
                # 线边已够但工序未开工：进度指向首站，不再回领料
                label = info.get("pick_satisfied_label") or mat_lab or "线边已够"
                path = info.get("path") or _mo_fg_path(mo, db)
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
                        label, path = nxt.get("label") or label, nxt.get("path") or path
                        station = nxt.get("station") or ""
                if not path:
                    label, path = "可入库", _mo_fg_path(mo, db)

        slot = enrich_stuck_slot(mo, label, path, station=station)
        out[key] = slot
        if so_no:
            out[(so_no, model_norm)] = slot
    return out


def progress_for_so(db: Session, so: ErpSalesOrder) -> dict:
    """无加工单时：按销售单已确认的工程 MRS 路线预览火车厢（对齐 456：工程定线后即可看工序）。

    过板数为设备/扫码已产生的数；未下达加工单前不做「当前领料」卡点，整条为待执行预览。
    """
    from mrs_route_exec import enabled_steps, station_label
    from so_eng_process_service import parse_so_mrs_route

    purchase_no = (getattr(so, "external_po_no", None) or so.so_no or "").strip()
    route = parse_so_mrs_route(so) or {}
    w_steps = enabled_steps(route)
    if not w_steps:
        return {
            "purchase_no": purchase_no,
            "stuck_label": "",
            "path": "",
            "steps": [],
        }

    # 取首行料号做设备计数（与列表过板列同源）
    model = ""
    try:
        from models import ErpSalesOrderLine

        ln0 = (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.so_id == int(so.id))
            .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
            .first()
        )
        model = (getattr(ln0, "material_code", None) or "").strip() if ln0 else ""
    except Exception:
        model = ""
    counts = _counts(db, purchase_no, model) if purchase_no else {}
    device_map = {
        "W07": int(counts.get("aoi", 0) or 0),
        "W05": int(counts.get("pre_oven", 0) or 0),
        "W13": int(counts.get("ict", 0) or 0),
        "W16": int(counts.get("ate", 0) or 0),
    }

    so_q = quote(purchase_no or so.so_no or "")
    so_part = f"so_id={int(so.id)}"
    chain_steps: list[dict] = [
        {
            "label": "领料",
            "station": "",
            "qty": 0,
            "state": "wait",
            "path": f"/planning/production-plan?{so_part}&q={so_q}",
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
                "path": f"/production/stations?station={quote(no)}&{so_part}&q={so_q}",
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
        "stuck_label": "待齐套/生产计划",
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
        info = progress_for_so(db, so)
        return {
            "purchase_no": info.get("purchase_no") or key,
            "mo_no": "",
            "steps": info.get("steps") or [],
        }
    return {"purchase_no": key, "mo_no": "", "steps": []}


def assert_scan_inbound(db: Session, mo: ProductionOrder, add_qty: float) -> None:
    issued = float(mo.issued_sets or 0)
    already = float(mo.fg_qty or 0)
    nxt = round(already + float(add_qty or 0), 4)
    if issued + 1e-6 < nxt:
        raise ValueError(f"已领套数 {issued:g}，不能入到 {nxt:g}")
    info = progress_for_mo(db, mo)
    ready = float(info["ready_qty"] or 0)
    if nxt <= ready + 1e-6:
        return
    if ready <= 1e-6 and info["stuck_label"]:
        raise ValueError(f"卡在{info['stuck_label']}，还没合格，不能入库")
    last = info["last_label"] or "最后一道"
    raise ValueError(f"{last}合格 {ready:g}，不能入到 {nxt:g}")
