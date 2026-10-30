"""MRS（SwiftMOM）线体 / 工序主数据 — 与现场清单对齐。"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

_DATA_DIR = Path(__file__).resolve().parent / "data" / "mrs"

# 类型展示顺序（下达下拉分组）
_TYPE_ORDER = ("SMT", "DIP", "ATE", "TF", "ZZ", "BZ", "")

_TYPE_LABEL = {
    "SMT": "SMT",
    "DIP": "DIP",
    "ATE": "ATE测试",
    "TF": "涂覆",
    "ZZ": "组装",
    "BZ": "包装/QA",
    "": "其他",
}


def type_label(type_code: str) -> str:
    t = (type_code or "").strip()
    return _TYPE_LABEL.get(t, t or "其他")


def _load_json(name: str) -> list[dict[str, Any]]:
    path = _DATA_DIR / name
    if not path.is_file():
        return []
    raw = json.loads(path.read_text(encoding="utf-8"))
    return raw if isinstance(raw, list) else []


@lru_cache(maxsize=1)
def _lines() -> tuple[dict[str, Any], ...]:
    return tuple(_load_json("prod_lines.json"))


@lru_cache(maxsize=1)
def _routes() -> tuple[dict[str, Any], ...]:
    return tuple(_load_json("routes.json"))


def reload_cache() -> None:
    _lines.cache_clear()
    _routes.cache_clear()


def _save_json(name: str, rows: list[dict[str, Any]]) -> None:
    path = _DATA_DIR / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def soft_delete_prod_line(line_no: str) -> dict[str, Any]:
    """停用线体（locked=1），不再出现在下达/加工单线体列表。"""
    key = (line_no or "").strip()
    if not key:
        raise ValueError("线体编号不能为空")
    rows = _load_json("prod_lines.json")
    hit = None
    for row in rows:
        if (row.get("line_no") or "").strip().upper() == key.upper():
            hit = row
            key = (row.get("line_no") or "").strip()
            break
    if not hit:
        raise ValueError(f"线体不存在：{key}")
    if str(hit.get("locked") or "0") in ("1", "true", "True"):
        raise ValueError(f"线体已删除/停用：{key}")
    hit["locked"] = "1"
    _save_json("prod_lines.json", rows)
    reload_cache()
    return {
        "line_no": key,
        "line_name": (hit.get("line_name") or "").strip(),
        "type": (hit.get("type") or "").strip(),
        "locked": "1",
    }


_ALLOWED_LINE_TYPES = frozenset({"SMT", "DIP", "ATE", "TF", "ZZ", "BZ", ""})


def update_prod_line(
    line_no: str,
    *,
    line_name: str | None = None,
    type_code: str | None = None,
    new_line_no: str | None = None,
) -> dict[str, Any]:
    """修改线体基本信息。new_line_no 可选（改编号须调用方保证无在用加工单）。"""
    key = (line_no or "").strip()
    if not key:
        raise ValueError("线体编号不能为空")
    rows = _load_json("prod_lines.json")
    hit = None
    for row in rows:
        if (row.get("line_no") or "").strip().upper() == key.upper():
            hit = row
            key = (row.get("line_no") or "").strip()
            break
    if not hit:
        raise ValueError(f"线体不存在：{key}")
    if str(hit.get("locked") or "0") in ("1", "true", "True"):
        raise ValueError(f"线体已删除/停用：{key}")

    if line_name is not None:
        hit["line_name"] = str(line_name).strip()
    if type_code is not None:
        t = str(type_code).strip().upper()
        if t not in _ALLOWED_LINE_TYPES:
            raise ValueError("类型只能是：SMT / DIP / ATE / TF / ZZ / BZ / 空")
        hit["type"] = t

    nn = (new_line_no or "").strip()
    # 编号未变（含大小写不同）：统一写回规范编号，不算重复
    if nn and nn.upper() == key.upper():
        hit["line_no"] = nn
        key = nn
    elif nn and nn.upper() != key.upper():
        # 仅与「未停用」线体判重；已删除(locked)的编号可复用
        conflict = None
        locked_reuse = None
        for row in rows:
            if row is hit:
                continue
            other = (row.get("line_no") or "").strip()
            if other.upper() != nn.upper():
                continue
            if str(row.get("locked") or "0") in ("1", "true", "True"):
                locked_reuse = row
            else:
                conflict = other
                break
        if conflict:
            raise ValueError(f"线体编号已存在：{conflict}")
        if locked_reuse is not None:
            # 清掉停用占位，释放编号给当前线体
            rows = [r for r in rows if r is not locked_reuse]
        hit["line_no"] = nn
        key = nn

    _save_json("prod_lines.json", rows)
    reload_cache()
    t = (hit.get("type") or "").strip()
    name = (hit.get("line_name") or "").strip()
    return {
        "line_no": key,
        "line_name": name,
        "type": t,
        "type_label": _TYPE_LABEL.get(t, t or "其他"),
        "label": f"{key} · {name}" if name else key,
        "locked": str(hit.get("locked") or "0"),
    }


def list_prod_lines(
    *,
    type_code: str = "",
    q: str = "",
    include_locked: bool = False,
) -> list[dict[str, Any]]:
    type_code = (type_code or "").strip().upper()
    q = (q or "").strip().lower()
    items: list[dict[str, Any]] = []
    for row in _lines():
        if not include_locked and str(row.get("locked") or "0") not in ("0", "", "false", "False"):
            continue
        t = (row.get("type") or "").strip()
        if type_code and t.upper() != type_code:
            continue
        line_no = (row.get("line_no") or "").strip()
        line_name = (row.get("line_name") or "").strip()
        if q and q not in line_no.lower() and q not in line_name.lower():
            continue
        items.append(
            {
                "line_no": line_no,
                "line_name": line_name,
                "type": t,
                "type_label": _TYPE_LABEL.get(t, t or "其他"),
                "label": f"{line_no} · {line_name}" if line_name else line_no,
                "org_id": row.get("org_id") or "",
                "locked": str(row.get("locked") or "0"),
            }
        )
    items.sort(key=lambda x: (_TYPE_ORDER.index(x["type"]) if x["type"] in _TYPE_ORDER else 99, x["line_no"]))
    return items


def list_process_routes(*, type_code: str = "", q: str = "") -> list[dict[str, Any]]:
    type_code = (type_code or "").strip().upper()
    q = (q or "").strip().lower()
    items: list[dict[str, Any]] = []
    for row in _routes():
        t = (row.get("type") or "").strip()
        if type_code and t.upper() != type_code:
            continue
        route_no = (row.get("route_no") or "").strip()
        route_name = (row.get("route_name") or "").strip()
        if q and q not in route_no.lower() and q not in route_name.lower():
            continue
        items.append(
            {
                "route_no": route_no,
                "route_name": route_name,
                "type": t,
                "type_label": _TYPE_LABEL.get(t, t or "其他"),
                "label": f"{route_no} · {route_name}" if route_name else route_no,
                "repair": str(row.get("repair") or "0"),
                "test": str(row.get("test") or "0"),
                "smt_bind": str(row.get("smt_bind") or "0"),
            }
        )
    items.sort(key=lambda x: (_TYPE_ORDER.index(x["type"]) if x["type"] in _TYPE_ORDER else 99, x["route_no"].upper()))
    return items


def work_line_codes() -> list[str]:
    return [x["line_no"] for x in list_prod_lines() if x.get("line_no")]


def default_work_line() -> str:
    """兼容旧调用：默认 SMT 线。"""
    return default_smt_line()


def default_smt_line() -> str:
    prefer = ("HZJLC/SMT-L01", "HZ/SMT-L01", "HZJLC/SMT-L02")
    codes = {x["line_no"] for x in list_prod_lines(type_code="SMT")}
    for p in prefer:
        if p in codes:
            return p
    items = list_prod_lines(type_code="SMT")
    return items[0]["line_no"] if items else "HZJLC/SMT-L01"


def default_dip_line() -> str:
    prefer = ("HZJLC/DIP-L01", "HZ/DIP-L01", "HZJLC/DIP-L02")
    codes = {x["line_no"] for x in list_prod_lines(type_code="DIP")}
    for p in prefer:
        if p in codes:
            return p
    items = list_prod_lines(type_code="DIP")
    return items[0]["line_no"] if items else "HZJLC/DIP-L01"


def work_line_options_for_push() -> list[dict[str, Any]]:
    return list_prod_lines()


def smt_line_options() -> list[dict[str, Any]]:
    return list_prod_lines(type_code="SMT")


def dip_line_options() -> list[dict[str, Any]]:
    return list_prod_lines(type_code="DIP")


def process_route_options() -> list[dict[str, Any]]:
    return list_process_routes()


def find_line(line_no: str) -> Optional[dict[str, Any]]:
    key = (line_no or "").strip()
    if not key:
        return None
    for row in list_prod_lines(include_locked=True):
        if row["line_no"] == key:
            return row
    return None


def find_route(route_no: str) -> Optional[dict[str, Any]]:
    key = (route_no or "").strip()
    if not key:
        return None
    for row in list_process_routes():
        if row["route_no"].upper() == key.upper():
            return row
    return None
