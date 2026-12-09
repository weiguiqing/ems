"""Postgres 增量迁移：补齐 SQLite migrate() 曾建、但 PG 启动跳过的唯一索引等。"""
from __future__ import annotations

import logging
import re

from sqlalchemy import text

from database import engine

logger = logging.getLogger(__name__)

_ADD_COL_RE = re.compile(
    r"ALTER\s+TABLE\s+(\w+)\s+ADD\s+COLUMN\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)",
    re.IGNORECASE | re.DOTALL,
)


def _column_exists(conn, table: str, column: str) -> bool:
    return bool(
        conn.execute(
            text(
                "SELECT 1 FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = :t AND column_name = :c"
            ),
            {"t": table.lower(), "c": column.lower()},
        ).scalar()
    )


def _should_skip_add_column(conn, sql: str) -> bool:
    """列已存在则跳过：PG 的 ADD COLUMN IF NOT EXISTS 仍要抢 AccessExclusiveLock。"""
    m = _ADD_COL_RE.search(sql or "")
    if not m:
        return False
    return _column_exists(conn, m.group(1), m.group(2))


def _exec_ddl(conn, sql: str) -> None:
    if _should_skip_add_column(conn, sql):
        return
    conn.execute(text(sql))


def migrate_postgres() -> None:
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as conn:
        # 多 worker 同时 migrate 易死锁：拿不到锁的进程直接跳过
        locked = conn.execute(
            text("SELECT pg_try_advisory_lock(:k)"), {"k": 872014901}
        ).scalar()
        if not locked:
            logger.info("Postgres 增量迁移：其他进程持锁，本进程跳过")
            return
        # 表忙时 DDL 最多等 3s，避免无限堵业务查询（表现为整站连不上）
        conn.execute(text("SET LOCAL lock_timeout = '3s'"))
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
            "ALTER TABLE prod_material_docs ADD COLUMN IF NOT EXISTS source VARCHAR(24) DEFAULT ''",
            "ALTER TABLE prod_material_docs ADD COLUMN IF NOT EXISTS ticket_id INTEGER",
            "ALTER TABLE prod_material_docs ADD COLUMN IF NOT EXISTS supplement_category VARCHAR(24) DEFAULT ''",
            "ALTER TABLE prod_material_docs ADD COLUMN IF NOT EXISTS shop_segment VARCHAR(24) DEFAULT ''",
            "ALTER TABLE prod_material_docs ADD COLUMN IF NOT EXISTS l1_by VARCHAR(64) DEFAULT ''",
            "ALTER TABLE prod_material_docs ADD COLUMN IF NOT EXISTS l1_at TIMESTAMP",
            "ALTER TABLE prod_material_docs ADD COLUMN IF NOT EXISTS l2_by VARCHAR(64) DEFAULT ''",
            "ALTER TABLE prod_material_docs ADD COLUMN IF NOT EXISTS l2_at TIMESTAMP",
            "CREATE INDEX IF NOT EXISTS ix_prod_mat_docs_source ON prod_material_docs (source)",
            "CREATE INDEX IF NOT EXISTS ix_prod_mat_docs_ticket ON prod_material_docs (ticket_id)",
            "CREATE INDEX IF NOT EXISTS ix_prod_mat_docs_supp_cat ON prod_material_docs (supplement_category)",
            "CREATE INDEX IF NOT EXISTS ix_prod_mat_docs_shop_seg ON prod_material_docs (shop_segment)",
            """
            CREATE TABLE IF NOT EXISTS app_settings (
                key VARCHAR(64) PRIMARY KEY,
                value_json TEXT DEFAULT '{}',
                updated_by VARCHAR(64) DEFAULT '',
                updated_at TIMESTAMP
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS sys_todos (
                id SERIAL PRIMARY KEY,
                biz_type VARCHAR(48) DEFAULT '',
                biz_id VARCHAR(64) DEFAULT '',
                to_user VARCHAR(64) DEFAULT '',
                from_user VARCHAR(64) DEFAULT '',
                title VARCHAR(128) DEFAULT '',
                summary VARCHAR(512) DEFAULT '',
                path VARCHAR(256) DEFAULT '',
                status VARCHAR(16) DEFAULT 'unread',
                created_at TIMESTAMP,
                done_at TIMESTAMP
            )
            """,
            "CREATE INDEX IF NOT EXISTS ix_sys_todos_to_user ON sys_todos (to_user)",
            "CREATE INDEX IF NOT EXISTS ix_sys_todos_status ON sys_todos (status)",
            "CREATE INDEX IF NOT EXISTS ix_sys_todos_biz ON sys_todos (biz_type, biz_id)",
            """
            CREATE TABLE IF NOT EXISTS board_repair_parts (
                id SERIAL PRIMARY KEY,
                ticket_id INTEGER NOT NULL,
                material_code VARCHAR(128) DEFAULT '',
                material_name VARCHAR(256) DEFAULT '',
                spec VARCHAR(512) DEFAULT '',
                refdes VARCHAR(128) DEFAULT '',
                qty DOUBLE PRECISION DEFAULT 1,
                unit VARCHAR(16) DEFAULT 'PCS',
                remark VARCHAR(256) DEFAULT '',
                created_at TIMESTAMP
            )
            """,
            "CREATE INDEX IF NOT EXISTS ix_board_repair_parts_ticket ON board_repair_parts (ticket_id)",
            "ALTER TABLE board_repair_parts ADD COLUMN IF NOT EXISTS spec VARCHAR(512) DEFAULT ''",
            """
            CREATE TABLE IF NOT EXISTS order_progress_station_snapshots (
                id SERIAL PRIMARY KEY,
                line_key VARCHAR(128) NOT NULL UNIQUE,
                purchase_no VARCHAR(64) DEFAULT '',
                model_code VARCHAR(128) DEFAULT '',
                aoi_test_qty INTEGER DEFAULT 0,
                aoi_t_qty INTEGER DEFAULT 0,
                aoi_b_qty INTEGER DEFAULT 0,
                prep_qty INTEGER DEFAULT 0,
                plugin_qty INTEGER DEFAULT 0,
                pre_oven_aoi_qty INTEGER DEFAULT 0,
                post_oven_aoi_qty INTEGER DEFAULT 0,
                post_solder_qty INTEGER DEFAULT 0,
                ict_test_qty INTEGER DEFAULT 0,
                burn_qty INTEGER DEFAULT 0,
                ate_test_qty INTEGER DEFAULT 0,
                coating_load_qty INTEGER DEFAULT 0,
                coating_qty INTEGER DEFAULT 0,
                qa_qty INTEGER DEFAULT 0,
                packing_qty INTEGER DEFAULT 0,
                assy_qty INTEGER DEFAULT 0,
                assy_fct_qty INTEGER DEFAULT 0,
                assy_aging_qty INTEGER DEFAULT 0,
                updated_at TIMESTAMP
            )
            """,
            "CREATE INDEX IF NOT EXISTS ix_ops_station_snap_line ON order_progress_station_snapshots (line_key)",
            "CREATE INDEX IF NOT EXISTS ix_ops_station_snap_pn ON order_progress_station_snapshots (purchase_no)",
            "CREATE INDEX IF NOT EXISTS ix_ops_station_snap_updated ON order_progress_station_snapshots (updated_at)",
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
            "ALTER TABLE erp_sales_orders ADD COLUMN IF NOT EXISTS finance_submitted_by VARCHAR(64) DEFAULT ''",
            "ALTER TABLE erp_sales_orders ADD COLUMN IF NOT EXISTS finance_submitted_at TIMESTAMP",
            # 历史已提审单：用创建人/更新时间补提交痕迹，避免录单节点横杠
            """
            UPDATE erp_sales_orders
            SET finance_submitted_by = COALESCE(NULLIF(TRIM(created_by), ''), salesperson, '（历史提交）'),
                finance_submitted_at = COALESCE(updated_at, created_at, NOW())
            WHERE COALESCE(finance_submitted_by, '') = ''
              AND status IS NOT NULL
              AND status NOT IN ('draft', 'void')
            """,
            "ALTER TABLE erp_sales_order_lines ADD COLUMN IF NOT EXISTS major_process_json TEXT DEFAULT ''",
            "ALTER TABLE erp_sales_order_lines ADD COLUMN IF NOT EXISTS customer_wo_no VARCHAR(64) DEFAULT ''",
            "CREATE INDEX IF NOT EXISTS ix_erp_sales_order_lines_customer_wo_no ON erp_sales_order_lines (customer_wo_no)",
            # A103 历史：客户工单号写在行备注前缀（WWGD80-…，说明）
            """
            UPDATE erp_sales_order_lines
            SET customer_wo_no = LEFT(
              split_part(
                TRIM(
                  split_part(
                    REPLACE(REPLACE(COALESCE(remark, ''), '，', ','), '；', ','),
                    ',',
                    1
                  )
                ),
                ' ',
                1
              ),
              64
            )
            WHERE COALESCE(TRIM(customer_wo_no), '') = ''
              AND UPPER(TRIM(COALESCE(remark, ''))) LIKE 'WW%'
            """,
            "ALTER TABLE board_repair_tickets ADD COLUMN IF NOT EXISTS defect_symptom VARCHAR(512) DEFAULT ''",
            "ALTER TABLE board_repair_tickets ADD COLUMN IF NOT EXISTS repair_refdes VARCHAR(256) DEFAULT ''",
            "ALTER TABLE board_repair_tickets ADD COLUMN IF NOT EXISTS repair_action VARCHAR(512) DEFAULT ''",
            "ALTER TABLE board_repair_tickets ADD COLUMN IF NOT EXISTS started_by VARCHAR(64) DEFAULT ''",
            "ALTER TABLE board_repair_tickets ADD COLUMN IF NOT EXISTS started_at TIMESTAMP",
            "ALTER TABLE board_repair_tickets ADD COLUMN IF NOT EXISTS repair_segment VARCHAR(16) DEFAULT ''",
            "CREATE INDEX IF NOT EXISTS ix_board_repair_segment ON board_repair_tickets (repair_segment)",
            # 有条码模块统一按销售行 line_key 归类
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
            """
            CREATE TABLE IF NOT EXISTS user_ui_prefs (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL,
                pref_key VARCHAR(128) NOT NULL,
                payload_json TEXT DEFAULT '{}',
                updated_at TIMESTAMP
            )
            """,
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_user_ui_prefs_user_key ON user_ui_prefs (user_id, pref_key)",
            "CREATE INDEX IF NOT EXISTS ix_user_ui_prefs_user_id ON user_ui_prefs (user_id)",
            "CREATE INDEX IF NOT EXISTS ix_user_ui_prefs_pref_key ON user_ui_prefs (pref_key)",
        ]
        for sql in statements:
            if _should_skip_add_column(conn, sql):
                continue
            try:
                conn.execute(text("SAVEPOINT ems_mig"))
                conn.execute(text(sql))
                conn.execute(text("RELEASE SAVEPOINT ems_mig"))
            except Exception as exc:
                logger.warning(
                    "Postgres migrate 语句跳过: %s | %s",
                    sql.strip().split("\n")[0][:80],
                    exc,
                )
                try:
                    conn.execute(text("ROLLBACK TO SAVEPOINT ems_mig"))
                except Exception:
                    logger.exception("ROLLBACK TO SAVEPOINT 失败")
                    raise

        try:
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": 872014901})
        except Exception:
            logger.exception("释放 Postgres 迁移锁失败")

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

    # 库管王误进已确认/待排池：无真实工程核对且无下游生产 → 收回待工程核对
    try:
        from database import SessionLocal
        from kuguanwang_sales_sync import repair_kgw_skip_eng_gate

        db = SessionLocal()
        try:
            fix = repair_kgw_skip_eng_gate(db)
            db.commit()
            if fix.get("repaired"):
                logger.info(
                    "库管王工程门收回：扫描 %s，收回 %s，有下游跳过 %s，已真实工程跳过 %s",
                    fix.get("scanned", 0),
                    fix.get("repaired", 0),
                    fix.get("skipped_downstream", 0),
                    fix.get("skipped_real_eng", 0),
                )
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
    except Exception:
        logger.exception("库管王工程门收回失败（可忽略，不影响启动）")

    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS station_manual_confirms (
                    id SERIAL PRIMARY KEY,
                    line_key VARCHAR(128) NOT NULL,
                    station VARCHAR(32) NOT NULL,
                    status VARCHAR(16) DEFAULT 'pending',
                    purchase_no VARCHAR(64) DEFAULT '',
                    model_code VARCHAR(128) DEFAULT '',
                    confirmed_by VARCHAR(64) DEFAULT '',
                    confirmed_at TIMESTAMP,
                    remark VARCHAR(256) DEFAULT '',
                    updated_at TIMESTAMP
                )
                """
            )
        )
        conn.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_station_manual_confirm_line_station "
                "ON station_manual_confirms (line_key, station)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_station_manual_confirms_line_key "
                "ON station_manual_confirms (line_key)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_station_manual_confirms_station "
                "ON station_manual_confirms (station)"
            )
        )
        # 列已在则跳过 DDL：ADD COLUMN 即使 IF NOT EXISTS 也要 AccessExclusiveLock，
        # 与在制查询互相堵会死锁整站（表现为「无法连接服务器」）。
        existing = {
            r[0]
            for r in conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = 'production_orders' "
                    "AND column_name LIKE 'stuck%'"
                )
            ).fetchall()
        }
        stuck_ddls = [
            ("stuck_label", "ALTER TABLE production_orders ADD COLUMN stuck_label VARCHAR(64) DEFAULT ''"),
            ("stuck_path", "ALTER TABLE production_orders ADD COLUMN stuck_path VARCHAR(512) DEFAULT ''"),
            ("stuck_station", "ALTER TABLE production_orders ADD COLUMN stuck_station VARCHAR(32) DEFAULT ''"),
            ("stuck_updated_at", "ALTER TABLE production_orders ADD COLUMN stuck_updated_at TIMESTAMP"),
        ]
        need = [(c, s) for c, s in stuck_ddls if c not in existing]
        if need:
            conn.execute(text("SET LOCAL lock_timeout = '3s'"))
            for col, stmt in need:
                try:
                    conn.execute(text(stmt))
                except Exception as exc:
                    logger.warning("production_orders.%s 补列跳过: %s", col, exc)

        # 必须在卡点回填/ORM 读 production_orders 之前补齐，否则 UndefinedColumn
        for col_sql in (
            "ALTER TABLE production_plan_lines ADD COLUMN IF NOT EXISTS source_so_line_id INTEGER",
            "ALTER TABLE production_orders ADD COLUMN IF NOT EXISTS source_so_line_id INTEGER",
        ):
            try:
                _exec_ddl(conn, col_sql)
            except Exception as exc:
                logger.warning("source_so_line_id 补列跳过: %s", exc)
        for idx_sql in (
            "CREATE INDEX IF NOT EXISTS ix_prod_plan_lines_so_line ON production_plan_lines (source_so_line_id)",
            "CREATE INDEX IF NOT EXISTS ix_production_orders_so_line ON production_orders (source_so_line_id)",
        ):
            try:
                conn.execute(text(idx_sql))
            except Exception as exc:
                logger.warning("source_so_line_id 索引跳过: %s", exc)

    # 在制/历史加工单卡点回填（列表只读快照）
    try:
        from database import SessionLocal
        from stuck_snapshot_service import backfill_stuck_snapshots

        db = SessionLocal()
        try:
            counts = backfill_stuck_snapshots(db, limit=3000)
            db.commit()
            if counts.get("filled"):
                logger.info(
                    "加工单卡点回填：扫描 %s 填 %s 跳过 %s",
                    counts.get("scanned", 0),
                    counts.get("filled", 0),
                    counts.get("skipped", 0),
                )
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
    except Exception:
        logger.exception("加工单卡点回填失败（可忽略，列表会懒回填）")

    # 订单进度工序数量快照：少量回填，完整靠列表第二包/事件写；失败可忽略
    try:
        from database import SessionLocal
        from station_snapshot_service import backfill_station_snapshots

        db = SessionLocal()
        try:
            sc = backfill_station_snapshots(db, limit=200, only_incomplete=True)
            db.commit()
            if sc.get("filled"):
                logger.info(
                    "工序数量快照回填：扫描 %s 填 %s 采购组 %s",
                    sc.get("scanned", 0),
                    sc.get("filled", 0),
                    sc.get("purchase_groups", 0),
                )
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
    except Exception:
        logger.exception("工序数量快照回填失败（可忽略，列表第二包会回写）")

    # 进度行根治：ems|MO 孤儿迁回 ems_so；草稿已锁/已加工单保留投影
    try:
        from database import SessionLocal
        from progress_bridge_service import heal_mo_keyed_progress_orphans

        db = SessionLocal()
        try:
            healed = heal_mo_keyed_progress_orphans(db, limit=3000)
            db.commit()
            if healed.get("healed"):
                logger.info(
                    "进度孤儿迁回：扫描 %s 修复 %s 剩余 %s",
                    healed.get("scanned", 0),
                    healed.get("healed", 0),
                    healed.get("left", 0),
                )
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
    except Exception:
        logger.exception("进度孤儿迁回失败（可忽略，锁料/桥接会再修）")

    # 历史线体前缀：HZJLC/SMT|DIP → 现行 HZ/…
    try:
        from database import SessionLocal
        from mrs_master_service import rewrite_legacy_hzjlc_work_lines

        db = SessionLocal()
        try:
            rewritten = rewrite_legacy_hzjlc_work_lines(db)
            db.commit()
            if rewritten.get("updated"):
                logger.info(
                    "线体前缀归一：扫描 %s 更新 %s",
                    rewritten.get("scanned", 0),
                    rewritten.get("updated", 0),
                )
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
    except Exception:
        logger.exception("线体前缀归一失败（可忽略，保存时会 canonicalize）")

    # PMC 日排产板：日期产量 JSON + 领料日/标产/派工
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL lock_timeout = '3s'"))
            for col_sql in (
                "ALTER TABLE production_schedules ADD COLUMN IF NOT EXISTS pick_date VARCHAR(32)",
                "ALTER TABLE production_schedules ADD COLUMN IF NOT EXISTS std_uph DOUBLE PRECISION",
                "ALTER TABLE production_schedules ADD COLUMN IF NOT EXISTS dispatch_ok VARCHAR(16)",
            ):
                _exec_ddl(conn, col_sql)
            conn.execute(
                text(
                    "ALTER TABLE production_schedules "
                    "ALTER COLUMN daily_plan TYPE TEXT"
                )
            )
            conn.execute(
                text(
                    "ALTER TABLE production_schedules "
                    "ALTER COLUMN process TYPE VARCHAR(128)"
                )
            )
    except Exception:
        logger.exception("production_schedules 日排产列迁移失败（可忽略）")

    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL lock_timeout = '3s'"))
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS pmc_schedule_tasks (
                        id SERIAL PRIMARY KEY,
                        status VARCHAR(24) DEFAULT 'pool',
                        stage VARCHAR(16) DEFAULT 'smt',
                        sort_order INTEGER DEFAULT 0,
                        so_id INTEGER,
                        so_line_id INTEGER,
                        so_no VARCHAR(64) DEFAULT '',
                        external_po_no VARCHAR(64) DEFAULT '',
                        customer_code VARCHAR(64) DEFAULT '',
                        customer_name VARCHAR(128) DEFAULT '',
                        material_code VARCHAR(128) DEFAULT '',
                        material_name VARCHAR(256) DEFAULT '',
                        process_text VARCHAR(256) DEFAULT '',
                        order_qty DOUBLE PRECISION DEFAULT 0,
                        due_date VARCHAR(32) DEFAULT '',
                        pick_date VARCHAR(32) DEFAULT '',
                        line_no VARCHAR(64) DEFAULT '',
                        line_name VARCHAR(64) DEFAULT '',
                        std_uph DOUBLE PRECISION,
                        dispatch_ok VARCHAR(16) DEFAULT '',
                        material_status VARCHAR(24) DEFAULT 'unknown',
                        day_qty_json TEXT DEFAULT '',
                        mo_id INTEGER,
                        mo_no VARCHAR(64) DEFAULT '',
                        remark VARCHAR(256) DEFAULT '',
                        updated_by VARCHAR(64) DEFAULT '',
                        created_at TIMESTAMP,
                        updated_at TIMESTAMP,
                        CONSTRAINT uq_pmc_task_so_line_stage UNIQUE (so_line_id, stage)
                    )
                    """
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_pmc_tasks_stage_line "
                    "ON pmc_schedule_tasks (stage, line_no, sort_order)"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_pmc_tasks_status "
                    "ON pmc_schedule_tasks (status)"
                )
            )
            for col_sql in (
                "ALTER TABLE pmc_schedule_tasks ADD COLUMN IF NOT EXISTS std_uph_t DOUBLE PRECISION",
                "ALTER TABLE pmc_schedule_tasks ADD COLUMN IF NOT EXISTS std_uph_b DOUBLE PRECISION",
            ):
                try:
                    _exec_ddl(conn, col_sql)
                except Exception:
                    logger.exception(
                        "pmc_schedule_tasks 标产 T/B 列迁移失败（可忽略）: %s", col_sql
                    )
    except Exception:
        logger.exception("pmc_schedule_tasks 建表失败（可忽略，create_all 会补）")

    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL lock_timeout = '3s'"))
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS mc_shortage_notices (
                        id SERIAL PRIMARY KEY,
                        status VARCHAR(16) DEFAULT 'open',
                        so_id INTEGER,
                        so_line_id INTEGER,
                        so_no VARCHAR(64) DEFAULT '',
                        external_po_no VARCHAR(64) DEFAULT '',
                        customer_code VARCHAR(64) DEFAULT '',
                        customer_name VARCHAR(128) DEFAULT '',
                        material_code VARCHAR(128) DEFAULT '',
                        material_name VARCHAR(256) DEFAULT '',
                        order_qty DOUBLE PRECISION DEFAULT 0,
                        due_date VARCHAR(32) DEFAULT '',
                        mo_id INTEGER,
                        mo_no VARCHAR(64) DEFAULT '',
                        plan_id INTEGER,
                        plan_no VARCHAR(64) DEFAULT '',
                        task_id INTEGER,
                        shortage_count INTEGER DEFAULT 0,
                        shortage_summary VARCHAR(512) DEFAULT '',
                        shortage_detail_json TEXT DEFAULT '',
                        kit_status VARCHAR(24) DEFAULT '',
                        kit_status_label VARCHAR(32) DEFAULT '',
                        lock_no VARCHAR(64) DEFAULT '',
                        events_json TEXT DEFAULT '',
                        released_by VARCHAR(64) DEFAULT '',
                        released_at TIMESTAMP,
                        follow_by VARCHAR(64) DEFAULT '',
                        follow_at TIMESTAMP,
                        follow_note VARCHAR(256) DEFAULT '',
                        closed_by VARCHAR(64) DEFAULT '',
                        closed_at TIMESTAMP,
                        close_reason VARCHAR(256) DEFAULT '',
                        created_at TIMESTAMP,
                        updated_at TIMESTAMP,
                        CONSTRAINT uq_mc_shortage_so_line_mo UNIQUE (so_line_id, mo_id)
                    )
                    """
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_mc_shortage_status "
                    "ON mc_shortage_notices (status)"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_mc_shortage_mo "
                    "ON mc_shortage_notices (mo_no)"
                )
            )
            for col_sql in (
                "ALTER TABLE mc_shortage_notices ADD COLUMN IF NOT EXISTS shortage_detail_json TEXT DEFAULT ''",
                "ALTER TABLE mc_shortage_notices ADD COLUMN IF NOT EXISTS events_json TEXT DEFAULT ''",
            ):
                try:
                    _exec_ddl(conn, col_sql)
                except Exception:
                    logger.exception("mc_shortage_notices 补列失败: %s", col_sql[:80])
    except Exception:
        logger.exception("mc_shortage_notices 建表/补列失败（可忽略，create_all 会补）")

    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS pmc_auto_events (
                        id SERIAL PRIMARY KEY,
                        status VARCHAR(16) DEFAULT 'ok',
                        action VARCHAR(32) DEFAULT '',
                        tick_id VARCHAR(36) DEFAULT '',
                        task_id INTEGER,
                        so_id INTEGER,
                        so_line_id INTEGER,
                        mo_no VARCHAR(64) DEFAULT '',
                        stage VARCHAR(16) DEFAULT '',
                        line_no VARCHAR(64) DEFAULT '',
                        message VARCHAR(512) DEFAULT '',
                        detail_json TEXT DEFAULT '',
                        resolved_by VARCHAR(64) DEFAULT '',
                        resolved_at TIMESTAMP,
                        created_at TIMESTAMP
                    )
                    """
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_pmc_auto_events_status "
                    "ON pmc_auto_events (status)"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_pmc_auto_events_tick "
                    "ON pmc_auto_events (tick_id)"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_pmc_auto_events_task "
                    "ON pmc_auto_events (task_id)"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_pmc_auto_events_created "
                    "ON pmc_auto_events (created_at)"
                )
            )
    except Exception:
        logger.exception("pmc_auto_events 建表失败（可忽略，create_all 会补）")

    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS pmc_clearance_items (
                        id SERIAL PRIMARY KEY,
                        so_id INTEGER,
                        purchase_no VARCHAR(64) DEFAULT '',
                        model_code VARCHAR(128) DEFAULT '',
                        from_station VARCHAR(32) DEFAULT '',
                        to_station VARCHAR(32) DEFAULT '',
                        order_qty DOUBLE PRECISION DEFAULT 0,
                        universe_qty INTEGER DEFAULT 0,
                        passed_qty INTEGER DEFAULT 0,
                        remain_qty INTEGER DEFAULT 0,
                        status VARCHAR(16) DEFAULT 'open',
                        overdue_count INTEGER DEFAULT 0,
                        current_round INTEGER DEFAULT 1,
                        due_at TIMESTAMP,
                        owner_user VARCHAR(64) DEFAULT '',
                        owner_dept VARCHAR(64) DEFAULT '',
                        escalation_level VARCHAR(8) DEFAULT 'l1',
                        first_seen_at TIMESTAMP,
                        completed_at TIMESTAMP,
                        refreshed_at TIMESTAMP,
                        refresh_batch_id VARCHAR(36) DEFAULT '',
                        remark VARCHAR(256) DEFAULT '',
                        created_at TIMESTAMP,
                        updated_at TIMESTAMP,
                        CONSTRAINT uq_pmc_clearance_pn_model_edge
                            UNIQUE (purchase_no, model_code, from_station, to_station)
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS pmc_clearance_rounds (
                        id SERIAL PRIMARY KEY,
                        item_id INTEGER,
                        round_no INTEGER DEFAULT 1,
                        due_at TIMESTAMP,
                        owner_user VARCHAR(64) DEFAULT '',
                        set_by VARCHAR(64) DEFAULT '',
                        set_at TIMESTAMP,
                        note VARCHAR(256) DEFAULT '',
                        result VARCHAR(16) DEFAULT 'pending'
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS pmc_clearance_barcodes (
                        id SERIAL PRIMARY KEY,
                        item_id INTEGER,
                        barcode VARCHAR(128) DEFAULT '',
                        refresh_batch_id VARCHAR(36) DEFAULT '',
                        created_at TIMESTAMP,
                        CONSTRAINT uq_pmc_clearance_item_barcode UNIQUE (item_id, barcode)
                    )
                    """
                )
            )
            for idx_sql in (
                "CREATE INDEX IF NOT EXISTS ix_pmc_clearance_items_status ON pmc_clearance_items (status)",
                "CREATE INDEX IF NOT EXISTS ix_pmc_clearance_items_overdue ON pmc_clearance_items (overdue_count)",
                "CREATE INDEX IF NOT EXISTS ix_pmc_clearance_items_due ON pmc_clearance_items (due_at)",
                "CREATE INDEX IF NOT EXISTS ix_pmc_clearance_items_pn ON pmc_clearance_items (purchase_no)",
                "CREATE INDEX IF NOT EXISTS ix_pmc_clearance_rounds_item ON pmc_clearance_rounds (item_id)",
                "CREATE INDEX IF NOT EXISTS ix_pmc_clearance_barcodes_item ON pmc_clearance_barcodes (item_id)",
            ):
                conn.execute(text(idx_sql))
    except Exception:
        logger.exception("pmc_clearance_* 建表失败（可忽略，create_all 会补）")


    logger.info("Postgres 增量迁移完成（唯一索引/查询索引）")

    # 机型工艺流程图（工程主数据，与扫码隔离）
    try:
        with engine.begin() as flow_conn:
            flow_conn.execute(
                text(
                    """
                CREATE TABLE IF NOT EXISTS model_process_flows (
                    id SERIAL PRIMARY KEY,
                    internal_code VARCHAR(16),
                    model_code VARCHAR(128),
                    model_name VARCHAR(256),
                    bom_model_id INTEGER,
                    steps_json TEXT,
                    remark VARCHAR(256),
                    updated_by VARCHAR(64),
                    updated_at TIMESTAMP,
                    created_at TIMESTAMP
                )
                """
                )
            )
            flow_conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_model_process_flows_code "
                    "ON model_process_flows (internal_code, model_code)"
                )
            )
            flow_conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_model_process_flows_bom "
                    "ON model_process_flows (bom_model_id)"
                )
            )
        logger.info("model_process_flows 已就绪")
    except Exception:
        logger.exception("model_process_flows 建表失败（可忽略，create_all 会补）")

    try:
        with engine.begin() as wh_conn:
            wh_conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS eng_std_work_hours (
                        id SERIAL PRIMARY KEY,
                        customer_code VARCHAR(32) DEFAULT '' ,
                        model_name VARCHAR(512) DEFAULT '',
                        model_key VARCHAR(256) DEFAULT '',
                        plugin_heads DOUBLE PRECISION,
                        qc_heads DOUBLE PRECISION,
                        oven_heads DOUBLE PRECISION,
                        std_seconds DOUBLE PRECISION,
                        post_solder_heads DOUBLE PRECISION,
                        upc_per_hour DOUBLE PRECISION,
                        total_heads DOUBLE PRECISION,
                        line_body VARCHAR(128) DEFAULT '',
                        solder_paste_g DOUBLE PRECISION,
                        img_t_path VARCHAR(512) DEFAULT '',
                        img_b_path VARCHAR(512) DEFAULT '',
                        img_t_name VARCHAR(256) DEFAULT '',
                        img_b_name VARCHAR(256) DEFAULT '',
                        source_file VARCHAR(256) DEFAULT '',
                        source_mtime DOUBLE PRECISION,
                        source_row INTEGER DEFAULT 0,
                        extra_json TEXT DEFAULT '',
                        remark VARCHAR(512) DEFAULT '',
                        synced_at TIMESTAMP,
                        updated_by VARCHAR(64) DEFAULT '',
                        created_at TIMESTAMP DEFAULT NOW(),
                        updated_at TIMESTAMP DEFAULT NOW()
                    )
                    """
                )
            )
            wh_conn.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_eng_std_wh_cust_model_file "
                    "ON eng_std_work_hours (customer_code, model_key, source_file)"
                )
            )
            wh_conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_eng_std_wh_cust ON eng_std_work_hours (customer_code)"
                )
            )
            wh_conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_eng_std_wh_model ON eng_std_work_hours (model_key)"
                )
            )
        logger.info("eng_std_work_hours 已就绪")
    except Exception:
        logger.exception("eng_std_work_hours 建表失败（可忽略，create_all 会补）")

    try:
        with engine.begin() as wi_conn:
            wi_conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS eng_work_instructions (
                        id SERIAL PRIMARY KEY,
                        title VARCHAR(256) DEFAULT '',
                        customer_code VARCHAR(32) DEFAULT '',
                        model_name VARCHAR(512) DEFAULT '',
                        model_key VARCHAR(256) DEFAULT '',
                        process_name VARCHAR(128) DEFAULT '',
                        video_path VARCHAR(512) DEFAULT '',
                        video_name VARCHAR(256) DEFAULT '',
                        video_duration_sec DOUBLE PRECISION,
                        status VARCHAR(32) DEFAULT 'draft',
                        remark VARCHAR(512) DEFAULT '',
                        updated_by VARCHAR(64) DEFAULT '',
                        created_at TIMESTAMP DEFAULT NOW(),
                        updated_at TIMESTAMP DEFAULT NOW()
                    )
                    """
                )
            )
            wi_conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS eng_work_instruction_steps (
                        id SERIAL PRIMARY KEY,
                        doc_id INTEGER NOT NULL,
                        step_no INTEGER DEFAULT 1,
                        start_sec DOUBLE PRECISION DEFAULT 0,
                        end_sec DOUBLE PRECISION DEFAULT 0,
                        duration_sec DOUBLE PRECISION DEFAULT 0,
                        step_label VARCHAR(256) DEFAULT '',
                        step_desc TEXT DEFAULT '',
                        key_action VARCHAR(256) DEFAULT '',
                        img_start_path VARCHAR(512) DEFAULT '',
                        img_end_path VARCHAR(512) DEFAULT '',
                        img_ref_path VARCHAR(512) DEFAULT '',
                        remark VARCHAR(256) DEFAULT '',
                        updated_at TIMESTAMP DEFAULT NOW()
                    )
                    """
                )
            )
            wi_conn.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_eng_wi_step_doc_no "
                    "ON eng_work_instruction_steps (doc_id, step_no)"
                )
            )
            wi_conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_eng_wi_cust ON eng_work_instructions (customer_code)"
                )
            )
            wi_conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_eng_wi_model ON eng_work_instructions (model_key)"
                )
            )
            wi_conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_eng_wi_steps_doc ON eng_work_instruction_steps (doc_id)"
                )
            )
        logger.info("eng_work_instructions 已就绪")
    except Exception:
        logger.exception("eng_work_instructions 建表失败（可忽略，create_all 会补）")

    # 同单同料多行：计划行/加工单挂销售订单行 id，下达按行拆单
    try:
        with engine.begin() as line_conn:
            line_conn.execute(text("SET LOCAL lock_timeout = '3s'"))
            for col_sql in (
                "ALTER TABLE production_plan_lines ADD COLUMN IF NOT EXISTS source_so_line_id INTEGER",
                "ALTER TABLE production_orders ADD COLUMN IF NOT EXISTS source_so_line_id INTEGER",
            ):
                _exec_ddl(line_conn, col_sql)
            for idx_sql in (
                "CREATE INDEX IF NOT EXISTS ix_prod_plan_lines_so_line ON production_plan_lines (source_so_line_id)",
                "CREATE INDEX IF NOT EXISTS ix_production_orders_so_line ON production_orders (source_so_line_id)",
            ):
                line_conn.execute(text(idx_sql))
        logger.info("source_so_line_id 列/索引已就绪")
    except Exception:
        logger.exception("source_so_line_id 补列失败")

    # 独立事务补热点索引：避免主迁移某步失败导致连接关闭后索引漏建
    try:
        with engine.begin() as idx_conn:
            for idx_sql in (
                "CREATE INDEX IF NOT EXISTS ix_production_orders_source_so_no ON production_orders (source_so_no)",
                "CREATE INDEX IF NOT EXISTS ix_prod_mat_docs_mo_status_kind ON prod_material_docs (mo_id, status, kind)",
                "CREATE INDEX IF NOT EXISTS ix_so_material_locks_so_status ON so_material_locks (so_id, status)",
                "CREATE INDEX IF NOT EXISTS ix_so_material_lock_lines_code ON so_material_lock_lines (material_code)",
            ):
                idx_conn.execute(text(idx_sql))
        logger.info("订单进度热点索引已就绪")
    except Exception:
        logger.exception("订单进度热点索引补建失败")

    # ATE 双阶段唯一：表忙时普通 DROP INDEX 易 lock_timeout。
    # 已存在联合唯一则跳过；否则提示用 scripts/migrate_ate_dual_phase.py（CONCURRENTLY）
    try:
        with engine.begin() as ate_conn:
            has_phase = ate_conn.execute(
                text(
                    "SELECT 1 FROM pg_indexes WHERE tablename='ate_board_results' "
                    "AND indexname='uq_ate_board_results_barcode_phase'"
                )
            ).scalar()
            still_unique_bc = ate_conn.execute(
                text(
                    """
                    SELECT 1
                    FROM pg_indexes
                    WHERE tablename = 'ate_board_results'
                      AND indexname IN (
                        'ix_ate_board_results_barcode',
                        'ate_board_results_barcode_key'
                      )
                      AND indexdef ILIKE '%%UNIQUE%%'
                    """
                )
            ).scalar()
            if has_phase and not still_unique_bc:
                logger.info("ate_board_results 双阶段唯一已就绪")
            elif still_unique_bc or not has_phase:
                logger.warning(
                    "ate_board_results 仍需双阶段迁移：请跑 "
                    "backend/scripts/migrate_ate_dual_phase.py"
                )
    except Exception:
        logger.exception("检查 ate_board_results 双阶段索引失败")

    # PMC 发货计划 + 出货单挂接
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS ship_plans (
                        id SERIAL PRIMARY KEY,
                        plan_no VARCHAR(32) UNIQUE,
                        status VARCHAR(24) DEFAULT 'draft',
                        plan_date VARCHAR(16) DEFAULT '',
                        customer_id VARCHAR(64) DEFAULT '',
                        customer_name VARCHAR(128) DEFAULT '',
                        category VARCHAR(24) DEFAULT '',
                        remark VARCHAR(512) DEFAULT '',
                        created_by VARCHAR(64) DEFAULT '',
                        confirmed_by VARCHAR(64) DEFAULT '',
                        confirmed_at TIMESTAMP,
                        created_at TIMESTAMP,
                        updated_at TIMESTAMP
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS ship_plan_lines (
                        id SERIAL PRIMARY KEY,
                        plan_id INTEGER,
                        sort_order INTEGER DEFAULT 0,
                        line_key VARCHAR(128) DEFAULT '',
                        purchase_no VARCHAR(64) DEFAULT '',
                        customer_id VARCHAR(64) DEFAULT '',
                        customer_name VARCHAR(128) DEFAULT '',
                        model_code VARCHAR(128) DEFAULT '',
                        model_name VARCHAR(256) DEFAULT '',
                        unit VARCHAR(16) DEFAULT 'PCS',
                        category VARCHAR(24) DEFAULT '',
                        plan_qty DOUBLE PRECISION DEFAULT 0,
                        shipped_qty DOUBLE PRECISION DEFAULT 0,
                        pending_snapshot DOUBLE PRECISION DEFAULT 0,
                        remark VARCHAR(256) DEFAULT ''
                    )
                    """
                )
            )
            for idx_sql in (
                "CREATE INDEX IF NOT EXISTS ix_ship_plans_status ON ship_plans (status)",
                "CREATE INDEX IF NOT EXISTS ix_ship_plans_plan_date ON ship_plans (plan_date)",
                "CREATE INDEX IF NOT EXISTS ix_ship_plans_customer ON ship_plans (customer_id)",
                "CREATE INDEX IF NOT EXISTS ix_ship_plan_lines_plan ON ship_plan_lines (plan_id)",
                "CREATE INDEX IF NOT EXISTS ix_ship_plan_lines_line_key ON ship_plan_lines (line_key)",
                "CREATE INDEX IF NOT EXISTS ix_ship_plan_lines_purchase ON ship_plan_lines (purchase_no)",
            ):
                conn.execute(text(idx_sql))
            # shipments.ship_plan_id
            has_col = conn.execute(
                text(
                    """
                    SELECT 1 FROM information_schema.columns
                    WHERE table_name = 'shipments' AND column_name = 'ship_plan_id'
                    """
                )
            ).fetchone()
            if not has_col:
                conn.execute(
                    text("ALTER TABLE shipments ADD COLUMN ship_plan_id INTEGER")
                )
                conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_shipments_ship_plan_id "
                        "ON shipments (ship_plan_id)"
                    )
                )
            logger.info("ship_plans / ship_plan_lines 已就绪")
    except Exception:
        logger.exception("ship_plans 建表失败（可忽略，create_all 会补）")

    # 工序扫码曾用 utcnow 写入 naive scanned_at，相对北京时间偏 -8h；一次性校正（AOI 机台 tested_at 除外）
    try:
        with engine.begin() as tz_conn:
            tz_conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS ems_migration_flags (
                        flag VARCHAR(64) PRIMARY KEY,
                        applied_at TIMESTAMP DEFAULT NOW(),
                        note TEXT DEFAULT ''
                    )
                    """
                )
            )
            hit = tz_conn.execute(
                text(
                    "SELECT 1 FROM ems_migration_flags WHERE flag = 'process_scan_scanned_at_utc_to_cn_v1'"
                )
            ).fetchone()
            if not hit:
                res = tz_conn.execute(
                    text(
                        """
                        UPDATE process_scan_records
                        SET scanned_at = scanned_at + INTERVAL '8 hours'
                        WHERE scanned_at IS NOT NULL
                          AND COALESCE(operator, '') NOT LIKE 'post-oven-aoi%'
                          AND COALESCE(operator, '') NOT LIKE 'pre-oven-aoi%'
                          AND COALESCE(operator, '') NOT LIKE 'aoi:%'
                        """
                    )
                )
                tz_conn.execute(
                    text(
                        "INSERT INTO ems_migration_flags(flag, note) "
                        "VALUES ('process_scan_scanned_at_utc_to_cn_v1', :note)"
                    ),
                    {"note": f"rows={getattr(res, 'rowcount', -1)}"},
                )
                logger.info(
                    "process_scan scanned_at UTC→北京时间 已回填 rows=%s",
                    getattr(res, "rowcount", -1),
                )
            else:
                logger.info("process_scan scanned_at UTC→北京时间 已执行过，跳过")
    except Exception:
        logger.exception("process_scan scanned_at 时区回填失败")

    # 绑料明细曾用 utcnow 写入 naive scanned_at，相对北京时间偏 -8h；一次性校正
    try:
        with engine.begin() as tz_conn:
            tz_conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS ems_migration_flags (
                        flag VARCHAR(64) PRIMARY KEY,
                        applied_at TIMESTAMP DEFAULT NOW(),
                        note TEXT DEFAULT ''
                    )
                    """
                )
            )
            hit = tz_conn.execute(
                text(
                    "SELECT 1 FROM ems_migration_flags WHERE flag = 'smt_bind_scanned_at_utc_to_cn_v1'"
                )
            ).fetchone()
            if not hit:
                res = tz_conn.execute(
                    text(
                        """
                        UPDATE smt_bind_records
                        SET scanned_at = scanned_at + INTERVAL '8 hours'
                        WHERE scanned_at IS NOT NULL
                        """
                    )
                )
                tz_conn.execute(
                    text(
                        "INSERT INTO ems_migration_flags(flag, note) "
                        "VALUES ('smt_bind_scanned_at_utc_to_cn_v1', :note)"
                    ),
                    {"note": f"rows={getattr(res, 'rowcount', -1)}"},
                )
                logger.info(
                    "smt_bind scanned_at UTC→北京时间 已回填 rows=%s",
                    getattr(res, "rowcount", -1),
                )
            else:
                logger.info("smt_bind scanned_at UTC→北京时间 已执行过，跳过")
    except Exception:
        logger.exception("smt_bind scanned_at 时区回填失败")

    # 发货单：可由发货计划直接生成草稿（issue_id 可空 + 挂 ship_plan）
    try:
        with engine.begin() as conn:
            cols = {
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name = 'delivery_notes'"
                    )
                ).fetchall()
            }
            if "ship_plan_id" not in cols:
                conn.execute(text("ALTER TABLE delivery_notes ADD COLUMN ship_plan_id INTEGER"))
                conn.execute(
                    text("CREATE INDEX IF NOT EXISTS ix_delivery_notes_ship_plan_id ON delivery_notes (ship_plan_id)")
                )
            if "ship_plan_no" not in cols:
                conn.execute(
                    text("ALTER TABLE delivery_notes ADD COLUMN ship_plan_no VARCHAR(32) DEFAULT ''")
                )
            if "customer_code" not in cols:
                conn.execute(
                    text("ALTER TABLE delivery_notes ADD COLUMN customer_code VARCHAR(64) DEFAULT ''")
                )
            # issue_id 改为可空（发货计划直出草稿）
            conn.execute(text("ALTER TABLE delivery_notes ALTER COLUMN issue_id DROP NOT NULL"))
            logger.info("delivery_notes 已支持发货计划直出草稿（issue_id 可空）")
    except Exception:
        logger.exception("delivery_notes 发货计划字段迁移失败")
