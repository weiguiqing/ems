from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import case, false, func, or_, tuple_
from sqlalchemy.orm import Session

from database import get_db
from excel_export import build_orders_xlsx, export_content_disposition
from manual_order_service import create_manual_order, list_manual_customers
from models import (
    AoiBoardResult,
    AteBoardResult,
    ErpSalesOrder,
    IctBoardResult,
    PostOvenAoiBoardResult,
    PreOvenAoiBoardResult,
    ProcessScanRecord,
    SrmOrder,
    StationManualConfirm,
)
from order_newness import NEW_ORDER_DAYS, is_new_order, new_order_date_from_str
from packing_service import get_scan_stats
from schemas import ManualOrderIn, OrderDeleteIn, OrderRemarkUpdate, SrmOrderOut, KittingOut
from ops_secrets import order_delete_password
from system_auth import AuthPrincipal, require_admin, require_manual_order, require_order_delete, require_system_auth

logger = logging.getLogger(__name__)

# 订单进度相关页：角色管理勾选「修改/审核」可确认成型，「反审核」可改回
_PREP_CONFIRM_PAGES = ("prd-order-track", "so-flow", "orders-list")


def _can_prep_confirm(principal: AuthPrincipal) -> bool:
    return any(principal.has_action(p, "edit", "audit") for p in _PREP_CONFIRM_PAGES)


def _can_prep_revert(principal: AuthPrincipal) -> bool:
    return any(principal.has_action(p, "unaudit") for p in _PREP_CONFIRM_PAGES)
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


def _orders_list_order_by():
    """全链路列表：按下单日期先后（早→晚），空日期置后。"""
    empty = or_(SrmOrder.purchase_date.is_(None), SrmOrder.purchase_date == "")
    return (
        case((empty, 1), else_=0).asc(),
        SrmOrder.purchase_date.asc(),
        SrmOrder.id.asc(),
    )


def _norm_sql(col):
    """与 normalize_code 近似：去空格、转大写（料号匹配用）。"""
    return func.upper(func.replace(func.trim(col), " ", ""))


def _norm_loose_sql(col):
    """与 normalize_loose 近似：去空格/下划线/横线后大写。"""
    return func.upper(
        func.replace(
            func.replace(func.replace(func.trim(col), " ", ""), "_", ""),
            "-",
            "",
        )
    )


