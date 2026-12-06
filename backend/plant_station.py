"""本厂工序站码（唯一真相）。

对齐工艺表《工艺(1).xlsx》细工序名称与顺序。
智硕 Wxx 仅用于：历史数据迁移、过渡期双读（迁完可删映射）。
新写库、工程勾选、进度展示一律用本厂码。
SMT-AOI 机台推送走 aoi_board_results，与本模块无关。
"""
from __future__ import annotations

from typing import Iterable

# 本厂工序：码 → 中文名（过站 / 工程勾选 / 进度）——与工艺表一致
PLANT_STATION_LABELS: dict[str, str] = {
    "smt_load": "SMT上板",
    "spi": "SPI检测",
    "smt_bind": "SMT绑料过站",
    "smt": "AOI检验",
    "prep": "成型确认",
    "dip_load": "DIP上板",
    "plugin": "DIP插件",
    "plugin_bind": "DIP插件绑料",
    "pre_oven": "DIP-炉前AOI",
    "post_oven": "DIP-炉后AOI",
    "ict": "ICT测试",
    "post_solder": "后焊",
    "post_solder_bind": "后焊绑料",
    "burn": "软件烧录",
    "ate": "ATE测试",
    "coating_load": "涂覆上板",
    "coating_pre": "涂覆前点胶",
    "coating_post": "涂覆后点胶",
    "coating": "涂覆QC检验",
    "qa": "QA",
    "packing": "包装",
    "pallet_pack": "栈板包装",
    "assy": "组装绑",
    "assy_fct": "组装ATE测试",
    "assy_aging": "组装老化",
    "assy_pack": "整机包装",
    "assy_pallet": "组装栈板包装",
    "repair": "返工维修",
    "repair_qa": "维修QA",
}

PLANT_STATIONS: frozenset[str] = frozenset(PLANT_STATION_LABELS)

# 本厂站 → 大类（下拉分组 / 旧 MRS type 兼容）
PLANT_STATION_TYPES: dict[str, str] = {
    "smt_load": "SMT",
    "spi": "SMT",
    "smt_bind": "SMT",
    "smt": "SMT",
    "prep": "SMT",
    "dip_load": "DIP",
    "plugin": "DIP",
    "plugin_bind": "DIP",
    "pre_oven": "DIP",
    "post_oven": "DIP",
    "post_solder": "DIP",
    "post_solder_bind": "DIP",
    # ICT 与烧录/ATE 同属测试大类（维修台进「单板功能」）
    "ict": "ATE",
    "burn": "ATE",
    "ate": "ATE",
    "coating_load": "TF",
    "coating_pre": "TF",
    "coating_post": "TF",
    "coating": "TF",
    "qa": "BZ",
    "packing": "BZ",
    "pallet_pack": "BZ",
    "assy": "ZZ",
    "assy_aging": "ZZ",
    "assy_pack": "ZZ",
    "assy_pallet": "ZZ",
    "assy_fct": "ATE",
    "repair": "",
    "repair_qa": "",
}

_TYPE_LABEL = {
    "SMT": "SMT",
    "DIP": "DIP",
    "ATE": "ATE测试",
    "TF": "涂覆",
    "ZZ": "成品组装",
    "BZ": "包装/QA",
    "": "其他",
}

# 工程勾选 / 默认路线顺序（本厂码）：严格对齐工艺表 Sheet1
PLANT_ROUTE_ORDER: tuple[str, ...] = (
    "smt_load",
    "spi",
    "smt_bind",
    "smt",
    "prep",
    "dip_load",
    "plugin",
    "plugin_bind",
    "pre_oven",
    "post_oven",
    "ict",
    "post_solder",
    "post_solder_bind",
    "burn",
    "ate",
    "coating_load",
    "coating_pre",
    "coating_post",
    "coating",
    "qa",
    "packing",
    "pallet_pack",
    "assy",
    "assy_fct",
    "assy_aging",
    "assy_pack",
    "assy_pallet",
)

# 菜单/下拉完整顺序（含维修）
PLANT_CATALOG_ORDER: tuple[str, ...] = PLANT_ROUTE_ORDER + ("repair", "repair_qa")

# 智硕 W → 本厂码（迁移 + 过渡双读；不做长期业务逻辑）
W_TO_PLANT: dict[str, str] = {
    "W01": "prep",
    "W04": "smt_bind",
    "W05": "pre_oven",
    "W07": "smt",
    "W10": "plugin",
    "W13": "ict",
    "W14": "post_solder",
    "W15": "burn",
    "W16": "ate",
    "W17": "coating",
    "W21": "assy",
    "W24": "assy_fct",
    "W28": "packing",
    "W40": "repair",
    "W41": "repair_qa",
    "W42": "pre_oven",
    "W44": "post_solder",
}

