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


def classify_aoi_tb_side(side: str | None) -> str:
    """AOI 面别 → T / B。

    能识别为 B（B面/BOT/底面等）→ B；
    其余（含空、乱码、历史无面别）暂一律归 T，后续以机台名称面别为准。
    """
    s = (side or "").strip()
    if not s:
        return "T"
    u = s.upper().replace(" ", "")
    if u in ("B", "BOT", "BOTTOM") or "B面" in s or "底" in s or u.startswith("BOT"):
        return "B"
    if u.startswith("B") and not u.startswith("T"):
        return "B"
    return "T"


def aoi_tb_counts_by_purchase_model(
    db: Session,
    purchase_nos: list[str],
) -> dict[str, dict[tuple[str, str], int]]:
    """SMT-AOI 按 (purchase_no, model) × 面别(T/B) 计数。返回 {\"T\": map, \"B\": map}。"""
    empty: dict[str, dict[tuple[str, str], int]] = {"T": {}, "B": {}}
    if not purchase_nos:
        return empty
    hot = AOI_HOT
    archive = AOI_ARCHIVE
    in_b = _in_clause("b.purchase_no")
    in_a = _in_clause("a.purchase_no")
    like_parts_b = " OR ".join(f"b.purchase_no LIKE :lp{i}" for i in range(len(purchase_nos)))
    like_parts_a = " OR ".join(f"a.purchase_no LIKE :lp{i}" for i in range(len(purchase_nos)))
    params: dict = {"pns": purchase_nos}
    for i, pn in enumerate(purchase_nos):
        params[f"lp{i}"] = f"{(pn or '').strip()}-%"

    def _run(include_archive: bool) -> list:
        where_b = f"({in_b}" + (f" OR {like_parts_b}" if like_parts_b else "") + ")"
        where_a = f"({in_a}" + (f" OR {like_parts_a}" if like_parts_a else "") + ")"
        model_key_expr = (
            "upper(replace(COALESCE(NULLIF(TRIM(model_code), ''), ''), ' ', ''))"
        )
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
                {archive_model_expr} AS model_code,
                a.side AS side
            FROM {archive} a
            LEFT JOIN laser_batches lb ON lb.id = a.laser_batch_id
            WHERE {where_a}
            """
            if include_archive
            else ""
        )
        sql = text(
            f"""
            SELECT purchase_no, {model_key_expr} AS model_key, side, {_count_int_expr("count(*)")} AS n
            FROM (
                SELECT
                    b.purchase_no,
                    {board_model_expr} AS model_code,
                    b.side AS side
                FROM {hot} b
                LEFT JOIN laser_batches lb ON lb.id = b.laser_batch_id
                WHERE {where_b}
                {archive_part}
            ) t
            WHERE purchase_no IS NOT NULL AND purchase_no <> ''
            GROUP BY purchase_no, {model_key_expr}, side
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
        for pn, _mk, _side, _n in rows
        if (pn or "").strip() and (pn or "").strip() not in bases
    }
    registered = _registered_order_nos(db, suffix_hits)
    out: dict[str, dict[tuple[str, str], int]] = {"T": {}, "B": {}}
    for pn, model_key, side, n in rows:
        # 空/无法识别 → T（历史数据暂挂 T）
        tb = classify_aoi_tb_side(side) or "T"
        if tb not in ("T", "B"):
            tb = "T"
        pk = (pn or "").strip()
        mk = normalize_code(model_key) if (model_key or "").strip() else ""
        if not pk:
            continue
        fold = pk
        if pk not in bases:
            if pk in registered:
                continue
            for b in bases:
                if pk.startswith(b + "-"):
                    fold = b
                    break
        key = (fold, mk)
        out[tb][key] = int(out[tb].get(key, 0) or 0) + int(n or 0)
    return out


