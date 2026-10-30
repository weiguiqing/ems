"""从采集原始库回填 aoi_board_results.defect_summary / aoi_remark / bad_point_qty。

机台 FAIL 的不良位号在 payload.remark（如 U53_1,Y1_4）；改判 PASS 时常被空 remark 冲掉。
运行：backend 目录
  .venv\\Scripts\\python.exe _backfill_aoi_defect_summary.py
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from aoi_collector_db import db_path
from aoi_sync import format_aoi_defect_summary
from database import SessionLocal
from models import AoiBoardResult


def _as_int(v) -> int:
    try:
        return int(float(str(v).strip()))
    except Exception:
        return 0


def main() -> None:
    path: Path = db_path()
    if not path.exists():
        raise SystemExit(f"collector db missing: {path}")

    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        select barcode, payload_json, result
        from aoi_ingest_raw
        where payload_json is not null and payload_json <> ''
        order by id asc
        """
    ).fetchall()
    conn.close()

    # barcode -> best remark / bad_point from history (prefer nonempty remark)
    best: dict[str, dict] = {}
    for r in rows:
        try:
            p = json.loads(r["payload_json"] or "{}")
        except Exception:
            continue
        if not isinstance(p, dict):
            continue
        code = (r["barcode"] or p.get("pcbSeq") or "").strip()
        if not code:
            continue
        code_u = code.upper() if code[:3].upper() in ("JAZ", "PCBA") else code
        remark = str(p.get("remark") or p.get("memo") or p.get("note") or "").strip()
        bad = _as_int(p.get("badPointQty") or p.get("ngPointQty") or 0)
        main = str(p.get("mainPcbSeq") or p.get("mpcbSeq") or "").strip()
        cur = best.get(code_u) or {
            "remark": "",
            "bad": 0,
            "main": "",
            "barcode": code_u,
        }
        if remark and (not cur["remark"] or len(remark) >= len(cur["remark"])):
            cur["remark"] = remark
        if bad > int(cur["bad"] or 0):
            cur["bad"] = bad
        if main and not cur["main"]:
            cur["main"] = main
        best[code_u] = cur

    db = SessionLocal()
    updated = 0
    try:
        for code, info in best.items():
            remark = (info.get("remark") or "").strip()
            if not remark and not info.get("bad") and not info.get("main"):
                continue
            row = (
                db.query(AoiBoardResult)
                .filter(AoiBoardResult.barcode == code)
                .first()
            )
            if not row:
                # try original case barcode
                row = (
                    db.query(AoiBoardResult)
                    .filter(AoiBoardResult.barcode == info["barcode"])
                    .first()
                )
            if not row:
                continue
            changed = False
            summary = format_aoi_defect_summary(remark) if remark else ""
            if summary and not (row.defect_summary or "").strip():
                row.defect_summary = summary
                changed = True
            if remark and not (row.defect_detail or "").strip():
                row.defect_detail = remark
                changed = True
            if remark and not (row.aoi_remark or "").strip():
                row.aoi_remark = remark
                changed = True
            if int(info.get("bad") or 0) > 0 and not int(row.bad_point_qty or 0):
                row.bad_point_qty = int(info["bad"])
                changed = True
            if info.get("main") and not (row.main_pcb_seq or "").strip():
                row.main_pcb_seq = info["main"]
                changed = True
            if changed:
                updated += 1
        db.commit()
    finally:
        db.close()
    print(f"scanned_raw={len(rows)} barcodes_with_payload={len(best)} updated={updated}")


if __name__ == "__main__":
    main()
