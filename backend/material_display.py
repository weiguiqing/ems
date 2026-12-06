"""物料显示名：过滤「未指定规格型号」等占位品名，优先用规格摘要。"""
from __future__ import annotations

import re

_PLACEHOLDER_RE = re.compile(r"未指定(规格型号|品牌|型号|规格)")


def is_placeholder_material_name(name: str, code: str = "") -> bool:
    s = (name or "").strip()
    if not s:
        return True
    if _PLACEHOLDER_RE.search(s):
        return True
    c = (code or "").strip()
    if c and s in {c, f"{c}-未指定规格型号", f"{c}_未指定规格型号", f"{c}-未指定品牌"}:
        return True
    return False


def spec_brief(spec: str, *, max_len: int = 48) -> str:
    sp = (spec or "").strip()
    if not sp:
        return ""
    parts = re.split(r"[\s,，;/|]+", sp)
    parts = [p for p in parts if p]
    brief = " ".join(parts[:4]) if parts else sp
    if len(brief) > max_len:
        return brief[:max_len].rstrip()
    return brief


def material_display_name(*, code: str = "", name: str = "", spec: str = "") -> str:
    """导出/列表用：占位品名时改用规格摘要。"""
    c = (code or "").strip()
    n = (name or "").strip()
    sp = (spec or "").strip()
    if n and not is_placeholder_material_name(n, c):
        return n
    brief = spec_brief(sp)
    if brief:
        return brief
    # 无规格时至少去掉「未指定…」尾巴，避免导出原样占位
    cleaned = _PLACEHOLDER_RE.sub("", n).strip(" -_/,，")
    if cleaned and cleaned != c and not is_placeholder_material_name(cleaned, c):
        return cleaned
    return cleaned or c


def sanitize_material_name_for_store(*, code: str = "", name: str = "", spec: str = "") -> str:
    """入库建档写入主档：不要把占位串落成正式品名。"""
    return material_display_name(code=code, name=name, spec=spec)
