"""销售单作废/删除时联动清理：生产进度、加工单、过板及相关下游。

规则：销售单没了，对应进度行、加工单、扫码/AOI 等过板数据不得残留。
"""
from __future__ import annotations

from typing import Any, Iterable

from sqlalchemy import text
from sqlalchemy.orm import Session

from models import (
    ErpSalesOrder,
    ErpSalesOrderLine,
    ProductionOrder,
    SrmOrder,
)


def _keys_for_so(so: ErpSalesOrder) -> list[str]:
    out: list[str] = []
    for v in (getattr(so, "so_no", None), getattr(so, "external_po_no", None)):
        s = (v or "").strip()
        if s and s not in out:
            out.append(s)
    return out


def _exec_delete(db: Session, sql: str, params: dict[str, Any]) -> int:
    """单表删除；失败只回滚本语句（SAVEPOINT），不吞掉整单清理事务。"""
    try:
        db.execute(text("SAVEPOINT ems_so_purge"))
        r = db.execute(text(sql), params)
        db.execute(text("RELEASE SAVEPOINT ems_so_purge"))
        return int(r.rowcount or 0)
    except Exception:
        try:
            db.execute(text("ROLLBACK TO SAVEPOINT ems_so_purge"))
        except Exception:
            pass
        # 表不存在等：跳过，不阻断主流程
        return 0


def _delete_by_purchase_nos(db: Session, table: str, purchase_nos: Iterable[str], *, col: str = "purchase_no") -> int:
    nos = [p for p in purchase_nos if p]
    if not nos:
        return 0
    # 逐个删，避免空 IN / 驱动差异
    n = 0
    for pn in nos:
        n += _exec_delete(db, f"DELETE FROM {table} WHERE {col} = :pn", {"pn": pn})
    return n


