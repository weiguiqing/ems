"""在线迁移：ate_board_results 支持老化前/后各一行。

barcode 单列唯一 → (barcode, program_name) 联合唯一。
使用 DROP/CREATE INDEX CONCURRENTLY，尽量不堵机台推送。
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import text

from database import engine

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("migrate_ate_dual_phase")


def main() -> int:
    if engine.dialect.name != "postgresql":
        logger.error("仅 Postgres")
        return 1

    # CONCURRENTLY 必须在自动提交连接上执行（先 commit 再开 autocommit）
    with engine.connect() as conn:
        logger.info("normalize null program_name")
        conn.execute(
            text(
                "UPDATE ate_board_results SET program_name = '' WHERE program_name IS NULL"
            )
        )
        conn.commit()

        raw = conn.connection.dbapi_connection
        raw.autocommit = True
        try:
            for idx in (
                "ix_ate_board_results_barcode",
                "ate_board_results_barcode_key",
            ):
                logger.info("DROP INDEX CONCURRENTLY IF EXISTS %s", idx)
                try:
                    conn.execute(text(f"DROP INDEX CONCURRENTLY IF EXISTS {idx}"))
                except Exception:
                    logger.exception("drop %s failed", idx)
                    return 2

            logger.info("CREATE INDEX CONCURRENTLY ix_ate_board_results_barcode")
            conn.execute(
                text(
                    "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_ate_board_results_barcode "
                    "ON ate_board_results (barcode)"
                )
            )

            logger.info(
                "CREATE UNIQUE INDEX CONCURRENTLY uq_ate_board_results_barcode_phase"
            )
            conn.execute(
                text(
                    "CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS "
                    "uq_ate_board_results_barcode_phase "
                    "ON ate_board_results (barcode, program_name)"
                )
            )
        finally:
            try:
                raw.autocommit = False
            except Exception:
                pass

    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes "
                "WHERE tablename='ate_board_results' "
                "AND (indexname LIKE '%barcode%' OR indexname LIKE '%phase%') "
                "ORDER BY indexname"
            )
        ).fetchall()
        for r in rows:
            logger.info("%s | %s", r[0], r[1])
    logger.info("done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
