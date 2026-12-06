"""历史归类：按条码打印区间（订单号+料号+数量段）重挂工序/机台记录。

规则：
  条码落在哪段 barcode_bind_ranges → 写回该段的 purchase_no / laser_batch_id / 料号
  同料多行靠不同打印数量/流水段区分，禁止整单混挂。
"""
from __future__ import annotations

import sys
from dataclasses import dataclass

from database import SessionLocal
from models import (
    AoiBoardResult,
    AteBoardResult,
    IctBoardResult,
    ProcessScanRecord,
)
from sqlalchemy import text


@dataclass(frozen=True)
class BindHit:
    id: int
    purchase_no: str
    laser_batch_id: int | None
    pcba: str
    prefix: str
    seq_from: int
    seq_to: int
    seq_width: int
    seq_suffix: str
    prefix_len: int


def _load_binds(db) -> list[BindHit]:
    from models import BarcodeBindRange

    rows = (
        db.query(BarcodeBindRange)
        .filter(BarcodeBindRange.barcode_prefix != "")
        .order_by(BarcodeBindRange.id.desc())
        .all()
    )
    out: list[BindHit] = []
    for r in rows:
        prefix = (r.barcode_prefix or "").strip()
        if not prefix:
            continue
        out.append(
            BindHit(
                id=int(r.id),
                purchase_no=(r.purchase_no or r.order_no or "").strip(),
                laser_batch_id=int(r.laser_batch_id) if r.laser_batch_id else None,
                pcba=(r.pcba_code or r.model_code or "").strip(),
                prefix=prefix,
                seq_from=int(r.seq_from or 0),
                seq_to=int(r.seq_to or 0),
                seq_width=int(r.seq_width or 0) or 0,
                seq_suffix=(r.seq_suffix or "").strip(),
                prefix_len=len(prefix),
            )
        )
    return out


def _extract_seq(barcode: str, b: BindHit) -> int | None:
    bc = (barcode or "").strip().upper()
    prefix = b.prefix.upper()
    if not bc.startswith(prefix):
        return None
    rest = bc[len(prefix) :]
    suffix = (b.seq_suffix or "").upper()
    if suffix:
        if not rest.endswith(suffix):
            return None
        rest = rest[: -len(suffix)]
    if b.seq_width > 0:
        if len(rest) < b.seq_width:
            return None
        chunk = rest[: b.seq_width]
        if not chunk.isdigit():
            return None
        return int(chunk)
    # 无固定宽度：取前缀后连续数字
    digits = []
    for ch in rest:
        if ch.isdigit():
            digits.append(ch)
        else:
            break
    if not digits:
        return None
    return int("".join(digits))


def match_bind(barcode: str, binds: list[BindHit]) -> BindHit | None:
    hits: list[BindHit] = []
    for b in binds:
        seq = _extract_seq(barcode, b)
        if seq is None:
            continue
        lo, hi = b.seq_from, b.seq_to
        if hi < lo:
            lo, hi = hi, lo
        if lo <= seq <= hi:
            hits.append(b)
    if not hits:
        return None
    # 更长前缀优先，其次更新的绑定（id 更大；binds 已按 id desc）
    hits.sort(key=lambda x: (x.prefix_len, x.id), reverse=True)
    return hits[0]


def rematch_table(db, model, binds: list[BindHit], *, label: str) -> dict[str, int]:
    scanned = fixed = unmatched = 0
    q = db.query(model).order_by(model.id.asc())
    batch_size = 2000
    last_id = 0
    while True:
        rows = q.filter(model.id > last_id).limit(batch_size).all()
        if not rows:
            break
        for row in rows:
            scanned += 1
            last_id = int(row.id)
            code = (getattr(row, "barcode", None) or "").strip()
            if not code:
                unmatched += 1
                continue
            hit = match_bind(code, binds)
            if not hit:
                unmatched += 1
                continue
            changed = False
            if hit.purchase_no and (getattr(row, "purchase_no", None) or "").strip() != hit.purchase_no:
                row.purchase_no = hit.purchase_no
                changed = True
            if hit.laser_batch_id and getattr(row, "laser_batch_id", None) != hit.laser_batch_id:
                row.laser_batch_id = hit.laser_batch_id
                changed = True
            mc_attr = "model_code" if hasattr(row, "model_code") else None
            if mc_attr and hit.pcba:
                cur = (getattr(row, mc_attr) or "").strip()
                if cur != hit.pcba:
                    setattr(row, mc_attr, hit.pcba)
                    changed = True
            # Ate 用 part_no
            if hasattr(row, "part_no") and hit.pcba:
                cur = (getattr(row, "part_no") or "").strip()
                if cur != hit.pcba:
                    row.part_no = hit.pcba
                    changed = True
            if changed:
                fixed += 1
        db.commit()
        print(f"  [{label}] scanned={scanned} fixed={fixed} last_id={last_id}", flush=True)
    return {"scanned": scanned, "fixed": fixed, "unmatched": unmatched}