def _purchase_family_keys(purchase_no: str) -> list[str]:
    """同单多行时子单号 PO10-xxx-1 与母单 PO10-xxx 互认。"""
    pn = (purchase_no or "").strip()
    if not pn:
        return []
    out = [pn]
    # 母单：去掉末尾 -N
    if "-" in pn:
        parts = pn.rsplit("-", 1)
        if len(parts) == 2 and parts[1].isdigit():
            out.append(parts[0])
    return out


def _assign_batches_to_lines(
    lines: list[tuple[str, float]],
    batches: list[tuple[int, float, Any]],
) -> dict[str, Any]:
    """多销售行 ↔ 多打印区间：按数量最近一对一挂靠。

    batches: (batch_id, range_qty, payload)
    返回 line_key → payload（int 则求和；dict 则按键相加）。
    """
    if not lines:
        return {}
    if len(lines) == 1:
        lk = lines[0][0]
        only = batches
        sample = only[0][2] if only else 0
        if isinstance(sample, dict):
            merged: dict[str, int] = {}
            for _b, _q, payload in only:
                if not isinstance(payload, dict):
                    continue
                for k, v in payload.items():
                    merged[k] = int(merged.get(k, 0) or 0) + int(v or 0)
            return {lk: merged}
        return {lk: sum(int(payload or 0) for _b, _q, payload in only)}

    used_lines: set[str] = set()
    used_batches: set[int] = set()
    candidates: list[tuple[float, str, int, Any, float]] = []
    for lk, lq in lines:
        for bid, rq, payload in batches:
            diff = abs(float(lq) - float(rq))
            weight = (
                sum(int(v or 0) for v in payload.values())
                if isinstance(payload, dict)
                else int(payload or 0)
            )
            candidates.append((diff, lk, bid, payload, float(weight)))
    candidates.sort(key=lambda x: (x[0], -x[4]))

    empty: Any = {} if (batches and isinstance(batches[0][2], dict)) else 0
    assigned: dict[str, Any] = {
        lk: (dict(empty) if isinstance(empty, dict) else 0) for lk, _ in lines
    }

    def _add(lk: str, payload: Any) -> None:
        if isinstance(payload, dict):
            bucket = assigned.setdefault(lk, {})
            if not isinstance(bucket, dict):
                bucket = {}
                assigned[lk] = bucket
            for k, v in payload.items():
                bucket[k] = int(bucket.get(k, 0) or 0) + int(v or 0)
        else:
            assigned[lk] = int(assigned.get(lk, 0) or 0) + int(payload or 0)

    for diff, lk, bid, payload, _w in candidates:
        if lk in used_lines or bid in used_batches:
            continue
        line_qty = next((q for k, q in lines if k == lk), 0.0)
        tol = max(50.0, abs(float(line_qty)) * 0.08)
        if diff > tol and float(line_qty) > 0:
            continue
        _add(lk, payload)
        used_lines.add(lk)
        used_batches.add(bid)

    for bid, rq, payload in batches:
        if bid in used_batches:
            continue
        weight = (
            sum(int(v or 0) for v in payload.values())
            if isinstance(payload, dict)
            else int(payload or 0)
        )
        if not weight:
            continue
        rest = [(lk, q) for lk, q in lines if lk not in used_lines]
        if not rest:
            rest = lines
        best_lk = min(rest, key=lambda x: abs(float(x[1]) - float(rq)))[0]
        _add(best_lk, payload)
        used_batches.add(bid)
        used_lines.add(best_lk)
    return assigned


def assign_laser_batch_ids_to_lines(
    lines: list[tuple[str, float]],
    batches: list[tuple[int, float]],
) -> dict[str, list[int]]:
    """同料多行 ↔ 打印区间：返回 line_key → [laser_batch_id, ...]。"""
    if not lines:
        return {}
    wrapped = [(int(bid), float(rq), {int(bid): 1}) for bid, rq in batches]
    assigned = _assign_batches_to_lines(lines, wrapped)
    out: dict[str, list[int]] = {}
    for lk, payload in assigned.items():
        if isinstance(payload, dict):
            out[lk] = sorted(int(k) for k in payload.keys())
        else:
            out[lk] = []
    return out