# SMT AOI 按面手工扫入口（写库保留面别；闸门/工程勾选仍归 smt）
SMT_FACE_STATIONS: frozenset[str] = frozenset({"smt_t", "smt_b"})
# SMT 绑料按面
SMT_BIND_FACE_STATIONS: frozenset[str] = frozenset({"smt_bind_t", "smt_bind_b"})

# 旧闸门 / 机型对照里的别名 → 本厂码
_LEGACY_ALIASES: dict[str, str] = {
    "insert": "plugin",
    "pre_oven_aoi": "pre_oven",
    "post_oven_aoi": "post_oven",
    "conformal": "coating",
    # 旧 boolean「炉后标签」仍并入执锡；新站 post_oven 为独立炉后AOI
    "post_oven_label": "post_solder",
    "test": "ict",
    "wave": "plugin",
    # 人工 SMT AOI 按面扫：闸门/路由仍归 smt，写库保留面别码
    "smt_t": "smt",
    "smt_b": "smt",
    "smt_bind_t": "smt_bind",
    "smt_bind_b": "smt_bind",
    # 旧简称
    "aoi": "smt",
    "spi_check": "spi",
}

# 本厂码 → 历史上可能写成的站码（过渡双读；含自身）
_PLANT_HISTORY: dict[str, tuple[str, ...]] = {
    "smt_load": ("smt_load",),
    "spi": ("spi", "spi_check"),
    "prep": ("prep", "W01"),
    "smt_bind": ("smt_bind", "W04", "smt_bind_t", "smt_bind_b"),
    "smt": ("smt", "W07", "smt_t", "smt_b", "aoi"),
    "dip_load": ("dip_load",),
    "plugin": ("plugin", "insert", "W10"),
    "plugin_bind": ("plugin_bind",),
    "pre_oven": ("pre_oven", "pre_oven_aoi", "W05", "W42"),
    "post_oven": ("post_oven", "post_oven_aoi"),
    "post_solder": ("post_solder", "W14", "W44"),
    "post_solder_bind": ("post_solder_bind",),
    "ict": ("ict", "test", "W13"),
    "burn": ("burn", "W15"),
    "ate": ("ate", "W16"),
    "coating_load": ("coating_load",),
    "coating_pre": ("coating_pre",),
    "coating_post": ("coating_post",),
    "coating": ("coating", "conformal", "W17"),
    "qa": ("qa",),
    "packing": ("packing", "W28"),
    "pallet_pack": ("pallet_pack",),
    "assy": ("assy", "W21"),
    "assy_fct": ("assy_fct", "W24"),
    "assy_aging": ("assy_aging",),
    "assy_pack": ("assy_pack",),
    "assy_pallet": ("assy_pallet",),
    "repair": ("repair", "W40"),
    "repair_qa": ("repair_qa", "W41"),
}


def normalize_station_code(station: str) -> str:
    raw = (station or "").strip()
    if not raw:
        return ""
    up = raw.upper().replace("-", "")
    if up.startswith("W") and up[1:].isdigit():
        return up
    return raw.lower()


def to_plant_station(station: str) -> str:
    """任意入参 → 本厂站码；无法识别则原样（小写/W 大写已归一）。"""
    st = normalize_station_code(station)
    if not st:
        return ""
    if st in PLANT_STATIONS:
        return st
    if st in _LEGACY_ALIASES:
        return _LEGACY_ALIASES[st]
    if st.upper() in W_TO_PLANT:
        return W_TO_PLANT[st.upper()]
    return st


# 历史中文名 → 现行显示名（库内旧文案读出时纠偏）
_LABEL_DISPLAY_ALIASES: dict[str, str] = {
    "预加工": "成型确认",
    "预加": "成型确认",
    "成型": "成型确认",
    "SMT AOI": "AOI检验",
    "SMT绑料": "SMT绑料过站",
    "插件": "DIP插件",
    "插件AOI": "DIP-炉前AOI",
    "炉后AOI": "DIP-炉后AOI",
    "执锡QC检验": "后焊",
    "执锡检验(绑定小板)": "后焊绑料",
    "ICT": "ICT测试",
    "烧录": "软件烧录",
    "ATE": "ATE测试",
    "涂覆": "涂覆QC检验",
    "三防涂覆": "涂覆QC检验",
    "QA检验": "QA",
    "组装": "组装绑",
    "整测": "组装ATE测试",
    "组装包装": "整机包装",
}


def display_station_label(name: str) -> str:
    n = (name or "").strip()
    return _LABEL_DISPLAY_ALIASES.get(n, n) or n


def plant_label(station: str) -> str:
    raw = normalize_station_code(station)
    if raw == "smt_t":
        return "AOI检验—T"
    if raw == "smt_b":
        return "AOI检验—B"
    if raw == "smt_bind_t":
        return "SMT绑料过站T"
    if raw == "smt_bind_b":
        return "SMT绑料过站B"
    plant = to_plant_station(station)
    if plant in PLANT_STATION_LABELS:
        return PLANT_STATION_LABELS[plant]
    return display_station_label(plant or (station or "").strip())


