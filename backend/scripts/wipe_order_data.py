"""清空系统「订单链路」业务数据（销售/SRM/计划/生产/采购/委外/包装/出货/财务对账/过站）。

保留：users、BOM、客户供应商、仓库、MRS 主数据、单号序列等。

用法（backend + venv）:
  python scripts/wipe_order_data.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import text

from database import SessionLocal, engine

# 叶 → 根；不存在的表自动跳过
WIPE_TABLES = [
    # 财务 / 售后 / 出货
    "gl_voucher_lines",
    "gl_vouchers",
    "fin_bills",
    "invoice_regs",
    "receipt_doc_lines",
    "receipt_docs",
    "payment_request_lines",
    "payment_requests",
    "payment_docs",
    "ar_receivable_stubs",
    "ap_payable_stubs",
    "cash_ledgers",
    "so_finance_recons",
    "sales_return_lines",
    "sales_returns",
    "complaint_docs",
    "delivery_note_lines",
    "delivery_notes",
    "sales_issue_barcodes",
    "sales_issue_lines",
    "sales_issues",
    # 包装 / 发货（KGW 路径）
    "shipment_boxes",
    "shipments",
    "shipment_slips",
    "order_scans",
    "legacy_packing_scans",
    "srm_reconciliation",
    # 过站 / 机台 / 维修
    "board_repair_tickets",
    "smt_bind_records",
    "process_scan_records",
    "process_station_records",
    "production_dispatch_lines",
    "production_dispatches",
    "dip_first_article_lines",
    "dip_first_article_sessions",
    "smt_ipqc_lines",
    "smt_ipqc_sessions",
    # 生产
    "prod_material_lines",
    "prod_material_docs",
    "production_barcodes",
    "production_qas",
    "fg_receipts",
    "production_orders",
    # 委外
    "outsource_return_lines",
    "outsource_returns",
    "outsource_receipt_lines",
    "outsource_receipts",
    "outsource_inspect_lines",
    "outsource_inspects",
    "outsource_ship_lines",
    "outsource_ship_docs",
    "outsource_barcodes",
    "outsource_order_lines",
    "outsource_orders",
    # 客供 / 预生产 / 齐套锁
    "pre_production_plan_lines",
    "pre_production_plans",
    "customer_supply_returns",
    "customer_supply_lines",
    "customer_supply_orders",
    "so_material_lock_lines",
    "so_material_locks",
    "mc_kitting_lock_lines",  # 旧名兼容
    "mc_kitting_locks",
    # 智能体交接 / 投诉缺陷
    "agent_handoffs",
    "complaint_images",
    "complaint_records",
    "complaint_import_batches",
    "process_defect_records",
    "process_defect_import_batches",
    # 采购
    "purchase_return_lines",
    "purchase_returns",
    "purchase_receipt_lines",
    "purchase_receipts",
    "purchase_inspect_lines",
    "purchase_inspects",
    "purchase_arrival_barcodes",
    "purchase_order_lines",
    "purchase_orders",
    # 计划 / MRP
    "purchase_plan_lines",
    "purchase_plans",
    "purchase_forecast_lines",
    "purchase_forecasts",
    "production_plan_lines",
    "production_plans",
    "outsource_plan_lines",
    "outsource_plans",
    "customer_forecast_lines",
    "customer_forecasts",
    "mrp_runs",
    "production_schedules",
    "production_master_plans",
    # 销售 / 备货 / 样品（订单侧）
    "erp_sales_order_lines",
    "erp_sales_orders",
    "erp_stock_order_lines",
    "erp_stock_orders",
    "sample_loans",
    "sample_mails",
    "sample_orders",
    "sample_designs",
    "presales_inquiry_lines",
    "presales_inquiries",
    "quote_cost_lines",
    "quote_bom_lines",
    "quote_orders",
    # 一单到底 / SRM 投影
    "srm_orders",
    "order_line_prices",
    "receive_qty_events",
    "receive_qty_snapshots",
    # 工程订单挂靠（不删 BOM 本体）
    "eng_issue_print_logs",
    "eng_review_inbox",
    "eng_order_hides",
    # 库存流水、现存量、货品库存主档（BOM 不删）
    "stocktake_lines",
    "stocktake_docs",
    "transfer_lines",
    "transfer_docs",
    "warehouse_movements",
    "warehouse_materials",
    "stock_ledger",
    "stock_returns",
    "stock_issues",
    "stock_in_records",
    "erp_stock_products",
    # 机台过站结果（跟生产订单，非 BOM）
    "aoi_board_results",
    "aoi_qc_overrides",
    "aoi_sync_files",
    "ate_board_results",
    "ate_sync_files",
    "ict_board_results",
    "ict_sync_files",
    "pre_oven_aoi_board_results",
    "pre_oven_aoi_qc_records",
    "pre_oven_aoi_sync_files",
    "laser_batches",
    "smt_station_rows",
    "smt_station_files",
    "yonglian_sub_sheet_lines",
    "yonglian_sub_sheets",
]


def table_exists(conn, name: str) -> bool:
    row = conn.execute(
        text("SELECT 1 FROM sqlite_master WHERE type='table' AND name=:n LIMIT 1"),
        {"n": name},
    ).fetchone()
    return bool(row)


def main() -> None:
    deleted: list[tuple[str, int]] = []
    skipped: list[str] = []
    with engine.begin() as conn:
        conn.execute(text("PRAGMA foreign_keys=OFF"))
        for t in WIPE_TABLES:
            if not table_exists(conn, t):
                skipped.append(t)
                continue
            n = conn.execute(text(f"SELECT COUNT(*) FROM [{t}]")).scalar() or 0
            conn.execute(text(f"DELETE FROM [{t}]"))
            deleted.append((t, int(n)))
        # 清理自增序列（仅被清的表）
        if table_exists(conn, "sqlite_sequence"):
            names = [t for t, _ in deleted]
            for name in names:
                conn.execute(text("DELETE FROM sqlite_sequence WHERE name=:n"), {"n": name})
        conn.execute(text("PRAGMA foreign_keys=ON"))

    db = SessionLocal()
    try:
        from master_data_service import ensure_master_defaults

        seeded = ensure_master_defaults(db)
        db.commit()
        print("SEED_DEFAULTS", seeded)
    finally:
        db.close()

    print("--- 订单链路已清空 ---")
    total = 0
    for t, n in deleted:
        if n:
            print(f"  {t}: {n}")
            total += n
    print(f"合计删除行: {total}")
    print(f"跳过不存在表: {len(skipped)}")
    print("保留: users / BOM / 客户供应商 / 仓库主档 / MRS / 单号序列")
    print("已清: 订单链路 + 货品库存（结存与货品主档）")


if __name__ == "__main__":
    main()