def expand_laser_batch_aliases(db: Session, batch_ids: list[int]) -> list[int]:
    """同一条码前缀+流水段可能因重打绑定产生多个 laser_batch_id；统计时并入。"""
    from models import LaserBatch

    ids = sorted({int(x) for x in batch_ids if x is not None})
    if not ids:
        return []
    out: set[int] = set(ids)
    rows = db.query(LaserBatch).filter(LaserBatch.id.in_(ids)).all()
    for lb in rows:
        prefix = (lb.barcode_prefix or "").strip()
        if not prefix:
            continue
        for (sid,) in (
            db.query(LaserBatch.id)
            .filter(
                LaserBatch.barcode_prefix == prefix,
                LaserBatch.seq_from == lb.seq_from,
                LaserBatch.seq_to == lb.seq_to,
            )
            .all()
        ):
            out.add(int(sid))
    return sorted(out)


def resolve_line_laser_batch_ids(
    db: Session,
    *,
    purchase_no: str,
    model_code: str = "",
    line_key: str = "",
    batch_pur_qty: float | None = None,
) -> list[int] | None:
    """按 订单号+料号+数量/line_key 解析本行对应的打印批次。

    返回:
    - None：无需按批次过滤（同料仅一行，或缺少拆分条件）
    - []：同料多行但本行对不上任何打印区间（禁止共用其它行）
    - [id, ...]：只统计这些 laser_batch_id
    """
    from engineering_service import normalize_code
    from models import SrmOrder

    pn = (purchase_no or "").strip()
    mk = normalize_code(model_code or "")
    lk = (line_key or "").strip()
    if not pn:
        return None

    q = db.query(SrmOrder).filter(SrmOrder.purchase_no == pn)
    if mk:
        q = q.filter(SrmOrder.product_goods_no == mk)
    siblings = q.all()
    if mk and not siblings:
        # 兼容料号归一前后不一致
        siblings = [
            o
            for o in db.query(SrmOrder).filter(SrmOrder.purchase_no == pn).all()
            if normalize_code(o.product_goods_no or "") == mk
        ]
    if not siblings:
        return None

    if lk:
        target = next((o for o in siblings if (o.line_key or "").strip() == lk), None)
        if target is None:
            return []
        mk = normalize_code(target.product_goods_no or "") or mk
        siblings = [
            o
            for o in siblings
            if normalize_code(o.product_goods_no or "") == mk
        ] or [target]

    lines = _order_line_groups(siblings).get((pn, mk)) or []
    if not lines:
        # 单行无 line_key 分组时兜底
        lines = [
            (
                (o.line_key or "").strip(),
                float(o.batch_pur_qty or 0),
            )
            for o in siblings
            if (o.line_key or "").strip()
        ]
    if len(lines) <= 1:
        return None

    binds = _bind_ranges_for_orders(db, siblings)
    raw = binds.get((pn, mk)) or []
    if not raw:
        return []

    seen: set[int] = set()
    batches: list[tuple[int, float]] = []
    for bid, rq, _bpn in raw:
        if bid in seen:
            continue
        seen.add(bid)
        batches.append((int(bid), float(rq)))

    by_line = assign_laser_batch_ids_to_lines(lines, batches)
    chosen: list[int] = []
    if lk and lk in by_line:
        chosen = list(by_line.get(lk) or [])
    elif batch_pur_qty is not None and float(batch_pur_qty) > 1e-9:
        # 无 line_key：用数量最近匹配一行
        bq = float(batch_pur_qty)
        best_lk = min(lines, key=lambda x: abs(float(x[1]) - bq))[0]
        if abs(float(next(q for k, q in lines if k == best_lk)) - bq) <= max(
            50.0, abs(bq) * 0.08
        ):
            chosen = list(by_line.get(best_lk) or [])
        else:
            return []
    else:
        return None
    if not chosen:
        return []
    try:
        return expand_laser_batch_aliases(db, chosen)
    except Exception:
        return chosen


