# -*- coding: utf-8 -*-
"""Scan 2026 quality monthly reports on NAS and summarize Excel structure."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import openpyxl

SERVER = "192.168.0.10"
OUT_DIR = Path(__file__).resolve().parent / "_tmp_qa_report_scan"
OUT_DIR.mkdir(exist_ok=True)

# unicode-safe keywords
KW_QA = "\u54c1\u8d28"  # 品质
KW_DOC = "\u6587\u63a7"  # 文控
KW_REPORT = "\u62a5\u8868"  # 报表
KW_MONTH = "\u6708\u62a5"  # 月报


def list_shares(server: str) -> list[str]:
    import ctypes
    from ctypes import wintypes

    class SHARE_INFO_1(ctypes.Structure):
        _fields_ = [
            ("shi1_netname", wintypes.LPWSTR),
            ("shi1_type", wintypes.DWORD),
            ("shi1_remark", wintypes.LPWSTR),
        ]

    netapi = ctypes.WinDLL("netapi32")
    NetShareEnum = netapi.NetShareEnum
    NetShareEnum.argtypes = [
        wintypes.LPWSTR,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    NetApiBufferFree = netapi.NetApiBufferFree
    buf = ctypes.c_void_p()
    read = wintypes.DWORD()
    total = wintypes.DWORD()
    resume = wintypes.DWORD()
    st = NetShareEnum(
        f"\\\\{server}",
        1,
        ctypes.byref(buf),
        0xFFFFFFFF,
        ctypes.byref(read),
        ctypes.byref(total),
        ctypes.byref(resume),
    )
    if st != 0:
        raise RuntimeError(f"NetShareEnum failed: {st}")
    size = ctypes.sizeof(SHARE_INFO_1)
    names = []
    for i in range(read.value):
        info = SHARE_INFO_1.from_address(buf.value + i * size)
        if info.shi1_netname and not info.shi1_netname.endswith("$"):
            names.append(info.shi1_netname)
    NetApiBufferFree(buf)
    return names


def safe_iterdir(path: Path):
    try:
        for p in path.iterdir():
            if p.name.startswith("#") or p.name.lower() == "system volume information":
                continue
            yield p
    except OSError as e:
        print("skip iter", path, e)


def find_2026_root() -> Path:
    shares = list_shares(SERVER)
    print("SHARES:", shares)
    preferred = [
        n
        for n in shares
        if (KW_DOC in n and KW_QA in n) or (KW_QA in n and KW_REPORT in n)
    ]
    order = preferred + [n for n in shares if n not in preferred]
    for name in order:
        base = Path(f"\\\\{SERVER}\\{name}")
        for k in safe_iterdir(base):
            try:
                is_dir = k.is_dir()
            except OSError:
                continue
            if not is_dir:
                continue
            if k.name.startswith("2026") and (KW_QA in k.name or KW_MONTH in k.name or KW_REPORT in k.name):
                return k
            if k.name.startswith("2026") and name in preferred:
                return k
    raise FileNotFoundError("2026 quality monthly folder not found")


def sheet_preview(ws, max_rows=30, max_cols=50):
    rows = []
    for i, row in enumerate(ws.iter_rows(min_row=1, max_row=max_rows, max_col=max_cols, values_only=True), 1):
        vals = []
        empty = True
        for c in row:
            if c is None:
                vals.append(None)
            else:
                empty = False
                s = str(c).replace("\n", " ").strip()
                if len(s) > 100:
                    s = s[:97] + "..."
                vals.append(s)
        if not empty:
            rows.append({"r": i, "c": vals})
    return rows


def analyze_workbook(path: Path) -> dict:
    info = {
        "file": str(path),
        "name": path.name,
        "size": path.stat().st_size,
        "sheets": [],
        "error": None,
    }
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as e:
        info["error"] = f"openpyxl: {e}"
        return info
    try:
        for sn in wb.sheetnames:
            ws = wb[sn]
            info["sheets"].append(
                {
                    "title": sn,
                    "max_row": ws.max_row,
                    "max_column": ws.max_column,
                    "preview": sheet_preview(ws),
                }
            )
    finally:
        wb.close()
    return info


def main() -> int:
    root = find_2026_root()
    print("ROOT=", root)
    files: list[Path] = []
    for p in sorted(root.rglob("*")):
        try:
            if not p.is_file():
                continue
        except OSError:
            continue
        if p.name.startswith("~$"):
            continue
        files.append(p)

    summary = {"root": str(root), "file_count": len(files), "files": [], "workbooks": []}
    for p in files:
        rel = str(p.relative_to(root))
        summary["files"].append({"rel": rel, "name": p.name, "suffix": p.suffix.lower(), "size": p.stat().st_size})
        print("FILE", rel, p.stat().st_size)

    for p in files:
        suf = p.suffix.lower()
        if suf == ".xls":
            summary["workbooks"].append({"file": str(p), "name": p.name, "error": "xls legacy"})
            continue
        if suf not in {".xlsx", ".xlsm"}:
            continue
        print("ANALYZE", p.name, flush=True)
        wb_info = analyze_workbook(p)
        summary["workbooks"].append(wb_info)
        md = OUT_DIR / (p.stem[:100].replace("/", "_").replace("\\", "_") + ".md")
        lines = [f"# {p.name}", "", f"- path: `{p}`", f"- size: {wb_info['size']}", ""]
        if wb_info.get("error"):
            lines += [f"**error**: {wb_info['error']}", ""]
        for sh in wb_info.get("sheets") or []:
            lines += [f"## Sheet: {sh['title']}", f"- size: {sh['max_row']} x {sh['max_column']}", "", "```"]
            for row in sh["preview"]:
                cells = ["" if c is None else c for c in row["c"]]
                while cells and cells[-1] == "":
                    cells.pop()
                lines.append(f"R{row['r']}: " + " | ".join(cells))
            lines += ["```", ""]
        md.write_text("\n".join(lines), encoding="utf-8")

    out_json = OUT_DIR / "summary.json"
    out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("WROTE", out_json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
