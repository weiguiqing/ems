from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import false, func, or_, tuple_
from sqlalchemy.orm import Session

from database import get_db
from excel_export import build_orders_xlsx, export_content_disposition
from manual_order_service import create_manual_order, list_manual_customers
from models import AoiBoardResult, AteBoardResult, ErpSalesOrder, IctBoardResult, SrmOrder
from order_newness import NEW_ORDER_DAYS, is_new_order, new_order_date_from_str
from packing_service import get_scan_stats
from schemas import ManualOrderIn, OrderDeleteIn, OrderRemarkUpdate, SrmOrderOut, KittingOut
from ops_secrets import order_delete_password
from system_auth import AuthPrincipal, require_manual_order, require_order_delete, require_system_auth
from tooling_service import empty_tooling_summary, tooling_summaries_for_orders
from order_biz_kind import BIZ_KIND_LABELS

router = APIRouter(
    prefix="/api/orders",
    tags=["orders"],
    dependencies=[Depends(require_system_auth)],
)


def _require_order_delete_password(password: str) -> None:
    if (password or "").strip() != order_delete_password():
        raise HTTPException(status_code=403, detail="操作密码错误")


def _date_column(date_field: str = "purchase"):
    """列表日期筛选字段：purchase=下单日期，expect=交期。"""
    field = (date_field or "purchase").strip().lower()
    if field in ("expect", "expect_arrival", "arrival", "due"):
        return SrmOrder.expect_arrival_date
    return SrmOrder.purchase_date


def _norm_sql(col):
    """与 normalize_code 近似：去空格、转大写（料号匹配用）。"""
    return func.upper(func.replace(func.trim(col), " ", ""))


def _device_line_keys(db: Session, kind: str) -> tuple[list[tuple[str, str]], list[str]]:
    """预计算有测试数据的 (采购单, 料号) 与整单兜底采购单。

    与列表 _sum_po(po_fallback=True) 一致（精确采购单号，不含独立拆单后缀）：
    - 有料号拆分 → 只返回对得上的 (po, part)
    - 全无料号 → 该 po 进 fallback，各行都算有
    """
    from engineering_service import normalize_code

    model = {"ate": AteBoardResult, "ict": IctBoardResult, "aoi": AoiBoardResult}.get(kind)
    if model is None:
        return [], []
    part_col = model.part_no if kind == "ate" else model.model_code
    rows = (
        db.query(model.purchase_no, part_col)
        .filter(model.purchase_no.isnot(None), model.purchase_no != "")
        .distinct()
        .all()
    )
    by_po: dict[str, set[str]] = {}
    for pn, part in rows:
        key = (pn or "").strip()
        if not key:
            continue
        by_po.setdefault(key, set()).add(normalize_code(part))
    match_keys: list[tuple[str, str]] = []
    fallback_pos: list[str] = []
    for pn, parts in by_po.items():
        nonempty = {p for p in parts if p}
        if not nonempty:
            fallback_pos.append(pn)
        else:
            for p in nonempty:
                match_keys.append((pn, p))
    return match_keys, fallback_pos


def _device_line_has_qty(db: Session, kind: str):
    """本行（采购单+料号）有测试数量的 SQL 条件。"""
    match_keys, fallback_pos = _device_line_keys(db, kind)
    if not match_keys and not fallback_pos:
        return None  # 库内无此类数据
    clauses = []
    if fallback_pos:
        clauses.append(SrmOrder.purchase_no.in_(fallback_pos))
    if match_keys:
        clauses.append(
            tuple_(SrmOrder.purchase_no, _norm_sql(SrmOrder.product_goods_no)).in_(match_keys)
        )
    return or_(*clauses) if len(clauses) > 1 else clauses[0]