def _order_line_groups(orders: list[Any]) -> dict[tuple[str, str], list[tuple[str, float]]]:
    from engineering_service import normalize_code

    groups: dict[tuple[str, str], list[tuple[str, float]]] = {}
    for o in orders:
        pn = (getattr(o, "purchase_no", None) or "").strip()
        mk = normalize_code(getattr(o, "product_goods_no", None) or "")
        lk = (getattr(o, "line_key", None) or "").strip()
        if not pn or not mk or not lk:
            continue
        qty = float(getattr(o, "batch_pur_qty", None) or getattr(o, "output_qty", None) or 0)
        groups.setdefault((pn, mk), []).append((lk, qty))
    return groups


def _bind_ranges_for_orders(
    db: Session, orders: list[Any]
) -> dict[tuple[str, str], list[tuple[int, float, str]]]:
    """(进度行 purchase_no, pcba) → [(batch_id, range_qty, bind_purchase_no), ...]。

    含母/子单号（PO10-xxx 与 PO10-xxx-1），同料多行靠区间批量区分。
    """
    from engineering_service import normalize_code
    from models import BarcodeBindRange, LaserBatch
    from sqlalchemy import or_

    out: dict[tuple[str, str], list[tuple[int, float, str]]] = {}
    pns = sorted(
        {
            (getattr(o, "purchase_no", None) or "").strip()
            for o in orders
            if (getattr(o, "purchase_no", None) or "").strip()
        }
    )
    if not pns:
        return out
    family: set[str] = set()
    for pn in pns:
        family.update(_purchase_family_keys(pn))
        family.add(pn)
    fam_list = sorted(family)
    pn_conds = []
    for pn in fam_list:
        pn_conds.append(BarcodeBindRange.purchase_no == pn)
        pn_conds.append(BarcodeBindRange.purchase_no.like(f"{pn}-%"))
        pn_conds.append(BarcodeBindRange.order_no == pn)
        pn_conds.append(BarcodeBindRange.order_no.like(f"{pn}-%"))
    related = (
        db.query(BarcodeBindRange, LaserBatch)
        .outerjoin(LaserBatch, LaserBatch.id == BarcodeBindRange.laser_batch_id)
        .filter(BarcodeBindRange.laser_batch_id.isnot(None), or_(*pn_conds))
        .all()
    )

    # 把绑定挂到「进度行用的 purchase_no」键上：优先精确，否则挂到母单
    order_pns = set(pns)
    for br, lb in related:
        bpn = (br.purchase_no or br.order_no or "").strip()
        mk = normalize_code(br.pcba_code or br.model_code or "")
        if not mk:
            continue
        bid = int(br.laser_batch_id)
        rq = 0.0
        if lb is not None:
            rq = float(getattr(lb, "order_qty", None) or 0)
            if rq <= 1e-9:
                try:
                    rq = float(int(lb.seq_to or 0) - int(lb.seq_from or 0) + 1)
                except Exception:
                    rq = 0.0
        if rq <= 1e-9:
            try:
                rq = float(int(br.seq_to or 0) - int(br.seq_from or 0) + 1)
            except Exception:
                rq = 0.0
        # 映射到订单进度里的 purchase_no
        target_pns: set[str] = set()
        if bpn in order_pns:
            target_pns.add(bpn)
        else:
            for pn in order_pns:
                if bpn.startswith(pn + "-") or pn.startswith(bpn + "-") or bpn == pn:
                    target_pns.add(pn)
            if not target_pns:
                # 母单绑定挂到所有同前缀进度单
                for pn in order_pns:
                    for fam in _purchase_family_keys(pn):
                        if bpn == fam or bpn.startswith(fam + "-"):
                            target_pns.add(pn)
        for tpn in target_pns:
            out.setdefault((tpn, mk), []).append((bid, float(rq), bpn))
    return out


