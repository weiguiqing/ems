"""产线操作时间必须用北京墙钟，防止再写回 utcnow。"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path

from timeutil import ensure_naive_shanghai, now_shanghai

_BACKEND = Path(__file__).resolve().parents[1]

# 给人看的操作时间写入路径：禁止 scanned_at / opened_at / closed_at / started_at = utcnow
_GUARD_FILES = (
    "mrs_shopfloor_service.py",
    "process_scan_service.py",
    "scan_service.py",
    "packing_service.py",
    "barcode_print_service.py",
)
_FORBIDDEN = re.compile(
    r"(scanned_at|opened_at|closed_at|started_at)\s*=\s*datetime\.utcnow\s*\(",
    re.I,
)


def test_now_shanghai_is_naive_beijing_wall():
    wall = now_shanghai()
    assert wall.tzinfo is None
    # 与 UTC 差约 8 小时（允许几秒抖动）
    utc = datetime.utcnow()
    delta = wall - utc
    assert timedelta(hours=7, minutes=50) <= delta <= timedelta(hours=8, minutes=10)


def test_ensure_naive_shanghai_strips_tz():
    from zoneinfo import ZoneInfo

    aware = datetime(2026, 12, 6, 1, 35, 0, tzinfo=ZoneInfo("UTC"))
    out = ensure_naive_shanghai(aware)
    assert out == datetime(2026, 12, 6, 9, 35, 0)
    assert out.tzinfo is None


def test_shopfloor_services_no_utcnow_on_op_timestamps():
    bad: list[str] = []
    for name in _GUARD_FILES:
        text = (_BACKEND / name).read_text(encoding="utf-8")
        for i, line in enumerate(text.splitlines(), 1):
            if _FORBIDDEN.search(line):
                bad.append(f"{name}:{i}: {line.strip()}")
    assert not bad, "操作时间禁止 datetime.utcnow():\n" + "\n".join(bad)


def test_bind_and_process_scan_model_defaults_use_shanghai():
    from models import BoardRepairTicket, ProcessScanRecord, SmtBindRecord

    def _is_shanghai_default(col) -> bool:
        fn = getattr(col.default, "arg", None)
        return callable(fn) and getattr(fn, "__name__", "") == "now_shanghai"

    assert _is_shanghai_default(ProcessScanRecord.__table__.c.scanned_at)
    assert _is_shanghai_default(SmtBindRecord.__table__.c.scanned_at)
    assert _is_shanghai_default(BoardRepairTicket.__table__.c.opened_at)