def _apply_filters(
    db: Session,
    q,
    keyword: str = "",
    completed: str = "all",
    srm_status: str = "",
    date_from: str = "",
    date_to: str = "",
    receive_filter: str = "all",
    customer_id: str = "",
    controlled: str = "all",
    new_only: bool = False,
    biz_kind: str = "processing",
    workorder_filter: str = "all",
    date_field: str = "purchase",
    device_data: str = "all",
):
    if customer_id:
        from config import expand_customer_ids_for_filter

        cids = expand_customer_ids_for_filter(customer_id)
        if len(cids) <= 1:
            q = q.filter(SrmOrder.customer_id == (cids[0] if cids else customer_id))
        else:
            q = q.filter(SrmOrder.customer_id.in_(cids))
    if biz_kind in ("processing", "expense"):
        q = q.filter(SrmOrder.biz_kind == biz_kind)
    if new_only:
        # 近 N 天下单：字符串日期 YYYY-MM-DD 可直接比较
        q = q.filter(
            SrmOrder.purchase_date.isnot(None),
            SrmOrder.purchase_date != "",
            SrmOrder.purchase_date >= new_order_date_from_str(),
        )
    if completed == "incomplete":
        q = q.filter(SrmOrder.is_completed.is_(False))
    elif completed == "completed":
        q = q.filter(SrmOrder.is_completed.is_(True))

    if srm_status:
        q = q.filter(SrmOrder.srm_status_name == srm_status)

    date_col = _date_column(date_field)
    if date_from:
        q = q.filter(date_col.isnot(None), date_col != "", date_col >= date_from)
    if date_to:
        q = q.filter(date_col.isnot(None), date_col != "", date_col <= date_to)

    if receive_filter == "unreceived":
        q = q.filter(SrmOrder.un_receive_qty > 0)
    elif receive_filter == "received":
        q = q.filter(SrmOrder.receive_qty > 0)
    elif receive_filter == "undelivered":
        q = q.filter(SrmOrder.delivery_qty <= 0)

    if workorder_filter == "missing":
        q = q.filter((SrmOrder.workorder_no.is_(None)) | (SrmOrder.workorder_no == ""))
    elif workorder_filter == "has":
        q = q.filter(SrmOrder.workorder_no.isnot(None), SrmOrder.workorder_no != "")

    # 测试数据：按本行（采购单+料号）是否有数量，与列表 W16/ICT/AOI 列一致
    dd = (device_data or "all").strip().lower()
    if dd in ("has_ate", "no_ate", "has_ict", "no_ict", "has_aoi", "no_aoi"):
        kind = dd.split("_", 1)[1]
        line_has = _device_line_has_qty(db, kind)
        if dd.startswith("has_"):
            if line_has is None:
                q = q.filter(false())  # 库内无数据 → 「有」为空
            else:
                q = q.filter(line_has)
        else:
            if line_has is not None:
                q = q.filter(~line_has)

    if controlled == "yes":
        from material_control_service import _order_has_control_exists

        exists_q = _order_has_control_exists(db, include_draft=True)
        q = q.filter((SrmOrder.is_controlled.is_(True)) | exists_q)
    elif controlled == "no":
        from material_control_service import _order_has_control_exists

        exists_q = _order_has_control_exists(db, include_draft=True)
        q = q.filter(SrmOrder.is_controlled.is_(False), ~exists_q)

    if keyword:
        like = f"%{keyword}%"
        q = q.filter(
            (SrmOrder.purchase_no.like(like))
            | (SrmOrder.workorder_no.like(like))
            | (SrmOrder.product_goods_no.like(like))
            | (SrmOrder.product_goods_name.like(like))
            | (SrmOrder.product_spec.like(like))
            | (SrmOrder.remark.like(like))
            | (SrmOrder.line_key.like(like))
        )
    return q


def _ensure_so_progress(db: Session, so_id: int | None) -> None:
    if not so_id or so_id <= 0:
        return
    try:
        from progress_bridge_service import ensure_progress_for_so

        ensure_progress_for_so(db, int(so_id))
        db.commit()
    except Exception:
        db.rollback()


def _prune_orphan_progress(db: Session) -> None:
    """列表入口顺带清扫过期 ems_so 投影（反审/改行残留）。"""
    try:
        from progress_bridge_service import prune_orphan_ems_so_progress

        n = prune_orphan_ems_so_progress(db, limit=3000)
        if n:
            db.commit()
    except Exception:
        db.rollback()


