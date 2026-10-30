"""清空手工/测试业务数据与主数据（保留登录账号 users、单据号序列）。

用法（在 backend 目录、venv 下）:
  python scripts/wipe_test_and_master_data.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import text

from database import SessionLocal, engine


# 按依赖从叶到根；不存在的表自动跳过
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
    # 生产 / 委外 / 派工
    "production_dispatch_lines",
    "production_dispatches",
    "prod_material_lines",
    "prod_material_docs",
    "production_barcodes",
    "production_qas",
    "fg_receipts",
    "production_orders",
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
    "pre_production_plan_lines",
    "pre_production_plans",
    "customer_supply_returns",
    "customer_supply_lines",
    "customer_supply_orders",
    # 采购 / 计划
    "purchase_return_lines",
    "purchase_returns",
    "purchase_receipt_lines",
    "purchase_receipts",
    "purchase_inspect_lines",
    "purchase_inspects",
    "purchase_arrival_barcodes",
    "purchase_order_lines",
    "purchase_orders",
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
    # 销售 / 备货 / 售前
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
    # 库存
    "stocktake_lines",
    "stocktake_docs",
    "transfer_lines",
    "transfer_docs",
    "warehouse_movements",
    "stock_ledger",
    "stock_returns",
    "stock_issues",
    "stock_in_records",
    "warehouse_sheet_snapshots",
    "warehouse_workbook_snapshots",
    "warehouse_materials",
    "material_mount_profiles",
    # 工程 BOM
    "eng_issue_print_logs",
    "eng_review_inbox",
    "eng_order_hides",
    "pcb_gerber_packages",
    "pcb_placement_lines",
    "pcb_placement_files",
    "pcb_refmap_files",
    "bom_lines",
    "bom_models",
    "material_control_changes",
    "material_control_orders",
    "material_control_groups",
    "material_controls",
    "substitution_rules",
    "model_process_routes",
    "model_tooling_entries",
    # 主数据
    "erp_price_items",
    "erp_stock_products",
    "erp_customers",
    "erp_suppliers",
    "erp_warehouses",
    # 组织（角色保留系统预置，下面单独处理）
    "org_positions",
    "hr_leave_records",
    "hr_employees",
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
            n = conn.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar() or 0
            conn.execute(text(f"DELETE FROM {t}"))
            deleted.append((t, int(n)))
        # 部门全清（启动 ensure_org_defaults 会重建默认）
        if table_exists(conn, "org_departments"):
            n = conn.execute(text("SELECT COUNT(*) FROM org_departments")).scalar() or 0
            conn.execute(text("DELETE FROM org_departments"))
            deleted.append(("org_departments", int(n)))
        # 非系统角色清掉；系统角色保留
        if table_exists(conn, "org_roles"):
            n = conn.execute(text("DELETE FROM org_roles WHERE COALESCE(is_system,0)=0")).rowcount
            deleted.append(("org_roles(non-system)", int(n or 0)))
        conn.execute(text("PRAGMA foreign_keys=ON"))

    # 重建默认仓 + 默认组织
    db = SessionLocal()
    try:
        from master_data_service import ensure_master_defaults
        from org_service import ensure_org_defaults

        ensure_master_defaults(db)
        ensure_org_defaults(db)
        db.commit()
        print("已重建默认仓库与默认组织架构")
    finally:
        db.close()

    print("--- 已删除 ---")
    for t, n in deleted:
        if n:
            print(f"  {t}: {n}")
    print(f"跳过不存在表: {len(skipped)}")
    print("保留: users / org_roles(系统) / doc_number_seqs 等")


if __name__ == "__main__":
    main()