def purge_sales_order_downstream(
    db: Session,
    so: ErpSalesOrder,
    *,
    remove_header: bool = False,
) -> dict[str, int]:
    """清掉本销售单的进度 / 加工单 / 过板及计划锁帐等下游。

    remove_header=True 时连销售单头+行一并物理删除（草稿/作废删单用）。
    """
    so_id = int(so.id)
    keys = _keys_for_so(so)
    stats: dict[str, int] = {}

    # 1) 加工单（先取号，再清过板/进度里挂的 MO）
    from sqlalchemy import or_

    mo_conds = [ProductionOrder.source_so_id == so_id]
    if keys:
        mo_conds.append(ProductionOrder.source_so_no.in_(keys))
    mos = db.query(ProductionOrder).filter(or_(*mo_conds)).all()
    mo_nos = [(m.mo_no or "").strip() for m in mos if (m.mo_no or "").strip()]
    mo_ids = [int(m.id) for m in mos]

    # 2) 生产进度投影
    n = (
        db.query(SrmOrder)
        .filter(SrmOrder.line_key.like(f"ems_so|{so_id}|%"))
        .delete(synchronize_session=False)
    )
    stats["srm_by_line_key"] = int(n or 0)
    for pn in keys:
        n = db.query(SrmOrder).filter(SrmOrder.purchase_no == pn).delete(synchronize_session=False)
        stats["srm_by_purchase"] = stats.get("srm_by_purchase", 0) + int(n or 0)
    for mo_no in mo_nos:
        n = (
            db.query(SrmOrder)
            .filter((SrmOrder.line_key == f"ems|{mo_no}") | (SrmOrder.workorder_no == mo_no))
            .delete(synchronize_session=False)
        )
        stats["srm_by_mo"] = stats.get("srm_by_mo", 0) + int(n or 0)

    # 3) 过板 / 设备结果 / 条码（按销售单号）
    board_tables = [
        ("aoi_board_results", "purchase_no"),
        ("aoi_board_results_archive", "purchase_no"),
        ("aoi_qc_overrides", "purchase_no"),
        ("pre_oven_aoi_board_results", "purchase_no"),
        ("pre_oven_aoi_qc_records", "purchase_no"),
        ("ate_board_results", "purchase_no"),
        ("ict_board_results", "purchase_no"),
        ("ict_board_results_archive", "purchase_no"),
        ("process_scan_records", "purchase_no"),
        ("order_scans", "purchase_no"),
        ("smt_bind_records", "purchase_no"),
        ("barcode_print_records", "purchase_no"),
        ("barcode_bind_ranges", "purchase_no"),
        ("laser_batches", "purchase_no"),
        ("board_repair_tickets", "purchase_no"),
        ("dip_first_article_sessions", "purchase_no"),
        ("smt_ipqc_sessions", "purchase_no"),
        ("smt_station_files", "purchase_no"),
        ("smt_station_rows", "purchase_no"),
        ("shipment_boxes", "purchase_no"),
        ("shipments", "purchase_no"),
        ("production_schedules", "purchase_no"),
        ("production_master_plans", "purchase_no"),
        ("material_control_orders", "purchase_no"),
        ("eng_issue_print_logs", "purchase_no"),
        ("eng_order_hides", "purchase_no"),
        ("eng_review_inbox", "purchase_no"),
        ("pcb_gerber_packages", "purchase_no"),
        ("pcb_placement_files", "purchase_no"),
        ("pcb_refmap_files", "purchase_no"),
    ]
    for table, col in board_tables:
        stats[table] = _delete_by_purchase_nos(db, table, keys, col=col)

    stats["process_station_records"] = _delete_by_purchase_nos(
        db, "process_station_records", keys, col="so_no"
    )
    for mo_no in mo_nos:
        stats["process_station_by_mo"] = stats.get("process_station_by_mo", 0) + _exec_delete(
            db, "DELETE FROM process_station_records WHERE mo_no = :m", {"m": mo_no}
        )

    # 4) 领料/成品/发料等挂加工单
    for mo_id in mo_ids:
        stats["fg_receipts"] = stats.get("fg_receipts", 0) + _exec_delete(
            db, "DELETE FROM fg_receipts WHERE mo_id = :id", {"id": mo_id}
        )
        stats["prod_material_docs"] = stats.get("prod_material_docs", 0) + _exec_delete(
            db, "DELETE FROM prod_material_docs WHERE mo_id = :id", {"id": mo_id}
        )
        stats["production_qas"] = stats.get("production_qas", 0) + _exec_delete(
            db, "DELETE FROM production_qas WHERE mo_id = :id", {"id": mo_id}
        )
    for mo_no in mo_nos:
        stats["fg_by_mo_no"] = stats.get("fg_by_mo_no", 0) + _exec_delete(
            db, "DELETE FROM fg_receipts WHERE mo_no = :m", {"m": mo_no}
        )
        stats["prod_mat_by_mo_no"] = stats.get("prod_mat_by_mo_no", 0) + _exec_delete(
            db, "DELETE FROM prod_material_docs WHERE mo_no = :m", {"m": mo_no}
        )
        stats["dispatch_lines"] = stats.get("dispatch_lines", 0) + _exec_delete(
            db, "DELETE FROM production_dispatch_lines WHERE mo_no = :m", {"m": mo_no}
        )

    # 5a) 锁料：尽量先解锁还账，再删锁单/明细（避免库存悬空）
    try:
        from mc_kitting_lock import unlock_and_restore_so_materials

        unlock_and_restore_so_materials(db, so_id, "so_cascade_purge")
        stats["material_unlock"] = 1
    except Exception:
        stats["material_unlock"] = 0

    # 5b) 清尾子表 → 清尾主档（按 so_id + 单号）
    stats["pmc_clearance_barcodes"] = _exec_delete(
        db,
        "DELETE FROM pmc_clearance_barcodes WHERE item_id IN "
        "(SELECT id FROM pmc_clearance_items WHERE so_id = :id)",
        {"id": so_id},
    )
    stats["pmc_clearance_rounds"] = _exec_delete(
        db,
        "DELETE FROM pmc_clearance_rounds WHERE item_id IN "
        "(SELECT id FROM pmc_clearance_items WHERE so_id = :id)",
        {"id": so_id},
    )
    for pn in keys:
        stats["pmc_clearance_barcodes"] += _exec_delete(
            db,
            "DELETE FROM pmc_clearance_barcodes WHERE item_id IN "
            "(SELECT id FROM pmc_clearance_items WHERE purchase_no = :pn)",
            {"pn": pn},
        )
        stats["pmc_clearance_rounds"] += _exec_delete(
            db,
            "DELETE FROM pmc_clearance_rounds WHERE item_id IN "
            "(SELECT id FROM pmc_clearance_items WHERE purchase_no = :pn)",
            {"pn": pn},
        )
        stats["pmc_clearance_items"] = stats.get("pmc_clearance_items", 0) + _exec_delete(
            db, "DELETE FROM pmc_clearance_items WHERE purchase_no = :pn", {"pn": pn}
        )
    stats["pmc_clearance_items"] = stats.get("pmc_clearance_items", 0) + _exec_delete(
        db, "DELETE FROM pmc_clearance_items WHERE so_id = :id", {"id": so_id}
    )

    # 5c) 计划 / 锁帐 / 客供 / 出库等挂 so_id（先清子表）
    for sql, label in [
        (
            "DELETE FROM so_material_lock_lines WHERE lock_id IN "
            "(SELECT id FROM so_material_locks WHERE so_id = :id)",
            "so_material_lock_lines",
        ),
        (
            "DELETE FROM pre_production_plan_lines WHERE plan_id IN "
            "(SELECT id FROM pre_production_plans WHERE so_id = :id)",
            "pre_production_plan_lines",
        ),
        (
            "DELETE FROM sales_issue_lines WHERE issue_id IN "
            "(SELECT id FROM sales_issues WHERE so_id = :id)",
            "sales_issue_lines",
        ),
        (
            "DELETE FROM delivery_note_lines WHERE delivery_id IN "
            "(SELECT id FROM delivery_notes WHERE so_id = :id)",
            "delivery_note_lines",
        ),
        (
            "DELETE FROM sales_return_lines WHERE return_id IN "
            "(SELECT id FROM sales_returns WHERE so_id = :id)",
            "sales_return_lines",
        ),
    ]:
        stats[label] = _exec_delete(db, sql, {"id": so_id})

    so_id_tables = [
        ("pmc_schedule_tasks", "so_id"),
        ("pmc_auto_events", "so_id"),
        ("mc_shortage_notices", "so_id"),
        ("so_material_locks", "so_id"),
        ("pre_production_plans", "so_id"),
        ("customer_supply_orders", "so_id"),
        ("sales_issues", "so_id"),
        ("delivery_notes", "so_id"),
        ("sales_returns", "so_id"),
        ("complaint_docs", "so_id"),
        ("agent_handoffs", "so_id"),
        ("so_finance_recons", "so_id"),
        ("production_dispatches", "so_id"),
        ("production_barcodes", "source_so_id"),
    ]
    for table, col in so_id_tables:
        stats[table] = _exec_delete(db, f"DELETE FROM {table} WHERE {col} = :id", {"id": so_id})

    # PMC / MC：按单号兜底（历史行可能未写 so_id）
    for pn in keys:
        for table, col in (
            ("pmc_schedule_tasks", "so_no"),
            ("pmc_schedule_tasks", "external_po_no"),
            ("mc_shortage_notices", "so_no"),
            ("mc_shortage_notices", "external_po_no"),
        ):
            stats[f"{table}_by_{col}"] = stats.get(f"{table}_by_{col}", 0) + _exec_delete(
                db, f"DELETE FROM {table} WHERE {col} = :pn", {"pn": pn}
            )

    # 待办：清尾 / 订单相关
    for pn in keys:
        stats["sys_todos"] = stats.get("sys_todos", 0) + _exec_delete(
            db,
            "DELETE FROM sys_todos WHERE path LIKE :p OR summary LIKE :s",
            {"p": f"%{pn}%", "s": f"%{pn}%"},
        )

    # 计划明细（采购/生产/委外）
    for table in ("purchase_plan_lines", "production_plan_lines", "outsource_plan_lines"):
        stats[table] = _exec_delete(
            db, f"DELETE FROM {table} WHERE source_so_id = :id", {"id": so_id}
        )

    # 明细被级联删光后，空表头会变成「空白计划」；一并作废，避免列表占位假行
    for table in ("production_plans", "purchase_plans", "outsource_plans"):
        line_table = table.replace("_plans", "_plan_lines")
        stats[f"{table}_empty_void"] = _exec_delete(
            db,
            f"""
            UPDATE {table}
               SET status = 'void',
                   updated_at = CURRENT_TIMESTAMP,
                   remark = CASE
                     WHEN coalesce(remark, '') LIKE '%无明细自动作废%' THEN remark
                     WHEN coalesce(remark, '') = '' THEN '无明细自动作废'
                     ELSE remark || ' · 无明细自动作废'
                   END
             WHERE status <> 'void'
               AND NOT EXISTS (
                     SELECT 1 FROM {line_table} ln WHERE ln.plan_id = {table}.id
                   )
            """,
            {},
        )

    # 6) 加工单本身
    if mo_ids:
        n = (
            db.query(ProductionOrder)
            .filter(ProductionOrder.id.in_(mo_ids))
            .delete(synchronize_session=False)
        )
        stats["production_orders"] = int(n or 0)

    # 7) 可选：删销售单头行
    if remove_header:
        n = (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.so_id == so_id)
            .delete(synchronize_session=False)
        )
        stats["so_lines"] = int(n or 0)
        db.delete(so)
        stats["so_header"] = 1

    db.flush()
    return stats