def _serialize_orders(
    orders: list[SrmOrder],
    db: Session,
    *,
    include_device_stats: bool = True,
    include_live_kit: bool | None = None,
) -> list[SrmOrderOut]:
    from config import get_engineering_customer_by_srm_id
    from engineering_service import batch_live_order_kit_summaries, normalize_code
    from material_control_service import control_summary_by_purchase_model
    from models import ProductionMasterPlan

    # 入库/发货数量始终带上（扫码展示依赖）；AOI/ICT/工序/工装可按需跳过以减轻列表高峰锁库
    # 齐套现算很重（按 BOM×全仓库存），首屏默认关闭，用订单存值；需要时 include_live_kit=true
    from datetime import date as _date

    from packing_service import shipped_qty_by_ship_date

    if include_live_kit is None:
        include_live_kit = bool(include_device_stats)

    stats_map = get_scan_stats(db, [o.line_key for o in orders])
    today_ship_map = shipped_qty_by_ship_date(
        db, [o.line_key for o in orders], ship_date=_date.today().isoformat()
    )
    ctrl_tree: dict = {}
    if include_device_stats:
        ctrl_tree = control_summary_by_purchase_model(db, [o.purchase_no for o in orders])

    live_kit_map: dict[str, dict] = {}
    if include_live_kit:
        try:
            live_kit_map = batch_live_order_kit_summaries(db, orders)
        except Exception:
            live_kit_map = {}
    pick_map: dict[str, dict] = {}
    if include_device_stats:
        try:
            from production_service import batch_pick_group_status

            pick_map = batch_pick_group_status(db, orders)
        except Exception:
            pick_map = {}

    purchase_nos = sorted({(o.purchase_no or "").strip() for o in orders if (o.purchase_no or "").strip()})
    aoi_map: dict[tuple[str, str], int] = {}
    pre_oven_map: dict[tuple[str, str], int] = {}
    ict_map: dict[tuple[str, str], int] = {}
    ate_map: dict[tuple[str, str], int] = {}
    process_map: dict[tuple[str, str], dict[str, int]] = {}
    stuck_index: dict = {}
    ict_by_line: dict[str, int] = {}
    if include_device_stats and purchase_nos:
        from board_progress import load_device_count_maps, stuck_index_for_purchases
        from device_board_archive import ict_counts_by_print_range_for_lines

        # Sprint-2：设备计数只拉一次，卡点复用同一份 maps（不再 300× progress_for_mo）
        count_maps = load_device_count_maps(db, purchase_nos)
        aoi_map = count_maps.get("aoi") or {}
        pre_oven_map = count_maps.get("pre_oven") or {}
        ict_map = count_maps.get("ict") or {}
        ate_map = count_maps.get("ate") or {}
        process_map = count_maps.get("process") or {}
        try:
            ict_by_line = ict_counts_by_print_range_for_lines(db, orders) or {}
        except Exception:
            ict_by_line = {}
        # 一单多机型：limit 要盖住本页所有采购单下的加工单，避免机型进度被截断/串挂
        stuck_index = stuck_index_for_purchases(
            db,
            purchase_nos,
            count_maps=count_maps,
            limit=max(80, min(max(len(orders) * 4, len(purchase_nos) * 10), 2000)),
        )

    # 计划状态：按 line_key 是否已在「生产主计划」
    line_keys = [o.line_key for o in orders if (o.line_key or "").strip()]
    in_plan_keys: set[str] = set()
    if line_keys:
        planned_rows = (
            db.query(ProductionMasterPlan.line_key)
            .filter(
                ProductionMasterPlan.line_key.in_(line_keys),
                ProductionMasterPlan.line_key.isnot(None),
                ProductionMasterPlan.line_key != "",
            )
            .distinct()
            .all()
        )
        in_plan_keys = {(r[0] or "").strip() for r in planned_rows if (r[0] or "").strip()}

    eng_cache: dict[str, Optional[dict]] = {}
    tooling_pairs: list[tuple[Optional[str], Optional[str]]] = []
    order_ics: list[Optional[str]] = []
    for order in orders:
        cid = order.customer_id or ""
        if cid not in eng_cache:
            eng_cache[cid] = get_engineering_customer_by_srm_id(cid)
        eng = eng_cache[cid]
        ic = eng.get("internal_code") if eng else None
        order_ics.append(ic)
        if include_device_stats:
            tooling_pairs.append((ic, order.product_goods_no))
    tooling_map = tooling_summaries_for_orders(db, tooling_pairs) if include_device_stats else {}
    empty_tooling = empty_tooling_summary()

    # 生产进度齐套列：so_id + MC 齐套/锁帐（不重算 BOM）
    so_id_by_line: dict[str, int] = {}
    so_ids_needed: list[int] = []
    purchase_keys = sorted({(o.purchase_no or "").strip() for o in orders if (o.purchase_no or "").strip()})
    so_by_po: dict[str, int] = {}
    so_rows_for_fuzzy: list = []
    if purchase_keys:
        try:
            from models import ErpSalesOrder

            so_rows_for_fuzzy = (
                db.query(ErpSalesOrder)
                .filter(
                    (ErpSalesOrder.external_po_no.in_(purchase_keys))
                    | (ErpSalesOrder.so_no.in_(purchase_keys))
                )
                .all()
            )
            for so in so_rows_for_fuzzy:
                for key in ((so.external_po_no or "").strip(), (so.so_no or "").strip()):
                    if key and key not in so_by_po:
                        so_by_po[key] = int(so.id)
            # 精确没命中时：采购单号与 SO 号互相包含（与前端 resolveSoId 一致）
            unresolved = [k for k in purchase_keys if k not in so_by_po]
            if unresolved:
                from sqlalchemy import or_

                like_filters = []
                for k in unresolved[:80]:
                    like_filters.append(ErpSalesOrder.so_no.contains(k))
                    like_filters.append(ErpSalesOrder.external_po_no.contains(k))
                    if len(k) >= 4:
                        like_filters.append(ErpSalesOrder.so_no.like(f"%{k}%"))
                extra = (
                    db.query(ErpSalesOrder).filter(or_(*like_filters)).limit(200).all()
                    if like_filters
                    else []
                )
                seen_ids = {int(s.id) for s in so_rows_for_fuzzy}
                for so in extra:
                    if int(so.id) not in seen_ids:
                        so_rows_for_fuzzy.append(so)
                        seen_ids.add(int(so.id))
                for pn in unresolved:
                    if pn in so_by_po:
                        continue
                    for so in so_rows_for_fuzzy:
                        sn = (so.so_no or "").strip()
                        po = (so.external_po_no or "").strip()
                        if sn and (pn == sn or pn in sn or sn in pn):
                            so_by_po[pn] = int(so.id)
                            break
                        if po and (pn == po or pn in po or po in pn):
                            so_by_po[pn] = int(so.id)
                            break
        except Exception:
            so_by_po = {}
    for order in orders:
        sid = 0
        lk = (order.line_key or "").strip()
        if lk.startswith("ems_so|"):
            try:
                sid = int(lk.split("|")[1] or 0)
            except Exception:
                sid = 0
        if sid <= 0:
            sid = int(so_by_po.get((order.purchase_no or "").strip()) or 0)
        if sid > 0:
            so_id_by_line[order.line_key] = sid
            so_ids_needed.append(sid)
    # 按销售订单行回写齐套/锁料列（同单不同机型互不影响）
    mc_kit_by_line: dict[int, dict] = {}
    if so_ids_needed:
        try:
            from mc_kitting_lock import mc_kit_column_status_by_line

            mc_kit_by_line = mc_kit_column_status_by_line(db, so_ids_needed)
        except Exception:
            mc_kit_by_line = {}

    result = []
    for order, ic in zip(orders, order_ics):
        stats = stats_map.get(order.line_key, {"pending": 0, "awaiting": 0, "shipped": 0})
        payload = SrmOrderOut.model_validate(order)
        # 客户代码：工程档案 internal_code 优先，否则从 customer_id（如 ems:A139）截取
        code = (ic or "").strip().upper()
        if not code:
            raw_cid = (order.customer_id or "").strip()
            if ":" in raw_cid:
                code = raw_cid.split(":", 1)[-1].strip().upper()
            else:
                code = raw_cid.upper()
        payload.customer_code = code
        pending = int(stats.get("pending", 0) or 0)
        awaiting = int(stats.get("awaiting", 0) or 0)
        shipped = int(stats.get("shipped", 0) or 0)
        payload.pending_ship_qty = pending
        payload.shipped_local_qty = shipped
        payload.shipped_today_qty = int(today_ship_map.get(order.line_key, 0) or 0)
        payload.awaiting_ship_qty = awaiting
        # 未入库 = 未收 − 入库（入库=pending+awaiting+shipped）；已结案未收按 0
        inbound = pending + awaiting + shipped
        un_recv = 0.0 if order.is_completed else float(order.un_receive_qty or 0)
        payload.stock_balance_qty = int(round(un_recv - inbound))
        pn_key = (order.purchase_no or "").strip()
        model_norm = normalize_code(order.product_goods_no)
        line_key = (pn_key, model_norm)
        ps = process_map.get(line_key) or {}
        # AOI/ICT：必须按机型挂靠，一单多机型不可整单摊到每一行
        from board_progress import _sum_po

        # AOI/ICT：机型对得上按机型；对不上则按工单号整单挂（避免采集机型解析偏差导致进度空白）
        payload.aoi_test_qty = int(_sum_po(aoi_map, pn_key, model_norm, po_fallback=True) or 0) + int(
            ps.get("smt") or 0
        )
        payload.pre_oven_aoi_qty = int(
            _sum_po(pre_oven_map, pn_key, model_norm, po_fallback=True) or 0
        ) + int(ps.get("pre_oven") or 0)
        # ICT：有条码打印区间时按行拆分（同单同料号 2000/1500 各挂各的）；否则回退原逻辑
        lk = (order.line_key or "").strip()
        if lk and lk in ict_by_line:
            payload.ict_test_qty = int(ict_by_line.get(lk) or 0) + int(ps.get("ict") or 0)
        else:
            payload.ict_test_qty = int(
                _sum_po(ict_map, pn_key, model_norm, po_fallback=True) or 0
            ) + int(ps.get("ict") or 0)
        payload.ate_test_qty = int(_sum_po(ate_map, pn_key, model_norm, po_fallback=True) or 0) + int(
            ps.get("ate") or 0
        )
        payload.plugin_qty = int(ps.get("plugin") or 0)
        payload.post_solder_qty = int(ps.get("post_solder") or 0)
        payload.coating_qty = int(ps.get("coating") or 0)
        payload.prep_qty = int(ps.get("prep") or 0)
        payload.burn_qty = int(ps.get("burn") or 0)
        payload.assy_qty = int(ps.get("assy") or 0)
        payload.assy_fct_qty = int(ps.get("assy_fct") or 0)
        stuck = stuck_index.get((pn_key, model_norm)) or {}
        payload.stuck_label = stuck.get("label") or ""
        payload.stuck_path = stuck.get("path") or ""
        payload.stuck_station = stuck.get("station") or ""
        payload.mo_id = stuck.get("mo_id")
        payload.mo_no = stuck.get("mo_no") or ""
        payload.mo_issued_sets = float(stuck.get("issued_sets") or 0)
        payload.mo_fg_qty = float(stuck.get("fg_qty") or 0)
        payload.mo_qty = float(stuck.get("mo_qty") or 0)
        pn = pn_key
        info = (ctrl_tree.get(pn) or {}).get(model_norm) or {}
        payload.control_nos = info.get("active_nos") or []
        payload.control_draft_nos = info.get("draft_nos") or []
        # 以机型命中为准（避免同 PO 其它机型被整单打标）
        payload.is_controlled = bool(payload.control_nos)
        payload.has_control = bool(payload.control_nos or payload.control_draft_nos)
        # 齐套：BOM×库存现算（只读）；失败时回退订单存值
        live = live_kit_map.get(order.line_key) or {}
        if live:
            payload.material_status = live.get("material_status") or order.material_status
            payload.collected_sets_qty = float(live.get("collected_sets_qty") or 0)
            payload.customer_kit_status = live.get("customer_kit_status") or "na"
            payload.customer_kit_status_label = live.get("customer_kit_status_label") or "—"
        else:
            from customer_kitting import CUSTOMER_KIT_LABELS, compute_customer_kit_status

            material_status = order.material_status
            payload.material_status = material_status
            order_qty = order.batch_pur_qty or order.output_qty or 0
            kit_status = compute_customer_kit_status(
                order.collected_sets_qty,
                order_qty,
                order.customer_id,
                material_status,
                delivery_qty=getattr(order, "delivery_qty", None),
                un_delivery_qty=getattr(order, "un_delivery_qty", None),
                receive_qty=getattr(order, "receive_qty", None),
                is_completed=bool(getattr(order, "is_completed", False)),
            )
            payload.customer_kit_status = kit_status
            payload.customer_kit_status_label = CUSTOMER_KIT_LABELS.get(kit_status, "—")
        picks = pick_map.get(order.line_key) or {}
        payload.pick_smt = picks.get("pick_smt") or ""
        payload.pick_smt_label = picks.get("pick_smt_label") or ""
        payload.pick_dip = picks.get("pick_dip") or ""
        payload.pick_dip_label = picks.get("pick_dip_label") or ""
        payload.pick_assy = picks.get("pick_assy") or ""
        payload.pick_assy_label = picks.get("pick_assy_label") or ""
        if ic and order.product_goods_no:
            tooling = tooling_map.get(
                ((ic or "").strip().upper(), normalize_code(order.product_goods_no)),
                empty_tooling,
            )
        else:
            tooling = empty_tooling
        payload.tooling_registered_count = tooling["tooling_registered_count"]
        payload.tooling_complete = tooling["tooling_complete"]
        payload.tooling_status = tooling["tooling_status"]
        payload.tooling_status_label = tooling["tooling_status_label"]
        payload.is_new_order = is_new_order(order.purchase_date)
        kind = (getattr(order, "biz_kind", None) or "processing").strip() or "processing"
        payload.biz_kind = kind
        payload.biz_kind_label = BIZ_KIND_LABELS.get(kind, kind)
        in_plan = (order.line_key or "").strip() in in_plan_keys
        payload.in_plan = in_plan
        payload.plan_status = "done" if in_plan else "pending"
        payload.plan_status_label = "已转计划" if in_plan else "待转计划"
        sid = so_id_by_line.get(order.line_key) or 0
        payload.so_id = sid or None
        so_line_id = 0
        lk = (order.line_key or "").strip()
        if lk.startswith("ems_so|"):
            parts = lk.split("|")
            if len(parts) >= 3:
                try:
                    so_line_id = int(parts[2] or 0)
                except Exception:
                    so_line_id = 0
        mk = mc_kit_by_line.get(so_line_id) if so_line_id > 0 else {}
        mk = mk or {}
        payload.mc_kit_status = mk.get("mc_kit_status") or "pending"
        payload.mc_kit_status_label = mk.get("mc_kit_status_label") or "未运算"
        payload.material_lock_status = mk.get("material_lock_status") or "none"
        payload.material_lock_status_label = mk.get("material_lock_status_label") or "未锁"
        payload.material_lock_no = mk.get("material_lock_no") or ""
        result.append(payload)
    return result