def verify_315(db) -> None:
    from models import SrmOrder
    from process_scan_service import list_scans_for_purchase

    rows = (
        db.query(SrmOrder)
        .filter(
            SrmOrder.purchase_no == "PO10-261106001",
            SrmOrder.product_goods_no == "315401315",
        )
        .order_by(SrmOrder.batch_pur_qty.asc())
        .all()
    )
    print("=== verify 315401315 ===")
    for r in rows:
        for st in ("post_solder", "ate", "smt_t"):
            d = list_scans_for_purchase(
                db,
                r.purchase_no,
                station=st,
                model_code=r.product_goods_no or "",
                line_key=r.line_key,
                batch_pur_qty=float(r.batch_pur_qty or 0),
                limit=3,
            )
            sample = [x.get("barcode") for x in (d.get("items") or [])[:2]]
            print(
                f"  qty={r.batch_pur_qty} {st} n={d.get('total_distinct')} sample={sample}"
            )


def main() -> int:
    db = SessionLocal()
    try:
        print("loading bind ranges…", flush=True)
        binds = _load_binds(db)
        print(f"binds={len(binds)}", flush=True)

        stats = {}
        print("rematch process_scan_records…", flush=True)
        stats["process_scan"] = rematch_table(
            db, ProcessScanRecord, binds, label="process_scan"
        )
        print("rematch aoi_board_results…", flush=True)
        stats["aoi"] = rematch_table(db, AoiBoardResult, binds, label="aoi")
        print("rematch ict_board_results…", flush=True)
        stats["ict"] = rematch_table(db, IctBoardResult, binds, label="ict")
        print("rematch ate_board_results…", flush=True)
        stats["ate"] = rematch_table(db, AteBoardResult, binds, label="ate")

        # 炉前/炉后若有表则 SQL 更新（按已重挂的 process/AOI 同口径：直接跑匹配太重时跳过空表）
        for tbl in ("pre_oven_aoi_board_results", "post_oven_aoi_board_results"):
            try:
                n = db.execute(text(f"SELECT COUNT(*) FROM {tbl}")).scalar() or 0
            except Exception:
                print(f"  skip {tbl} (missing)")
                continue
            print(f"rematch {tbl} count={n} …", flush=True)
            # 轻量：仅修正 laser_batch_id 空或 purchase_no 空的，用 Python 批处理
            # 动态映射到 ORM 太散，这里用 process 同逻辑的 raw rows
            from sqlalchemy.orm import mapped_column  # noqa: F401
            from sqlalchemy import Integer, String
            from database import Base

            # 简单 raw fetch + update
            last_id = 0
            fixed = scanned = 0
            while True:
                rows = db.execute(
                    text(
                        f"""
                        SELECT id, barcode, purchase_no, laser_batch_id, model_code
                        FROM {tbl}
                        WHERE id > :lid
                        ORDER BY id
                        LIMIT 2000
                        """
                    ),
                    {"lid": last_id},
                ).fetchall()
                if not rows:
                    break
                for rid, barcode, pn, bid, model in rows:
                    scanned += 1
                    last_id = int(rid)
                    hit = match_bind(barcode or "", binds)
                    if not hit:
                        continue
                    sets = []
                    params = {"id": rid}
                    if hit.purchase_no and (pn or "") != hit.purchase_no:
                        sets.append("purchase_no = :pn")
                        params["pn"] = hit.purchase_no
                    if hit.laser_batch_id and bid != hit.laser_batch_id:
                        sets.append("laser_batch_id = :bid")
                        params["bid"] = hit.laser_batch_id
                    if hit.pcba and (model or "") != hit.pcba:
                        sets.append("model_code = :mc")
                        params["mc"] = hit.pcba
                    if not sets:
                        continue
                    db.execute(
                        text(f"UPDATE {tbl} SET {', '.join(sets)} WHERE id = :id"),
                        params,
                    )
                    fixed += 1
                db.commit()
                print(f"  [{tbl}] scanned={scanned} fixed={fixed} last_id={last_id}", flush=True)
            stats[tbl] = {"scanned": scanned, "fixed": fixed}

        print("STATS", stats)
        verify_315(db)
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
