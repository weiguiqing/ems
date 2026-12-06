"""条码校验（开发桩：完整实现未包含在本源码包中）。"""
from __future__ import annotations

import re


# 允许空格：如 A061「B14140405 2610290700-J」
_BARCODE_RE = re.compile(r"^[A-Za-z0-9\-_. ]{4,64}$")


def purge_truncated_suffixes(*args, **_kwargs) -> str:
    """兼容 purge_truncated_suffixes(code) / (db, code, ...)。"""
    if len(args) >= 2:
        code = args[1]
    elif len(args) == 1:
        code = args[0]
    else:
        code = _kwargs.get("barcode") or _kwargs.get("code") or ""
    text = str(code or "").strip()
    for suffix in ("-P", "-F", "-R", "_P", "_F"):
        if text.upper().endswith(suffix):
            return text[: -len(suffix)].rstrip()
    return text


def validate_packing_barcode(*args, **_kwargs) -> str:
    """校验包装扫码。兼容 validate_packing_barcode(code) / (db, code, ...)。"""
    code = ""
    if len(args) >= 2:
        code = args[1]
    elif len(args) == 1:
        code = args[0]
    else:
        code = _kwargs.get("barcode") or _kwargs.get("code") or ""
    if code is not None and not isinstance(code, str):
        # 误把 Session 当成唯一位置参数
        code = _kwargs.get("barcode") or _kwargs.get("code") or ""
    text = purge_truncated_suffixes(str(code or ""))
    if not text or not _BARCODE_RE.match(text):
        raise ValueError("条码格式无效")
    return text


def is_plausible_aoi_barcode(code: str = "") -> bool:
    text = (code or "").strip()
    return bool(text) and len(text) >= 4 and bool(_BARCODE_RE.match(text))