@router.get("/new-orders")
def list_new_orders(
    limit: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
):
    """近 3 个自然日下单的订单（弹窗列表用）。"""
    date_from = new_order_date_from_str()
    q = (
        db.query(SrmOrder)
        .filter(
            SrmOrder.purchase_date.isnot(None),
            SrmOrder.purchase_date != "",
            SrmOrder.purchase_date >= date_from,
        )
        .order_by(SrmOrder.purchase_date.desc(), SrmOrder.id.desc())
    )
    total = q.count()
    rows = q.limit(limit).all()
    return {
        "days": NEW_ORDER_DAYS,
        "date_from": date_from,
        "count": total,
        "items": _serialize_orders(rows, db),
    }


@router.get("/status-options")
def get_status_options(customer_id: str = "", db: Session = Depends(get_db)):
    q = db.query(SrmOrder.srm_status_name, func.count(SrmOrder.id))
    if customer_id:
        from config import expand_customer_ids_for_filter

        cids = expand_customer_ids_for_filter(customer_id)
        if len(cids) <= 1:
            q = q.filter(SrmOrder.customer_id == (cids[0] if cids else customer_id))
        else:
            q = q.filter(SrmOrder.customer_id.in_(cids))
    rows = (
        q.filter(SrmOrder.srm_status_name.isnot(None), SrmOrder.srm_status_name != "")
        .group_by(SrmOrder.srm_status_name)
        .order_by(func.count(SrmOrder.id).desc())
        .all()
    )
    return [{"name": name, "count": count} for name, count in rows]