def _direct_counts_by_line_key(
    db: Session,
    model: Any,
    line_keys: list[str],
) -> dict[str, int]:
    """已写入 line_key 的记录直接按行计数（与 resolve_barcode_to_sales_line 同口径）。"""
    from sqlalchemy import func

    keys = sorted({(k or "").strip() for k in line_keys if (k or "").strip()})
    if not keys or not hasattr(model, "line_key"):
        return {}
    out: dict[str, int] = {}
    try:
        for lk, n in (
            db.query(model.line_key, func.count(model.id))
            .filter(model.line_key.in_(keys), model.line_key != "", model.line_key.isnot(None))
            .group_by(model.line_key)
            .all()
        ):
            if lk:
                out[str(lk)] = int(n or 0)
    except Exception:
        logger.exception("direct line_key count 失败: %s", getattr(model, "__tablename__", model))
    return out


def ict_counts_by_print_range_for_lines(
    db: Session,
    orders: list[Any],
) -> dict[str, int]:
    """按条码打印区间把 ICT 数拆到订单行（line_key → 数量）。

    同一销售单+料号若有多行（如 2000/1500），对应多段条码区间时分别挂数；
    无打印区间可对时不写入（调用方再走原 (PO,机型) 汇总）。
    已回填 line_key 的行优先用直计，避免与区间分配两套算法。
    """
    from engineering_service import normalize_code
    from models import IctBoardResult

    out: dict[str, int] = {}
    if not orders:
        return out

    groups = _order_line_groups(orders)
    if not groups:
        return out
    all_lks = [lk for lines in groups.values() for lk, _q in lines if lk]
    direct = _direct_counts_by_line_key(db, IctBoardResult, all_lks)
    if direct:
        out.update(direct)
    binds = _bind_ranges_for_orders(db, orders)
    if not binds:
        # 兼容旧路径：仅精确 purchase_no IN
        pns = sorted({pn for pn, _ in groups.keys()})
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
        for pn, pcba, batch_id, range_qty, ict_n in rows:
            pk = (pn or "").strip()
            mk = normalize_code(pcba or "")
            if not pk or not mk or batch_id is None:
                continue
            binds.setdefault((pk, mk), []).append((int(batch_id), float(range_qty or 0), pk))

    # batch_id → ict count
    batch_ids = sorted({bid for ranges in binds.values() for bid, _rq, _bpn in ranges})
    ict_n_by_batch: dict[int, int] = {}
    if batch_ids:
        try:
            from sqlalchemy import func

            for bid, n in (
                db.query(IctBoardResult.laser_batch_id, func.count(IctBoardResult.id))
                .filter(IctBoardResult.laser_batch_id.in_(batch_ids))
                .group_by(IctBoardResult.laser_batch_id)
                .all()
            ):
                if bid is not None:
                    ict_n_by_batch[int(bid)] = int(n or 0)
        except Exception:
            logger.exception("ict batch count 失败")

    for key, lines in groups.items():
        raw = binds.get(key) or []
        if not raw:
            continue
        # 去重 batch
        seen: set[int] = set()
        batches: list[tuple[int, float, int]] = []
        for bid, rq, _bpn in raw:
            if bid in seen:
                continue
            seen.add(bid)
            batches.append((bid, float(rq), int(ict_n_by_batch.get(bid, 0) or 0)))
        assigned = _assign_batches_to_lines(lines, batches)
        for lk, n in assigned.items():
            if lk in direct:
                continue
            out[lk] = int(n or 0)
    return out


