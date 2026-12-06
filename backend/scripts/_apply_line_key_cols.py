from __future__ import annotations

import time

from database import engine
from sqlalchemy import text

STMTS = [
    "ALTER TABLE process_scan_records ADD COLUMN IF NOT EXISTS line_key VARCHAR(128)",
    "CREATE INDEX IF NOT EXISTS ix_process_scan_line_key ON process_scan_records (line_key)",
    "ALTER TABLE board_repair_tickets ADD COLUMN IF NOT EXISTS line_key VARCHAR(128)",
    "CREATE INDEX IF NOT EXISTS ix_board_repair_line_key ON board_repair_tickets (line_key)",
    "ALTER TABLE aoi_board_results ADD COLUMN IF NOT EXISTS line_key VARCHAR(128)",
    "CREATE INDEX IF NOT EXISTS ix_aoi_board_line_key ON aoi_board_results (line_key)",
    "ALTER TABLE ict_board_results ADD COLUMN IF NOT EXISTS line_key VARCHAR(128)",
    "CREATE INDEX IF NOT EXISTS ix_ict_board_line_key ON ict_board_results (line_key)",
    "ALTER TABLE ate_board_results ADD COLUMN IF NOT EXISTS line_key VARCHAR(128)",
    "CREATE INDEX IF NOT EXISTS ix_ate_board_line_key ON ate_board_results (line_key)",
    "ALTER TABLE pre_oven_aoi_board_results ADD COLUMN IF NOT EXISTS line_key VARCHAR(128)",
    "CREATE INDEX IF NOT EXISTS ix_pre_oven_aoi_line_key ON pre_oven_aoi_board_results (line_key)",
    "ALTER TABLE post_oven_aoi_board_results ADD COLUMN IF NOT EXISTS line_key VARCHAR(128)",
    "CREATE INDEX IF NOT EXISTS ix_post_oven_aoi_line_key ON post_oven_aoi_board_results (line_key)",
    "ALTER TABLE pmc_clearance_items ADD COLUMN IF NOT EXISTS line_key VARCHAR(128) DEFAULT ''",
    "CREATE INDEX IF NOT EXISTS ix_pmc_clearance_line_key ON pmc_clearance_items (line_key)",
    "ALTER TABLE pmc_clearance_items DROP CONSTRAINT IF EXISTS uq_pmc_clearance_pn_model_edge",
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_pmc_clearance_pn_model_edge_line
    ON pmc_clearance_items (purchase_no, model_code, from_station, to_station, line_key)
    """,
]


def main() -> None:
    for s in STMTS:
        label = s.strip().splitlines()[0][:90]
        ok = False
        for attempt in range(1, 6):
            try:
                with engine.begin() as conn:
                    conn.execute(text("SET lock_timeout = '15s'"))
                    conn.execute(text(s))
                print("OK", label)
                ok = True
                break
            except Exception as e:
                msg = str(e).split("\n", 1)[0]
                print(f"RETRY{attempt}", label, "|", msg[:120])
                time.sleep(2 * attempt)
        if not ok:
            print("FAIL", label)
    print("done")


if __name__ == "__main__":
    main()
