"""板测结果冷热分离：热表保留近 N 天，更早迁入 *_archive。

工序扫码量小且卡控依赖「是否已扫」，暂不归档。
列表计数 / 板码抽屉 / 卡控查条码时：热表优先，必要时合并归档。
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any, Optional  # Any: order-like rows for line split

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


def _is_sqlite(db: Session) -> bool:
    try:
        return db.get_bind().dialect.name == "sqlite"
    except Exception:
        return True


def _in_clause(column: str, param: str = "pns") -> str:
    """SQLite/Postgres 通用的 IN 列表条件（配合 expanding bindparam）。"""
    return f"{column} IN :{param}"


def _expanding_text(sql: str, param: str = "pns"):
    return text(sql).bindparams(bindparam(param, expanding=True))


def _count_int_expr(expr: str = "count(*)") -> str:
    """避免 Postgres 的 count(*)::int 在 SQLite 上报错。"""
    return f"CAST({expr} AS INTEGER)"


def _run_with_archive_fallback(db: Session, with_archive, without_archive):
    """归档表缺失时退回热表；用 savepoint，避免 db.rollback() 冲掉主业务事务。"""
    try:
        with db.begin_nested():
            return with_archive()
    except Exception:
        return without_archive()


DEFAULT_BOARD_HOT_DAYS = 60
BATCH_SIZE = 3000

ICT_HOT = "ict_board_results"
ICT_ARCHIVE = "ict_board_results_archive"
AOI_HOT = "aoi_board_results"
AOI_ARCHIVE = "aoi_board_results_archive"

# 与热表同结构的列（归档表另加 archived_at）
ICT_COLS = (
    "id, barcode, model_mid, model_ver, laser_date, seq, model_code, board_name, "
    "result, machine_id, ict_id, tested_at, source_file, source_host, "
    "purchase_no, customer_id, laser_batch_id, synced_at"
)
AOI_COLS = (
    "id, barcode, model_mid, model_ver, laser_date, seq, model_code, product_name, "
    "side, result, ori_result, machine, line_name, site_no, prod_no, program_name, "
    "main_pcb_seq, part_sn, track_name, company_no, point_qty, bad_point_qty, "
    "begin_time, end_time, created_datetime, aoi_remark, tested_at, source_file, "
    "defect_summary, defect_detail, purchase_no, customer_id, laser_batch_id, synced_at"
)


def board_hot_days() -> int:
    raw = (os.environ.get("EMS_BOARD_HOT_DAYS") or "").strip()
    if raw.isdigit():
        return max(30, min(int(raw), 730))
    return DEFAULT_BOARD_HOT_DAYS


def ensure_board_archive_tables(db: Session) -> None:
    """幂等创建归档表与索引（亦由 migrate_postgres 创建）。"""
    statements = [
        f"CREATE TABLE IF NOT EXISTS {ICT_ARCHIVE} AS TABLE {ICT_HOT} WITH NO DATA",
        f"CREATE TABLE IF NOT EXISTS {AOI_ARCHIVE} AS TABLE {AOI_HOT} WITH NO DATA",
        f"ALTER TABLE {ICT_ARCHIVE} ADD COLUMN IF NOT EXISTS archived_at TIMESTAMP",
        f"ALTER TABLE {AOI_ARCHIVE} ADD COLUMN IF NOT EXISTS archived_at TIMESTAMP",
        f"CREATE UNIQUE INDEX IF NOT EXISTS ux_{ICT_ARCHIVE}_barcode ON {ICT_ARCHIVE} (barcode)",
        f"CREATE UNIQUE INDEX IF NOT EXISTS ux_{AOI_ARCHIVE}_barcode ON {AOI_ARCHIVE} (barcode)",
        f"CREATE INDEX IF NOT EXISTS ix_{ICT_ARCHIVE}_purchase ON {ICT_ARCHIVE} (purchase_no)",
        f"CREATE INDEX IF NOT EXISTS ix_{AOI_ARCHIVE}_purchase ON {AOI_ARCHIVE} (purchase_no)",
        f"CREATE INDEX IF NOT EXISTS ix_{ICT_ARCHIVE}_tested ON {ICT_ARCHIVE} (tested_at)",
        f"CREATE INDEX IF NOT EXISTS ix_{AOI_ARCHIVE}_tested ON {AOI_ARCHIVE} (tested_at)",
        f"CREATE INDEX IF NOT EXISTS ix_{ICT_ARCHIVE}_purchase_tested ON {ICT_ARCHIVE} (purchase_no, tested_at DESC NULLS LAST)",
        f"CREATE INDEX IF NOT EXISTS ix_{AOI_ARCHIVE}_purchase_tested ON {AOI_ARCHIVE} (purchase_no, tested_at DESC NULLS LAST)",
    ]
    for sql in statements:
        db.execute(text(sql))
    db.commit()


def _archive_table(
    db: Session,
    *,
    hot: str,
    archive: str,
    cols: str,
    cutoff: datetime,
) -> int:
    total = 0
    while True:
        # 先插入归档（冲突则跳过），再删热表，避免唯一约束打架
        result = db.execute(
            text(
                f"""
                WITH pick AS (
                    SELECT id FROM {hot}
                    WHERE coalesce(tested_at, synced_at) < :cutoff
                    ORDER BY id
                    LIMIT :lim
                ),
                moved AS (
                    INSERT INTO {archive} ({cols}, archived_at)
                    SELECT {cols}, now()
                    FROM {hot} h
                    WHERE h.id IN (SELECT id FROM pick)
                    ON CONFLICT (barcode) DO NOTHING
                    RETURNING id
                )
                DELETE FROM {hot} h
                WHERE h.id IN (SELECT id FROM pick)
                RETURNING h.id
                """
            ),
            {"cutoff": cutoff, "lim": BATCH_SIZE},
        )
        n = len(result.fetchall())
        db.commit()
        total += n
        if n < BATCH_SIZE:
            break
    return total


def archive_cold_board_results(db: Session, days: Optional[int] = None) -> dict[str, Any]:
    """将超出热窗口的 ICT/AOI 板测迁入归档表。"""
    ensure_board_archive_tables(db)
    hot_days = board_hot_days() if days is None else max(30, int(days))
    cutoff = datetime.utcnow() - timedelta(days=hot_days)
    out: dict[str, Any] = {
        "hot_days": hot_days,
        "cutoff": cutoff.isoformat(sep=" ", timespec="seconds"),
        "ict_archived": 0,
        "aoi_archived": 0,
    }
    try:
        out["ict_archived"] = _archive_table(
            db, hot=ICT_HOT, archive=ICT_ARCHIVE, cols=ICT_COLS, cutoff=cutoff
        )
        out["aoi_archived"] = _archive_table(
            db, hot=AOI_HOT, archive=AOI_ARCHIVE, cols=AOI_COLS, cutoff=cutoff
        )
        logger.info(
            "板测冷热归档完成：热窗口 %s 天，截止 %s，ict=%s aoi=%s",
            hot_days,
            out["cutoff"],
            out["ict_archived"],
            out["aoi_archived"],
        )
    except Exception:
        logger.exception("板测冷热归档失败")
        db.rollback()
        raise
    return out


def analyze_device_tables(db: Session) -> None:
    """更新规划器统计，避免大表清理/归档后仍按旧基数规划。"""
    tables = [
        ICT_HOT,
        ICT_ARCHIVE,
        AOI_HOT,
        AOI_ARCHIVE,
        "ict_sync_files",
        "aoi_sync_files",
        "process_scan_records",
        "srm_orders",
    ]
    for t in tables:
        try:
            # ANALYZE 不能在事务块里用 ORM 事务语义干扰；autocommit 风格
            db.execute(text(f"ANALYZE {t}"))
            db.commit()
        except Exception:
            db.rollback()
            logger.debug("ANALYZE %s 跳过", t, exc_info=True)


def counts_by_purchase_nos(
    db: Session,
    purchase_nos: list[str],
    *,
    kind: str,
) -> dict[str, int]:
    """按采购单合计（热表 + 归档）。同 PO 多机型时勿用于订单行展示。"""
    out: dict[str, int] = {}
    if not purchase_nos:
        return out
    hot = ICT_HOT if kind == "ict" else AOI_HOT
    archive = ICT_ARCHIVE if kind == "ict" else AOI_ARCHIVE
    cnt = _count_int_expr("count(*)")
    in_pn = _in_clause("purchase_no")
    sql = _expanding_text(
        f"""
        SELECT purchase_no, {cnt} AS n FROM (
            SELECT purchase_no FROM {hot} WHERE {in_pn}
            UNION ALL
            SELECT purchase_no FROM {archive} WHERE {in_pn}
        ) t
        WHERE purchase_no IS NOT NULL AND purchase_no <> ''
        GROUP BY purchase_no
        """
    )
    rows = _run_with_archive_fallback(
        db,
        lambda: db.execute(sql, {"pns": purchase_nos}).fetchall(),
        lambda: db.execute(
            _expanding_text(
                f"""
                SELECT purchase_no, {cnt}
                FROM {hot}
                WHERE {in_pn}
                GROUP BY purchase_no
                """
            ),
            {"pns": purchase_nos},
        ).fetchall(),
    )
    for pn, n in rows:
        key = (pn or "").strip()
        if key:
            out[key] = int(n or 0)
    return out


def _registered_order_nos(db: Session, candidates: set[str]) -> set[str]:
    """candidates 中已登记为独立销售单/SRM 采购单的单号（不可再折叠进母单）。"""
    cand = {(c or "").strip() for c in candidates if (c or "").strip()}
    if not cand:
        return set()
    try:
        from models import ErpSalesOrder, SrmOrder

        hit: set[str] = set()
        for row in (
            db.query(ErpSalesOrder.so_no, ErpSalesOrder.external_po_no)
            .filter(
                (ErpSalesOrder.so_no.in_(cand))
                | (ErpSalesOrder.external_po_no.in_(cand))
            )
            .all()
        ):
            for v in row:
                s = (v or "").strip()
                if s in cand:
                    hit.add(s)
        for (pn,) in (
            db.query(SrmOrder.purchase_no)
            .filter(SrmOrder.purchase_no.in_(cand))
            .distinct()
            .all()
        ):
            s = (pn or "").strip()
            if s in cand:
                hit.add(s)
        return hit
    except Exception:
        logger.exception("registered order lookup failed")
        return set()


def counts_by_purchase_model(
    db: Session,
    purchase_nos: list[str],
    *,
    kind: str,
) -> dict[tuple[str, str], int]:
    """订单列表用：按 (purchase_no, model_code) 合计。

    数字料号（板表/镭雕桥 PCBA）优先；否则回退 laser_batches 名称规格，
    避免中文机型名把整单 ICT 摊到每一行。

    机台偶发写入「进度单号-行号」变体时，可折叠到进度单号；但若该变体
    本身已是独立销售单/SRM 单（如拆单后的 母单-3），则绝不并进母单。
    """
    out: dict[tuple[str, str], int] = {}
    if not purchase_nos:
        return out
    hot = ICT_HOT if kind == "ict" else AOI_HOT
    archive = ICT_ARCHIVE if kind == "ict" else AOI_ARCHIVE
    cnt = _count_int_expr("count(*)")
    in_b = _in_clause("b.purchase_no")
    in_a = _in_clause("a.purchase_no")

    # 精确 PO + 行号后缀变体（PO80-xxx-4），避免 AOI 工单号对不上进度单号
    like_parts_b = " OR ".join(f"b.purchase_no LIKE :lp{i}" for i in range(len(purchase_nos)))
    like_parts_a = " OR ".join(f"a.purchase_no LIKE :lp{i}" for i in range(len(purchase_nos)))
    params: dict = {"pns": purchase_nos}
    for i, pn in enumerate(purchase_nos):
        params[f"lp{i}"] = f"{(pn or '').strip()}-%"

    def _run(include_archive: bool) -> list:
        where_b = f"({in_b}" + (f" OR {like_parts_b}" if like_parts_b else "") + ")"
        where_a = f"({in_a}" + (f" OR {like_parts_a}" if like_parts_a else "") + ")"
        # SELECT/GROUP BY 表达式必须一致（Postgres 严格；SQLite 曾放宽）
        model_key_expr = (
            "upper(replace(COALESCE(NULLIF(TRIM(model_code), ''), ''), ' ', ''))"
        )
        # 板表料号（数字 PCBA）优先于镭雕桥中文名称，避免一单多行都吃到整单数
        board_model_expr = f"""
            CASE
              WHEN NULLIF(TRIM(b.model_code), '') ~ '^[0-9]{{6,}}$' THEN TRIM(b.model_code)
              WHEN NULLIF(TRIM(lb.model_code), '') ~ '^[0-9]{{6,}}$' THEN TRIM(lb.model_code)
              ELSE COALESCE(NULLIF(TRIM(lb.model_code), ''), NULLIF(TRIM(b.model_code), ''))
            END
        """
        archive_model_expr = f"""
            CASE
              WHEN NULLIF(TRIM(a.model_code), '') ~ '^[0-9]{{6,}}$' THEN TRIM(a.model_code)
              WHEN NULLIF(TRIM(lb.model_code), '') ~ '^[0-9]{{6,}}$' THEN TRIM(lb.model_code)
              ELSE COALESCE(NULLIF(TRIM(lb.model_code), ''), NULLIF(TRIM(a.model_code), ''))
            END
        """
        archive_part = (
            f"""
            UNION ALL
            SELECT
                a.purchase_no,
                {archive_model_expr} AS model_code
            FROM {archive} a
            LEFT JOIN laser_batches lb ON lb.id = a.laser_batch_id
            WHERE {where_a}
            """
            if include_archive
            else ""
        )
        sql = text(
            f"""
            SELECT purchase_no, {model_key_expr} AS model_key, {cnt} AS n
            FROM (
                SELECT
                    b.purchase_no,
                    {board_model_expr} AS model_code
                FROM {hot} b
                LEFT JOIN laser_batches lb ON lb.id = b.laser_batch_id
                WHERE {where_b}
                {archive_part}
            ) t
            WHERE purchase_no IS NOT NULL AND purchase_no <> ''
            GROUP BY purchase_no, {model_key_expr}
            """
        ).bindparams(bindparam("pns", expanding=True))
        return db.execute(sql, params).fetchall()

    rows = _run_with_archive_fallback(
        db,
        lambda: _run(include_archive=True),
        lambda: _run(include_archive=False),
    )
    from engineering_service import normalize_code

    bases = {(p or "").strip() for p in purchase_nos if (p or "").strip()}
    suffix_hits = {
        (pn or "").strip()
        for pn, _mk, _n in rows
        if (pn or "").strip() and (pn or "").strip() not in bases
    }
    registered = _registered_order_nos(db, suffix_hits)
    for pn, model_key, n in rows:
        pk = (pn or "").strip()
        mk = normalize_code(model_key) if (model_key or "").strip() else ""
        if not pk:
            continue
        # 后缀工单号折叠到进度单号；独立拆单号（已登记）绝不并进母单
        fold = pk
        if pk not in bases:
            if pk in registered:
                # 本查询未要该独立单：丢弃，留给其自身列表行统计
                continue
            for b in bases:
                if pk.startswith(b + "-"):
                    fold = b
                    break
        out[(fold, mk)] = int(out.get((fold, mk), 0) or 0) + int(n or 0)
    return out


def ict_counts_by_print_range_for_lines(
    db: Session,
    orders: list[Any],
) -> dict[str, int]:
    """按条码打印区间把 ICT 数拆到订单行（line_key → 数量）。

    同一销售单+料号若有多行（如 2000/1500），对应多段条码区间时分别挂数；
    无打印区间可对时不写入（调用方再走原 (PO,机型) 汇总）。
    """
    from engineering_service import normalize_code

    out: dict[str, int] = {}
    if not orders:
        return out

    pns = sorted(
        {
            (getattr(o, "purchase_no", None) or "").strip()
            for o in orders
            if (getattr(o, "purchase_no", None) or "").strip()
        }
    )
    if not pns:
        return out

    # 区间产能：优先 order_qty，否则 seq 跨度；ICT 按 laser_batch_id 计
    sql = _expanding_text(
        f"""
        SELECT
            br.purchase_no AS purchase_no,
            br.pcba_code AS pcba_code,
            lb.id AS batch_id,
            COALESCE(NULLIF(lb.order_qty, 0), (lb.seq_to - lb.seq_from + 1), 0) AS range_qty,
            CAST(COUNT(b.id) AS INTEGER) AS ict_n
        FROM barcode_bind_ranges br
        INNER JOIN laser_batches lb ON lb.id = br.laser_batch_id
        LEFT JOIN {ICT_HOT} b ON b.laser_batch_id = lb.id
        WHERE br.purchase_no IN :pns
          AND br.laser_batch_id IS NOT NULL
          AND COALESCE(NULLIF(TRIM(br.pcba_code), ''), '') <> ''
        GROUP BY br.purchase_no, br.pcba_code, lb.id, lb.order_qty, lb.seq_from, lb.seq_to
        """
    )
    try:
        rows = db.execute(sql, {"pns": pns}).fetchall()
    except Exception:
        logger.exception("ict_counts_by_print_range_for_lines 查询失败")
        return out

    # (pn, pcba_norm) -> [(batch_id, range_qty, ict_n), ...]
    ranges: dict[tuple[str, str], list[tuple[int, float, int]]] = {}
    for pn, pcba, batch_id, range_qty, ict_n in rows:
        pk = (pn or "").strip()
        mk = normalize_code(pcba or "")
        if not pk or not mk or batch_id is None:
            continue
        ranges.setdefault((pk, mk), []).append(
            (int(batch_id), float(range_qty or 0), int(ict_n or 0))
        )

    # (pn, model) -> [(line_key, line_qty), ...]
    groups: dict[tuple[str, str], list[tuple[str, float]]] = {}
    for o in orders:
        pn = (getattr(o, "purchase_no", None) or "").strip()
        mk = normalize_code(getattr(o, "product_goods_no", None) or "")
        lk = (getattr(o, "line_key", None) or "").strip()
        if not pn or not mk or not lk:
            continue
        qty = float(getattr(o, "batch_pur_qty", None) or getattr(o, "output_qty", None) or 0)
        groups.setdefault((pn, mk), []).append((lk, qty))

    for key, lines in groups.items():
        bucket = ranges.get(key) or []
        if not bucket:
            continue
        # 单行：该料号下所有区间合计
        if len(lines) == 1:
            out[lines[0][0]] = sum(n for _b, _q, n in bucket)
            continue
        # 多行：按数量最接近一对一挂区间（各用一次）
        used_lines: set[str] = set()
        used_batches: set[int] = set()
        candidates: list[tuple[float, str, int, int]] = []
        for lk, lq in lines:
            for bid, rq, n in bucket:
                diff = abs(float(lq) - float(rq))
                # 允许打印多打少量（如 2000↔2020、1500↔1503）
                candidates.append((diff, lk, bid, n))
        candidates.sort(key=lambda x: (x[0], -x[3]))
        assigned: dict[str, int] = {lk: 0 for lk, _ in lines}
        for diff, lk, bid, n in candidates:
            if lk in used_lines or bid in used_batches:
                continue
            # 差距过大则不硬配（避免乱挂）
            line_qty = next((q for k, q in lines if k == lk), 0.0)
            tol = max(50.0, abs(float(line_qty)) * 0.08)
            if diff > tol and float(line_qty) > 0:
                continue
            assigned[lk] = int(n or 0)
            used_lines.add(lk)
            used_batches.add(bid)
        # 尚未配上的区间：加到仍未挂数且数量最接近的一行（避免漏数）
        for bid, rq, n in bucket:
            if bid in used_batches or not n:
                continue
            rest = [(lk, q) for lk, q in lines if lk not in used_lines]
            if not rest:
                # 都已挂过：并入差距最小的一行
                rest = lines
            best_lk = min(rest, key=lambda x: abs(float(x[1]) - float(rq)))[0]
            assigned[best_lk] = int(assigned.get(best_lk, 0) or 0) + int(n or 0)
            used_batches.add(bid)
            used_lines.add(best_lk)
        for lk, n in assigned.items():
            out[lk] = int(n or 0)
    return out


def _row_to_ns(row) -> SimpleNamespace:
    if hasattr(row, "_mapping"):
        return SimpleNamespace(**dict(row._mapping))
    return SimpleNamespace(**dict(row))


def find_board_by_barcode(db: Session, barcode: str, *, kind: str) -> Optional[SimpleNamespace]:
    """卡控用：热表优先，没有再查归档。"""
    code = (barcode or "").strip()
    if not code:
        return None
    hot = ICT_HOT if kind == "ict" else AOI_HOT
    archive = ICT_ARCHIVE if kind == "ict" else AOI_ARCHIVE
    row = db.execute(
        text(f"SELECT * FROM {hot} WHERE barcode = :b LIMIT 1"),
        {"b": code},
    ).first()
    if row:
        return _row_to_ns(row)
    try:
        with db.begin_nested():
            row = db.execute(
                text(f"SELECT * FROM {archive} WHERE barcode = :b LIMIT 1"),
                {"b": code},
            ).first()
    except Exception:
        return None
    return _row_to_ns(row) if row else None


def purchase_board_stats(
    db: Session,
    purchase_no: str,
    *,
    kind: str,
    customer_id: str = "",
) -> dict[str, int]:
    """单采购单 PASS/FAIL/合计（热+归档）。"""
    pn = (purchase_no or "").strip()
    if not pn:
        return {"total": 0, "pass_count": 0, "fail_count": 0, "unknown_count": 0}
    hot = ICT_HOT if kind == "ict" else AOI_HOT
    archive = ICT_ARCHIVE if kind == "ict" else AOI_ARCHIVE
    cust_sql = " AND customer_id = :cid" if customer_id else ""
    params: dict[str, Any] = {"pn": pn}
    if customer_id:
        params["cid"] = customer_id
    cnt = _count_int_expr("count(*)")
    pass_n = _count_int_expr(
        "coalesce(sum(CASE WHEN upper(result) = 'PASS' THEN 1 ELSE 0 END), 0)"
    )
    fail_n = _count_int_expr(
        "coalesce(sum(CASE WHEN upper(result) IN ('FAIL','FALL','NG') THEN 1 ELSE 0 END), 0)"
    )
    sql = text(
        f"""
        SELECT
          {cnt} AS total,
          {pass_n} AS pass_n,
          {fail_n} AS fail_n
        FROM (
          SELECT result FROM {hot} WHERE purchase_no = :pn{cust_sql}
          UNION ALL
          SELECT result FROM {archive} WHERE purchase_no = :pn{cust_sql}
        ) t
        """
    )
    row = _run_with_archive_fallback(
        db,
        lambda: db.execute(sql, params).one(),
        lambda: db.execute(
            text(
                f"""
                SELECT
                  {cnt},
                  {pass_n},
                  {fail_n}
                FROM {hot}
                WHERE purchase_no = :pn{cust_sql}
                """
            ),
            params,
        ).one(),
    )
    total, pass_n, fail_n = int(row[0] or 0), int(row[1] or 0), int(row[2] or 0)
    return {
        "total": total,
        "pass_count": pass_n,
        "fail_count": fail_n,
        "unknown_count": max(0, total - pass_n - fail_n),
    }
