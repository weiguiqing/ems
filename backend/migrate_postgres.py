"""Postgres 增量迁移：补齐 SQLite migrate() 曾建、但 PG 启动跳过的唯一索引等。"""
from __future__ import annotations

import logging

from sqlalchemy import text

from database import engine

logger = logging.getLogger(__name__)


def migrate_postgres() -> None:
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as conn:
        # 仓库物料：先清已知重复再加唯一
        dups = conn.execute(
            text(
                """
                SELECT customer_id, material_code, array_agg(id ORDER BY id) AS ids
                FROM warehouse_materials
                GROUP BY customer_id, material_code
                HAVING count(*) > 1
                """
            )
        ).fetchall()
        for customer_id, material_code, ids in dups:
            keep, *drop = list(ids)
            logger.warning(
                "合并重复仓库物料 %s/%s 保留 id=%s 删除 %s",
                customer_id,
                material_code,
                keep,
                drop,
            )
            for did in drop:
                conn.execute(
                    text("DELETE FROM warehouse_materials WHERE id = :id"),
                    {"id": did},
                )

        statements = [
            """
            CREATE TABLE IF NOT EXISTS legacy_packing_scans (
                id SERIAL PRIMARY KEY,
                remote_id INTEGER UNIQUE,
                barcode VARCHAR(128) DEFAULT '',
                barcode_norm VARCHAR(128) DEFAULT '',
                order_no VARCHAR(64) DEFAULT '',
                product_code VARCHAR(128) DEFAULT '',
                product_name VARCHAR(256) DEFAULT '',
                package_no VARCHAR(128) DEFAULT '',
                package_status VARCHAR(16) DEFAULT '',
                package_at TIMESTAMP,
                remote_updated_at TIMESTAMP,
                line_key VARCHAR(128),
                match_status VARCHAR(16) DEFAULT 'pending',
                synced_to_scans BOOLEAN DEFAULT FALSE,
                raw_json TEXT,
                created_at TIMESTAMP,
                updated_at TIMESTAMP
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_legacy_packing_barcode_norm
            ON legacy_packing_scans (barcode_norm)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_legacy_packing_order_no
            ON legacy_packing_scans (order_no)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_legacy_packing_match
            ON legacy_packing_scans (match_status)
            """,
            """
            CREATE TABLE IF NOT EXISTS eng_order_hides (
                id SERIAL PRIMARY KEY,
                internal_code VARCHAR(16) NOT NULL,
                purchase_no VARCHAR(64) NOT NULL,
                model_code VARCHAR(128) DEFAULT '',
                model_code_norm VARCHAR(128) DEFAULT '',
                hidden_by VARCHAR(64),
                created_at TIMESTAMP
            )
            """,
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_eng_order_hides_scope
            ON eng_order_hides (internal_code, purchase_no, model_code_norm)
            """,
            # 工序扫码：同一条码同一工位只能一条
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_process_scan_barcode_station
            ON process_scan_records (barcode, station)
            """,
            # ICT / AOI 同步文件去重
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_ict_sync_files_machine_file
            ON ict_sync_files (machine_id, filename)
            """,
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_aoi_sync_files_machine_file
            ON aoi_sync_files (machine_id, filename)
            """,
            # 仓库：客户 + 料号
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_warehouse_materials_customer_code
            ON warehouse_materials (customer_id, material_code)
            """,
            # 工装登记（与 SQLite migrate 一致：机型 + 工装类型）
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ix_model_tooling_unique
            ON model_tooling_entries (internal_code, model_code, tool_type)
            """,
            # 常用查询加速
            """
            CREATE INDEX IF NOT EXISTS ix_ict_board_barcode
            ON ict_board_results (barcode)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_ict_board_purchase_no
            ON ict_board_results (purchase_no)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_warehouse_movements_customer_code
            ON warehouse_movements (customer_id, material_code)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_process_scan_purchase_station
            ON process_scan_records (purchase_no, station)
            """,
            # —— 联合索引：避免板测/工序/订单常用列表全表扫描 ——
            """
            CREATE INDEX IF NOT EXISTS ix_ict_board_purchase_tested
            ON ict_board_results (purchase_no, tested_at DESC NULLS LAST)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_aoi_board_purchase_tested
            ON aoi_board_results (purchase_no, tested_at DESC NULLS LAST)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_process_scan_purchase_station_scanned
            ON process_scan_records (purchase_no, station, scanned_at DESC)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_order_scans_line_status
            ON order_scans (line_key, status)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_srm_orders_customer_completed
            ON srm_orders (customer_id, is_completed)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_srm_orders_customer_purchase_date
            ON srm_orders (customer_id, purchase_date DESC NULLS LAST)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_receive_events_customer_date
            ON receive_qty_events (customer_id, event_date)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_stock_ledger_material_created
            ON stock_ledger (material_id, created_at DESC)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_wh_movements_customer_doc_date
            ON warehouse_movements (customer_id, doc_date DESC NULLS LAST)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_ict_sync_files_processed_at
            ON ict_sync_files (processed_at)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_aoi_sync_files_processed_at
            ON aoi_sync_files (processed_at)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_ict_board_unmatched
            ON ict_board_results (id DESC)
            WHERE purchase_no IS NULL OR purchase_no = ''
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_aoi_board_unmatched
            ON aoi_board_results (id DESC)
            WHERE purchase_no IS NULL OR purchase_no = ''
            """,
            # —— 板测冷热归档表 ——
            """
            CREATE TABLE IF NOT EXISTS ict_board_results_archive
            AS TABLE ict_board_results WITH NO DATA
            """,
            """
            CREATE TABLE IF NOT EXISTS aoi_board_results_archive
            AS TABLE aoi_board_results WITH NO DATA
            """,
            """
            ALTER TABLE ict_board_results_archive
            ADD COLUMN IF NOT EXISTS archived_at TIMESTAMP
            """,
            """
            ALTER TABLE aoi_board_results_archive
            ADD COLUMN IF NOT EXISTS archived_at TIMESTAMP
            """,
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_ict_board_results_archive_barcode
            ON ict_board_results_archive (barcode)
            """,
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_aoi_board_results_archive_barcode
            ON aoi_board_results_archive (barcode)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_ict_board_results_archive_purchase
            ON ict_board_results_archive (purchase_no)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_aoi_board_results_archive_purchase
            ON aoi_board_results_archive (purchase_no)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_ict_archive_purchase_tested
            ON ict_board_results_archive (purchase_no, tested_at DESC NULLS LAST)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_aoi_archive_purchase_tested
            ON aoi_board_results_archive (purchase_no, tested_at DESC NULLS LAST)
            """,
            """
            ALTER TABLE laser_batches
            ADD COLUMN IF NOT EXISTS barcode_prefix VARCHAR(16)
            """,
            "ALTER TABLE prod_material_docs ADD COLUMN IF NOT EXISTS dept_received_by VARCHAR(64) DEFAULT ''",
            "ALTER TABLE prod_material_docs ADD COLUMN IF NOT EXISTS dept_received_at TIMESTAMP",
            """
            CREATE INDEX IF NOT EXISTS ix_laser_batches_barcode_prefix
            ON laser_batches (barcode_prefix)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_laser_enjiu_prefix_seq
            ON laser_batches (customer_id, barcode_prefix, seq_from, seq_to)
            """,
            # AOI 采集报文全字段（编码明细）
            "ALTER TABLE aoi_board_results ADD COLUMN IF NOT EXISTS ori_result VARCHAR(16)",
            "ALTER TABLE aoi_board_results ADD COLUMN IF NOT EXISTS site_no VARCHAR(64)",
            "ALTER TABLE aoi_board_results ADD COLUMN IF NOT EXISTS prod_no VARCHAR(64)",
            "ALTER TABLE aoi_board_results ADD COLUMN IF NOT EXISTS program_name VARCHAR(256)",
            "ALTER TABLE aoi_board_results ADD COLUMN IF NOT EXISTS main_pcb_seq VARCHAR(64)",
            "ALTER TABLE aoi_board_results ADD COLUMN IF NOT EXISTS part_sn VARCHAR(32)",
            "ALTER TABLE aoi_board_results ADD COLUMN IF NOT EXISTS track_name VARCHAR(32)",
            "ALTER TABLE aoi_board_results ADD COLUMN IF NOT EXISTS company_no VARCHAR(32)",
            "ALTER TABLE aoi_board_results ADD COLUMN IF NOT EXISTS point_qty INTEGER",
            "ALTER TABLE aoi_board_results ADD COLUMN IF NOT EXISTS bad_point_qty INTEGER",
            "ALTER TABLE aoi_board_results ADD COLUMN IF NOT EXISTS begin_time VARCHAR(32)",
            "ALTER TABLE aoi_board_results ADD COLUMN IF NOT EXISTS end_time VARCHAR(32)",
            "ALTER TABLE aoi_board_results ADD COLUMN IF NOT EXISTS created_datetime VARCHAR(32)",
            "ALTER TABLE aoi_board_results ADD COLUMN IF NOT EXISTS aoi_remark VARCHAR(256)",
            "ALTER TABLE aoi_board_results_archive ADD COLUMN IF NOT EXISTS ori_result VARCHAR(16)",
            "ALTER TABLE aoi_board_results_archive ADD COLUMN IF NOT EXISTS site_no VARCHAR(64)",
            "ALTER TABLE aoi_board_results_archive ADD COLUMN IF NOT EXISTS prod_no VARCHAR(64)",
            "ALTER TABLE aoi_board_results_archive ADD COLUMN IF NOT EXISTS program_name VARCHAR(256)",
            "ALTER TABLE aoi_board_results_archive ADD COLUMN IF NOT EXISTS main_pcb_seq VARCHAR(64)",
            "ALTER TABLE aoi_board_results_archive ADD COLUMN IF NOT EXISTS part_sn VARCHAR(32)",
            "ALTER TABLE aoi_board_results_archive ADD COLUMN IF NOT EXISTS track_name VARCHAR(32)",
            "ALTER TABLE aoi_board_results_archive ADD COLUMN IF NOT EXISTS company_no VARCHAR(32)",
            "ALTER TABLE aoi_board_results_archive ADD COLUMN IF NOT EXISTS point_qty INTEGER",
            "ALTER TABLE aoi_board_results_archive ADD COLUMN IF NOT EXISTS bad_point_qty INTEGER",
            "ALTER TABLE aoi_board_results_archive ADD COLUMN IF NOT EXISTS begin_time VARCHAR(32)",
            "ALTER TABLE aoi_board_results_archive ADD COLUMN IF NOT EXISTS end_time VARCHAR(32)",
            "ALTER TABLE aoi_board_results_archive ADD COLUMN IF NOT EXISTS created_datetime VARCHAR(32)",
            "ALTER TABLE aoi_board_results_archive ADD COLUMN IF NOT EXISTS aoi_remark VARCHAR(256)",
            """
            CREATE INDEX IF NOT EXISTS ix_aoi_board_prod_no
            ON aoi_board_results (prod_no)
            """,
            """
            ALTER TABLE laser_batches
            ALTER COLUMN barcode_prefix TYPE VARCHAR(64)
            """,
            """
            CREATE TABLE IF NOT EXISTS barcode_print_records (
                id SERIAL PRIMARY KEY,
                source_type VARCHAR(24) DEFAULT 'jlc_print',
                machine_code VARCHAR(32) DEFAULT '',
                source_file VARCHAR(256) DEFAULT '',
                sheet_name VARCHAR(64) DEFAULT '',
                row_no INTEGER DEFAULT 0,
                order_no VARCHAR(128) DEFAULT '',
                purchase_no VARCHAR(64),
                pcba_code VARCHAR(128) DEFAULT '',
                model_name VARCHAR(256) DEFAULT '',
                bom_version VARCHAR(64) DEFAULT '',
                qty DOUBLE PRECISION DEFAULT 0,
                seq_start VARCHAR(128) DEFAULT '',
                seq_end VARCHAR(128) DEFAULT '',
                printed_at TIMESTAMP,
                picker VARCHAR(64) DEFAULT '',
                picked_at TIMESTAMP,
                reprint_note VARCHAR(512) DEFAULT '',
                arrived BOOLEAN,
                arrived_at TIMESTAMP,
                remark VARCHAR(512) DEFAULT '',
                parse_status VARCHAR(24) DEFAULT 'ok',
                parse_message VARCHAR(256) DEFAULT '',
                file_mtime DOUBLE PRECISION,
                created_at TIMESTAMP DEFAULT NOW(),
                updated_at TIMESTAMP DEFAULT NOW(),
                CONSTRAINT uq_barcode_print_row UNIQUE (source_type, machine_code, source_file, sheet_name, row_no)
            )
            """,
            "CREATE INDEX IF NOT EXISTS ix_bpr_source ON barcode_print_records (source_type)",
            "CREATE INDEX IF NOT EXISTS ix_bpr_machine ON barcode_print_records (machine_code)",
            "CREATE INDEX IF NOT EXISTS ix_bpr_order ON barcode_print_records (order_no)",
            "CREATE INDEX IF NOT EXISTS ix_bpr_purchase ON barcode_print_records (purchase_no)",
            "CREATE INDEX IF NOT EXISTS ix_bpr_pcba ON barcode_print_records (pcba_code)",
            "CREATE INDEX IF NOT EXISTS ix_bpr_printed ON barcode_print_records (printed_at)",
            """
            CREATE TABLE IF NOT EXISTS barcode_bind_ranges (
                id SERIAL PRIMARY KEY,
                print_record_id INTEGER,
                source_type VARCHAR(24) DEFAULT 'jlc_print',
                machine_code VARCHAR(32) DEFAULT '',
                order_no VARCHAR(128) DEFAULT '',
                purchase_no VARCHAR(64) DEFAULT '',
                pcba_code VARCHAR(128) DEFAULT '',
                model_code VARCHAR(128) DEFAULT '',
                barcode_prefix VARCHAR(96) DEFAULT '',
                seq_from INTEGER DEFAULT 0,
                seq_to INTEGER DEFAULT 0,
                seq_width INTEGER DEFAULT 0,
                seq_suffix VARCHAR(16) DEFAULT '',
                seq_start_raw VARCHAR(128) DEFAULT '',
                seq_end_raw VARCHAR(128) DEFAULT '',
                laser_batch_id INTEGER,
                created_at TIMESTAMP DEFAULT NOW(),
                updated_at TIMESTAMP DEFAULT NOW()
            )
            """,
            "CREATE INDEX IF NOT EXISTS ix_bbr_prefix ON barcode_bind_ranges (barcode_prefix)",
            "CREATE INDEX IF NOT EXISTS ix_bbr_purchase ON barcode_bind_ranges (purchase_no)",
            "CREATE INDEX IF NOT EXISTS ix_bbr_order ON barcode_bind_ranges (order_no)",
            "CREATE INDEX IF NOT EXISTS ix_bbr_record ON barcode_bind_ranges (print_record_id)",
            "CREATE INDEX IF NOT EXISTS ix_bbr_machine ON barcode_bind_ranges (machine_code)",
            """
            ALTER TABLE barcode_bind_ranges
            ALTER COLUMN seq_from TYPE BIGINT,
            ALTER COLUMN seq_to TYPE BIGINT
            """,
            "ALTER TABLE so_material_locks ADD COLUMN IF NOT EXISTS kit_status VARCHAR(32) DEFAULT ''",
            "ALTER TABLE so_material_locks ADD COLUMN IF NOT EXISTS kit_status_label VARCHAR(32) DEFAULT ''",
            "ALTER TABLE so_material_locks ADD COLUMN IF NOT EXISTS kit_shortage_count INTEGER DEFAULT 0",
            "ALTER TABLE so_material_locks ADD COLUMN IF NOT EXISTS kit_snapshot_json TEXT",
            "ALTER TABLE so_material_locks ADD COLUMN IF NOT EXISTS so_line_ids_json TEXT",
            "ALTER TABLE erp_sales_orders ADD COLUMN IF NOT EXISTS finance_confirm_snapshot_json TEXT DEFAULT ''",
            "ALTER TABLE erp_sales_orders ADD COLUMN IF NOT EXISTS eng_confirm_snapshot_json TEXT DEFAULT ''",
            "ALTER TABLE erp_sales_order_lines ADD COLUMN IF NOT EXISTS major_process_json TEXT DEFAULT ''",
            "ALTER TABLE board_repair_tickets ADD COLUMN IF NOT EXISTS defect_symptom VARCHAR(512) DEFAULT ''",
            "ALTER TABLE board_repair_tickets ADD COLUMN IF NOT EXISTS repair_refdes VARCHAR(256) DEFAULT ''",
            "ALTER TABLE board_repair_tickets ADD COLUMN IF NOT EXISTS repair_action VARCHAR(512) DEFAULT ''",
            "ALTER TABLE board_repair_tickets ADD COLUMN IF NOT EXISTS started_by VARCHAR(64) DEFAULT ''",
            "ALTER TABLE board_repair_tickets ADD COLUMN IF NOT EXISTS started_at TIMESTAMP",
            "ALTER TABLE board_repair_tickets ADD COLUMN IF NOT EXISTS repair_segment VARCHAR(16) DEFAULT ''",
            "CREATE INDEX IF NOT EXISTS ix_board_repair_segment ON board_repair_tickets (repair_segment)",
        ]
        for sql in statements:
            try:
                conn.execute(text(sql))
            except Exception:
                logger.exception("Postgres migrate 语句失败: %s", sql.strip().split("\n")[0][:80])
                raise

        # AOI CSV 无测试时间列，时间在文件名 YYYYMMDDHHMMSS；回填历史空 tested_at
        try:
            result = conn.execute(
                text(
                    """
                    UPDATE aoi_board_results
                    SET tested_at = to_timestamp(
                        substring(source_file from '(\\d{14})\\.csv$'),
                        'YYYYMMDDHH24MISS'
                    )
                    WHERE tested_at IS NULL
                      AND source_file ~ '\\d{14}\\.csv$'
                    """
                )
            )
            filled = result.rowcount or 0
            if filled:
                logger.info("AOI tested_at 自文件名回填 %s 行", filled)
        except Exception:
            logger.exception("AOI tested_at 回填失败（可忽略，不影响启动）")

    # 历史财务/工程确认补写留存快照（仅空快照）
    try:
        from database import SessionLocal
        from sales_service import backfill_so_confirm_snapshots

        db = SessionLocal()
        try:
            counts = backfill_so_confirm_snapshots(db)
            db.commit()
            if counts.get("finance") or counts.get("eng"):
                logger.info(
                    "销售单确认快照回填：财务 %s 单，工程 %s 单",
                    counts.get("finance", 0),
                    counts.get("eng", 0),
                )
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
    except Exception:
        logger.exception("销售单确认快照回填失败（可忽略，不影响启动）")

    logger.info("Postgres 增量迁移完成（唯一索引/查询索引）")
