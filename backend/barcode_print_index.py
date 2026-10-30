"""从共享目录的客户条码打印记录认出板子属于哪张工单。

表在 \\\\192.168.0.10\\惠州景立创资材部文件\\条码打印记录\\景立创条码
一行是一批：工单号、PCBA、起始条码，尾号或打印数量给出结束流水。
条码形态：PCBA + 空格 + 年月日6位 + 流水4位，可带 -J。
"""
from __future__ import annotations

import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

_DEFAULT_DIR = r"\\192.168.0.10\惠州景立创资材部文件\条码打印记录\景立创条码"
_CODE_RE = re.compile(
    r"([A-Z][A-Z0-9]{3,})\s*(\d{6})(\d{4})(?:-([A-Z0-9]+))?",
    re.I,
)
_WO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-]{2,31}$")
_CACHE_SEC = 60.0
_lock = threading.Lock()
_cache_at = 0.0
_cache_stamp = ""
_ranges: dict[tuple[str, str], list[tuple[int, int, str, str, str]]] = {}


@dataclass(frozen=True)
class PrintHit:
    barcode: str
    work_order: str
    pcba: str
    customer: str


def print_dir() -> Path:
    return Path(os.environ.get("BARCODE_PRINT_DIR") or _DEFAULT_DIR)


def parse_print_barcode(raw: str) -> dict | None:
    text = re.sub(r"\s+", "", (raw or "").strip().upper())
    m = _CODE_RE.fullmatch(text)
    if not m:
        found = list(_CODE_RE.finditer(text))
        if len(found) != 1 or found[0].span() != (0, len(text)):
            return None
        m = found[0]
    pcba, day, seq_s, suffix = m.group(1).upper(), m.group(2), m.group(3), (m.group(4) or "").upper()
    seq = int(seq_s)
    tail = f"{day}{seq:04d}" + (f"-{suffix}" if suffix else "")
    return {
        "pcba": pcba,
        "day": day,
        "seq": seq,
        "suffix": suffix,
        "barcode": f"{pcba} {tail}",
    }


def _header_map(row: tuple) -> dict[str, list[int]]:
    found: dict[str, list[int]] = {}
    for i, cell in enumerate(row):
        name = str(cell or "").strip().replace("\n", "")
        if name.startswith("工单号"):
            found.setdefault("wo", []).append(i)
        elif name.startswith("PCBA"):
            found.setdefault("pcba", []).append(i)
        elif name.startswith("条码序列号"):
            found.setdefault("codes", []).append(i)
        elif name.startswith("客户"):
            found.setdefault("customer", []).append(i)
        elif name.startswith("批量"):
            found.setdefault("batch", []).append(i)
        elif name.startswith("打印数量"):
            found.setdefault("printed", []).append(i)
    if "wo" in found and "codes" in found:
        return found
    return {}


def _cell(row: tuple, idxs: list[int], n: int = 0):
    if n >= len(idxs):
        return None
    i = idxs[n]
    if i >= len(row):
        return None
    return row[i]


def _qty(value) -> int:
    if value is None or value == "":
        return 0
    try:
        n = int(float(value))
    except (TypeError, ValueError):
        return 0
    return n if n > 0 else 0


def _work_order(value) -> str:
    text = str(value or "").strip()
    if not text or not _WO_RE.match(text):
        return ""
    if any("\u4e00" <= ch <= "\u9fff" for ch in text):
        return ""
    return text.upper()


def _customer_code(value, fallback: str) -> str:
    text = str(value or "").strip().upper()
    if re.fullmatch(r"A\d{2,4}", text):
        return text
    return fallback


