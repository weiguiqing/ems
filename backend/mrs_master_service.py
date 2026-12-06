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
    key = canonicalize_line_no((line_no or "").strip()) or (line_no or "").strip()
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
    raw = (line_no or "").strip()
    key = canonicalize_line_no(raw) or raw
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


def list_legacy_mrs_routes(*, type_code: str = "", q: str = "") -> list[dict[str, Any]]:
    """旧 MRS routes.json 只读（历史对照 / 未映射 W 兜底）；业务清单勿用。"""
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
                "legacy": True,
                "station_scheme": "mrs_legacy",
            }
        )
    items.sort(
        key=lambda x: (
            _TYPE_ORDER.index(x["type"]) if x["type"] in _TYPE_ORDER else 99,
            x["route_no"].upper(),
        )
    )
    return items


def list_process_routes(*, type_code: str = "", q: str = "") -> list[dict[str, Any]]:
    """工序主数据对外清单：本厂站码（plant_station），不再吐 Wxx。"""
    from plant_station import list_plant_process_routes

    return list_plant_process_routes(type_code=type_code, q=q)


def work_line_codes() -> list[str]:
    return [x["line_no"] for x in list_prod_lines() if x.get("line_no")]


def _line_locked(row: dict[str, Any]) -> bool:
    return str(row.get("locked") or "0") in ("1", "true", "True")


def canonicalize_line_no(line_no: str) -> str:
    """把历史 HZJLC/… 幽灵编号归一到现行 HZ/…（主数据有对应则用之）。"""
    key = (line_no or "").strip()
    if not key:
        return ""
    rows = list_prod_lines(include_locked=True)
    by_upper: dict[str, dict[str, Any]] = {}
    for row in rows:
        no = (row.get("line_no") or "").strip()
        if no:
            by_upper[no.upper()] = row

    def _pick(cands: list[str]) -> str | None:
        unlocked: list[str] = []
        locked: list[str] = []
        for c in cands:
            hit = by_upper.get(c.upper())
            if not hit:
                continue
            no = (hit.get("line_no") or "").strip()
            if _line_locked(hit):
                locked.append(no)
            else:
                unlocked.append(no)
        if unlocked:
            return unlocked[0]
        if locked:
            return locked[0]
        return None

    # 已是主数据编号（大小写不敏感）
    exact = _pick([key])
    if exact:
        # 若当前是停用的 HZJLC，且存在可用 HZ 同号，优先 HZ
        if key.upper().startswith("HZJLC/") and _line_locked(by_upper[key.upper()]):
            alt = "HZ/" + key.split("/", 1)[1]
            better = _pick([alt])
            if better:
                return better
        return exact

    cands: list[str] = []
    if "/" in key:
        prefix, rest = key.split("/", 1)
        pu = prefix.upper()
        if pu == "HZJLC":
            cands.append(f"HZ/{rest}")
        elif pu == "HZ":
            cands.append(f"HZJLC/{rest}")
    hit = _pick(cands)
    if hit:
        return hit

    # 主数据尚无条目时，SMT/DIP/ATE 仍统一写成 HZ/，避免继续产生幽灵号
    up = key.upper()
    if up.startswith("HZJLC/") and any(tag in up for tag in ("/SMT-", "/DIP-", "/ATE-", "/TF-", "/ZZ-", "/BZ-")):
        return "HZ/" + key.split("/", 1)[1]
    return key


def default_work_line() -> str:
    """兼容旧调用：默认 SMT 线。"""
    return default_smt_line()


def default_smt_line() -> str:
    prefer = ("HZ/SMT-L01", "HZ/SMT-L02", "HZJLC/SMT-L01")
    codes = {x["line_no"] for x in list_prod_lines(type_code="SMT")}
    for p in prefer:
        if p in codes:
            return p
    items = list_prod_lines(type_code="SMT")
    return items[0]["line_no"] if items else "HZ/SMT-L01"


