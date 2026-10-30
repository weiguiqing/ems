# -*- coding: utf-8 -*-
"""一次性清理：清空仓库库存相关数据，保留仓别/货品主数据/BOM/人事/系统等。"""
from __future__ import annotations

import os
from sqlalchemy import create_engine, text

# 仓别、货品档案、挂载档案等主数据保留（不在 CLEAR 中）
KEEP_EXAMPLES = [
    "erp_warehouses",
    "erp_stock_products",
    "material_mount_profiles",
    "users",
    "erp_customers",
    "bom_models",
    "bom_lines",
]

CLEAR = [
    # locks
    "so_material_lock_lines",
    "so_material_locks",
    # scan / stocktake / transfer
    "scan_pick_lines",
    "scan_pick_docs",
    "stocktake_lines",
    "stocktake_docs",
    "transfer_lines",
    "transfer_docs",
    # docs / ledger / movements
    "stock_returns",
    "stock_issues",
    "stock_in_records",
    "stock_ledger",
    "warehouse_movements",
    "warehouse_sheet_snapshots",
    "warehouse_workbook_snapshots",
    "excel_import_logs",
    # batches + on-hand (含线边)
    "material_lots",
    "warehouse_materials",
]


def main() -> None:
    url = (os.environ.get("DATABASE_URL") or "").strip()
    if not url:
        raise SystemExit("DATABASE_URL 未设置")
    if "postgresql" not in url and "postgres" not in url:
        raise SystemExit(f"拒绝非 Postgres：{url[:40]}…")

    engine = create_engine(url)
    with engine.begin() as conn:
        existing = {
            r[0]
            for r in conn.execute(
                text(
                    "SELECT tablename FROM pg_tables "
                    "WHERE schemaname = 'public'"
                )
            ).fetchall()
        }
        targets = [t for t in CLEAR if t in existing]
        missing = [t for t in CLEAR if t not in existing]
        if missing:
            print("skip missing:", ", ".join(missing))

        before: dict[str, int] = {}
        for t in targets:
            before[t] = int(conn.execute(text(f'SELECT COUNT(*) FROM "{t}"')).scalar() or 0)

        keep_before: dict[str, int] = {}
        for t in KEEP_EXAMPLES:
            if t in existing:
                keep_before[t] = int(
                    conn.execute(text(f'SELECT COUNT(*) FROM "{t}"')).scalar() or 0
                )

        print("=== BEFORE (CLEAR) ===")
        for t in targets:
            print(f"  {t}: {before[t]}")
        print("=== BEFORE (KEEP sample) ===")
        for t, n in keep_before.items():
            print(f"  {t}: {n}")

        if not targets:
            print("无可清表")
            return

        quoted = ", ".join(f'"{t}"' for t in targets)
        conn.execute(text(f"TRUNCATE TABLE {quoted} RESTART IDENTITY"))

        print("=== AFTER (CLEAR) ===")
        for t in targets:
            n = int(conn.execute(text(f'SELECT COUNT(*) FROM "{t}"')).scalar() or 0)
            print(f"  {t}: {n} (was {before[t]})")
        print("=== AFTER (KEEP sample) ===")
        for t, was in keep_before.items():
            n = int(conn.execute(text(f'SELECT COUNT(*) FROM "{t}"')).scalar() or 0)
            flag = "OK" if n == was else "CHANGED!"
            print(f"  {t}: {n} (was {was}) {flag}")
        print("DONE: warehouse stock purged")


if __name__ == "__main__":
    main()
