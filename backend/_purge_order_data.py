# -*- coding: utf-8 -*-
"""一次性清理：清订单业务单据，保留 BOM/仓库/人事/系统/品质/客户档案。"""
from __future__ import annotations

import os
from sqlalchemy import create_engine, text

KEEP = [
    # system
    "users",
    "org_departments",
    "org_positions",
    "org_roles",
    "ops_audit_logs",
    "sync_logs",
    "doc_number_seqs",
    # hr
    "hr_employees",
    "hr_leave_records",
    # customer
    "erp_customers",
    # warehouse
    "warehouse_materials",
    "material_mount_profiles",
    "stock_in_records",
    "stock_issues",
    "stock_returns",
    "stock_ledger",
    "warehouse_movements",
    "warehouse_workbook_snapshots",
    "warehouse_sheet_snapshots",
    "erp_warehouses",
    "erp_stock_products",
    "material_lots",
    "stocktake_docs",
    "stocktake_lines",
    "transfer_docs",
    "transfer_lines",
    "excel_import_logs",
    "customer_supply_orders",
    "customer_supply_lines",
    "customer_supply_returns",
    # bom / eng master
    "bom_models",
    "bom_lines",
    "bom_import_maps",
    "substitution_rules",
    "yonglian_sub_sheets",
    "yonglian_sub_sheet_lines",
    "model_process_routes",
    "model_tooling_entries",
    "material_controls",
    "material_control_groups",
    "material_control_changes",
    "pcb_placement_files",
    "pcb_placement_lines",
    "pcb_refmap_files",
    "pcb_gerber_packages",
    # quality
    "aoi_board_results",
    "aoi_sync_files",
    "aoi_qc_overrides",
    "pre_oven_aoi_board_results",
    "pre_oven_aoi_sync_files",
    "pre_oven_aoi_qc_records",
    "process_defect_import_batches",
    "process_defect_records",
    "complaint_import_batches",
    "complaint_records",
    "complaint_images",
    "ict_board_results",
    "ict_sync_files",
    "ate_board_results",
    "ate_sync_files",
    "process_scan_records",
    "smt_bind_records",
    "board_repair_tickets",
    "dip_first_article_sessions",
    "dip_first_article_lines",
    "smt_ipqc_sessions",
    "smt_ipqc_lines",
    "smt_station_files",
    "smt_station_rows",
    "qa_monthly_sync_files",
    "qa_monthly_sync_runs",
    "qa_lot_inspect_records",
    "qa_repair_records",
    "qa_event_records",
    "laser_batches",
    # other master
    "erp_suppliers",
    "erp_price_items",
    "cash_accounts",
    "gl_accounts",
    "gl_periods",
    "fixed_assets",
]

CLEAR = [
    "srm_orders",
    "internal_wo_daily_seq",
    "order_scans",
    "legacy_packing_scans",
    "shipment_slips",
    "shipments",
    "shipment_boxes",
    "srm_reconciliation",
    "receive_qty_snapshots",
    "receive_qty_events",
    "order_line_prices",
    "quote_cost_lines",
    "quote_bom_lines",
    "quote_orders",
    "production_schedules",
    "production_master_plans",
    "presales_inquiry_lines",
    "presales_inquiries",
    "sample_designs",
    "sample_mails",
    "sample_loans",
    "sample_orders",
    "erp_sales_order_lines",
    "erp_sales_orders",
    "erp_stock_order_lines",
    "erp_stock_orders",
    "customer_forecast_lines",
    "customer_forecasts",
    "purchase_forecast_lines",
    "purchase_forecasts",
    "mrp_runs",
    "purchase_plan_lines",
    "purchase_plans",
    "production_plan_lines",
    "production_plans",
    "outsource_plan_lines",
    "outsource_plans",
    "purchase_arrival_barcodes",
    "purchase_inspect_lines",
    "purchase_inspects",
    "purchase_receipt_lines",
    "purchase_receipts",
    "purchase_return_lines",
    "purchase_returns",
    "purchase_order_lines",
    "purchase_orders",
    "ap_payable_stubs",
    "process_station_records",
    "production_barcodes",
    "prod_material_lines",
    "prod_material_docs",
    "production_qas",
    "fg_receipts",
    "production_orders",
    "outsource_ship_lines",
    "outsource_ship_docs",
    "outsource_barcodes",
    "outsource_inspect_lines",
    "outsource_inspects",
    "outsource_receipt_lines",
    "outsource_receipts",
    "outsource_return_lines",
    "outsource_returns",
    "outsource_order_lines",
    "outsource_orders",
    "sales_issue_barcodes",
    "sales_issue_lines",
    "sales_issues",
    "delivery_note_lines",
    "delivery_notes",
    "ar_receivable_stubs",
    "complaint_docs",
    "sales_return_lines",
    "sales_returns",
    "so_finance_recons",
    "payment_request_lines",
    "payment_requests",
    "payment_docs",
    "receipt_doc_lines",
    "receipt_docs",
    "invoice_regs",
    "fin_bills",
    "cash_ledgers",
    "gl_voucher_lines",
    "gl_vouchers",
    "pre_production_plan_lines",
    "pre_production_plans",
    "production_dispatch_lines",
    "production_dispatches",
    "agent_handoffs",
    "so_material_lock_lines",
    "so_material_locks",
    "scan_pick_lines",
    "scan_pick_docs",
    "sn_process_logs",
    "pcba_sns",
    "barcode_print_records",
    "barcode_bind_ranges",
    "scan_events",
    "eng_review_inbox",
    "eng_order_hides",
    "eng_issue_print_logs",
    "material_control_orders",
    "prod_line_day_members",
    "prod_line_day_rosters",
    "prod_line_stops",
]