def _device_line_keys(db: Session, kind: str) -> tuple[list[tuple[str, str]], list[str]]:
    """预计算有测试数据的 (采购单, 料号) 与整单兜底采购单。

    与列表 _sum_po(po_fallback=True) 对齐（精确采购单号，不含独立拆单后缀）：
    - 采集料号能对上进度行 → 只返回对得上的 (po, part)
    - 采集全无料号 → 该 po 进 fallback，各行都算有
    - 采集有料号但对不上任何进度料号 → 整单 fallback
      （例：ATE part=315401764，SRM 行只有 315401078，否则「有 ATE」筛不到）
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

    srm_by_po: dict[str, set[str]] = {}
    pns = list(by_po.keys())
    if pns:
        for pn, goods in (
            db.query(SrmOrder.purchase_no, SrmOrder.product_goods_no)
            .filter(SrmOrder.purchase_no.in_(pns))
            .all()
        ):
            key = (pn or "").strip()
            if not key:
                continue
            srm_by_po.setdefault(key, set()).add(normalize_code(goods))

    match_keys: list[tuple[str, str]] = []
    fallback_pos: list[str] = []
    for pn, parts in by_po.items():
        nonempty = {p for p in parts if p}
        if not nonempty:
            fallback_pos.append(pn)
            continue
        srm_parts = {p for p in srm_by_po.get(pn, set()) if p}
        hit = nonempty & srm_parts
        if hit:
            for p in hit:
                match_keys.append((pn, p))
        else:
            # 采集机型与进度料号两套码：整单算「有」，与列表 ATE 列回退一致
            fallback_pos.append(pn)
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
    workorder_filter: str = "has",
    date_field: str = "purchase",
    device_data: str = "all",
    purchase_no: str = "",
    model_code: str = "",
    batch_pur_qty: float | None = None,
    line_key: str = "",
):
    # 板码/打印认单：销售单 + 料号 +（可选）数量/行键精确锁定（优先于模糊 keyword）
    lk_exact = (line_key or "").strip()
    if lk_exact:
        q = q.filter(SrmOrder.line_key == lk_exact)
    pn_exact = (purchase_no or "").strip()
    if pn_exact and not lk_exact:
        q = q.filter(func.upper(func.trim(SrmOrder.purchase_no)) == pn_exact.upper())
    mc_exact = (model_code or "").strip()
    if mc_exact and not lk_exact:
        mc_key = _progress_model_key(mc_exact)
        if mc_key:
            q = q.filter(_norm_loose_sql(SrmOrder.product_goods_no) == mc_key)
    if batch_pur_qty is not None and float(batch_pur_qty) > 1e-9 and not lk_exact:
        bq = float(batch_pur_qty)
        q = q.filter(
            SrmOrder.batch_pur_qty >= bq - 1e-6,
            SrmOrder.batch_pur_qty <= bq + 1e-6,
        )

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

    # 已结案行常无加工单号；若仍强制「已下达」会整表空，选已结案时忽略 has
    wo = (workorder_filter or "").strip()
    if completed == "completed" and wo == "has":
        wo = "all"
    if wo == "missing":
        q = q.filter((SrmOrder.workorder_no.is_(None)) | (SrmOrder.workorder_no == ""))
    elif wo == "has":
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

    kw = (keyword or "").strip()
    if kw:
        # 模糊：前后任意；ilike 兼容 PG 大小写；并命中关联销售单号
        like = f"%{kw}%"
        clauses = [
            SrmOrder.purchase_no.ilike(like),
            SrmOrder.workorder_no.ilike(like),
            SrmOrder.product_goods_no.ilike(like),
            SrmOrder.product_goods_name.ilike(like),
            SrmOrder.product_spec.ilike(like),
            SrmOrder.remark.ilike(like),
            SrmOrder.line_key.ilike(like),
        ]
        try:
            so_hit = (
                db.query(ErpSalesOrder.id, ErpSalesOrder.so_no, ErpSalesOrder.external_po_no)
                .filter(
                    or_(
                        ErpSalesOrder.so_no.ilike(like),
                        ErpSalesOrder.external_po_no.ilike(like),
                    )
                )
                .limit(300)
                .all()
            )
            so_ids: list[int] = []
            so_nos: list[str] = []
            for sid, so_no, po in so_hit:
                if sid:
                    so_ids.append(int(sid))
                for v in ((so_no or "").strip(), (po or "").strip()):
                    if v:
                        so_nos.append(v)
            if so_ids:
                # ems_so|{id}|… 行
                for sid in so_ids[:80]:
                    clauses.append(SrmOrder.line_key.ilike(f"ems_so|{sid}|%"))
                    clauses.append(SrmOrder.line_key.ilike(f"%|{sid}|%"))
            if so_nos:
                uniq = list(dict.fromkeys(so_nos))[:120]
                clauses.append(SrmOrder.purchase_no.in_(uniq))
        except Exception:
            pass
        q = q.filter(or_(*clauses))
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
    lean: bool = False,
) -> list[SrmOrderOut]:
    from config import get_engineering_customer_by_srm_id
    from engineering_service import batch_live_order_kit_summaries, normalize_code
    from material_control_service import control_summary_by_purchase_model
    from models import ProductionMasterPlan

    # 入库/发货数量始终带上（扫码展示依赖）；AOI/ICT/工序/工装可按需跳过以减轻列表高峰锁库
    # 齐套现算很重（按 BOM×全仓库存），首屏默认关闭，用订单存值；需要时 include_live_kit=true
    # lean=True：物料进度等只需要 pick/kit/lock，跳过扫码/卡点/计划等重查询
    from datetime import date as _date

    from packing_service import batch_pack_order_categories, shipped_qty_by_ship_date

    if include_live_kit is None:
        include_live_kit = bool(include_device_stats) and not lean

    stats_map: dict = {}
    today_ship_map: dict = {}
    pack_cat_map: dict[str, str] = {}
    if not lean:
        stats_map = get_scan_stats(db, [o.line_key for o in orders])
        today_ship_map = shipped_qty_by_ship_date(
            db, [o.line_key for o in orders], ship_date=_date.today().isoformat()
        )
        try:
            pack_cat_map = batch_pack_order_categories(db, orders)
        except Exception:
            pack_cat_map = {}
    ctrl_tree: dict = {}
    if include_device_stats and not lean:
        ctrl_tree = control_summary_by_purchase_model(db, [o.purchase_no for o in orders])

    live_kit_map: dict[str, dict] = {}
    if include_live_kit:
        try:
            live_kit_map = batch_live_order_kit_summaries(db, orders)
        except Exception:
            live_kit_map = {}
    # 发料/领用列：物料进度/订单进度需要；lean 汇总（今日生产）跳过
    pick_map: dict[str, dict] = {}
    if not lean:
        try:
            from production_service import batch_pick_group_status

            pick_map = batch_pick_group_status(db, orders)
        except Exception:
            pick_map = {}

    purchase_nos = sorted({(o.purchase_no or "").strip() for o in orders if (o.purchase_no or "").strip()})
    aoi_map: dict[tuple[str, str], int] = {}
    aoi_t_map: dict[tuple[str, str], int] = {}
    aoi_b_map: dict[tuple[str, str], int] = {}
    pre_oven_map: dict[tuple[str, str], int] = {}
    post_oven_map: dict[tuple[str, str], int] = {}
    ict_map: dict[tuple[str, str], int] = {}
    ate_map: dict[tuple[str, str], int] = {}
    assy_fct_map: dict[tuple[str, str], int] = {}
    assy_aging_map: dict[tuple[str, str], int] = {}
    process_map: dict[tuple[str, str], dict[str, int]] = {}
    process_extra: dict[tuple[str, str], dict[str, int]] = {}
    stuck_index: dict = {}
    ict_by_line: dict[str, int] = {}
    process_by_line: dict[str, dict[str, int]] = {}
    aoi_by_line: dict[str, dict[str, int]] = {}
    # 同采购单下进度料号集合：单料号时 AOI 按订单号整单挂
    siblings_by_po: dict[str, set[str]] = {}
    lines_per_pm: dict[tuple[str, str], int] = {}
    if purchase_nos and not lean:
        from engineering_service import normalize_code as _norm_code

        for pn, mg in (
            db.query(SrmOrder.purchase_no, SrmOrder.product_goods_no)
            .filter(SrmOrder.purchase_no.in_(purchase_nos))
            .all()
        ):
            p = (pn or "").strip()
            m = _norm_code(mg)
            if not p:
                continue
            siblings_by_po.setdefault(p, set())
            if m:
                siblings_by_po[p].add(m)
                lines_per_pm[(p, m)] = int(lines_per_pm.get((p, m), 0) or 0) + 1
    # 工序数量快照：首屏只读；第二包现算并可回写快照
    station_snap_by_lk: dict = {}
    if orders and not lean and not include_device_stats:
        try:
            from station_snapshot_service import load_snaps_by_line_keys

            station_snap_by_lk = load_snaps_by_line_keys(
                db, [o.line_key for o in orders if (o.line_key or "").strip()]
            )
        except Exception:
            station_snap_by_lk = {}

    # 进度卡点：首屏只读落库；第二包带设备统计时可懒回填缺快照的卡点
    if purchase_nos and not lean:
        from board_progress import load_device_count_maps, stuck_index_for_purchases

        count_maps = None
        if include_device_stats:
            from device_board_archive import (
                aoi_counts_by_print_range_for_lines,
                ict_counts_by_print_range_for_lines,
                process_counts_by_print_range_for_lines,
            )

            count_maps = load_device_count_maps(db, purchase_nos)
            aoi_map = count_maps.get("aoi") or {}
            aoi_t_map = count_maps.get("aoi_t") or {}
            aoi_b_map = count_maps.get("aoi_b") or {}
            pre_oven_map = count_maps.get("pre_oven") or {}
            post_oven_map = count_maps.get("post_oven") or {}
            ict_map = count_maps.get("ict") or {}
            ate_map = count_maps.get("ate") or {}
            assy_fct_map = count_maps.get("assy_fct") or {}
            assy_aging_map = count_maps.get("assy_aging") or {}
            process_map = count_maps.get("process") or {}
            process_extra = count_maps.get("process_extra") or {}
            try:
                ict_by_line = ict_counts_by_print_range_for_lines(db, orders) or {}
            except Exception:
                ict_by_line = {}
            try:
                process_by_line = process_counts_by_print_range_for_lines(db, orders) or {}
            except Exception:
                process_by_line = {}
            try:
                aoi_by_line = aoi_counts_by_print_range_for_lines(db, orders) or {}
            except Exception:
                aoi_by_line = {}
        stuck_index = stuck_index_for_purchases(
            db,
            purchase_nos,
            count_maps=count_maps,
            limit=max(80, min(max(len(orders) * 4, len(purchase_nos) * 10), 2000)),
            snapshot_only=not include_device_stats,
        )

    clearance_alert_index_map: dict = {}
    if orders and not lean:
        try:
            from pmc_clearance_service import clearance_alert_index

            pm_pairs = [
                (
                    (o.purchase_no or "").strip(),
                    (o.product_goods_no or "").strip(),
                )
                for o in orders
                if (o.purchase_no or "").strip()
            ]
            clearance_alert_index_map = clearance_alert_index(db, pm_pairs)
        except Exception:
            clearance_alert_index_map = {}

    # 计划状态：按 line_key 是否已在「生产主计划」
    line_keys = [o.line_key for o in orders if (o.line_key or "").strip()]
    in_plan_keys: set[str] = set()
    if line_keys and not lean:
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
    # 旧进度行 line_key=ems|MO… 时解析不出 so_line_id，用 so_id+料号兜底对齐锁料齐套
    so_line_id_by_so_mat: dict[tuple[int, str], int] = {}
    if so_ids_needed:
        try:
            from mc_kitting_lock import mc_kit_column_status_by_line

            mc_kit_by_line = mc_kit_column_status_by_line(db, so_ids_needed)
        except Exception:
            mc_kit_by_line = {}
        try:
            from models import ErpSalesOrderLine

            uniq_so = sorted({int(x) for x in so_ids_needed if int(x or 0) > 0})
            if uniq_so:
                for ln in (
                    db.query(ErpSalesOrderLine.id, ErpSalesOrderLine.so_id, ErpSalesOrderLine.material_code)
                    .filter(ErpSalesOrderLine.so_id.in_(uniq_so))
                    .all()
                ):
                    mk = normalize_code(ln.material_code)
                    sid = int(ln.so_id or 0)
                    lid = int(ln.id or 0)
                    if sid > 0 and mk and lid > 0 and (sid, mk) not in so_line_id_by_so_mat:
                        so_line_id_by_so_mat[(sid, mk)] = lid
        except Exception:
            so_line_id_by_so_mat = {}

    prep_confirm_map: dict = {}
    if include_device_stats and orders:
        try:
            from station_manual_confirm_service import confirms_by_line_keys, effective_prep_status

            prep_confirm_map = confirms_by_line_keys(db, [o.line_key for o in orders])
        except Exception:
            prep_confirm_map = {}
            effective_prep_status = None  # type: ignore
    else:
        effective_prep_status = None  # type: ignore

    # 机型工艺流程图：仅挂展示字段，绝不写入扫码闸门
    model_flow_map: dict = {}
    if not lean and orders:
        try:
            from model_process_flow_service import batch_saved_flows

            flow_pairs: list[tuple[str, str]] = []
            for order, ic in zip(orders, order_ics):
                code = (ic or "").strip().upper()
                if not code:
                    raw_cid = (order.customer_id or "").strip()
                    code = (
                        raw_cid.split(":", 1)[-1].strip().upper()
                        if ":" in raw_cid
                        else raw_cid.upper()
                    )
                mc = (order.product_goods_no or "").strip()
                if mc:
                    flow_pairs.append((code or "", mc))
            model_flow_map = batch_saved_flows(db, flow_pairs)
        except Exception:
            model_flow_map = {}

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
        lk = (order.line_key or "").strip()
        payload.order_category = (pack_cat_map.get(lk) or "board").strip().lower() or "board"
        # 首屏：工序数量读快照；第二包仍现算（并在循环后回写快照）
        if not include_device_stats:
            try:
                from station_snapshot_service import apply_snap_to_payload

                apply_snap_to_payload(payload, station_snap_by_lk.get(lk))
            except Exception:
                pass
            # 成型确认状态仍可读（轻量）；数量以快照 prep_qty 为准
            scan_prep = int(payload.prep_qty or 0)
            if effective_prep_status is not None:
                try:
                    pst = effective_prep_status(
                        db,
                        line_key=order.line_key or "",
                        purchase_no=pn_key,
                        model_code=order.product_goods_no or "",
                        scan_prep_qty=scan_prep,
                        confirm=prep_confirm_map.get(order.line_key),
                    )
                    payload.prep_status = pst.get("status") or "pending"
                    payload.prep_confirmed_by = pst.get("confirmed_by") or ""
                    payload.prep_confirmed_at = pst.get("confirmed_at")
                except Exception:
                    payload.prep_status = "done" if scan_prep > 0 else "pending"
            else:
                payload.prep_status = "done" if scan_prep > 0 else "pending"
        else:
            # 同单同料多行：优先用打印区间拆到的本行工序；禁止整桶复制
            multi_same = int(lines_per_pm.get((pn_key, model_norm), 0) or 0) > 1
            if lk and lk in process_by_line:
                ps = process_by_line.get(lk) or {}
            elif multi_same:
                ps = {}
            else:
                ps = process_map.get(line_key) or {}
            # 设备类只加「机台没有的」人工扫码，避免 AOI 56 + 人工 W07 两片变成 58
            pe = process_extra.get(line_key) or {}
            # AOI/ICT：必须按机型挂靠，一单多机型不可整单摊到每一行
            from board_progress import _sum_po

            sib = siblings_by_po.get(pn_key) or ({model_norm} if model_norm else set())
            # SMT-AOI：同料多行按打印区间机台数 + 本行工序 smt_t/smt_b（近似并集，禁止整桶共用）
            if multi_same and lk and (lk in aoi_by_line or lk in process_by_line):
                aoi_line = aoi_by_line.get(lk) or {}
                mt = int(aoi_line.get("T") or 0)
                mb = int(aoi_line.get("B") or 0)
                ht = int(ps.get("smt_t") or 0)
                hb = int(ps.get("smt_b") or 0)
                payload.aoi_t_qty = mt + max(0, ht - mt)
                payload.aoi_b_qty = mb + max(0, hb - mb)
                mall = int(aoi_line.get("all") or 0) or (mt + mb)
                hs = int(ps.get("smt") or 0) + ht + hb
                payload.aoi_test_qty = mall + max(0, hs - mall)
            elif multi_same:
                payload.aoi_t_qty = int(ps.get("smt_t") or 0)
                payload.aoi_b_qty = int(ps.get("smt_b") or 0)
                payload.aoi_test_qty = (
                    int(ps.get("smt") or 0)
                    + int(ps.get("smt_t") or 0)
                    + int(ps.get("smt_b") or 0)
                )
            else:
                payload.aoi_test_qty = int(
                    _sum_po(aoi_map, pn_key, model_norm, po_fallback=True, sibling_models=sib)
                    or 0
                ) + int(pe.get("smt") or 0) + int(pe.get("smt_t") or 0) + int(
                    pe.get("smt_b") or 0
                )
                payload.aoi_t_qty = int(
                    _sum_po(aoi_t_map, pn_key, model_norm, po_fallback=True, sibling_models=sib)
                    or 0
                ) + int(pe.get("smt_t") or 0)
                payload.aoi_b_qty = int(
                    _sum_po(aoi_b_map, pn_key, model_norm, po_fallback=True, sibling_models=sib)
                    or 0
                ) + int(pe.get("smt_b") or 0)
            payload.pre_oven_aoi_qty = int(
                _sum_po(pre_oven_map, pn_key, model_norm, po_fallback=True, sibling_models=sib) or 0
            ) + int(pe.get("pre_oven") or 0)
            payload.post_oven_aoi_qty = int(
                _sum_po(post_oven_map, pn_key, model_norm, po_fallback=True, sibling_models=sib) or 0
            ) + int(pe.get("post_oven") or 0)
            # ICT：有条码打印区间时按行拆分；同料多行无区间则不整桶复制
            if lk and lk in ict_by_line:
                payload.ict_test_qty = int(ict_by_line.get(lk) or 0) + int(pe.get("ict") or 0)
            elif multi_same:
                payload.ict_test_qty = int(pe.get("ict") or 0)
            else:
                payload.ict_test_qty = int(
                    _sum_po(ict_map, pn_key, model_norm, po_fallback=True, sibling_models=sib) or 0
                ) + int(pe.get("ict") or 0)
            # ATE：同料多行优先用打印区间拆开的工序扫码 ate；禁止两行共用 216
            if multi_same and lk and lk in process_by_line:
                payload.ate_test_qty = int((process_by_line.get(lk) or {}).get("ate") or 0)
            elif multi_same:
                payload.ate_test_qty = int(pe.get("ate") or 0)
            else:
                payload.ate_test_qty = int(
                    _sum_po(ate_map, pn_key, model_norm, po_fallback=True, sibling_models=sib)
                    or 0
                ) + int(pe.get("ate") or 0)
            # 工序（后焊/插件/三防…）：同料多行必须用打印区间拆行结果
            payload.plugin_qty = int(ps.get("plugin") or 0)
            payload.post_solder_qty = int(ps.get("post_solder") or 0)
            payload.coating_load_qty = int(ps.get("coating_load") or 0)
            payload.coating_qty = int(ps.get("coating") or 0)
            payload.qa_qty = int(ps.get("qa") or 0)
            payload.packing_qty = int(ps.get("packing") or 0)
            scan_prep = int(ps.get("prep") or 0)
            payload.prep_qty = scan_prep
            if effective_prep_status is not None:
                try:
                    pst = effective_prep_status(
                        db,
                        line_key=order.line_key or "",
                        purchase_no=pn_key,
                        model_code=order.product_goods_no or "",
                        scan_prep_qty=scan_prep,
                        confirm=prep_confirm_map.get(order.line_key),
                    )
                    payload.prep_status = pst.get("status") or "pending"
                    payload.prep_confirmed_by = pst.get("confirmed_by") or ""
                    payload.prep_confirmed_at = pst.get("confirmed_at")
                    if payload.prep_status == "done":
                        # 列兼容：完成时用订单数占位，前端以 prep_status 为准
                        payload.prep_qty = int(round(float(order.batch_pur_qty or 0))) or max(scan_prep, 1)
                    else:
                        payload.prep_qty = 0
                except Exception:
                    payload.prep_status = "done" if scan_prep > 0 else "pending"
            else:
                payload.prep_status = "done" if scan_prep > 0 else "pending"
            payload.burn_qty = int(ps.get("burn") or 0)
            payload.assy_qty = int(ps.get("assy") or 0)
            payload.assy_fct_qty = int(
                _sum_po(assy_fct_map, pn_key, model_norm, po_fallback=True, sibling_models=sib) or 0
            ) + int(pe.get("assy_fct") or 0)
            payload.assy_aging_qty = int(
                _sum_po(assy_aging_map, pn_key, model_norm, po_fallback=True, sibling_models=sib)
                or 0
            ) + int(ps.get("assy_aging") or 0)
        stuck = stuck_index.get((pn_key, model_norm)) or {}
        payload.stuck_label = stuck.get("label") or ""
        payload.stuck_path = stuck.get("path") or ""
        payload.stuck_station = stuck.get("station") or ""
        try:
            from board_progress import status_label_from_stuck

            payload.internal_status_label = status_label_from_stuck(
                payload.stuck_label,
                srm_status_name=getattr(order, "srm_status_name", None) or "",
                is_completed=bool(getattr(order, "is_completed", False)),
            )
        except Exception:
            payload.internal_status_label = (getattr(order, "srm_status_name", None) or "").strip()
        # stuck 按 (单号,料号) 索引，同料多行会串到同一张加工单；数量不一致则本行视为无加工单
        stuck_mo_id = stuck.get("mo_id")
        stuck_mo_qty = float(stuck.get("mo_qty") or 0)
        line_qty = float(order.batch_pur_qty or 0)
        mo_qty_mismatch = (
            bool(stuck_mo_id)
            and line_qty > 1e-9
            and stuck_mo_qty > 1e-9
            and abs(stuck_mo_qty - line_qty) > 1e-6
        )
        if mo_qty_mismatch:
            # 禁止串挂：清掉共用加工单的链路/卡滞入口，列表明示「无加工单」
            payload.mo_id = None
            payload.mo_no = ""
            payload.workorder_no = ""
            payload.pmc_released_at = None
            payload.mo_issued_sets_book = 0.0
            payload.mo_issued_sets = 0.0
            payload.mo_fg_qty = 0.0
            payload.mo_qty = 0.0
            payload.stuck_label = "无加工单"
            payload.stuck_path = ""
            payload.stuck_station = ""
            try:
                from board_progress import status_label_from_stuck

                payload.internal_status_label = status_label_from_stuck(
                    "无加工单",
                    srm_status_name=getattr(order, "srm_status_name", None) or "",
                    is_completed=bool(getattr(order, "is_completed", False)),
                )
            except Exception:
                pass
        else:
            payload.mo_id = stuck_mo_id
            payload.mo_no = stuck.get("mo_no") or ""
            payload.pmc_released_at = (stuck.get("pmc_released_at") or "").strip() or None
            # 先填账面；有发料进度汇总后再用「进度已领」覆盖展示字段
            payload.mo_issued_sets_book = float(stuck.get("issued_sets") or 0)
            payload.mo_issued_sets = payload.mo_issued_sets_book
            payload.mo_fg_qty = float(stuck.get("fg_qty") or 0)
            payload.mo_qty = stuck_mo_qty
        ca = clearance_alert_index_map.get((pn_key, (model_norm or "").upper())) or {}
        if ca:
            payload.clearance_alert = True
            payload.clearance_alert_level = (ca.get("clearance_alert_level") or "").strip()
            rh = ca.get("clearance_remain_hours")
            payload.clearance_remain_hours = float(rh) if rh is not None else None
            payload.clearance_due_at = (ca.get("clearance_due_at") or "").strip() or None
            payload.clearance_remain_qty = int(ca.get("clearance_remain_qty") or 0)
            payload.clearance_edge_label = (ca.get("clearance_edge_label") or "").strip()
            payload.clearance_overdue_label = (ca.get("clearance_overdue_label") or "").strip()
            payload.clearance_path = (ca.get("clearance_path") or "").strip()
            try:
                payload.clearance_item_id = int(ca.get("clearance_item_id") or 0) or None
            except Exception:
                payload.clearance_item_id = None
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
        payload.pick_smt_doc_id = int(picks.get("pick_smt_doc_id") or 0)
        payload.pick_dip = picks.get("pick_dip") or ""
        payload.pick_dip_label = picks.get("pick_dip_label") or ""
        payload.pick_dip_doc_id = int(picks.get("pick_dip_doc_id") or 0)
        payload.pick_assy = picks.get("pick_assy") or ""
        payload.pick_assy_label = picks.get("pick_assy_label") or ""
        payload.pick_assy_doc_id = int(picks.get("pick_assy_doc_id") or 0)
        # 全链路「已领」与 SMT/DIP「已领用」同口径：含线边已够；账面另存
        if "book_issued_sets" in picks:
            payload.mo_issued_sets_book = float(picks.get("book_issued_sets") or 0)
        if "progress_issued_sets" in picks:
            payload.mo_issued_sets = float(picks.get("progress_issued_sets") or 0)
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
        if so_line_id <= 0 and sid > 0:
            so_line_id = int(
                so_line_id_by_so_mat.get((int(sid), normalize_code(order.product_goods_no))) or 0
            )
        mk = mc_kit_by_line.get(so_line_id) if so_line_id > 0 else {}
        mk = mk or {}
        payload.material_lock_status = mk.get("material_lock_status") or "none"
        payload.material_lock_status_label = mk.get("material_lock_status_label") or "未锁"
        payload.material_lock_no = mk.get("material_lock_no") or ""
        # 齐套列：已锁用物控结论；未锁已领料/已开线不再挂「未运算」
        try:
            from mc_kitting_lock import resolve_mc_kit_list_display

            shop_progress = any(
                int(getattr(payload, k, 0) or 0) > 0
                for k in (
                    "aoi_t_qty",
                    "aoi_b_qty",
                    "aoi_test_qty",
                    "pre_oven_aoi_qty",
                    "post_oven_aoi_qty",
                    "ict_test_qty",
                    "ate_test_qty",
                    "plugin_qty",
                    "post_solder_qty",
                    "coating_load_qty",
                    "coating_qty",
                    "burn_qty",
                    "assy_qty",
                    "assy_fct_qty",
                    "assy_aging_qty",
                    "qa_qty",
                    "packing_qty",
                )
            ) or float(getattr(payload, "mo_fg_qty", 0) or 0) > 1e-9
            kit_st, kit_lab = resolve_mc_kit_list_display(
                mc_kit_status=mk.get("mc_kit_status") or "pending",
                mc_kit_status_label=mk.get("mc_kit_status_label") or "未运算",
                material_lock_status=payload.material_lock_status,
                progress_issued_sets=payload.mo_issued_sets,
                pick_statuses=(
                    payload.pick_smt or "",
                    payload.pick_dip or "",
                    payload.pick_assy or "",
                ),
                has_shop_progress=shop_progress,
            )
            payload.mc_kit_status = kit_st
            payload.mc_kit_status_label = kit_lab
        except Exception:
            payload.mc_kit_status = mk.get("mc_kit_status") or "pending"
            payload.mc_kit_status_label = mk.get("mc_kit_status_label") or "未运算"
        flow = None
        if model_norm:
            flow = model_flow_map.get((code, model_norm))
            if flow is None:
                for (_ic_k, mc_k), v in model_flow_map.items():
                    if mc_k == model_norm:
                        flow = v
                        break
        if flow:
            steps = list(flow.get("steps") or [])
            payload.model_flow_configured = True
            payload.model_flow_steps = steps
            payload.model_flow_col_keys = list(flow.get("col_keys") or [])
            payload.model_flow_display = str(flow.get("route_display") or "")
        else:
            payload.model_flow_configured = False
            payload.model_flow_steps = []
            payload.model_flow_col_keys = []
            payload.model_flow_display = ""
        result.append(payload)

    # 第二包现算后回写工序快照（savepoint 吞错，不拖垮列表会话）
    if include_device_stats and orders and not lean:
        try:
            from station_snapshot_service import STATION_QTY_FIELDS, upsert_snap_row

            with db.begin_nested():
                for order, payload in zip(orders, result):
                    lk = (order.line_key or "").strip()
                    if not lk:
                        continue
                    qty = {k: int(getattr(payload, k, 0) or 0) for k in STATION_QTY_FIELDS}
                    upsert_snap_row(
                        db,
                        line_key=lk,
                        purchase_no=(order.purchase_no or "").strip(),
                        model_code=(order.product_goods_no or "").strip(),
                        qty=qty,
                    )
        except Exception:
            logger.exception("station snap upsert after list serialize failed")
    return result


def _mask_order_customer_names(items: list) -> None:
    """生产班长等：去掉客户名称，只保留代码。"""
    for it in items or []:
        if hasattr(it, "customer_name"):
            try:
                setattr(it, "customer_name", "")
            except Exception:
                pass
        elif isinstance(it, dict):
            it["customer_name"] = ""


@router.get("/new-orders")
def list_new_orders(
    limit: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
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
    # 弹窗只需身份/数量/日期，禁止拉设备汇总（否则会极慢像「点了没反应」）
    items = _serialize_orders(rows, db, include_device_stats=False, lean=True)
    if principal.hide_customer_name:
        _mask_order_customer_names(items)
    return {
        "days": NEW_ORDER_DAYS,
        "date_from": date_from,
        "count": total,
        "items": items,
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
        code = key[4:] if key.lower().startswith("ems:") else ""
        if key.startswith("ems:") and label == key:
            label = code or key
        if not prev:
            merged[key] = {"id": key, "name": label, "code": code, "count": int(cnt or 0)}
        else:
            prev["count"] = int(prev.get("count") or 0) + int(cnt or 0)
            if not (prev.get("code") or "").strip() and code:
                prev["code"] = code
            if label and label != key and (prev.get("name") or "") in ("", key):
                prev["name"] = label
    items = sorted(merged.values(), key=lambda x: (-int(x.get("count") or 0), x.get("id") or ""))
    return [
        {
            "id": x["id"],
            "name": f'{x["name"]} ({x["count"]})',
            "code": (x.get("code") or "").strip(),
            "count": x["count"],
        }
        for x in items
    ]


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


@router.get("/lookup-by-barcode")
def api_lookup_order_by_barcode(
    barcode: str = Query(..., min_length=1, description="板码或订单号"),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    """扫板码反查全链路订单（打印登记→过站→镭雕→AOI）。

    必须注册在 /{line_key}/… 之前，避免被路径参数误吃。
    """
    from order_barcode_lookup import lookup_order_by_barcode

    return lookup_order_by_barcode(db, barcode)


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


@router.get("/{line_key}/prep-confirm")
def get_prep_confirm(
    line_key: str,
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    """成型人工确认状态。"""
    from station_manual_confirm_service import effective_prep_status, get_confirm

    order = db.query(SrmOrder).filter(SrmOrder.line_key == line_key).first()
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")
    row = get_confirm(db, line_key, "prep")
    st = effective_prep_status(
        db,
        line_key=line_key,
        purchase_no=order.purchase_no or "",
        model_code=order.product_goods_no or "",
        confirm=row,
    )
    return {
        "ok": True,
        "line_key": line_key,
        "purchase_no": order.purchase_no,
        "model_code": order.product_goods_no,
        "batch_pur_qty": float(order.batch_pur_qty or 0),
        **st,
    }


@router.post("/{line_key}/prep-confirm")
def set_prep_confirm_api(
    line_key: str,
    body: dict | None = None,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """成型人工确认：完成 / 未完成。权限跟角色管理「订单进度」勾选。"""
    from station_manual_confirm_service import set_prep_confirm

    data = body or {}
    status = str(data.get("status") or "").strip().lower()
    remark = str(data.get("remark") or "").strip()
    want_done = status in ("完成", "done", "ok", "pass", "confirmed")
    want_pending = status in ("未完成", "pending", "undo", "open")
    if want_done and not _can_prep_confirm(principal):
        raise HTTPException(status_code=403, detail="无成型确认权限（请在角色管理勾选订单进度「修改」或「审核」）")
    if want_pending and not _can_prep_revert(principal):
        raise HTTPException(status_code=403, detail="无改回权限（请在角色管理勾选订单进度「反审核」）")
    try:
        out = set_prep_confirm(
            db,
            line_key=line_key,
            status=status,
            actor=principal.display_name or principal.username or "",
            remark=remark,
            role=principal.role or "",
        )
        db.commit()
    except PermissionError as e:
        db.rollback()
        raise HTTPException(status_code=403, detail=str(e)) from e
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"ok": True, **out}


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
    principal: AuthPrincipal = Depends(require_admin),
):
    """把已有销售订单（及已挂销售的加工单）更新进生产进度板。仅管理员。"""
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


@router.post("/backfill-station-snapshots")
def api_backfill_station_snapshots(
    limit: int = Query(500, ge=1, le=5000, description="最多回填进度行数"),
    only_incomplete: bool = Query(True, description="仅未完成行"),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_admin),
):
    """回填订单进度工序列数量快照。仅管理员；不挡扫码。"""
    from station_snapshot_service import backfill_station_snapshots

    try:
        counts = backfill_station_snapshots(
            db, limit=limit, only_incomplete=only_incomplete
        )
        db.commit()
        return {"ok": True, **counts, "by": principal.username}
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"工序快照回填失败: {exc}") from exc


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
    workorder_filter: str = Query(
        "has",
        pattern="^(all|has|missing)$",
        description="工单号：默认 has=已下达；missing=未下达；all=全部",
    ),
    device_data: str = Query(
        "all",
        pattern="^(all|has_ate|no_ate|has_ict|no_ict|has_aoi|no_aoi)$",
        description="测试数据：本行有/无 ATE、ICT、AOI（按采购单+料号，与列表数量一致）",
    ),
    so_id: Optional[int] = Query(None, description="销售订单 id：投影到一单到底并优先筛本单"),
    purchase_no: str = Query("", description="精确销售/采购单号（板码认单）"),
    model_code: str = Query("", description="精确料号/机型（板码认单，与 purchase_no 联用）"),
    batch_pur_qty: Optional[float] = Query(
        None, description="精确订单数量（板码认单：打印区间批量，同单同料多行区分）"
    ),
    line_key: str = Query("", description="精确进度行键（板码认单优先）"),
    include_device_stats: bool = Query(
        False,
        description="是否附带 AOI/ICT/工序/工装汇总；首屏 false 出表，第二包 true 补齐。进度 stuck 始终读落库",
    ),
    include_live_kit: Optional[bool] = Query(
        False,
        description="是否现算齐套；默认 false。需要时显式 true",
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
        purchase_no=purchase_no,
        model_code=model_code,
        batch_pur_qty=batch_pur_qty,
        line_key=line_key,
    )
    if so_id and int(so_id) > 0:
        prefix = f"ems_so|{int(so_id)}|"
        q = q.filter(SrmOrder.line_key.like(f"{prefix}%"))
    orders = (
        q.order_by(*_orders_list_order_by())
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
    workorder_filter: str = Query(
        "has",
        pattern="^(all|has|missing)$",
        description="默认 has=已下达（有加工单）",
    ),
    device_data: str = Query(
        "all",
        pattern="^(all|has_ate|no_ate|has_ict|no_ict|has_aoi|no_aoi)$",
    ),
    so_id: Optional[int] = Query(None),
    purchase_no: str = Query("", description="精确销售/采购单号（板码认单）"),
    model_code: str = Query("", description="精确料号/机型（板码认单）"),
    batch_pur_qty: Optional[float] = Query(None, description="精确订单数量（板码认单）"),
    line_key: str = Query("", description="精确进度行键（板码认单优先）"),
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
        purchase_no=purchase_no,
        model_code=model_code,
        batch_pur_qty=batch_pur_qty,
        line_key=line_key,
    )
    if so_id and int(so_id) > 0:
        prefix = f"ems_so|{int(so_id)}|"
        q = q.filter(SrmOrder.line_key.like(f"{prefix}%"))
    return {"total": q.count()}


_PROGRESS_SUMMARY_QTY_FIELDS = (
    "aoi_t_qty",
    "aoi_b_qty",
    "prep_qty",
    "plugin_qty",
    "pre_oven_aoi_qty",
    "post_oven_aoi_qty",
    "post_solder_qty",
    "ict_test_qty",
    "burn_qty",
    "ate_test_qty",
    "coating_load_qty",
    "coating_qty",
    "qa_qty",
    "packing_qty",
    "assy_qty",
    "assy_fct_qty",
    "assy_aging_qty",
)


def _fmt_activity_dt(v: datetime | None) -> str:
    if not v:
        return ""
    try:
        return v.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return str(v)[:19]


def _progress_model_key(model_code: str | None) -> str:
    try:
        from aoi_match_service import normalize_loose

        return normalize_loose(model_code or "")
    except Exception:
        return re.sub(r"[\s_\-]", "", (model_code or "").strip()).upper()


def _merge_push_activity(
    bucket: dict[tuple[str, str], dict],
    purchase_no: str | None,
    at: datetime | None,
    source: str,
    model_code: str | None = None,
) -> None:
    """按（采购单 + 料号）汇总，避免同 PO 多料号互相串行。"""
    pn = (purchase_no or "").strip()
    if not pn or at is None:
        return
    key = (pn, _progress_model_key(model_code))
    cur = bucket.get(key)
    if not cur:
        bucket[key] = {"last_at": at, "first_at": at, "last_source": source}
        return
    if at > cur["last_at"]:
        cur["last_at"] = at
        cur["last_source"] = source
    if at < cur["first_at"]:
        cur["first_at"] = at


def _china_day_range(day: str | None = None) -> tuple[datetime, datetime, str]:
    """返回中国时区自然日 [start, end) 与 YYYY-MM-DD（库内时间为朴素墙钟/业务时）。"""
    from datetime import timedelta, timezone

    try:
        from zoneinfo import ZoneInfo

        tz = ZoneInfo("Asia/Shanghai")
    except Exception:
        tz = timezone(timedelta(hours=8))
    if (day or "").strip():
        try:
            y, m, d = [int(x) for x in str(day).strip()[:10].split("-")]
            local = datetime(y, m, d, tzinfo=tz)
        except Exception:
            local = datetime.now(tz)
    else:
        local = datetime.now(tz)
    start_local = local.replace(hour=0, minute=0, second=0, microsecond=0)
    end_local = start_local + timedelta(days=1)
    # 与现有 scanned_at/tested_at 展示一致：按朴素本地日比较
    start = start_local.replace(tzinfo=None)
    end = end_local.replace(tzinfo=None)
    return start, end, start_local.strftime("%Y-%m-%d")


def _china_day_window(
    day: str | None = None,
    days: int = 3,
) -> tuple[datetime, datetime, str, str, int]:
    """近 N 个中国自然日窗口 [start, end)，含锚定日当天。返回 start/end/day_from/day_to/days。"""
    from datetime import timedelta

    days_n = max(1, min(int(days or 1), 31))
    # 锚定日的次日 00:00 为 end；向前 days_n 天为 start
    _s, end, day_to = _china_day_range(day)
    start = end - timedelta(days=days_n)
    day_from = start.strftime("%Y-%m-%d")
    return start, end, day_from, day_to, days_n


def _last_push_activity_by_purchase(
    db: Session,
    purchase_nos: list[str] | None = None,
    *,
    day_start: datetime | None = None,
    day_end: datetime | None = None,
) -> dict[tuple[str, str], dict]:
    """按（采购单+料号）汇总最近/最早推送或过站时间（机台+工序扫码+成型确认）。"""
    pns = [p for p in {(x or "").strip() for x in (purchase_nos or [])} if p]
    out: dict[tuple[str, str], dict] = {}
    restrict = bool(pns)

    def _ingest(model, time_col, source: str, *, coalesce_synced: bool = False):
        ts = time_col
        if coalesce_synced and hasattr(model, "synced_at"):
            ts = func.coalesce(time_col, model.synced_at)
        model_col = getattr(model, "model_code", None)
        if model_col is not None:
            qy = db.query(model.purchase_no, model_col, func.max(ts), func.min(ts))
        else:
            qy = db.query(model.purchase_no, func.max(ts), func.min(ts))
        if restrict:
            qy = qy.filter(model.purchase_no.in_(pns))
        else:
            qy = qy.filter(model.purchase_no.isnot(None), model.purchase_no != "")
        if day_start is not None:
            qy = qy.filter(ts >= day_start)
        if day_end is not None:
            qy = qy.filter(ts < day_end)
        if model_col is not None:
            rows = qy.group_by(model.purchase_no, model_col).all()
            for pn, mc, mx, mn in rows:
                _merge_push_activity(out, pn, mx, source, mc)
                _merge_push_activity(out, pn, mn, source, mc)
        else:
            rows = qy.group_by(model.purchase_no).all()
            for pn, mx, mn in rows:
                _merge_push_activity(out, pn, mx, source, None)
                _merge_push_activity(out, pn, mn, source, None)

    try:
        _ingest(ProcessScanRecord, ProcessScanRecord.scanned_at, "工序扫码")
    except Exception:
        pass
    try:
        _ingest(AoiBoardResult, AoiBoardResult.tested_at, "SMT-AOI", coalesce_synced=True)
    except Exception:
        pass
    try:
        _ingest(PreOvenAoiBoardResult, PreOvenAoiBoardResult.tested_at, "插件AOI", coalesce_synced=True)
    except Exception:
        pass
    try:
        _ingest(PostOvenAoiBoardResult, PostOvenAoiBoardResult.tested_at, "炉后AOI", coalesce_synced=True)
    except Exception:
        pass
    try:
        _ingest(IctBoardResult, IctBoardResult.tested_at, "ICT", coalesce_synced=True)
    except Exception:
        pass
    # ATE 表用 part_no 作料号（无 model_code）；误走 _ingest 会落到空料号桶，今日生产/进度汇总对不上行
    try:
        ts = func.coalesce(AteBoardResult.tested_at, AteBoardResult.synced_at)
        qy = db.query(
            AteBoardResult.purchase_no,
            AteBoardResult.part_no,
            func.max(ts),
            func.min(ts),
        )
        if restrict:
            qy = qy.filter(AteBoardResult.purchase_no.in_(pns))
        else:
            qy = qy.filter(AteBoardResult.purchase_no.isnot(None), AteBoardResult.purchase_no != "")
        if day_start is not None:
            qy = qy.filter(ts >= day_start)
        if day_end is not None:
            qy = qy.filter(ts < day_end)
        rows = qy.group_by(AteBoardResult.purchase_no, AteBoardResult.part_no).all()
        for pn, mc, mx, mn in rows:
            _merge_push_activity(out, pn, mx, "ATE", mc)
            _merge_push_activity(out, pn, mn, "ATE", mc)
    except Exception:
        pass
    try:
        qy = db.query(
            StationManualConfirm.purchase_no,
            StationManualConfirm.model_code,
            func.max(StationManualConfirm.confirmed_at),
            func.min(StationManualConfirm.confirmed_at),
        ).filter(
            StationManualConfirm.station == "prep",
            StationManualConfirm.status == "done",
            StationManualConfirm.confirmed_at.isnot(None),
        )
        if restrict:
            qy = qy.filter(StationManualConfirm.purchase_no.in_(pns))
        else:
            qy = qy.filter(StationManualConfirm.purchase_no.isnot(None), StationManualConfirm.purchase_no != "")
        if day_start is not None:
            qy = qy.filter(StationManualConfirm.confirmed_at >= day_start)
        if day_end is not None:
            qy = qy.filter(StationManualConfirm.confirmed_at < day_end)
        rows = qy.group_by(StationManualConfirm.purchase_no, StationManualConfirm.model_code).all()
        for pn, mc, mx, mn in rows:
            _merge_push_activity(out, pn, mx, "成型确认", mc)
            _merge_push_activity(out, pn, mn, "成型确认", mc)
    except Exception:
        pass
    return out


_PROCESS_STATION_TO_QTY = {
    "plugin": "plugin_qty",
    "insert": "plugin_qty",
    "post_solder": "post_solder_qty",
    "coating_load": "coating_load_qty",
    "coating": "coating_qty",
    "qa": "qa_qty",
    "packing": "packing_qty",
    "burn": "burn_qty",
    "assy": "assy_qty",
    "assy_fct": "assy_fct_qty",
    "assy_aging": "assy_aging_qty",
    "prep": "prep_qty",
    "smt_t": "aoi_t_qty",
    "smt_b": "aoi_b_qty",
    "smt": "aoi_t_qty",
    "pre_oven": "pre_oven_aoi_qty",
    "post_oven": "post_oven_aoi_qty",
    "ict": "ict_test_qty",
    "ate": "ate_test_qty",
}


def _empty_qty_map() -> dict[str, int]:
    return {k: 0 for k in _PROGRESS_SUMMARY_QTY_FIELDS}


def _day_station_counts_by_purchase(
    db: Session,
    purchase_nos: list[str],
    day_start: datetime,
    day_end: datetime,
) -> dict[tuple[str, str], dict[str, int]]:
    """当日各工序/机台推送条数（按采购单+料号）。"""
    pns = [p for p in {(x or "").strip() for x in purchase_nos} if p]
    out: dict[tuple[str, str], dict[str, int]] = {}
    if not pns:
        return out

    def _add(pn: str | None, model_code: str | None, field: str, n: int = 1) -> None:
        key_pn = (pn or "").strip()
        if not key_pn or n <= 0 or field not in _PROGRESS_SUMMARY_QTY_FIELDS:
            return
        key = (key_pn, _progress_model_key(model_code))
        bucket = out.get(key)
        if bucket is None:
            bucket = _empty_qty_map()
            out[key] = bucket
        bucket[field] += int(n)

    try:
        rows = (
            db.query(
                ProcessScanRecord.purchase_no,
                ProcessScanRecord.model_code,
                ProcessScanRecord.station,
                func.count(),
            )
            .filter(
                ProcessScanRecord.purchase_no.in_(pns),
                ProcessScanRecord.scanned_at >= day_start,
                ProcessScanRecord.scanned_at < day_end,
            )
            .group_by(
                ProcessScanRecord.purchase_no,
                ProcessScanRecord.model_code,
                ProcessScanRecord.station,
            )
            .all()
        )
        for pn, mc, st, n in rows:
            field = _PROCESS_STATION_TO_QTY.get((st or "").strip().lower())
            if field:
                _add(pn, mc, field, int(n or 0))
    except Exception:
        pass

    try:
        ts = func.coalesce(AoiBoardResult.tested_at, AoiBoardResult.synced_at)
        rows = (
            db.query(
                AoiBoardResult.purchase_no,
                AoiBoardResult.model_code,
                AoiBoardResult.side,
                func.count(),
            )
            .filter(
                AoiBoardResult.purchase_no.in_(pns),
                ts >= day_start,
                ts < day_end,
            )
            .group_by(AoiBoardResult.purchase_no, AoiBoardResult.model_code, AoiBoardResult.side)
            .all()
        )
        from device_board_archive import classify_aoi_tb_side

        for pn, mc, side, n in rows:
            # 面别可能是「T面/B面」，不能只认字母 B
            tb = classify_aoi_tb_side(side) or "T"
            if tb == "B":
                _add(pn, mc, "aoi_b_qty", int(n or 0))
            else:
                _add(pn, mc, "aoi_t_qty", int(n or 0))
    except Exception:
        pass

    try:
        ts = func.coalesce(PreOvenAoiBoardResult.tested_at, PreOvenAoiBoardResult.synced_at)
        rows = (
            db.query(PreOvenAoiBoardResult.purchase_no, PreOvenAoiBoardResult.model_code, func.count())
            .filter(
                PreOvenAoiBoardResult.purchase_no.in_(pns),
                ts >= day_start,
                ts < day_end,
            )
            .group_by(PreOvenAoiBoardResult.purchase_no, PreOvenAoiBoardResult.model_code)
            .all()
        )
        for pn, mc, n in rows:
            _add(pn, mc, "pre_oven_aoi_qty", int(n or 0))
    except Exception:
        pass

    try:
        ts = func.coalesce(PostOvenAoiBoardResult.tested_at, PostOvenAoiBoardResult.synced_at)
        rows = (
            db.query(PostOvenAoiBoardResult.purchase_no, PostOvenAoiBoardResult.model_code, func.count())
            .filter(
                PostOvenAoiBoardResult.purchase_no.in_(pns),
                ts >= day_start,
                ts < day_end,
            )
            .group_by(PostOvenAoiBoardResult.purchase_no, PostOvenAoiBoardResult.model_code)
            .all()
        )
        for pn, mc, n in rows:
            _add(pn, mc, "post_oven_aoi_qty", int(n or 0))
    except Exception:
        pass

    try:
        ts = func.coalesce(IctBoardResult.tested_at, IctBoardResult.synced_at)
        rows = (
            db.query(IctBoardResult.purchase_no, IctBoardResult.model_code, func.count())
            .filter(
                IctBoardResult.purchase_no.in_(pns),
                ts >= day_start,
                ts < day_end,
            )
            .group_by(IctBoardResult.purchase_no, IctBoardResult.model_code)
            .all()
        )
        for pn, mc, n in rows:
            _add(pn, mc, "ict_test_qty", int(n or 0))
    except Exception:
        pass

    try:
        from ate_sync import _finished_purchase_nos, _norm_aging_phase

        finished_pns = _finished_purchase_nos(db, list(pns))
        ts = func.coalesce(AteBoardResult.tested_at, AteBoardResult.synced_at)
        rows = (
            db.query(
                AteBoardResult.purchase_no,
                AteBoardResult.part_no,
                AteBoardResult.program_name,
                func.count(),
            )
            .filter(
                AteBoardResult.purchase_no.in_(pns),
                ts >= day_start,
                ts < day_end,
            )
            .group_by(
                AteBoardResult.purchase_no,
                AteBoardResult.part_no,
                AteBoardResult.program_name,
            )
            .all()
        )
        for pn, mc, prog, n in rows:
            phase = _norm_aging_phase(prog)
            if phase == "老化前":
                field = "assy_fct_qty"
            elif phase == "老化后":
                field = "assy_aging_qty"
            elif (pn or "").strip() in finished_pns:
                field = "assy_fct_qty"
            else:
                field = "ate_test_qty"
            _add(pn, mc, field, int(n or 0))
    except Exception:
        pass

    try:
        rows = (
            db.query(StationManualConfirm.purchase_no, StationManualConfirm.model_code, func.count())
            .filter(
                StationManualConfirm.purchase_no.in_(pns),
                StationManualConfirm.station == "prep",
                StationManualConfirm.status == "done",
                StationManualConfirm.confirmed_at >= day_start,
                StationManualConfirm.confirmed_at < day_end,
            )
            .group_by(StationManualConfirm.purchase_no, StationManualConfirm.model_code)
            .all()
        )
        for pn, mc, n in rows:
            _add(pn, mc, "prep_qty", int(n or 0))
    except Exception:
        pass

    return out


def _classify_pf(result: str | None) -> str:
    """PASS / FAIL / OTHER（未知不计入良不良）。"""
    s = (result or "").strip().upper()
    if s in ("PASS", "OK", "合格", "通过", "PASSED", "PASSSED"):
        return "PASS"
    if s in ("FAIL", "FALL", "NG", "STOP", "不合格", "失败", "不通过", "FAILED", "FAILLED"):
        return "FAIL"
    return "OTHER"


def _empty_pf_map() -> dict[str, dict[str, int]]:
    return {k: {"pass": 0, "fail": 0} for k in _PROGRESS_SUMMARY_QTY_FIELDS}


def _day_station_quality_by_purchase(
    db: Session,
    purchase_nos: list[str],
    day_start: datetime,
    day_end: datetime,
) -> dict[tuple[str, str], dict[str, dict[str, int]]]:
    """当日各工序良/不良（机台看 result；工序扫码记良品，维修单 opened 记不良）。"""
    pns = [p for p in {(x or "").strip() for x in purchase_nos} if p]
    out: dict[tuple[str, str], dict[str, dict[str, int]]] = {}
    if not pns:
        return out

    def _bump(pn: str | None, model_code: str | None, field: str, kind: str, n: int = 1) -> None:
        key_pn = (pn or "").strip()
        if not key_pn or n <= 0 or field not in _PROGRESS_SUMMARY_QTY_FIELDS or kind not in ("pass", "fail"):
            return
        key = (key_pn, _progress_model_key(model_code))
        bucket = out.get(key)
        if bucket is None:
            bucket = _empty_pf_map()
            out[key] = bucket
        bucket[field][kind] += int(n)

    # 工序扫码：过站记良品（判不良走维修单，不在此表落 FAIL）
    try:
        rows = (
            db.query(
                ProcessScanRecord.purchase_no,
                ProcessScanRecord.model_code,
                ProcessScanRecord.station,
                func.count(),
            )
            .filter(
                ProcessScanRecord.purchase_no.in_(pns),
                ProcessScanRecord.scanned_at >= day_start,
                ProcessScanRecord.scanned_at < day_end,
            )
            .group_by(
                ProcessScanRecord.purchase_no,
                ProcessScanRecord.model_code,
                ProcessScanRecord.station,
            )
            .all()
        )
        for pn, mc, st, n in rows:
            field = _PROCESS_STATION_TO_QTY.get((st or "").strip().lower())
            if field:
                _bump(pn, mc, field, "pass", int(n or 0))
    except Exception:
        pass

    # 人工工序不良：维修单开立时间落入窗口
    try:
        from models import BoardRepairTicket

        rows = (
            db.query(
                BoardRepairTicket.purchase_no,
                BoardRepairTicket.model_code,
                BoardRepairTicket.fail_station,
                func.count(),
            )
            .filter(
                BoardRepairTicket.purchase_no.in_(pns),
                BoardRepairTicket.opened_at >= day_start,
                BoardRepairTicket.opened_at < day_end,
            )
            .group_by(
                BoardRepairTicket.purchase_no,
                BoardRepairTicket.model_code,
                BoardRepairTicket.fail_station,
            )
            .all()
        )
        for pn, mc, st, n in rows:
            field = _PROCESS_STATION_TO_QTY.get((st or "").strip().lower())
            if field:
                _bump(pn, mc, field, "fail", int(n or 0))
    except Exception:
        pass

    def _device_pf(model, field: str, model_col=None, *, side_split: bool = False) -> None:
        try:
            ts = func.coalesce(model.tested_at, model.synced_at) if hasattr(model, "synced_at") else model.tested_at
            mc_col = model_col if model_col is not None else model.model_code
            cols = [model.purchase_no, mc_col, model.result]
            if side_split:
                cols.append(model.side)
            cols.append(func.count())
            qy = db.query(*cols).filter(model.purchase_no.in_(pns), ts >= day_start, ts < day_end)
            group_cols = [model.purchase_no, mc_col, model.result]
            if side_split:
                group_cols.append(model.side)
            rows = qy.group_by(*group_cols).all()
            if side_split:
                from device_board_archive import classify_aoi_tb_side

                for pn, mc, result, side, n in rows:
                    kind = _classify_pf(result)
                    if kind == "OTHER":
                        continue
                    tb = classify_aoi_tb_side(side) or "T"
                    f = "aoi_b_qty" if tb == "B" else "aoi_t_qty"
                    _bump(pn, mc, f, "pass" if kind == "PASS" else "fail", int(n or 0))
            else:
                for pn, mc, result, n in rows:
                    kind = _classify_pf(result)
                    if kind == "OTHER":
                        continue
                    _bump(pn, mc, field, "pass" if kind == "PASS" else "fail", int(n or 0))
        except Exception:
            pass

    _device_pf(AoiBoardResult, "aoi_t_qty", side_split=True)
    _device_pf(PreOvenAoiBoardResult, "pre_oven_aoi_qty")
    _device_pf(PostOvenAoiBoardResult, "post_oven_aoi_qty")
    _device_pf(IctBoardResult, "ict_test_qty")
    try:
        from ate_sync import _finished_purchase_nos, _norm_aging_phase

        finished_pns = _finished_purchase_nos(db, list(pns))
        ts = func.coalesce(AteBoardResult.tested_at, AteBoardResult.synced_at)
        rows = (
            db.query(
                AteBoardResult.purchase_no,
                AteBoardResult.part_no,
                AteBoardResult.program_name,
                AteBoardResult.result,
                func.count(),
            )
            .filter(AteBoardResult.purchase_no.in_(pns), ts >= day_start, ts < day_end)
            .group_by(
                AteBoardResult.purchase_no,
                AteBoardResult.part_no,
                AteBoardResult.program_name,
                AteBoardResult.result,
            )
            .all()
        )
        for pn, mc, prog, result, n in rows:
            kind = _classify_pf(result)
            if kind == "OTHER":
                continue
            phase = _norm_aging_phase(prog)
            if phase == "老化前":
                field = "assy_fct_qty"
            elif phase == "老化后":
                field = "assy_aging_qty"
            elif (pn or "").strip() in finished_pns:
                field = "assy_fct_qty"
            else:
                field = "ate_test_qty"
            _bump(pn, mc, field, "pass" if kind == "PASS" else "fail", int(n or 0))
    except Exception:
        pass

    # 成型确认：全部记良品
    try:
        rows = (
            db.query(StationManualConfirm.purchase_no, StationManualConfirm.model_code, func.count())
            .filter(
                StationManualConfirm.purchase_no.in_(pns),
                StationManualConfirm.station == "prep",
                StationManualConfirm.status == "done",
                StationManualConfirm.confirmed_at >= day_start,
                StationManualConfirm.confirmed_at < day_end,
            )
            .group_by(StationManualConfirm.purchase_no, StationManualConfirm.model_code)
            .all()
        )
        for pn, mc, n in rows:
            _bump(pn, mc, "prep_qty", "pass", int(n or 0))
    except Exception:
        pass

    return out


def _lookup_progress_bucket(
    buckets: dict[tuple[str, str], dict],
    purchase_no: str,
    product_goods_no: str,
) -> dict | None:
    """按料号精确/兼容匹配当日桶；无料号活动不串到其它料号。"""
    pn = (purchase_no or "").strip()
    if not pn:
        return None
    goods_key = _progress_model_key(product_goods_no)
    if goods_key:
        hit = buckets.get((pn, goods_key))
        if hit:
            return hit
        try:
            from aoi_match_service import models_compatible

            for (p, m), val in buckets.items():
                if p == pn and m and models_compatible(m, product_goods_no or ""):
                    return val
        except Exception:
            pass
        return None
    # 行无料号：仅当该 PO 当日只有一个料号桶时才回落
    same = [(k, v) for k, v in buckets.items() if k[0] == pn]
    if len(same) == 1:
        return same[0][1]
    return buckets.get((pn, ""))


def build_progress_summary(
    db: Session,
    *,
    keyword: str = "",
    completed: str = "incomplete",
    srm_status: str = "",
    date_from: str = "",
    date_to: str = "",
    date_field: str = "purchase",
    receive_filter: str = "all",
    customer_id: str = "",
    controlled: str = "all",
    incomplete_only: bool = False,
    new_only: bool = False,
    biz_kind: str = "processing",
    workorder_filter: str = "has",
    device_data: str = "all",
    so_id: Optional[int] = None,
    purchase_no: str = "",
    model_code: str = "",
    day: str = "",
    days: int = 3,
    limit: int = 200,
    skip_prune: bool = False,
    lean: bool = False,
    skip_matched_count: bool = False,
) -> dict:
    """推送/过站汇总核心。lean/skip_* 供今日生产快路径。"""
    if incomplete_only:
        completed = "incomplete"
    day_start, day_end, day_from, day_to, days_n = _china_day_window(day, days)
    if not skip_prune:
        _prune_orphan_progress(db)
    if so_id and int(so_id) > 0:
        _ensure_so_progress(db, int(so_id))

    # 先找「窗口内有推送/过站」的（采购单+料号），再与列表筛选求交
    day_activity = _last_push_activity_by_purchase(db, None, day_start=day_start, day_end=day_end)
    day_pns = sorted({pn for pn, _mc in day_activity.keys() if pn})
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
        purchase_no=purchase_no,
        model_code=model_code,
    )
    if so_id and int(so_id) > 0:
        prefix = f"ems_so|{int(so_id)}|"
        q = q.filter(SrmOrder.line_key.like(f"{prefix}%"))
    matched_total = 0 if skip_matched_count else q.count()
    empty_pf = _empty_pf_map()
    if not day_pns:
        return {
            "matched_total": matched_total,
            "summarized": 0,
            "scanned_lines": 0,
            "limit": limit,
            "truncated": False,
            "day": day_to,
            "day_from": day_from,
            "day_to": day_to,
            "days": days_n,
            "day_only": days_n <= 1,
            "latest_at": "",
            "latest_source": "",
            "latest_purchase_no": "",
            "station_totals": _empty_qty_map(),
            "station_pass_totals": {k: 0 for k in _PROGRESS_SUMMARY_QTY_FIELDS},
            "station_fail_totals": {k: 0 for k in _PROGRESS_SUMMARY_QTY_FIELDS},
            "pass_total": 0,
            "fail_total": 0,
            "items": [],
        }

    q = q.filter(SrmOrder.purchase_no.in_(day_pns))
    # 多料号同 PO：多取一些行再按料号过滤，避免只拿到未过站的料号行
    fetch_n = min(max(limit * 8, limit), 2000)
    orders = q.order_by(*_orders_list_order_by()).limit(fetch_n).all()
    rows = _serialize_orders(
        orders,
        db,
        include_device_stats=False,
        include_live_kit=False,
        lean=bool(lean),
    )
    pns = [(r.purchase_no or "").strip() for r in rows if (r.purchase_no or "").strip()]
    day_counts = _day_station_counts_by_purchase(db, pns, day_start, day_end)
    day_quality = _day_station_quality_by_purchase(db, pns, day_start, day_end)
    station_totals = _empty_qty_map()
    station_pass_totals = {k: 0 for k in _PROGRESS_SUMMARY_QTY_FIELDS}
    station_fail_totals = {k: 0 for k in _PROGRESS_SUMMARY_QTY_FIELDS}
    items: list[dict] = []
    latest_at: datetime | None = None
    latest_source = ""
    latest_purchase_no = ""
    for row in rows:
        pn = (row.purchase_no or "").strip()
        goods = (row.product_goods_no or "").strip()
        act = _lookup_progress_bucket(day_activity, pn, goods) or {}
        qty_map = dict(_lookup_progress_bucket(day_counts, pn, goods) or _empty_qty_map())
        pf_map = _lookup_progress_bucket(day_quality, pn, goods) or empty_pf
        pass_map = {k: int((pf_map.get(k) or {}).get("pass") or 0) for k in _PROGRESS_SUMMARY_QTY_FIELDS}
        fail_map = {k: int((pf_map.get(k) or {}).get("fail") or 0) for k in _PROGRESS_SUMMARY_QTY_FIELDS}
        # 工序不良在维修单：把 fail 并入展示总量，避免「只有良品数」
        for k in _PROGRESS_SUMMARY_QTY_FIELDS:
            qv = int(qty_map.get(k) or 0)
            fv = int(fail_map.get(k) or 0)
            pv = int(pass_map.get(k) or 0)
            if fv > 0 and qv < pv + fv:
                qty_map[k] = pv + fv
        scan_total = sum(int(v or 0) for v in qty_map.values())
        row_pass = sum(pass_map.values())
        row_fail = sum(fail_map.values())
        # 有本行数量但活动落在空料号桶时（如旧 ATE），借用空桶时间；无数量不借，避免同 PO 其它料号被带出
        if not act.get("last_at") and scan_total > 0:
            act = day_activity.get((pn, "")) or act
        last_at = act.get("last_at")
        first_at = act.get("first_at")
        last_source = act.get("last_source") or ""
        if not last_at and scan_total <= 0:
            continue
        if scan_total <= 0:
            # 窗口内有时间痕迹但计数为 0 时仍展示一行，避免「有推送却空白」
            scan_total = 1
        for k, v in qty_map.items():
            station_totals[k] += int(v or 0)
            station_pass_totals[k] += int(pass_map.get(k) or 0)
            station_fail_totals[k] += int(fail_map.get(k) or 0)
        if latest_at is None or last_at > latest_at:
            latest_at = last_at
            latest_source = last_source
            latest_purchase_no = pn
        item = {
            "line_key": row.line_key,
            "purchase_no": row.purchase_no,
            "customer_name": row.customer_name or "",
            "customer_code": row.customer_code or "",
            "product_goods_no": row.product_goods_no or "",
            "product_goods_name": row.product_goods_name or "",
            "batch_pur_qty": float(row.batch_pur_qty or 0),
            "stuck_label": row.stuck_label or "",
            "stuck_station": row.stuck_station or "",
            "so_id": row.so_id,
            "scan_total": scan_total,
            "pass_total": row_pass,
            "fail_total": row_fail,
            "last_at": _fmt_activity_dt(last_at),
            "first_at": _fmt_activity_dt(first_at),
            "last_source": last_source,
            **qty_map,
        }
        for k in _PROGRESS_SUMMARY_QTY_FIELDS:
            item[f"{k}_pass"] = pass_map[k]
            item[f"{k}_fail"] = fail_map[k]
        items.append(item)
    items.sort(
        key=lambda x: (
            x.get("last_at") or "",
            int(x.get("scan_total") or 0),
            str(x.get("purchase_no") or ""),
        ),
        reverse=True,
    )
    pass_total = sum(station_pass_totals.values())
    fail_total = sum(station_fail_totals.values())
    # 按 limit 截断返回行；KPI 仍按全量累计。此前写死 items[:80] 会在多线同时生产时漏单。
    capped = items[: max(1, int(limit or 200))]
    return {
        "matched_total": matched_total,
        "summarized": len(items),
        "scanned_lines": len(items),
        "limit": limit,
        "truncated": len(items) > len(capped) or len(day_pns) > len({(r.purchase_no or "").strip() for r in orders}),
        "day": day_to,
        "day_from": day_from,
        "day_to": day_to,
        "days": days_n,
        "day_only": days_n <= 1,
        "latest_at": _fmt_activity_dt(latest_at),
        "latest_source": latest_source,
        "latest_purchase_no": latest_purchase_no,
        "station_totals": station_totals,
        "station_pass_totals": station_pass_totals,
        "station_fail_totals": station_fail_totals,
        "pass_total": pass_total,
        "fail_total": fail_total,
        "items": capped,
    }


@router.get("/progress-summary")
def progress_summary(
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
    workorder_filter: str = Query(
        "has",
        pattern="^(all|has|missing)$",
        description="默认 has=已下达（有加工单）",
    ),
    device_data: str = Query(
        "all",
        pattern="^(all|has_ate|no_ate|has_ict|no_ict|has_aoi|no_aoi)$",
    ),
    so_id: Optional[int] = Query(None),
    purchase_no: str = "",
    model_code: str = "",
    day: str = Query("", description="锚定日 YYYY-MM-DD（窗口末日），默认中国时区当天"),
    days: int = Query(3, ge=1, le=31, description="汇总窗口天数（含锚定日），默认近 3 天"),
    limit: int = Query(200, ge=1, le=500, description="窗口内有推送的订单最多返回行数"),
    db: Session = Depends(get_db),
):
    """订单进度：推送/过站汇总（默认近 3 天；数量为窗口内推送/过站条数）。"""
    return build_progress_summary(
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
        purchase_no=purchase_no,
        model_code=model_code,
        day=day,
        days=days,
        limit=limit,
    )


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
    workorder_filter: str = "has",
    date_field: str = "purchase",
    device_data: str = "all",
    purchase_no: str = "",
    model_code: str = "",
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
        purchase_no,
        model_code,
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
    workorder_filter: str = Query(
        "has",
        pattern="^(all|has|missing)$",
        description="默认 has=已下达（有加工单）",
    ),
    device_data: str = Query(
        "all",
        pattern="^(all|has_ate|no_ate|has_ict|no_ict|has_aoi|no_aoi)$",
    ),
    purchase_no: str = Query("", description="精确销售/采购单号"),
    model_code: str = Query("", description="精确料号/机型"),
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
        purchase_no,
        model_code,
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
        purchase_no,
        model_code,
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
        purchase_no=purchase_no,
        model_code=model_code,
    )
    orders = q.order_by(*_orders_list_order_by()).all()
    content = build_orders_xlsx(orders)
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": export_content_disposition()},
    )