@router.get("/manual-customers")
def get_manual_customers(db: Session = Depends(get_db)):
    return list_manual_customers(db)


@router.get("/filter-customers")
def get_filter_customers(db: Session = Depends(get_db)):
    """生产进度客户下拉：来自进度板实际货主（含库管王回填的 ems:Axxx）。"""
    rows = (
        db.query(SrmOrder.customer_id, SrmOrder.customer_name, func.count(SrmOrder.id))
        .filter(SrmOrder.customer_id.isnot(None), SrmOrder.customer_id != "")
        .group_by(SrmOrder.customer_id, SrmOrder.customer_name)
        .order_by(func.count(SrmOrder.id).desc())
        .all()
    )
    merged: dict[str, dict] = {}
    for cid, cname, cnt in rows:
        key = (cid or "").strip()
        if not key:
            continue
        prev = merged.get(key)
        label = (cname or "").strip() or key
        if key.startswith("ems:") and label == key:
            label = key[4:] or key
        if not prev:
            merged[key] = {"id": key, "name": label, "count": int(cnt or 0)}
        else:
            prev["count"] = int(prev.get("count") or 0) + int(cnt or 0)
            if label and label != key and (prev.get("name") or "") in ("", key):
                prev["name"] = label
    items = sorted(merged.values(), key=lambda x: (-int(x.get("count") or 0), x.get("id") or ""))
    return [{"id": x["id"], "name": f'{x["name"]} ({x["count"]})', "count": x["count"]} for x in items]


