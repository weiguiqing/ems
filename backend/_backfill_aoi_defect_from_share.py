"""从 AOI 机台 mes_txt（或本地 CSV 目录）按条码回填不良位号。

用法（backend 目录）：
  .venv\\Scripts\\python.exe _backfill_aoi_defect_from_share.py --dir D:\\mes_txt
  .venv\\Scripts\\python.exe _backfill_aoi_defect_from_share.py --unc \\\\AOI机台IP\\mes_txt --user A --password 000000
  .venv\\Scripts\\python.exe _backfill_aoi_defect_from_share.py --dir D:\\mes_txt --barcodes JAZ0100016652610200039,JAZ0100016652610200011

说明：机台复判 PASS 时常不带 remark；若 CSV 里仍保留原始 FAIL 行，本脚本可补进 EMS。
"""
from __future__ import annotations

import argparse
import csv
import io
import re
from pathlib import Path
from typing import Any, Iterable, Optional

from aoi_sync import format_aoi_defect_summary
from database import SessionLocal
from models import AoiBoardResult
from pcba_barcode import parse_pcba_barcode

BARCODE_KEYS = ("条码", "barcode", "Barcode", "BARCODE", "序列号", "SN", "板号", "pcbSeq", "PcbSeq")
RESULT_KEYS = ("测试结果", "结果", "Result", "result", "STATUS", "Status", "oriResult", "原始结果")
REMARK_KEYS = ("备注", "remark", "Remark", "不良位号", "缺陷", "defect", "Defect", "NG", "不良")
BAD_KEYS = ("不良点", "badPointQty", "NG点数", "不良点数", "缺陷数")


def _pick(row: dict, keys: tuple[str, ...]) -> str:
    lower = {str(k).strip().lower(): v for k, v in row.items()}
    for k in keys:
        if k in row and row[k] is not None and str(row[k]).strip():
            return str(row[k]).strip()
        v = lower.get(k.lower())
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


def _norm_code(raw: str) -> str:
    code = (raw or "").strip()
    if not code:
        return ""
    parsed = parse_pcba_barcode(code)
    if parsed and parsed.get("barcode"):
        return str(parsed["barcode"]).strip().upper()
    return code.upper() if re.match(r"^[A-Za-z]", code) else code


def _parse_csv_bytes(data: bytes) -> list[dict]:
    for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            text = data.decode(enc)
            break
        except Exception:
            text = None
    if text is None:
        text = data.decode("utf-8", errors="ignore")
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
    except Exception:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    return [dict(r) for r in reader if r]


def _iter_local_files(root: Path) -> Iterable[Path]:
    for p in root.rglob("*"):
        if p.is_file() and p.suffix.lower() in (".csv", ".txt"):
            yield p


def _iter_unc_files(unc: str, user: str, password: str) -> Iterable[tuple[str, bytes]]:
    from smbclient import listdir, open_file, register_session, reset_connection_cache, walk

    reset_connection_cache()
    host = unc.strip("\\").split("\\", 1)[0]
    register_session(host, username=user or "guest", password=password or "", connection_timeout=8)
    for dirpath, _dirnames, filenames in walk(unc):
        for name in filenames:
            lower = name.lower()
            if not (lower.endswith(".csv") or lower.endswith(".txt")):
                continue
            path = rf"{dirpath}\{name}"
            try:
                with open_file(path, mode="rb") as f:
                    yield path, f.read()
            except Exception:
                continue


def collect_defects_from_rows(
    rows: list[dict],
    want: Optional[set[str]],
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for raw in rows:
        code = _norm_code(_pick(raw, BARCODE_KEYS))
        if not code:
            continue
        if want is not None and code not in want and code.upper() not in want:
            continue
        remark = _pick(raw, REMARK_KEYS)
        if not remark:
            # 有的导出把位号摊在多列
            for k, v in raw.items():
                ks = str(k or "")
                if any(x in ks for x in ("位号", "缺陷", "不良", "NG", "Defect")) and str(v or "").strip():
                    remark = str(v).strip()
                    break
        if not remark:
            continue
        bad = 0
        try:
            bad = int(float(_pick(raw, BAD_KEYS) or 0))
        except Exception:
            bad = 0
        cur = out.get(code) or {"remark": "", "bad": 0}
        if len(remark) >= len(cur["remark"]):
            cur["remark"] = remark
        if bad > int(cur["bad"] or 0):
            cur["bad"] = bad
        out[code] = cur
    return out


def apply_to_ems(defects: dict[str, dict[str, Any]]) -> int:
    db = SessionLocal()
    n = 0
    try:
        for code, info in defects.items():
            remark = (info.get("remark") or "").strip()
            if not remark:
                continue
            row = db.query(AoiBoardResult).filter(AoiBoardResult.barcode == code).first()
            if not row:
                row = (
                    db.query(AoiBoardResult)
                    .filter(AoiBoardResult.barcode == code.upper())
                    .first()
                )
            if not row:
                continue
            summary = format_aoi_defect_summary(remark)
            changed = False
            if summary and (row.defect_summary or "").strip() != summary:
                row.defect_summary = summary
                changed = True
            if remark and (row.defect_detail or "").strip() != remark:
                row.defect_detail = remark
                changed = True
            if remark and not (row.aoi_remark or "").strip():
                row.aoi_remark = remark
                changed = True
            if int(info.get("bad") or 0) > 0 and not int(row.bad_point_qty or 0):
                row.bad_point_qty = int(info["bad"])
                changed = True
            if changed:
                n += 1
        db.commit()
    finally:
        db.close()
    return n


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", help="本地 CSV 目录")
    ap.add_argument("--unc", help=r"UNC 如 \\192.168.x.x\mes_txt")
    ap.add_argument("--user", default="A")
    ap.add_argument("--password", default="000000")
    ap.add_argument("--barcodes", default="", help="逗号分隔；空=凡 CSV 有位号都尝试回填缺位号行")
    args = ap.parse_args()

    want: Optional[set[str]] = None
    if (args.barcodes or "").strip():
        want = {_norm_code(x) for x in args.barcodes.split(",") if x.strip()}

    found: dict[str, dict[str, Any]] = {}
    files = 0
    if args.dir:
        root = Path(args.dir)
        if not root.exists():
            raise SystemExit(f"目录不存在: {root}")
        for fp in _iter_local_files(root):
            files += 1
            try:
                data = fp.read_bytes()
                rows = _parse_csv_bytes(data)
            except Exception:
                continue
            part = collect_defects_from_rows(rows, want)
            for k, v in part.items():
                cur = found.get(k)
                if not cur or len(v["remark"]) >= len(cur["remark"]):
                    found[k] = v
    elif args.unc:
        for path, data in _iter_unc_files(args.unc, args.user, args.password):
            files += 1
            try:
                rows = _parse_csv_bytes(data)
            except Exception:
                continue
            part = collect_defects_from_rows(rows, want)
            for k, v in part.items():
                cur = found.get(k)
                if not cur or len(v["remark"]) >= len(cur["remark"]):
                    found[k] = v
            _ = path
    else:
        raise SystemExit("请指定 --dir 或 --unc")

    updated = apply_to_ems(found)
    print(f"files_scanned={files} barcodes_with_remark={len(found)} ems_updated={updated}")
    for code, info in list(found.items())[:20]:
        print(code, "=>", format_aoi_defect_summary(info["remark"]))


if __name__ == "__main__":
    main()