def aoi_counts_by_print_range_for_lines(
    db: Session,
    orders: list[Any],
) -> dict[str, dict[str, int]]:
    """按打印区间把 SMT-AOI 机台数拆到订单行。

    返回 line_key → {\"T\": n, \"B\": n, \"all\": n}。
    同料多行无区间可对时不写入（调用方勿再整桶复制）。
    """
    from models import AoiBoardResult
    from sqlalchemy import func

    out: dict[str, dict[str, int]] = {}
    if not orders:
        return out
    groups = _order_line_groups(orders)
    if not groups:
        return out
    multi_keys = {k for k, lines in groups.items() if len(lines) > 1}
    if not multi_keys:
        return out

    all_lks = [lk for key in multi_keys for lk, _q in (groups.get(key) or []) if lk]
    # 直计：已挂 line_key 的按面别汇总
    try:
        for lk, side, n in (
            db.query(
                AoiBoardResult.line_key,
                AoiBoardResult.side,
                func.count(AoiBoardResult.id),
            )
            .filter(
                AoiBoardResult.line_key.in_(all_lks),
                AoiBoardResult.line_key != "",
                AoiBoardResult.line_key.isnot(None),
            )
            .group_by(AoiBoardResult.line_key, AoiBoardResult.side)
            .all()
        ):
            if not lk:
                continue
            tb = classify_aoi_tb_side(side) or "T"
            if tb not in ("T", "B"):
                tb = "T"
            bucket = out.setdefault(str(lk), {"T": 0, "B": 0, "all": 0})
            bucket[tb] = int(bucket.get(tb, 0) or 0) + int(n or 0)
            bucket["all"] = int(bucket.get("all", 0) or 0) + int(n or 0)
    except Exception:
        logger.exception("aoi direct line_key count 失败")

    binds = _bind_ranges_for_orders(db, orders)
    batch_ids = sorted(
        {bid for key in multi_keys for bid, _rq, _bpn in (binds.get(key) or [])}
    )
    if not batch_ids:
        return out

    # batch → {T,B,all}
    by_batch: dict[int, dict[str, int]] = {}
    try:
        rows = (
            db.query(
                AoiBoardResult.laser_batch_id,
                AoiBoardResult.side,
                func.count(AoiBoardResult.id),
            )
            .filter(AoiBoardResult.laser_batch_id.in_(batch_ids))
            .group_by(AoiBoardResult.laser_batch_id, AoiBoardResult.side)
            .all()
        )
        for bid, side, n in rows:
            if bid is None:
                continue
            tb = classify_aoi_tb_side(side) or "T"
            if tb not in ("T", "B"):
                tb = "T"
            bucket = by_batch.setdefault(int(bid), {"T": 0, "B": 0, "all": 0})
            bucket[tb] = int(bucket.get(tb, 0) or 0) + int(n or 0)
            bucket["all"] = int(bucket.get("all", 0) or 0) + int(n or 0)
    except Exception:
        logger.exception("aoi_counts_by_print_range_for_lines 查询失败")
        return out

    for key, lines in groups.items():
        if key not in multi_keys:
            continue
        raw = binds.get(key) or []
        if not raw:
            continue
        seen: set[int] = set()
        batches: list[tuple[int, float, dict[str, int]]] = []
        for bid, rq, _bpn in raw:
            if bid in seen:
                continue
            seen.add(bid)
            batches.append(
                (bid, float(rq), dict(by_batch.get(bid) or {"T": 0, "B": 0, "all": 0}))
            )
        assigned = _assign_batches_to_lines(lines, batches)
        for lk, payload in assigned.items():
            if lk in out:
                continue
            if isinstance(payload, dict):
                out[lk] = {
                    "T": int(payload.get("T") or 0),
                    "B": int(payload.get("B") or 0),
                    "all": int(payload.get("all") or 0),
                }
    return out