def main() -> None:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("DATABASE_URL required")
    engine = create_engine(url)

    with engine.begin() as conn:
        existing = {
            r[0]
            for r in conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname='public'")
            )
        }

        keep = list(KEEP)
        for t in sorted(existing):
            if t.endswith("_archive") and t.startswith(
                ("aoi_", "ict_", "ate_", "pre_oven_")
            ):
                if t not in keep:
                    keep.append(t)

        overlap = set(CLEAR) & set(keep)
        if overlap:
            raise SystemExit(f"KEEP/CLEAR overlap: {overlap}")

        keep_before = {}
        for t in keep:
            if t in existing:
                keep_before[t] = int(
                    conn.execute(text(f'SELECT COUNT(*) FROM "{t}"')).scalar() or 0
                )

        clear_exist = [t for t in CLEAR if t in existing]
        missing = [t for t in CLEAR if t not in existing]
        clear_before = {
            t: int(conn.execute(text(f'SELECT COUNT(*) FROM "{t}"')).scalar() or 0)
            for t in clear_exist
        }

        if clear_exist:
            stmt = (
                "TRUNCATE TABLE "
                + ", ".join(f'"{t}"' for t in clear_exist)
                + " RESTART IDENTITY"
            )
            conn.execute(text(stmt))

        keep_after = {}
        for t in keep_before:
            keep_after[t] = int(
                conn.execute(text(f'SELECT COUNT(*) FROM "{t}"')).scalar() or 0
            )

        changed_keep = {
            t: (keep_before[t], keep_after[t])
            for t in keep_before
            if keep_before[t] != keep_after[t]
        }
        cleared_nonzero = {t: n for t, n in clear_before.items() if n}

        print("CLEARED_TABLES", len(clear_exist))
        print("MISSING_SKIPPED", missing)
        print("ROWS_REMOVED")
        for t, n in sorted(cleared_nonzero.items(), key=lambda x: -x[1]):
            print(f"  {t}: {n}")
        print("KEEP_CHANGED", changed_keep if changed_keep else "none")
        print("KEEP_SAMPLE")
        for t in [
            "erp_customers",
            "bom_models",
            "bom_lines",
            "erp_stock_products",
            "stock_ledger",
            "hr_employees",
            "users",
            "org_roles",
            "qa_lot_inspect_records",
            "aoi_board_results",
            "customer_supply_orders",
        ]:
            if t in keep_before:
                print(f"  {t}: {keep_before[t]} -> {keep_after[t]}")
        for t in [
            "erp_sales_orders",
            "srm_orders",
            "production_orders",
            "production_plans",
            "prod_material_docs",
            "purchase_orders",
            "so_material_locks",
        ]:
            if t in existing:
                n = int(conn.execute(text(f'SELECT COUNT(*) FROM "{t}"')).scalar() or 0)
                print(f"VERIFY_EMPTY {t}: {n}")


if __name__ == "__main__":
    main()