def default_dip_line() -> str:
    prefer = ("HZ/DIP-L01", "HZ/DIP-L02", "HZJLC/DIP-L01")
    codes = {x["line_no"] for x in list_prod_lines(type_code="DIP")}
    for p in prefer:
        if p in codes:
            return p
    items = list_prod_lines(type_code="DIP")
    return items[0]["line_no"] if items else "HZ/DIP-L01"


def work_line_options_for_push() -> list[dict[str, Any]]:
    return list_prod_lines()


def smt_line_options() -> list[dict[str, Any]]:
    return list_prod_lines(type_code="SMT")


def dip_line_options() -> list[dict[str, Any]]:
    return list_prod_lines(type_code="DIP")


def assy_line_options() -> list[dict[str, Any]]:
    """组装段线体（type=ZZ）。"""
    return list_prod_lines(type_code="ZZ")


def default_assy_line() -> str:
    prefer = ("HZ/ZZ-L01", "HZ/ZZ-L02", "HZ/ZZ-L03", "HZ-ZZ-L01")
    codes = {x["line_no"] for x in list_prod_lines(type_code="ZZ")}
    for p in prefer:
        if p in codes:
            return p
    items = list_prod_lines(type_code="ZZ")
    return items[0]["line_no"] if items else "HZ/ZZ-L01"


def process_route_options() -> list[dict[str, Any]]:
    return list_process_routes()


def find_line(line_no: str) -> Optional[dict[str, Any]]:
    key = (line_no or "").strip()
    if not key:
        return None
    canon = canonicalize_line_no(key)
    for row in list_prod_lines(include_locked=True):
        no = (row.get("line_no") or "").strip()
        if no == key or no.upper() == key.upper() or (canon and no == canon):
            # 有可用正式号时，返回正式号那一行
            if canon and no != canon and no.upper() == key.upper():
                continue
            return row
    if canon and canon != key:
        for row in list_prod_lines(include_locked=True):
            if (row.get("line_no") or "").strip() == canon:
                return row
    return None


def rewrite_legacy_hzjlc_work_lines(db: Any) -> dict[str, int]:
    """把业务表里的 HZJLC/… 写成现行 HZ/…（人事线体、加工单、派工等）。"""
    from sqlalchemy import text

    targets = (
        ("hr_employees", ("work_line",)),
        ("production_orders", ("work_line", "work_line_smt", "work_line_dip")),
        ("production_dispatches", ("work_line",)),
        ("production_dispatch_lines", ("work_line",)),
    )
    updated = 0
    scanned = 0
    for table, cols in targets:
        for col in cols:
            try:
                rows = db.execute(
                    text(
                        f"SELECT DISTINCT {col} AS v FROM {table} "
                        f"WHERE {col} IS NOT NULL AND TRIM({col}) <> '' "
                        f"AND UPPER({col}) LIKE 'HZJLC/%'"
                    )
                ).fetchall()
            except Exception:
                continue
            for row in rows:
                scanned += 1
                old = (row[0] or "").strip()
                if not old:
                    continue
                new = canonicalize_line_no(old)
                if not new or new == old:
                    continue
                res = db.execute(
                    text(f"UPDATE {table} SET {col} = :new WHERE {col} = :old"),
                    {"new": new, "old": old},
                )
                updated += int(res.rowcount or 0)
    return {"scanned": scanned, "updated": updated}


def find_route(route_no: str) -> Optional[dict[str, Any]]:
    """查工序：优先本厂站（含 W→本厂映射）；未映射的旧 W 才回落 routes.json。"""
    key = (route_no or "").strip()
    if not key:
        return None
    from plant_station import find_plant_route

    plant_hit = find_plant_route(key)
    if plant_hit:
        return plant_hit
    for row in list_legacy_mrs_routes():
        if row["route_no"].upper() == key.upper():
            return row
    return None