def process_counts_by_print_range_for_lines(
    db: Session,
    orders: list[Any],
) -> dict[str, dict[str, int]]:
    """按打印区间把工序扫码数拆到订单行（line_key → {post_solder, plugin, ...}）。

    同单同料多行时禁止共用 (PO,料号) 桶；无区间可对时不写入，调用方勿再整桶复制。
    """
    from engineering_service import normalize_code
    from models import ProcessScanRecord
    from process_scan_service import STATION_POST_SOLDER, _count_station_key
    from sqlalchemy import func, or_

    out: dict[str, dict[str, int]] = {}
    if not orders:
        return out
    groups = _order_line_groups(orders)
    if not groups:
        return out
    # 仅多行同料需要拆；单行可走原汇总。这里仍算，便于统一口径
    multi_keys = {k for k, lines in groups.items() if len(lines) > 1}
    if not multi_keys:
        return out

    all_lks = [lk for key in multi_keys for lk, _q in (groups.get(key) or []) if lk]
    try:
        rows = (
            db.query(
                ProcessScanRecord.line_key,
                ProcessScanRecord.station,
                ProcessScanRecord.operator,
                func.count(ProcessScanRecord.id),
            )
            .filter(
                ProcessScanRecord.line_key.in_(all_lks),
                ProcessScanRecord.line_key != "",
                ProcessScanRecord.line_key.isnot(None),
            )
            .group_by(
                ProcessScanRecord.line_key,
                ProcessScanRecord.station,
                ProcessScanRecord.operator,
            )
            .all()
        )
        for lk, station, operator, n in rows:
            if not lk:
                continue
            sk = _count_station_key(station or "")
            if not sk:
                continue
            op = (operator or "").strip().lower()
            if sk == STATION_POST_SOLDER and (
                op.startswith("post-oven-aoi:") or op.startswith("post-oven:")
            ):
                continue
            bucket = out.setdefault(str(lk), {})
            bucket[sk] = int(bucket.get(sk, 0) or 0) + int(n or 0)
    except Exception:
        logger.exception("process direct line_key count 失败")

    binds = _bind_ranges_for_orders(db, orders)
    batch_ids = sorted(
        {
            bid
            for key in multi_keys
            for bid, _rq, _bpn in (binds.get(key) or [])
        }
    )
    if not batch_ids:
        return out

    # batch → station → n（扣机台炉后写入后焊）
    station_by_batch: dict[int, dict[str, int]] = {}
    try:
        rows = (
            db.query(
                ProcessScanRecord.laser_batch_id,
                ProcessScanRecord.station,
                ProcessScanRecord.operator,
                func.count(ProcessScanRecord.id),
            )
            .filter(ProcessScanRecord.laser_batch_id.in_(batch_ids))
            .group_by(
                ProcessScanRecord.laser_batch_id,
                ProcessScanRecord.station,
                ProcessScanRecord.operator,
            )
            .all()
        )
        for bid, station, operator, n in rows:
            if bid is None:
                continue
            sk = _count_station_key(station or "")
            if not sk:
                continue
            op = (operator or "").strip().lower()
            # 与 counts_by_purchase_model 一致：机台炉后写入不计入后焊手工
            if sk == STATION_POST_SOLDER and (
                op.startswith("post-oven-aoi:") or op.startswith("post-oven:")
            ):
                continue
            bucket = station_by_batch.setdefault(int(bid), {})
            bucket[sk] = int(bucket.get(sk, 0) or 0) + int(n or 0)
    except Exception:
        logger.exception("process_counts_by_print_range_for_lines 查询失败")
        return out

    for key, lines in groups.items():
        if key not in multi_keys:
            continue
        raw = binds.get(key) or []
        if not raw:
            continue
        seen: set[int] = set()
        batches: list[tuple[int, float, dict[str, int]]] = []
        for bid, rq, _bpn in raw:
            if bid in seen:
                continue
            seen.add(bid)
            batches.append((bid, float(rq), dict(station_by_batch.get(bid) or {})))
        assigned = _assign_batches_to_lines(lines, batches)
        for lk, payload in assigned.items():
            if lk in out:
                continue
            if isinstance(payload, dict):
                out[lk] = {k: int(v or 0) for k, v in payload.items()}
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