@router.post("/manual", response_model=SrmOrderOut)
def create_manual_order_api(
    payload: ManualOrderIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_manual_order),
):
    try:
        order = create_manual_order(db, payload.model_dump())
        db.commit()
        db.refresh(order)
        return _serialize_orders([order], db)[0]
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/print-codes")
def api_order_print_codes(
    purchase_no: str = "",
    product_code: str = "",
    workorder_no: str = "",
    q: str = "",
    db: Session = Depends(get_db),
):
    from process_scan_service import order_print_codes

    return order_print_codes(
        db,
        purchase_no=purchase_no,
        product_code=product_code,
        workorder_no=workorder_no,
        q=q,
    )


@router.get("/{line_key}/kitting", response_model=KittingOut)
def get_order_kitting_detail(line_key: str, db: Session = Depends(get_db)):
    """订单齐套明细（BOM×库存现算，只读展示；不涉及扫码卡控）。"""
    from engineering_service import order_kitting

    try:
        result = order_kitting(db, line_key)
        db.commit()
        return result
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/{line_key}/remark", response_model=SrmOrderOut)
def update_order_remark(
    line_key: str,
    payload: OrderRemarkUpdate,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    order = db.query(SrmOrder).filter(SrmOrder.line_key == line_key).first()
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")
    text = (payload.remark or "").strip()
    order.remark = text or None
    db.commit()
    db.refresh(order)
    return _serialize_orders([order], db)[0]


@router.get("/hub-inbox")
def order_hub_inbox(
    limit: int = Query(40, ge=1, le=100),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """与我相关的订单下一步（只读聚合，不扫盘）。"""
    from order_hub_service import build_order_hub, role_matches_hint

    rows = (
        db.query(SrmOrder)
        .filter(SrmOrder.is_completed.is_(False))
        .order_by(SrmOrder.expect_arrival_date.asc(), SrmOrder.id.desc())
        .limit(min(120, limit * 3))
        .all()
    )
    if not rows:
        return {"items": [], "count": 0, "checked_at": datetime.utcnow().isoformat()}
    payloads = _serialize_orders(rows, db, include_device_stats=True)
    by_key = {p.line_key: p for p in payloads}
    purchase_nos = sorted({(o.purchase_no or "").strip() for o in rows if (o.purchase_no or "").strip()})
    so_by_po: dict[str, int] = {}
    if purchase_nos:
        for so in (
            db.query(ErpSalesOrder)
            .filter(
                (ErpSalesOrder.external_po_no.in_(purchase_nos))
                | (ErpSalesOrder.so_no.in_(purchase_nos))
            )
            .all()
        ):
            for key in ((so.external_po_no or "").strip(), (so.so_no or "").strip()):
                if key and key not in so_by_po:
                    so_by_po[key] = int(so.id)
    items = []
    for order in rows:
        payload = by_key.get(order.line_key)
        if not payload:
            continue
        try:
            hub = build_order_hub(db, order.line_key, payload)
        except Exception:
            continue
        ns = hub.get("next_step") or {}
        if not role_matches_hint(principal.role or "", principal.username or "", ns.get("role_hint") or ""):
            continue
        pn = (order.purchase_no or "").strip()
        items.append(
            {
                "line_key": order.line_key,
                "purchase_no": order.purchase_no,
                "product_goods_no": order.product_goods_no,
                "customer_name": order.customer_name,
                "expect_arrival_date": order.expect_arrival_date,
                "so_id": so_by_po.get(pn),
                "next_step": ns,
            }
        )
        if len(items) >= limit:
            break
    return {"items": items, "count": len(items), "checked_at": datetime.utcnow().isoformat()}


@router.get("/{line_key}/hub")
def order_hub(
    line_key: str,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """订单工作台只读聚合。"""
    from order_hub_service import build_order_hub

    order = db.query(SrmOrder).filter(SrmOrder.line_key == line_key).first()
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")
    payload = _serialize_orders([order], db, include_device_stats=True)[0]
    try:
        return build_order_hub(db, line_key, payload)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{line_key}/hub/bom-export")
def order_hub_bom_export(
    line_key: str,
    mount_type: str = Query("", max_length=16),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """工作台导出 BOM：mount_type 空=总BOM；SMT/DIP=仅筛选行。只读，不影响扫码。"""
    from order_hub_service import export_order_hub_bom

    _ = principal
    try:
        content, disposition = export_order_hub_bom(db, line_key, mount_type=mount_type or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": disposition},
    )


@router.post("/{line_key}/nudge")
def order_nudge(
    line_key: str,
    body: dict | None = None,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """单内催办（写审计日志，不影响扫码）。"""
    from ops_audit_service import write_audit
    from order_hub_service import list_nudges

    order = db.query(SrmOrder).filter(SrmOrder.line_key == line_key).first()
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")
    data = body or {}
    message = str(data.get("message") or "请尽快处理该订单下一步").strip()[:200]
    write_audit(
        db,
        action="order_nudge",
        actor=principal.display_name or principal.username or "",
        target_type="srm_order",
        target_id=line_key,
        detail={
            "message": message,
            "purchase_no": order.purchase_no,
            "product_goods_no": order.product_goods_no,
        },
    )
    db.commit()
    return {"ok": True, "nudges": list_nudges(db, line_key, limit=10)}


@router.post("/{line_key}/delete")
def delete_order(
    line_key: str,
    payload: OrderDeleteIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_order_delete),
):
    """删除在制订单（需操作密码）。先缓存单价再删除，与同步清理口径一致。"""
    _ = principal
    _require_order_delete_password(payload.password)
    order = db.query(SrmOrder).filter(SrmOrder.line_key == line_key).first()
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")
    purchase_no = order.purchase_no or ""
    product_goods_no = order.product_goods_no or ""
    try:
        from order_price_service import upsert_from_order

        upsert_from_order(db, order, source="manual_delete_keep_price")
        db.delete(order)
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"删除失败: {exc}") from exc
    return {
        "ok": True,
        "line_key": line_key,
        "purchase_no": purchase_no,
        "product_goods_no": product_goods_no,
        "message": "订单已删除",
    }


@router.post("/backfill-progress")
def api_backfill_progress(
    only_with_mo: bool = Query(False, description="仅回填已有对应加工单的销售行"),
    limit: int = Query(0, ge=0, le=100000, description="最多写入条数，0=不限"),
    fill_workorders: bool = Query(True, description="给无工单号的进度行按销售单号补主加工单号"),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """把已有销售订单（及已挂销售的加工单）更新进生产进度板。"""
    from progress_bridge_service import (
        backfill_progress_from_mos,
        backfill_progress_from_sales,
        fill_missing_workorder_nos,
        workorder_coverage_report,
    )

    try:
        sales = backfill_progress_from_sales(db, only_with_mo=only_with_mo, limit=limit)
        mos = backfill_progress_from_mos(db, only_linked=True)
        filled = (
            fill_missing_workorder_nos(db, only_incomplete=True)
            if fill_workorders
            else {"updated": 0, "skipped": True}
        )
        db.commit()
        coverage = workorder_coverage_report(db)
        return {
            "ok": True,
            "sales": sales,
            "mos": mos,
            "fill_workorders": filled,
            "coverage": coverage,
            "by": principal.username,
        }
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"回填失败: {exc}") from exc


@router.get("/workorder-coverage")
def api_workorder_coverage(
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    from progress_bridge_service import workorder_coverage_report

    return workorder_coverage_report(db)


@router.get("", response_model=list[SrmOrderOut])
def list_orders(
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=500),
    keyword: str = "",
    completed: str = Query("incomplete", pattern="^(all|incomplete|completed)$"),
    srm_status: str = "",
    date_from: str = "",
    date_to: str = "",
    date_field: str = Query("purchase", pattern="^(purchase|expect)$", description="日期字段：purchase下单/expect交期"),
    receive_filter: str = Query("all", pattern="^(all|unreceived|received|undelivered)$"),
    customer_id: str = "",
    controlled: str = Query("all", pattern="^(all|yes|no)$"),
    incomplete_only: bool = False,
    new_only: bool = False,
    biz_kind: str = Query("processing", pattern="^(all|processing|expense)$"),
    workorder_filter: str = Query("all", pattern="^(all|has|missing)$", description="工单号：全部/有/无"),
    device_data: str = Query(
        "all",
        pattern="^(all|has_ate|no_ate|has_ict|no_ict|has_aoi|no_aoi)$",
        description="测试数据：本行有/无 ATE、ICT、AOI（按采购单+料号，与列表数量一致）",
    ),
    so_id: Optional[int] = Query(None, description="销售订单 id：投影到一单到底并优先筛本单"),
    include_device_stats: bool = Query(
        True,
        description="是否附带 AOI/ICT/工序/工装汇总；静默刷新可关以减轻库压，不影响扫码接口",
    ),
    include_live_kit: Optional[bool] = Query(
        None,
        description="是否现算齐套；默认与 include_device_stats 一致。首屏建议 false",
    ),
    db: Session = Depends(get_db),
):
    if incomplete_only:
        completed = "incomplete"
    _prune_orphan_progress(db)
    if so_id and int(so_id) > 0:
        _ensure_so_progress(db, int(so_id))
    q = _apply_filters(
        db,
        db.query(SrmOrder),
        keyword,
        completed,
        srm_status,
        date_from,
        date_to,
        receive_filter,
        customer_id,
        controlled,
        new_only=new_only,
        biz_kind=biz_kind,
        workorder_filter=workorder_filter,
        date_field=date_field,
        device_data=device_data,
    )
    if so_id and int(so_id) > 0:
        prefix = f"ems_so|{int(so_id)}|"
        q = q.filter(SrmOrder.line_key.like(f"{prefix}%"))
    orders = (
        q.order_by(SrmOrder.purchase_date.desc(), SrmOrder.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return _serialize_orders(
        orders,
        db,
        include_device_stats=include_device_stats,
        include_live_kit=include_live_kit,
    )


@router.get("/count")
def count_orders(
    keyword: str = "",
    completed: str = Query("incomplete", pattern="^(all|incomplete|completed)$"),
    srm_status: str = "",
    date_from: str = "",
    date_to: str = "",
    date_field: str = Query("purchase", pattern="^(purchase|expect)$"),
    receive_filter: str = Query("all", pattern="^(all|unreceived|received|undelivered)$"),
    customer_id: str = "",
    controlled: str = Query("all", pattern="^(all|yes|no)$"),
    incomplete_only: bool = False,
    new_only: bool = False,
    biz_kind: str = Query("processing", pattern="^(all|processing|expense)$"),
    workorder_filter: str = Query("all", pattern="^(all|has|missing)$"),
    device_data: str = Query(
        "all",
        pattern="^(all|has_ate|no_ate|has_ict|no_ict|has_aoi|no_aoi)$",
    ),
    so_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
):
    if incomplete_only:
        completed = "incomplete"
    if so_id and int(so_id) > 0:
        _ensure_so_progress(db, int(so_id))
    q = _apply_filters(
        db,
        db.query(SrmOrder),
        keyword,
        completed,
        srm_status,
        date_from,
        date_to,
        receive_filter,
        customer_id,
        controlled,
        new_only=new_only,
        biz_kind=biz_kind,
        workorder_filter=workorder_filter,
        date_field=date_field,
        device_data=device_data,
    )
    if so_id and int(so_id) > 0:
        prefix = f"ems_so|{int(so_id)}|"
        q = q.filter(SrmOrder.line_key.like(f"{prefix}%"))
    return {"total": q.count()}


def _filter_params(
    keyword: str = "",
    completed: str = "all",
    srm_status: str = "",
    date_from: str = "",
    date_to: str = "",
    receive_filter: str = "all",
    customer_id: str = "",
    controlled: str = "all",
    incomplete_only: bool = False,
    new_only: bool = False,
    biz_kind: str = "processing",
    workorder_filter: str = "all",
    date_field: str = "purchase",
    device_data: str = "all",
):
    if incomplete_only:
        completed = "incomplete"
    return (
        keyword,
        completed,
        srm_status,
        date_from,
        date_to,
        receive_filter,
        customer_id,
        controlled,
        new_only,
        biz_kind,
        workorder_filter,
        date_field,
        device_data,
    )


@router.get("/export")
def export_orders(
    keyword: str = "",
    completed: str = Query("incomplete", pattern="^(all|incomplete|completed)$"),
    srm_status: str = "",
    date_from: str = "",
    date_to: str = "",
    date_field: str = Query("purchase", pattern="^(purchase|expect)$"),
    receive_filter: str = Query("all", pattern="^(all|unreceived|received|undelivered)$"),
    customer_id: str = "",
    controlled: str = Query("all", pattern="^(all|yes|no)$"),
    incomplete_only: bool = False,
    new_only: bool = False,
    biz_kind: str = Query("processing", pattern="^(all|processing|expense)$"),
    workorder_filter: str = Query("all", pattern="^(all|has|missing)$"),
    device_data: str = Query(
        "all",
        pattern="^(all|has_ate|no_ate|has_ict|no_ict|has_aoi|no_aoi)$",
    ),
    db: Session = Depends(get_db),
):
    (
        keyword,
        completed,
        srm_status,
        date_from,
        date_to,
        receive_filter,
        customer_id,
        controlled,
        new_only,
        biz_kind,
        workorder_filter,
        date_field,
        device_data,
    ) = _filter_params(
        keyword,
        completed,
        srm_status,
        date_from,
        date_to,
        receive_filter,
        customer_id,
        controlled,
        incomplete_only,
        new_only,
        biz_kind,
        workorder_filter,
        date_field,
        device_data,
    )
    q = _apply_filters(
        db,
        db.query(SrmOrder),
        keyword,
        completed,
        srm_status,
        date_from,
        date_to,
        receive_filter,
        customer_id,
        controlled,
        new_only=new_only,
        biz_kind=biz_kind,
        workorder_filter=workorder_filter,
        date_field=date_field,
        device_data=device_data,
    )
    orders = q.order_by(SrmOrder.purchase_date.desc(), SrmOrder.id.desc()).all()
    content = build_orders_xlsx(orders)
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": export_content_disposition()},
    )