def _load_sheet(ws, fallback_customer: str, into: dict) -> None:
    header: dict[str, list[int]] = {}
    seen_header = False
    for row in ws.iter_rows(values_only=True):
        if not seen_header:
            header = _header_map(row)
            if header:
                seen_header = True
            continue
        wo = _work_order(_cell(row, header.get("wo") or []))
        if not wo:
            continue
        parsed = []
        for idx in header.get("codes") or []:
            raw = _cell(row, [idx])
            if raw is None:
                continue
            for m in _CODE_RE.finditer(str(raw).upper()):
                parsed.append(
                    (m.group(1).upper(), m.group(2), int(m.group(3)), (m.group(4) or "").upper())
                )
        if not parsed:
            continue
        groups: dict[tuple[str, str], list[tuple[int, str]]] = {}
        for pcba, day, seq, suffix in parsed:
            groups.setdefault((pcba, day), []).append((seq, suffix))
        qty = _qty(_cell(row, header.get("printed") or [])) or _qty(_cell(row, header.get("batch") or []))
        pcba_cell = str(_cell(row, header.get("pcba") or []) or "").strip().upper()
        customer = _customer_code(_cell(row, header.get("customer") or []), fallback_customer)
        for (pcba, day), seqs in groups.items():
            use_pcba = pcba or pcba_cell
            if not use_pcba:
                continue
            lo = min(s for s, _ in seqs)
            hi = max(s for s, _ in seqs)
            suffix = next((s for _, s in seqs if s), "")
            if lo == hi and qty > 1:
                hi = lo + qty - 1
            into.setdefault((use_pcba, day), []).append((lo, hi, wo, use_pcba, customer, suffix))


def _stamp(folder: Path) -> str:
    parts = []
    for path in sorted(folder.glob("*.xlsx")):
        if path.name.startswith("~$"):
            continue
        try:
            st = path.stat()
        except OSError:
            continue
        parts.append(f"{path.name}:{st.st_mtime_ns}:{st.st_size}")
    return "|".join(parts)


def _rebuild(folder: Path) -> dict:
    from openpyxl import load_workbook

    into: dict[tuple[str, str], list] = {}
    for path in sorted(folder.glob("*.xlsx")):
        if path.name.startswith("~$"):
            continue
        customer = path.name.split(" ", 1)[0].strip().upper()
        if not re.fullmatch(r"A\d{2,4}", customer):
            customer = ""
        try:
            wb = load_workbook(path, read_only=True, data_only=True)
        except OSError:
            continue
        try:
            for name in wb.sheetnames:
                _load_sheet(wb[name], customer, into)
        finally:
            wb.close()
    return into


def _ensure() -> None:
    global _cache_at, _cache_stamp, _ranges
    now = time.monotonic()
    if _ranges and now - _cache_at < _CACHE_SEC:
        return
    folder = print_dir()
    with _lock:
        now = time.monotonic()
        if _ranges and now - _cache_at < _CACHE_SEC:
            return
        try:
            stamp = _stamp(folder) if folder.exists() else ""
        except OSError:
            stamp = ""
        if stamp and stamp == _cache_stamp and _ranges:
            _cache_at = now
            return
        if not stamp:
            _cache_at = now
            return
        try:
            loaded = _rebuild(folder)
        except OSError:
            _cache_at = now
            return
        _ranges = loaded
        _cache_stamp = stamp
        _cache_at = now


def lookup_print_barcode(raw: str) -> PrintHit | None:
    parsed = parse_print_barcode(raw)
    if not parsed:
        return None
    _ensure()
    hits = []
    for lo, hi, wo, pcba, customer, suffix in _ranges.get((parsed["pcba"], parsed["day"]), []):
        if lo <= parsed["seq"] <= hi:
            use_suffix = parsed["suffix"] or suffix
            tail = f"{parsed['day']}{parsed['seq']:04d}" + (f"-{use_suffix}" if use_suffix else "")
            hits.append(PrintHit(f"{pcba} {tail}", wo, pcba, customer))
    if not hits:
        return None
    orders = {h.work_order for h in hits}
    if len(orders) > 1:
        return None
    return hits[0]


def iter_print_batches():
    """每条打印记录的一批编码：起止流水，不是逐张展开。"""
    _ensure()
    for (pcba, day), rows in _ranges.items():
        for lo, hi, wo, use_pcba, customer, suffix in rows:
            yield day, lo, hi, wo, use_pcba or pcba, customer, suffix