def is_plant_station(station: str) -> bool:
    return to_plant_station(station) in PLANT_STATIONS


def is_smt_face_station(station: str) -> bool:
    return normalize_station_code(station) in SMT_FACE_STATIONS


def is_smt_bind_face_station(station: str) -> bool:
    return normalize_station_code(station) in SMT_BIND_FACE_STATIONS


def is_process_scan_station(station: str) -> bool:
    """工序扫码可扫：本厂站 + SMT/绑料面别入口。成型确认为人工确认，不进扫码台。"""
    st = normalize_station_code(station)
    if not st:
        return False
    if st in SMT_FACE_STATIONS or st in SMT_BIND_FACE_STATIONS:
        return True
    plant = to_plant_station(st)
    if plant == "prep":
        return False
    return plant in PLANT_STATIONS


def is_repair_station(station: str) -> bool:
    return to_plant_station(station) in ("repair", "repair_qa")


def station_read_aliases(station: str) -> list[str]:
    """查已扫 / 卡控：本厂码 + 历史 W/旧别名（过渡双读）。"""
    plant = to_plant_station(station)
    if not plant:
        return []
    hist = _PLANT_HISTORY.get(plant, (plant,))
    out: set[str] = set()
    for a in hist:
        if not a:
            continue
        out.add(a)
        out.add(a.lower())
        out.add(a.upper())
    out.add(plant)
    return sorted(out)


def same_plant_station(a: str, b: str) -> bool:
    pa, pb = to_plant_station(a), to_plant_station(b)
    return bool(pa and pb and pa == pb)


def normalize_route_steps_to_plant(route: dict | None) -> dict | None:
    """把 route_steps / eng_process JSON 里的 route_no 归一成本厂码。"""
    if not route or not isinstance(route, dict):
        return route
    steps = route.get("steps")
    if not isinstance(steps, list):
        return route
    new_steps: list[dict] = []
    seen: set[str] = set()
    for s in steps:
        if not isinstance(s, dict):
            continue
        raw = str(s.get("route_no") or "").strip()
        plant = to_plant_station(raw)
        if not plant or plant in seen:
            continue
        seen.add(plant)
        item = dict(s)
        item["route_no"] = plant
        raw_name = str(item.get("route_name") or "").strip()
        if not raw_name or raw_name.upper().startswith("W") or plant in PLANT_STATION_LABELS:
            # 本厂站一律用现行中文名（含旧文案纠偏）
            item["route_name"] = plant_label(plant)
        else:
            item["route_name"] = display_station_label(raw_name)
        new_steps.append(item)
    # 保持 seq
    for i, s in enumerate(new_steps, start=1):
        s["seq"] = i
    out = dict(route)
    out["steps"] = new_steps
    out["station_scheme"] = "plant"
    return out


def migrate_station_value(station: str) -> str:
    """历史行 station 字段迁移用。"""
    return to_plant_station(station) or (station or "").strip()


def plant_stations_for_majors(route_nos: Iterable[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in route_nos:
        p = to_plant_station(str(raw))
        if p and p not in seen:
            seen.add(p)
            out.append(p)
    return out


def plant_route_dict(station: str) -> dict[str, str] | None:
    """本厂站一条目录行（供 list/find_route 统一形状）。"""
    plant = to_plant_station(station)
    if plant not in PLANT_STATIONS:
        return None
    typ = PLANT_STATION_TYPES.get(plant, "")
    name = PLANT_STATION_LABELS[plant]
    test_plants = {
        "ict",
        "burn",
        "ate",
        "assy_fct",
        "smt",
        "spi",
        "pre_oven",
        "post_oven",
        "qa",
    }
    bind_plants = {"smt_bind", "plugin_bind", "post_solder_bind", "assy"}
    return {
        "route_no": plant,
        "route_name": name,
        "type": typ,
        "type_label": _TYPE_LABEL.get(typ, typ or "其他"),
        "label": f"{plant} · {name}",
        "repair": "1" if plant in ("repair", "repair_qa") else "0",
        "test": "1" if plant in test_plants else "0",
        "smt_bind": "1" if plant in bind_plants else "0",
        "station_scheme": "plant",
    }


def list_plant_process_routes(*, type_code: str = "", q: str = "") -> list[dict[str, str]]:
    """工序主数据对外清单：只出本厂站码。"""
    type_code = (type_code or "").strip().upper()
    q = (q or "").strip().lower()
    items: list[dict[str, str]] = []
    for code in PLANT_CATALOG_ORDER:
        row = plant_route_dict(code)
        if not row:
            continue
        if type_code and (row.get("type") or "").upper() != type_code:
            continue
        if q and q not in row["route_no"].lower() and q not in row["route_name"].lower():
            continue
        items.append(row)
    return items


def find_plant_route(route_no: str) -> dict[str, str] | None:
    """任意入参（含旧 W）→ 本厂目录行；无法映射则 None。"""
    return plant_route_dict(route_no)
