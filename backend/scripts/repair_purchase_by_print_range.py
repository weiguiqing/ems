# -*- coding: utf-8 -*-
"""全库按「条码打印区间」重挂采购单号（AOI / ATE，可选 ICT）。

权威：barcode_bind_ranges（同料号多批的边界）。
策略：
  1) 条码命中打印区间 → purchase_no 改成区间登记单号
  2) 未命中但当前挂在某单、且条码明显不属于该单前缀 → 摘掉（AOI 可回退 prod_no）
  3) 小批量 commit，避免长事务把库打挂

用法：
  # 先看会改多少（推荐）
  python scripts/repair_purchase_by_print_range.py --dry-run

  # 只修 AOI
  python scripts/repair_purchase_by_print_range.py --tables aoi --yes

  # 全表（aoi+ate）正式执行
  python scripts/repair_purchase_by_print_range.py --yes

  # 更大窗口 / 更小提交
  python scripts/repair_purchase_by_print_range.py --yes --batch-size 200 --commit-every 200
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from aoi_match_service import prefer_line_purchase  # noqa: E402
from barcode_print_service import extract_seq_from_barcode, normalize_barcode  # noqa: E402
from database import SessionLocal  # noqa: E402
from sqlalchemy import text  # noqa: E402


def _resolve_target_pn(print_pn: str, current_pn: str) -> str:
    """打印区间权威，但同族子单（如 …-3）不被改回母单。"""
    exp = (print_pn or "").strip()
    cur = (current_pn or "").strip()
    if not exp:
        return cur
    if not cur:
        return exp
    return prefer_line_purchase(exp, cur)

OUT_DIR = ROOT / "data" / "audit"


class PrintRangeIndex:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        # 长前缀优先
        self.rows = sorted(
            rows,
            key=lambda r: (len(r.get("barcode_prefix") or ""), int(r.get("id") or 0)),
            reverse=True,
        )
        self._cache: dict[str, str] = {}

    def lookup(self, barcode: str) -> str:
        key = normalize_barcode(barcode)
        if not key:
            return ""
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        for r in self.rows:
            seq = extract_seq_from_barcode(
                key,
                r.get("barcode_prefix") or "",
                int(r.get("seq_width") or 0),
                r.get("seq_suffix") or "",
            )
            if seq is None:
                continue
            if int(r["seq_from"]) <= seq <= int(r["seq_to"]):
                pn = (r.get("purchase_no") or r.get("order_no") or "").strip()
                self._cache[key] = pn
                return pn
        self._cache[key] = ""
        return ""


def _load_ranges(db) -> PrintRangeIndex:
    rows = db.execute(
        text(
            """
            SELECT id, purchase_no, order_no, barcode_prefix, seq_from, seq_to, seq_width,
                   COALESCE(seq_suffix, '') AS seq_suffix
            FROM barcode_bind_ranges
            WHERE COALESCE(barcode_prefix, '') <> ''
            ORDER BY id DESC
            LIMIT 50000
            """
        )
    ).mappings().all()
    return PrintRangeIndex([dict(r) for r in rows])


def _table_id_span(db, table: str) -> tuple[Optional[int], Optional[int]]:
    for attempt in range(3):
        try:
            lo, hi = db.execute(text(f"SELECT MIN(id), MAX(id) FROM {table}")).one()
            if lo is None or hi is None:
                return None, None
            return int(lo), int(hi)
        except Exception:
            db.rollback()
            time.sleep(0.5 * (attempt + 1))
    return None, None


def _id_windows(lo: int, hi: int, *, chunk: int) -> Iterable[tuple[int, int]]:
    cur = int(lo)
    end = int(hi)
    step = max(500, int(chunk))
    while cur <= end:
        yield cur, min(cur + step - 1, end)
        cur += step


def _repair_aoi(
    db,
    index: PrintRangeIndex,
    *,
    dry_run: bool,
    id_from: int,
    id_to: int,
    commit_every: int,
) -> dict[str, int]:
    rows = db.execute(
        text(
            """
            SELECT id, barcode, purchase_no, COALESCE(prod_no, '') AS prod_no
            FROM aoi_board_results
            WHERE id BETWEEN :a AND :b
            """
        ),
        {"a": id_from, "b": id_to},
    ).mappings().all()
    moved = cleared = kept = scanned = 0
    updates: dict[str, list[int]] = defaultdict(list)
    clear_to_prod: list[tuple[int, Optional[str]]] = []

    for r in rows:
        scanned += 1
        rid = int(r["id"])
        cur = (r["purchase_no"] or "").strip()
        bc = (r["barcode"] or "").strip()
        exp = index.lookup(bc)
        if exp:
            target = _resolve_target_pn(exp, cur)
            if target and target != cur:
                updates[target].append(rid)
                moved += 1
            else:
                kept += 1
            continue
        # 无打印命中：若已挂单，保留；不做机型偷挂
        kept += 1

    if dry_run:
        return {
            "scanned": scanned,
            "moved": moved,
            "cleared": cleared,
            "kept": kept,
            "updated_ids": sum(len(v) for v in updates.values()),
        }

    pending = 0
    for pn, ids in updates.items():
        for i in range(0, len(ids), commit_every):
            chunk = ids[i : i + commit_every]
            db.execute(
                text("UPDATE aoi_board_results SET purchase_no=:pn WHERE id = ANY(:ids)"),
                {"pn": pn, "ids": chunk},
            )
            db.commit()
            pending += len(chunk)
    for rid, prod in clear_to_prod:
        db.execute(
            text(
                """
                UPDATE aoi_board_results
                SET purchase_no = CASE
                  WHEN :prod <> '' THEN :prod ELSE NULL
                END
                WHERE id = :id
                """
            ),
            {"id": rid, "prod": prod or ""},
        )
        pending += 1
        if pending % commit_every == 0:
            db.commit()
    if pending % commit_every:
        db.commit()
    return {
        "scanned": scanned,
        "moved": moved,
        "cleared": cleared,
        "kept": kept,
        "updated_ids": sum(len(v) for v in updates.values()),
    }


def _repair_ate(
    db,
    index: PrintRangeIndex,
    *,
    dry_run: bool,
    id_from: int,
    id_to: int,
    commit_every: int,
) -> dict[str, int]:
    rows = db.execute(
        text(
            """
            SELECT id, barcode, purchase_no
            FROM ate_board_results
            WHERE id BETWEEN :a AND :b
            """
        ),
        {"a": id_from, "b": id_to},
    ).mappings().all()
    moved = kept = scanned = 0
    updates: dict[str, list[int]] = defaultdict(list)
    for r in rows:
        scanned += 1
        rid = int(r["id"])
        cur = (r["purchase_no"] or "").strip()
        exp = index.lookup(r["barcode"] or "")
        target = _resolve_target_pn(exp, cur) if exp else cur
        if exp and target and target != cur:
            updates[target].append(rid)
            moved += 1
        else:
            kept += 1
    if dry_run:
        return {
            "scanned": scanned,
            "moved": moved,
            "cleared": 0,
            "kept": kept,
            "updated_ids": sum(len(v) for v in updates.values()),
        }
    for pn, ids in updates.items():
        for i in range(0, len(ids), commit_every):
            chunk = ids[i : i + commit_every]
            db.execute(
                text("UPDATE ate_board_results SET purchase_no=:pn WHERE id = ANY(:ids)"),
                {"pn": pn, "ids": chunk},
            )
            db.commit()
    return {
        "scanned": scanned,
        "moved": moved,
        "cleared": 0,
        "kept": kept,
        "updated_ids": sum(len(v) for v in updates.values()),
    }


def _repair_simple_table(
    db,
    index: PrintRangeIndex,
    *,
    table: str,
    dry_run: bool,
    id_from: int,
    id_to: int,
    commit_every: int,
) -> dict[str, int]:
    """通用：id/barcode/purchase_no 三列表按打印区间重挂。"""
    rows = db.execute(
        text(
            f"""
            SELECT id, barcode, purchase_no
            FROM {table}
            WHERE id BETWEEN :a AND :b
            """
        ),
        {"a": id_from, "b": id_to},
    ).mappings().all()
    moved = kept = scanned = 0
    updates: dict[str, list[int]] = defaultdict(list)
    for r in rows:
        scanned += 1
        rid = int(r["id"])
        cur = (r["purchase_no"] or "").strip()
        exp = index.lookup(r["barcode"] or "")
        target = _resolve_target_pn(exp, cur) if exp else cur
        if exp and target and target != cur:
            updates[target].append(rid)
            moved += 1
        else:
            kept += 1
    if dry_run:
        return {
            "scanned": scanned,
            "moved": moved,
            "cleared": 0,
            "kept": kept,
            "updated_ids": sum(len(v) for v in updates.values()),
        }
    for pn, ids in updates.items():
        for i in range(0, len(ids), commit_every):
            chunk = ids[i : i + commit_every]
            db.execute(
                text(f"UPDATE {table} SET purchase_no=:pn WHERE id = ANY(:ids)"),
                {"pn": pn, "ids": chunk},
            )
            db.commit()
    return {
        "scanned": scanned,
        "moved": moved,
        "cleared": 0,
        "kept": kept,
        "updated_ids": sum(len(v) for v in updates.values()),
    }


def _repair_ict(db, index, *, dry_run, id_from, id_to, commit_every):
    return _repair_simple_table(
        db,
        index,
        table="ict_board_results",
        dry_run=dry_run,
        id_from=id_from,
        id_to=id_to,
        commit_every=commit_every,
    )


def _repair_pre_oven(db, index, *, dry_run, id_from, id_to, commit_every):
    return _repair_simple_table(
        db,
        index,
        table="pre_oven_aoi_board_results",
        dry_run=dry_run,
        id_from=id_from,
        id_to=id_to,
        commit_every=commit_every,
    )


def _repair_post_oven(db, index, *, dry_run, id_from, id_to, commit_every):
    return _repair_simple_table(
        db,
        index,
        table="post_oven_aoi_board_results",
        dry_run=dry_run,
        id_from=id_from,
        id_to=id_to,
        commit_every=commit_every,
    )


def _repair_scan(db, index, *, dry_run, id_from, id_to, commit_every):
    return _repair_simple_table(
        db,
        index,
        table="process_scan_records",
        dry_run=dry_run,
        id_from=id_from,
        id_to=id_to,
        commit_every=commit_every,
    )


_HANDLERS = {
    "aoi": ("aoi_board_results", _repair_aoi),
    "ate": ("ate_board_results", _repair_ate),
    "ict": ("ict_board_results", _repair_ict),
    "pre_oven": ("pre_oven_aoi_board_results", _repair_pre_oven),
    "post_oven": ("post_oven_aoi_board_results", _repair_post_oven),
    "scan": ("process_scan_records", _repair_scan),
}


def main() -> int:
    ap = argparse.ArgumentParser(description="全库按条码打印区间重挂采购单")
    ap.add_argument(
        "--tables",
        default="aoi,ate",
        help="逗号分隔：aoi,ate,ict,pre_oven,post_oven,scan（默认 aoi,ate）",
    )
    ap.add_argument("--dry-run", action="store_true", help="只统计不写库")
    ap.add_argument("--yes", action="store_true", help="确认写库（与 --dry-run 互斥）")
    ap.add_argument("--batch-size", type=int, default=5000, help="按 id 窗口扫描大小")
    ap.add_argument("--commit-every", type=int, default=300, help="每次 UPDATE 行数")
    ap.add_argument("--sleep-ms", type=int, default=50, help="每窗提交后休眠，降压")
    args = ap.parse_args()

    if not args.dry_run and not args.yes:
        print("请先 --dry-run 看数量，确认后加 --yes 执行。")
        return 2
    if args.dry_run and args.yes:
        print("--dry-run 与 --yes 不能同时用")
        return 2

    tables = [t.strip().lower() for t in str(args.tables).split(",") if t.strip()]
    for t in tables:
        if t not in _HANDLERS:
            print(f"未知表: {t}，可选 {list(_HANDLERS)}")
            return 2

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    summary: dict[str, Any] = {
        "ts": ts,
        "dry_run": bool(args.dry_run),
        "tables": tables,
        "batch_size": args.batch_size,
        "commit_every": args.commit_every,
        "by_table": {},
        "failed_windows": [],
    }

    db = SessionLocal()
    try:
        index = _load_ranges(db)
        print(f"打印区间已加载: {len(index.rows)} 条")
    finally:
        try:
            db.close()
        except Exception:
            pass

    for key in tables:
        table, fn = _HANDLERS[key]
        tot = {
            "scanned": 0,
            "moved": 0,
            "cleared": 0,
            "kept": 0,
            "updated_ids": 0,
            "windows": 0,
            "failed": 0,
        }
        print(f"\n=== {key} ({table}) ===")
        db = SessionLocal()
        try:
            lo, hi = _table_id_span(db, table)
        finally:
            try:
                db.close()
            except Exception:
                pass
        if lo is None or hi is None:
            print("  空表或无法读取 id 范围，跳过")
            summary["by_table"][key] = tot
            continue
        print(f"  id span {lo} .. {hi}")

        for a, b in _id_windows(lo, hi, chunk=max(500, int(args.batch_size))):
            tot["windows"] += 1
            db = SessionLocal()
            try:
                part = fn(
                    db,
                    index,
                    dry_run=bool(args.dry_run),
                    id_from=a,
                    id_to=b,
                    commit_every=max(50, int(args.commit_every)),
                )
                for k in ("scanned", "moved", "cleared", "kept", "updated_ids"):
                    tot[k] += int(part.get(k) or 0)
            except Exception as e:
                try:
                    db.rollback()
                except Exception:
                    pass
                tot["failed"] += 1
                summary["failed_windows"].append(
                    {"table": key, "from": a, "to": b, "error": str(e)[:240]}
                )
                print(f"  window {a}-{b} FAIL: {e}")
            finally:
                try:
                    db.close()
                except Exception:
                    pass
            if tot["windows"] % 10 == 0:
                print(
                    f"  … id {a}-{b} scanned={tot['scanned']} "
                    f"moved={tot['moved']} updated={tot['updated_ids']} fail={tot['failed']}"
                )
            if args.sleep_ms > 0:
                time.sleep(args.sleep_ms / 1000.0)

        summary["by_table"][key] = tot
        print(
            f"  done scanned={tot['scanned']} moved={tot['moved']} "
            f"updated={tot['updated_ids']} fail={tot['failed']} windows={tot['windows']}"
        )

    tag = "dry" if args.dry_run else "fix"
    out = OUT_DIR / f"repair_print_range_{tag}_{ts}.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nJSON: {out}")
    return 0 if not summary["failed_windows"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
