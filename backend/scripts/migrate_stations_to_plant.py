"""一次性：把 process_scan / 维修单 / SO·MO 路线里的智硕 W 站改成本厂工序码。

不影响 SMT-AOI（aoi_board_results）。可重复执行（幂等）。
用法（在 backend 目录）:
  .venv\\Scripts\\python.exe scripts\\migrate_stations_to_plant.py
  .venv\\Scripts\\python.exe scripts\\migrate_stations_to_plant.py --dry-run
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import text

from database import SessionLocal
from plant_station import W_TO_PLANT, migrate_station_value, normalize_route_steps_to_plant, to_plant_station


def _migrate_json_route(raw: str | None) -> tuple[str | None, bool]:
    text_raw = (raw or "").strip()
    if not text_raw:
        return raw, False
    try:
        data = json.loads(text_raw)
    except Exception:
        return raw, False
    if not isinstance(data, dict) or not isinstance(data.get("steps"), list):
        return raw, False
    fixed = normalize_route_steps_to_plant(data)
    if not fixed:
        return raw, False
    new_raw = json.dumps(fixed, ensure_ascii=False)
    return new_raw, new_raw != text_raw


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    db = SessionLocal()
    try:
        # 1) process_scan_records
        rows = db.execute(text("select id, station from process_scan_records")).fetchall()
        scan_n = 0
        for rid, st in rows:
            plant = migrate_station_value(st or "")
            if plant and plant != (st or ""):
                scan_n += 1
                if not args.dry_run:
                    db.execute(
                        text("update process_scan_records set station=:p where id=:id"),
                        {"p": plant, "id": rid},
                    )
        print(f"process_scan_records: {scan_n} rows to plant")

        # 2) board_repair_tickets.fail_station
        tickets = db.execute(text("select id, fail_station from board_repair_tickets")).fetchall()
        ticket_n = 0
        for rid, st in tickets:
            plant = migrate_station_value(st or "")
            if plant and plant != (st or ""):
                ticket_n += 1
                if not args.dry_run:
                    db.execute(
                        text("update board_repair_tickets set fail_station=:p where id=:id"),
                        {"p": plant, "id": rid},
                    )
        print(f"board_repair_tickets: {ticket_n} rows to plant")

        # 3) production_orders.route_steps
        mos = db.execute(text("select id, route_steps from production_orders")).fetchall()
        mo_n = 0
        for rid, raw in mos:
            new_raw, changed = _migrate_json_route(raw)
            if changed:
                mo_n += 1
                if not args.dry_run:
                    db.execute(
                        text("update production_orders set route_steps=:r where id=:id"),
                        {"r": new_raw, "id": rid},
                    )
        print(f"production_orders.route_steps: {mo_n} updated")

        # 4) erp_sales_orders.eng_process_json
        sos = db.execute(
            text("select id, eng_process_json from erp_sales_orders where eng_process_json is not null and eng_process_json <> ''")
        ).fetchall()
        so_n = 0
        for rid, raw in sos:
            new_raw, changed = _migrate_json_route(raw)
            if changed:
                so_n += 1
                if not args.dry_run:
                    db.execute(
                        text("update erp_sales_orders set eng_process_json=:r where id=:id"),
                        {"r": new_raw, "id": rid},
                    )
        print(f"erp_sales_orders.eng_process_json: {so_n} updated")

        left = db.execute(
            text("select count(*) from process_scan_records where station ~ '^W[0-9]'")
        ).scalar()
        print(f"remaining W stations in process_scan_records: {left}")
        print("W_TO_PLANT keys:", sorted(W_TO_PLANT.keys()))
        if args.dry_run:
            print("DRY-RUN: no commit")
            db.rollback()
        else:
            db.commit()
            print("committed")
        return 0
    except Exception as e:
        db.rollback()
        print("FAILED", e)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
