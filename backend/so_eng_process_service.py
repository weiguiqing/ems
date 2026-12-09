"""销售订单工程工序确认 — 以本厂工序码为唯一路线。

eng_process_json 存与加工单 route_steps 同构的本厂路线；
旧版 boolean / 智硕 W 勾选读入时自动映射到本厂码。
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from models import ErpSalesOrder, ErpSalesOrderLine, ProductionOrder
from mrs_route_exec import dumps_route_steps, enabled_steps, normalize_station_code
from plant_station import (
    PLANT_ROUTE_ORDER,
    PLANT_STATION_LABELS,
    normalize_route_steps_to_plant,
    to_plant_station,
)
from process_route_service import default_steps, save_route

# 旧工程勾选 → 本厂站（可一对多）
_LEGACY_TO_MRS: dict[str, tuple[str, ...]] = {
    "prep": ("prep",),
    "smt": ("smt",),
    "pre_oven_aoi": ("pre_oven",),
    "post_oven": ("post_oven",),
    "insert": ("plugin",),
    "post_solder": ("post_solder",),
    "post_oven_label": ("plugin", "post_solder"),
    "test": ("ict",),
    "burn": ("burn",),
    "ate": ("ate",),
    "assy": ("assy",),
    "assy_fct": ("assy_fct",),
    "packing": ("packing",),
}

# 本厂站 / 历史 W → 旧 boolean（给扫码旧闸门 / 机型工艺对照兼容）
_MRS_TO_LEGACY: dict[str, str] = {
    "prep": "prep",
    "smt": "smt",
    "smt_bind": "smt",
    "plugin": "insert",
    "pre_oven": "pre_oven_aoi",
    "post_oven": "post_oven",
    "post_solder": "post_solder",
    "ict": "test",
    "burn": "burn",
    "ate": "ate",
    "coating": "conformal",
    "assy": "assy",
    "assy_fct": "assy_fct",
    "packing": "packing",
    # 历史 W（读旧 JSON）
    "W01": "prep",
    "W04": "smt",
    "W05": "pre_oven_aoi",
    "W07": "smt",
    "W10": "insert",
    "W13": "test",
    "W14": "post_solder",
    "W15": "burn",
    "W16": "ate",
    "W17": "conformal",
    "W21": "assy",
    "W24": "assy_fct",
    "W28": "packing",
    "W42": "pre_oven_aoi",
    "W44": "post_solder",
}


# 工程/下单勾选清单：本厂工序（顺序、名称对齐全链路）
# SMT AOI 仍是一站闸门；T/B 为面别子选项（smt_faces），不进 route 站序列。
# 顺序：SMT AOI → 成型 → 插件…
ORDER_PROCESS_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "key": "smt",
        "label": "SMT AOI",
        "route_no": "smt",
        "type": "SMT",
        "type_label": "工序产出",
        "default_on": True,
        "has_faces": True,
    },
    {"key": "prep", "label": "成型", "route_no": "prep", "type": "SMT", "type_label": "工序产出", "default_on": True},
    {"key": "plugin", "label": "插件", "route_no": "plugin", "type": "DIP", "type_label": "工序产出", "default_on": True},
    {"key": "pre_oven", "label": "插件AOI", "route_no": "pre_oven", "type": "DIP", "type_label": "工序产出", "default_on": False},
    {"key": "post_oven", "label": "炉后AOI", "route_no": "post_oven", "type": "DIP", "type_label": "工序产出", "default_on": False},
    {"key": "post_solder", "label": "后焊", "route_no": "post_solder", "type": "DIP", "type_label": "工序产出", "default_on": False},
    {"key": "ict", "label": "ICT", "route_no": "ict", "type": "ATE", "type_label": "工序产出", "default_on": True},
    {"key": "burn", "label": "烧录", "route_no": "burn", "type": "ATE", "type_label": "工序产出", "default_on": False},
    {"key": "ate", "label": "ATE", "route_no": "ate", "type": "ATE", "type_label": "工序产出", "default_on": False},
    {"key": "coating", "label": "涂覆", "route_no": "coating", "type": "TF", "type_label": "工序产出", "default_on": False},
    {"key": "assy", "label": "组装", "route_no": "assy", "type": "ZZ", "type_label": "工序产出", "default_on": False},
    {"key": "assy_fct", "label": "整测", "route_no": "assy_fct", "type": "ZZ", "type_label": "工序产出", "default_on": False},
    {"key": "packing", "label": "包装", "route_no": "packing", "type": "BZ", "type_label": "工序产出", "default_on": True},
)
_DEFAULT_ON_ROUTE_NOS = tuple(str(d["route_no"]) for d in ORDER_PROCESS_CATALOG if d.get("default_on"))

# 勾选入参里的面别键（勿当 route_no 写入）
_SMT_FACE_STEP_KEYS = frozenset({"smt_face_t", "smt_face_b", "smt_faces"})
_DEFAULT_SMT_FACES: tuple[str, ...] = ("T", "B")

# 组装 / 插件 / 后焊：工程可强制「单码」或「绑料」过站（落库 scan_modes）
_SCAN_MODE_STATIONS = frozenset({"assy", "plugin", "post_solder"})
_VALID_SCAN_MODES = frozenset({"single", "bind"})
_SCAN_MODE_SUFFIX = "_scan_mode"


def scan_mode_step_key(station: str) -> str:
    return f"{station}{_SCAN_MODE_SUFFIX}"


def is_scan_mode_step_key(key: str) -> bool:
    return str(key or "").strip().endswith(_SCAN_MODE_SUFFIX)


def normalize_scan_mode(raw: Any) -> str:
    m = str(raw or "").strip().lower()
    return m if m in _VALID_SCAN_MODES else ""


def extract_scan_modes_from_steps(steps: dict | None) -> dict[str, str]:
    """从工序勾选入参抽 scan_modes；仅保留已勾站。"""
    raw = steps if isinstance(steps, dict) else {}
    out: dict[str, str] = {}
    for st in _SCAN_MODE_STATIONS:
        if not raw.get(st):
            continue
        mode = normalize_scan_mode(raw.get(scan_mode_step_key(st)))
        out[st] = mode or "single"
    return out


def loads_line_scan_modes(raw: str | None) -> dict[str, str] | None:
    """读行 scan_modes。None=旧单未配置（过站可自由切）；dict=工程已设定。"""
    text = (raw or "").strip()
    if not text.startswith("{"):
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or "scan_modes" not in data:
        return None
    modes_raw = data.get("scan_modes")
    if not isinstance(modes_raw, dict):
        return {}
    out: dict[str, str] = {}
    for k, v in modes_raw.items():
        plant = to_plant_station(str(k)) or str(k).strip().lower()
        mode = normalize_scan_mode(v)
        if plant in _SCAN_MODE_STATIONS and mode:
            out[plant] = mode
    return out


def process_steps_payload_from_raw(raw: str | None) -> dict[str, Any]:
    """细站勾选 + 可选 *_scan_mode（工程 UI / 快照用）。"""
    plants = loads_explicit_line_plants(raw) or loads_line_plants(raw)
    steps: dict[str, Any] = process_steps_from_plants(plants)
    modes = loads_line_scan_modes(raw)
    if modes is None:
        return steps
    for st in _SCAN_MODE_STATIONS:
        if steps.get(st):
            steps[scan_mode_step_key(st)] = modes.get(st) or "single"
    return steps


def required_scan_mode_from_raw(raw: str | None, station: str) -> str | None:
    """过站强制模式：single/bind；None=未配置（自由切换）。"""
    plant = to_plant_station(str(station or "")) or str(station or "").strip().lower()
    if plant.endswith("_bind"):
        plant = plant[: -len("_bind")] or plant
    if plant not in _SCAN_MODE_STATIONS:
        return None
    modes = loads_line_scan_modes(raw)
    if modes is None:
        return None
    mode = modes.get(plant)
    if mode in _VALID_SCAN_MODES:
        return mode
    plants = loads_explicit_line_plants(raw) or loads_line_plants(raw)
    if plant in plants:
        return "single"
    return None


def normalize_smt_faces(raw: Any) -> list[str]:
    """面别归一：仅 T/B，保序去重；非法则空。"""
    items: list[Any]
    if raw is None:
        return []
    if isinstance(raw, str):
        s = raw.strip().upper().replace("＋", "+").replace("，", ",")
        if not s:
            return []
        if s in ("TB", "BT", "T+B", "B+T", "BOTH", "ALL", "双面"):
            return ["T", "B"]
        items = [x.strip() for x in s.replace("+", ",").split(",") if x.strip()]
    elif isinstance(raw, (list, tuple, set)):
        items = list(raw)
    else:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for it in items:
        f = str(it or "").strip().upper()
        if f in ("TOP", "正面", "A"):
            f = "T"
        elif f in ("BOTTOM", "背面", "BOT"):
            f = "B"
        if f not in ("T", "B") or f in seen:
            continue
        seen.add(f)
        out.append(f)
    return out


def format_smt_process_label(faces: list[str] | None) -> str:
    """摘要展示：SMT AOI（T+B）/ SMT AOI-T / SMT AOI-B。"""
    fs = normalize_smt_faces(faces)
    if set(fs) == {"T", "B"}:
        return "SMT AOI（T+B）"
    if fs == ["T"]:
        return "SMT AOI-T"
    if fs == ["B"]:
        return "SMT AOI-B"
    return "SMT AOI"


def extract_smt_faces_from_steps(steps: dict | None) -> list[str] | None:
    """从勾选入参抽面别。

    返回 None = 入参未声明面别（旧客户端 / 未传）→ 勾了 SMT 时默认 T+B。
    返回 [] = 显式两边都关（校验层应拦）。
    """
    raw = steps if isinstance(steps, dict) else {}
    if "smt_faces" in raw:
        return normalize_smt_faces(raw.get("smt_faces"))
    has_t_key = "smt_face_t" in raw
    has_b_key = "smt_face_b" in raw
    if not has_t_key and not has_b_key:
        return None
    out: list[str] = []
    if raw.get("smt_face_t"):
        out.append("T")
    if raw.get("smt_face_b"):
        out.append("B")
    return out


def strip_smt_face_keys(steps: dict | None) -> dict[str, Any]:
    """去掉面别键，避免误写成 route 站。"""
    raw = steps if isinstance(steps, dict) else {}
    return {k: v for k, v in raw.items() if str(k) not in _SMT_FACE_STEP_KEYS}


def smt_enabled_in_mrs(route: dict[str, Any] | None) -> bool:
    for s in enabled_steps(route):
        plant = to_plant_station(str(s.get("route_no") or ""))
        if plant == "smt":
            return True
    return False


def smt_faces_from_mrs(route: dict[str, Any] | None) -> list[str]:
    """读路线面别。

    - 未勾 SMT → []
    - 已写 smt_faces（含空列表）→ 原样；空 = 不选手动面别（机台计双面），UI 两面都灰
    - 旧单无字段 → 默认 T+B（兼容）
    """
    if not isinstance(route, dict):
        return []
    if not smt_enabled_in_mrs(route):
        return []
    if "smt_faces" in route:
        return normalize_smt_faces(route.get("smt_faces"))
    return list(_DEFAULT_SMT_FACES)


def attach_smt_faces(
    mrs: dict[str, Any] | None,
    faces: list[str] | None,
    *,
    require_when_smt: bool = False,
) -> dict[str, Any]:
    """把面别写入 MRS；未勾 SMT 则清除。

    现场 SMT AOI 以机台自动计数为主（正规板码后焊才贴），工程勾选 SMT 不强制选手动 T/B。
    - faces is None（旧客户端未传）→ 默认 T+B
    - faces == []（显式两边都关）→ 存空列表，UI 保持不勾；机台仍按双面计数
    require_when_smt 保留兼容，不再抛错。
    """
    route = dict(mrs or {"version": 1, "source": "so_eng", "steps": []})
    if not smt_enabled_in_mrs(route):
        route.pop("smt_faces", None)
        return route
    _ = require_when_smt
    if faces is None:
        route["smt_faces"] = list(_DEFAULT_SMT_FACES)
    else:
        # 显式空列表必须保留，不能再填成 T+B（否则保存后界面又两面全蓝）
        route["smt_faces"] = normalize_smt_faces(faces)
    return route

# 商务录单大工序 → 本厂工序产出
# SMT / 成型分开：勾选成型不得再自动带上 SMT AOI
# 大工序仅作订单摘要/展示；扫码真理是行上细站 plants（见 parse_so_line_mrs_route）。
# 禁止再靠改 route_nos「收窄/放宽」去修产线卡控。
# 大工序顺序/细站对齐工艺表：SMT→成型→DIP→ATE→涂覆→包装→成品组装
MAJOR_PROCESS_DEFS: tuple[dict[str, Any], ...] = (
    {
        "code": "SMT",
        "label": "SMT",
        "route_nos": ("smt_load", "spi", "smt_bind", "smt"),
        "source": "smt",
    },
    {"code": "PREP", "label": "成型", "route_nos": ("prep",), "source": "smt"},
    {
        "code": "DIP",
        "label": "DIP",
        "route_nos": (
            "dip_load",
            "plugin",
            "plugin_bind",
            "pre_oven",
            "post_oven",
            "ict",
            "post_solder",
            "post_solder_bind",
        ),
        "source": "wave",
    },
    # 保留 ICT 大类兼容旧单；细站仍可由 DIP 勾选
    {"code": "ICT", "label": "ICT测试", "route_nos": ("ict",), "source": "test"},
    {"code": "ATE", "label": "ATE测试", "route_nos": ("burn", "ate"), "source": "test"},
    {
        "code": "CONFORMAL",
        "label": "涂覆",
        "route_nos": ("coating_load", "coating_pre", "coating_post", "coating"),
        "source": "",
    },
    {
        "code": "PACK",
        "label": "包装",
        "route_nos": ("qa", "packing", "pallet_pack"),
        "source": "",
    },
    {
        "code": "ASSY",
        "label": "成品组装",
        "route_nos": ("assy", "assy_aging", "assy_pack", "assy_pallet"),
        "source": "",
    },
    {"code": "FCT", "label": "组装ATE测试", "route_nos": ("assy_fct",), "source": "test"},
)
_MAJOR_BY_CODE = {str(d["code"]): d for d in MAJOR_PROCESS_DEFS}


def major_process_options() -> list[dict[str, Any]]:
    """商务录单：大工序列表（有序）。"""
    return [{"code": d["code"], "label": d["label"]} for d in MAJOR_PROCESS_DEFS]


def normalize_major_processes(raw: Any) -> list[str]:
    """归一大工序码列表，保持 MAJOR_PROCESS_DEFS 顺序去重。"""
    codes: list[str] = []
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return []
        if s.startswith("["):
            try:
                raw = json.loads(s)
            except json.JSONDecodeError:
                raw = [x.strip() for x in s.replace("，", ",").split(",") if x.strip()]
        else:
            raw = [x.strip() for x in s.replace("→", ",").replace("-", ",").replace("，", ",").split(",") if x.strip()]
    if not isinstance(raw, (list, tuple)):
        return []
    seen: set[str] = set()
    label_to_code = {str(d["label"]): str(d["code"]) for d in MAJOR_PROCESS_DEFS}
    for item in raw:
        if item is None:
            continue
        key = str(item).strip()
        if not key:
            continue
        code = key.upper() if key.upper() in _MAJOR_BY_CODE else label_to_code.get(key, "")
        if not code and key in _MAJOR_BY_CODE:
            code = key
        if not code or code in seen:
            continue
        seen.add(code)
        codes.append(code)
    # 每款必有包装：有勾选其它大工序时自动带上 PACK
    if codes and "PACK" not in seen:
        codes.append("PACK")
        seen.add("PACK")
    # 按主数据顺序输出
    order = {str(d["code"]): i for i, d in enumerate(MAJOR_PROCESS_DEFS)}
    codes.sort(key=lambda c: order.get(c, 999))
    return codes


def plants_from_majors(codes: list[str] | None, *, legacy_smt_bundle: bool = True) -> set[str]:
    """大工序码 → 本厂站集合。

    legacy_smt_bundle：旧数据 SMT 曾捆绑成型；仅当 majors 里有 SMT、无 PREP、且无细站快照时补 prep。
    """
    codes_n = normalize_major_processes(codes or [])
    out: set[str] = set()
    for code in codes_n:
        d = _MAJOR_BY_CODE.get(code)
        if not d:
            continue
        for r in d.get("route_nos") or ():
            plant = to_plant_station(str(r)) or str(r).strip().lower()
            if plant:
                out.add(plant)
    if legacy_smt_bundle and "SMT" in codes_n and "PREP" not in codes_n:
        out.add("prep")
    return out


def majors_from_plants(plants: set[str] | list[str] | None) -> list[str]:
    """本厂站集合 → 大工序码（有任一站命中即纳入）。"""
    on = {to_plant_station(str(p)) or str(p).strip().lower() for p in (plants or []) if str(p or "").strip()}
    on = {p for p in on if p}
    kept: list[str] = []
    for d in MAJOR_PROCESS_DEFS:
        routes = [
            to_plant_station(str(r)) or str(r).strip().lower()
            for r in (d.get("route_nos") or ())
        ]
        if any(r and r in on for r in routes):
            kept.append(str(d["code"]))
    return normalize_major_processes(kept)


def majors_from_process_steps(steps: dict | None) -> list[str]:
    """工程勾选细站 dict → 该行大工序。"""
    raw = steps if isinstance(steps, dict) else {}
    plants: set[str] = set()
    for k, v in raw.items():
        if not v:
            continue
        key = str(k).strip()
        if not key or key in _SMT_FACE_STEP_KEYS or is_scan_mode_step_key(key):
            continue
        plant = to_plant_station(key) or normalize_station_code(key).lower()
        if plant:
            plants.add(plant)
    return majors_from_plants(plants)


def process_steps_from_plants(plants: set[str] | list[str] | None) -> dict[str, bool]:
    """本厂站集合 → 工程细站勾选态（目录内站）。"""
    on = {
        to_plant_station(str(p)) or str(p).strip().lower()
        for p in (plants or [])
        if str(p or "").strip()
    }
    on = {p for p in on if p}
    out: dict[str, bool] = {}
    for d in ORDER_PROCESS_CATALOG:
        key = str(d.get("key") or "")
        route = to_plant_station(str(d.get("route_no") or "")) or str(d.get("route_no") or "").strip().lower()
        if not key:
            continue
        out[key] = bool(route and route in on)
    return out


def process_steps_from_majors(codes: list[str] | None) -> dict[str, bool]:
    """行大工序 → 工程细站勾选态（目录内站）。"""
    return process_steps_from_plants(plants_from_majors(codes))


def plants_from_process_steps(steps: dict | None) -> set[str]:
    raw = steps if isinstance(steps, dict) else {}
    plants: set[str] = set()
    for k, v in raw.items():
        if not v:
            continue
        key = str(k).strip()
        if not key or key in _SMT_FACE_STEP_KEYS or is_scan_mode_step_key(key):
            continue
        plant = to_plant_station(key) or normalize_station_code(key).lower()
        if plant:
            plants.add(plant)
    return plants


def apply_line_process_steps(
    db: Session,
    so_id: int,
    line_process_steps: dict[str, dict] | None,
) -> None:
    """按销售行写入工序：细站 plants 为扫码真理，majors 仅摘要。"""
    raw = line_process_steps if isinstance(line_process_steps, dict) else {}
    if not raw:
        return
    lines = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id == int(so_id))
        .all()
    )
    by_id = {int(ln.id): ln for ln in lines if ln.id}
    for key, steps in raw.items():
        try:
            lid = int(key)
        except (TypeError, ValueError):
            continue
        ln = by_id.get(lid)
        if not ln:
            continue
        if not isinstance(steps, dict):
            continue
        plants = plants_from_process_steps(steps)
        majors = majors_from_plants(plants)
        modes = extract_scan_modes_from_steps(steps)
        ln.major_process_json = dumps_line_process_payload(majors, plants, scan_modes=modes)
    db.flush()


def update_so_line_processes(
    db: Session,
    so_id: int,
    line_process_steps: dict[str, dict] | None,
    *,
    user: str = "",
) -> dict[str, Any]:
    """按料号更新工序；扫码按该料号加工单路线，不再写整单并集。"""
    from sales_service import (
        _parse_confirm_snapshot,
        get_sales_order,
        sales_order_to_dict,
        save_eng_confirm_snapshot,
    )

    so, lines = get_sales_order(db, so_id)
    st = (so.status or "").strip()
    if st in ("void", "closed", "done"):
        raise ValueError("已作废/关闭/完成的订单不可再改工序")
    raw = line_process_steps if isinstance(line_process_steps, dict) else {}
    if not raw:
        raise ValueError("请至少提交一行工序")
    by_id = {int(ln.id): ln for ln in lines if ln.id}
    missing_proc: list[str] = []
    touched_ids: set[int] = set()
    for key, steps in raw.items():
        try:
            lid = int(key)
        except (TypeError, ValueError):
            continue
        ln = by_id.get(lid)
        if not ln:
            raise ValueError(f"明细行不存在：{key}")
        if not isinstance(steps, dict) or not majors_from_process_steps(steps):
            code = (ln.material_code or ln.material_name or str(lid)).strip() or str(lid)
            missing_proc.append(code)
        else:
            touched_ids.add(lid)
    if missing_proc:
        raise ValueError("每行至少勾选一道工序：" + "、".join(missing_proc[:8]))

    apply_line_process_steps(db, so_id, raw)
    so, lines = get_sales_order(db, so_id)
    full_map: dict[str, dict] = {}
    for ln in lines:
        if not ln.id:
            continue
        full_map[str(int(ln.id))] = process_steps_payload_from_raw(
            getattr(ln, "major_process_json", "") or ""
        )
    so._eng_line_process_steps = full_map  # type: ignore[attr-defined]

    # 扫码真理：只把改过的料号写到对应加工单，绝不并集写回整单 eng_process_json
    if touched_ids:
        sync_mo_routes_from_so_lines(db, so_id, line_ids=touched_ids)

    snap = _parse_confirm_snapshot(getattr(so, "eng_confirm_snapshot_json", "") or "")
    if snap:
        save_eng_confirm_snapshot(so, lines, user=user, merge_previous=True)
    else:
        so._eng_line_process_steps = full_map  # type: ignore[attr-defined]

    db.flush()
    so, lines = get_sales_order(db, so_id)
    data = sales_order_to_dict(so, lines, db=db)
    data["line_process_steps"] = full_map
    return data


def plant_labels_ordered(plants: set[str] | list[str] | None) -> list[str]:
    """细站集合 → 按本厂序的中文名（展示用）。"""
    on = {
        to_plant_station(str(p)) or str(p).strip().lower()
        for p in (plants or [])
        if str(p or "").strip()
    }
    on = {p for p in on if p}
    ordered: list[str] = []
    for no in PLANT_ROUTE_ORDER:
        if no in on:
            ordered.append(no)
            on.discard(no)
    ordered.extend(sorted(on))
    return [PLANT_STATION_LABELS.get(p, p) for p in ordered]


def so_line_process_summaries(lines: list[ErpSalesOrderLine]) -> list[dict[str, Any]]:
    """流程链/订单进度用：展示与勾选都以细站为准；majors 仅兼容旧字段。"""
    label_map = {o["code"]: o["label"] for o in major_process_options()}
    out: list[dict[str, Any]] = []
    for ln in lines:
        if not ln.id:
            continue
        raw = getattr(ln, "major_process_json", "") or ""
        plants = loads_explicit_line_plants(raw) or loads_line_plants(raw)
        majors = majors_from_plants(plants) if plants else loads_major_processes(raw)
        out.append(
            {
                "id": int(ln.id),
                "material_code": (ln.material_code or "").strip(),
                "material_name": (ln.material_name or "").strip(),
                "major_processes": majors,
                "major_process_labels": [label_map.get(c, c) for c in majors],
                "plant_labels": plant_labels_ordered(plants),
                "process_steps": process_steps_payload_from_raw(raw),
            }
        )
    return out


def dumps_major_processes(codes: list[str] | None) -> str:
    cleaned = normalize_major_processes(codes or [])
    return json.dumps(cleaned, ensure_ascii=False) if cleaned else ""


def dumps_line_process_payload(
    codes: list[str] | None,
    plants: set[str] | list[str] | None = None,
    scan_modes: dict[str, str] | None = None,
) -> str:
    """行工序落库：majors + 细站 plants（扫码/勾选以 plants 为准，避免 SMT 捆绑成型）。"""
    majors = normalize_major_processes(codes or [])
    plant_list: list[str] = []
    seen: set[str] = set()
    for p in plants or []:
        plant = to_plant_station(str(p)) or str(p).strip().lower()
        if not plant or plant in seen:
            continue
        seen.add(plant)
        plant_list.append(plant)
    if not majors and not plant_list:
        return ""
    if not plant_list:
        return dumps_major_processes(majors)
    payload: dict[str, Any] = {"v": 2, "majors": majors, "plants": plant_list}
    modes_out: dict[str, str] = {}
    for st, mode in (scan_modes or {}).items():
        plant = to_plant_station(str(st)) or str(st).strip().lower()
        m = normalize_scan_mode(mode)
        if plant in _SCAN_MODE_STATIONS and plant in seen and m:
            modes_out[plant] = m
    # 已勾可选站时始终落 scan_modes，过站可强制；未勾则不写该站
    for st in _SCAN_MODE_STATIONS:
        if st in seen and st not in modes_out:
            modes_out[st] = "single"
    if modes_out:
        payload["scan_modes"] = modes_out
    return json.dumps(payload, ensure_ascii=False)


def loads_major_processes(raw: str | None) -> list[str]:
    text = (raw or "").strip()
    if not text:
        return []
    if text.startswith("{"):
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return normalize_major_processes(text)
        if isinstance(data, dict):
            return normalize_major_processes(data.get("majors") or [])
    return normalize_major_processes(text)


def loads_explicit_line_plants(raw: str | None) -> set[str]:
    """只读行上已落库的细站 plants；没有就不推断（扫码用，禁止大工序展开）。"""
    text = (raw or "").strip()
    if not text.startswith("{"):
        return set()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return set()
    if not isinstance(data, dict) or not isinstance(data.get("plants"), list):
        return set()
    out: set[str] = set()
    for p in data.get("plants") or []:
        plant = to_plant_station(str(p)) or str(p).strip().lower()
        if plant:
            out.add(plant)
    return out


def loads_line_plants(raw: str | None) -> set[str]:
    """读行细站：优先 v2 plants；无细站时才用大工序映射（仅展示/旧单兼容，扫码勿走此回退）。"""
    explicit = loads_explicit_line_plants(raw)
    if explicit:
        return explicit
    text = (raw or "").strip()
    if not text:
        return set()
    if text.startswith("{"):
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict):
            return plants_from_majors(data.get("majors") or [], legacy_smt_bundle=False)
    return plants_from_majors(loads_major_processes(text), legacy_smt_bundle=True)


def major_processes_to_process_steps(codes: list[str] | None) -> dict[str, bool]:
    """大工序 → 本厂过站勾选态（prep/smt/packing…）。"""
    steps: dict[str, bool] = {}
    for code in normalize_major_processes(codes or []):
        d = _MAJOR_BY_CODE.get(code)
        if not d:
            continue
        for no in d.get("route_nos") or ():
            plant = to_plant_station(str(no)) or str(no).strip().lower()
            if plant:
                steps[plant] = True
    return steps


def union_major_processes_to_steps(lines_majors: list[list[str] | None]) -> dict[str, bool]:
    """多型号大工序并集 → 本单过站勾选（仅兼容旧展示/录单；扫码不再用）。"""
    merged: dict[str, bool] = {}
    for majors in lines_majors:
        for k, v in major_processes_to_process_steps(majors).items():
            if v:
                merged[k] = True
    return merged


def mrs_from_major_processes(
    codes: list[str] | None,
    *,
    source: str = "so_line",
) -> Optional[dict[str, Any]]:
    """单料号大工序 → 本厂扫码路线（含 catalog_pack 标记）。"""
    enabled = major_processes_to_process_steps(codes)
    if not enabled:
        return None
    mrs = mrs_from_enabled_map(enabled, source=source)
    flags = dict(mrs.get("special_flags") or {}) if isinstance(mrs.get("special_flags"), dict) else {}
    flags["catalog_pack"] = True
    mrs["special_flags"] = flags
    mrs = ensure_dip_plugin_scan_in_mrs(mrs) or mrs
    mrs = attach_smt_faces(mrs, None, require_when_smt=False)
    return mrs


def parse_so_line_mrs_route(line: ErpSalesOrderLine | None) -> Optional[dict[str, Any]]:
    """销售明细行工序 → 扫码路线：只认本料号细站 plants，绝不用大工序展开卡扫码。"""
    if line is None:
        return None
    raw = getattr(line, "major_process_json", None) or ""
    plants = loads_explicit_line_plants(raw)
    if not plants:
        return None
    enabled = {p: True for p in plants}
    mrs = mrs_from_enabled_map(enabled, source="so_line")
    flags = dict(mrs.get("special_flags") or {}) if isinstance(mrs.get("special_flags"), dict) else {}
    flags["catalog_pack"] = True
    mrs["special_flags"] = flags
    mrs = ensure_dip_plugin_scan_in_mrs(mrs) or mrs
    mrs = attach_smt_faces(mrs, None, require_when_smt=False)
    return mrs if enabled_steps(mrs) else None


def find_so_line_for_material(
    db: Session,
    so_id: int,
    material_code: str,
) -> Optional[ErpSalesOrderLine]:
    """按料号对齐销售明细（先精确再归一）。"""
    from engineering_service import normalize_code

    mc = (material_code or "").strip()
    if not so_id or not mc:
        return None
    hit = (
        db.query(ErpSalesOrderLine)
        .filter(
            ErpSalesOrderLine.so_id == int(so_id),
            ErpSalesOrderLine.material_code == mc,
        )
        .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
        .first()
    )
    if hit:
        return hit
    mc_n = normalize_code(mc)
    if not mc_n:
        return None
    for ln in (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id == int(so_id))
        .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
        .all()
    ):
        if normalize_code((ln.material_code or "").strip()) == mc_n:
            return ln
    return None


def parse_so_mrs_route_for_material(
    db: Session,
    so: ErpSalesOrder,
    material_code: str = "",
) -> Optional[dict[str, Any]]:
    """本料号取路：优先该料号行工序。

    多料号订单禁止回退整单 eng_process_json（那是确认快照并集，不是过站真理）。
    仅单明细 / 无料号上下文时才回退整单 JSON（旧单兼容）。
    """
    mc = (material_code or "").strip()
    so_id = int(getattr(so, "id", 0) or 0)
    line_count = 0
    if so_id:
        try:
            line_count = (
                db.query(ErpSalesOrderLine)
                .filter(ErpSalesOrderLine.so_id == so_id)
                .count()
            )
        except Exception:
            line_count = 0

    if mc and so_id:
        line = find_so_line_for_material(db, so_id, mc)
        mrs = parse_so_line_mrs_route(line)
        if mrs and enabled_steps(mrs):
            return mrs
        # 多料号：本料号未定工序 → 不回落整单并集
        if line_count > 1:
            return None

    if line_count > 1 and mc:
        return None
    return parse_so_mrs_route(so)


def sync_mo_routes_from_so_lines(
    db: Session,
    so_id: int,
    *,
    line_ids: set[int] | None = None,
    material_codes: set[str] | None = None,
) -> int:
    """把销售行工序写到对应在制加工单（按料号对齐，不写并集）。"""
    from engineering_service import normalize_code

    lines = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id == int(so_id))
        .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
        .all()
    )
    by_norm: dict[str, ErpSalesOrderLine] = {}
    by_raw: dict[str, ErpSalesOrderLine] = {}
    for ln in lines:
        if line_ids is not None and int(ln.id or 0) not in line_ids:
            continue
        code = (ln.material_code or "").strip()
        if material_codes is not None:
            want = {(c or "").strip() for c in material_codes}
            want_n = {normalize_code(c) for c in want if c}
            if code not in want and normalize_code(code) not in want_n:
                continue
        if code:
            by_raw[code] = ln
            by_norm[normalize_code(code)] = ln

    mos = (
        db.query(ProductionOrder)
        .filter(
            ProductionOrder.source_so_id == int(so_id),
            ~ProductionOrder.status.in_(("void", "closed", "fg_done")),
        )
        .all()
    )
    n = 0
    for mo in mos:
        mc = (getattr(mo, "material_code", None) or "").strip()
        ln = by_raw.get(mc) or by_norm.get(normalize_code(mc) if mc else "")
        if ln is None and len(lines) == 1 and line_ids is None and material_codes is None:
            ln = lines[0]
        if ln is None:
            continue
        mrs = parse_so_line_mrs_route(ln)
        if not mrs or not enabled_steps(mrs):
            continue
        data = {**mrs, "source": "so_line"}
        mo.route_steps = dumps_route_steps(data)
        mo.updated_at = datetime.utcnow()
        n += 1
    return n


def source_requirements_from_major_processes(codes: list[str] | None) -> dict[str, bool]:
    need_smt = False
    need_wave = False
    need_test = False
    for code in normalize_major_processes(codes or []):
        d = _MAJOR_BY_CODE.get(code)
        if not d:
            continue
        src = str(d.get("source") or "")
        if src == "smt":
            need_smt = True
        elif src == "wave":
            need_wave = True
        elif src == "test":
            need_test = True
    return {
        "material_source": True,
        "stencil_source": need_smt,
        "wave_fixture_source": need_wave,
        "test_fixture_source": need_test,
    }

# 无独立 W 站标记：仅兼容历史 special_flags，不再出现在勾选清单
_FLAG_DEFS: tuple[dict[str, Any], ...] = (
    {"key": "aging", "label": "老化（无独立过站）"},
    {"key": "bga", "label": "BGA（无独立过站）"},
)

# 兼容旧「特殊工艺」键（读历史数据；勾选清单不再展示表外项）
_SPECIAL_PROCESS_DEFS: tuple[dict[str, Any], ...] = (
    {"key": "W17", "label": "涂覆", "route_no": "coating"},
    {"key": "aging", "label": "老化", "route_no": None},
    {"key": "bga", "label": "BGA", "route_no": None},
    {"key": "W15", "label": "烧录", "route_no": "burn"},
    {"key": "W16", "label": "ATE", "route_no": "ate"},
)
_NORMAL_ROUTE_NOS = _DEFAULT_ON_ROUTE_NOS


def _is_repair_route(row: dict[str, Any]) -> bool:
    return str(row.get("repair") or "0").strip().lower() in ("1", "true")


def order_pass_station_defs() -> list[dict[str, Any]]:
    """下单/工程勾选：与全链路工序产出一致。勾选 = 本单必须过。"""
    out: list[dict[str, Any]] = []
    for d in ORDER_PROCESS_CATALOG:
        item = {
                "key": d["key"],
                "label": d["label"],
            "route_no": d["route_no"],
            "type": d.get("type") or "",
            "type_label": d.get("type_label") or "",
            "kind": "station",
            "default_on": bool(d.get("default_on")),
        }
        if d.get("has_faces"):
            item["has_faces"] = True
            item["face_keys"] = ["smt_face_t", "smt_face_b"]
        out.append(item)
    return out


def process_step_defs() -> list[dict[str, Any]]:
    """工程勾选 = 全链路工序产出同一套站。"""
    return [
        {
            "key": d["key"],
            "label": d["label"],
            "type_label": d.get("type_label") or "",
            "kind": d.get("kind") or "station",
            **({"has_faces": True, "face_keys": d.get("face_keys")} if d.get("has_faces") else {}),
        }
        for d in order_pass_station_defs()
    ]


def order_process_options() -> dict[str, Any]:
    """新建/编辑销售单：与全链路工序产出同一张清单。"""
    stations = order_pass_station_defs()
    # 旧前端仍读 normal/special；新前端用 stations
    normal = [s for s in stations if s.get("default_on")]
    special = [
        s
        for s in stations
        if s.get("key")
        in ("burn", "ate", "coating", "assy", "assy_fct", "packing", "pre_oven", "post_oven", "post_solder")
    ]
    return {"stations": stations, "normal": normal, "special": special}


def default_order_process_steps() -> dict[str, bool]:
    """脚本/导入兜底：默认勾选主链过站。"""
    return {no: True for no in _DEFAULT_ON_ROUTE_NOS}


_TEST_ROUTE_NOS = frozenset({"ict", "ate", "assy_fct", "W13", "W16", "W24"})
_SMT_ROUTE_NOS = frozenset({"prep", "smt", "smt_bind", "W01", "W04", "W07", "W02", "W03", "W05", "W06", "W30", "W31", "W34", "W35"})
_LEGACY_SOURCE_HINTS: dict[str, str] = {
    "smt": "smt",
    "pre_oven_aoi": "smt",
    "insert": "wave",
    "post_solder": "wave",
    "test": "test",
    "burn": "test",
    "assy_fct": "test",
}


def source_requirements_from_process_steps(steps: dict | None) -> dict[str, bool]:
    """按工序勾选决定来源必填：SMT→钢网，DIP(非测试)→波峰治具，测试站→测试治具；物料始终建议必填。"""
    defs = {str(d["key"]): d for d in order_pass_station_defs()}
    need_smt = False
    need_wave = False
    need_test = False
    raw = steps if isinstance(steps, dict) else {}
    for k, v in raw.items():
        if not v:
            continue
        key = str(k).strip()
        if not key:
            continue
        d = defs.get(key) or defs.get(key.upper())
        if d:
            route_no = to_plant_station(str(d.get("route_no") or "")) or normalize_station_code(
                str(d.get("route_no") or "")
            )
            typ = str(d.get("type") or "").strip().upper()
            label = str(d.get("label") or "")
            is_test = typ == "ATE" or route_no in _TEST_ROUTE_NOS or "测试" in label
            if typ == "SMT" or route_no in _SMT_ROUTE_NOS:
                need_smt = True
            if typ == "DIP" and not is_test:
                need_wave = True
            if is_test:
                need_test = True
            continue
        hint = _LEGACY_SOURCE_HINTS.get(key.lower())
        if hint == "smt":
            need_smt = True
        elif hint == "wave":
            need_wave = True
        elif hint == "test":
            need_test = True
    return {
        "material_source": True,
        "stencil_source": need_smt,
        "wave_fixture_source": need_wave,
        "test_fixture_source": need_test,
    }


def parse_special_flags(so: ErpSalesOrder) -> dict[str, bool]:
    raw = (getattr(so, "eng_process_json", None) or "").strip()
    empty = {d["key"]: False for d in _FLAG_DEFS}
    if not raw:
        return empty
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return empty
    if not isinstance(data, dict):
        return empty
    flags = data.get("special_flags") or {}
    if not isinstance(flags, dict):
        return empty
    return {d["key"]: bool(flags.get(d["key"])) for d in _FLAG_DEFS}


def order_process_selection(so: ErpSalesOrder) -> dict[str, bool]:
    """前端勾选态：过站清单（含无站标记）。"""
    opts = order_pass_station_defs()
    mrs = parse_so_mrs_route(so)
    on = {
        to_plant_station(str(s.get("route_no") or "")) or normalize_station_code(str(s.get("route_no") or ""))
        for s in enabled_steps(mrs)
    }
    flags = parse_special_flags(so)
    out: dict[str, bool] = {}
    for d in opts:
        key = str(d["key"])
        route_no = to_plant_station(str(d.get("route_no") or "")) or str(d.get("route_no") or "")
        if route_no:
            out[key] = route_no in on
        else:
            out[key] = bool(flags.get(key))
    return out


def apply_so_order_process(
    so: ErpSalesOrder,
    steps: dict | None,
    *,
    required: bool = True,
    confirm: bool = False,
    user: str = "",
) -> None:
    """下单时写入/更新本单必须过站路线（可含无站标记）。

    入参支持：本厂站（prep/smt/packing）、历史 Wxx、大工序映射后的并集。
    """
    from plant_station import PLANT_STATIONS, is_plant_station

    raw = steps if isinstance(steps, dict) else {}
    faces_in = extract_smt_faces_from_steps(raw)
    enabled_plant: dict[str, bool] = {}
    flags: dict[str, bool] = {}

    flag_keys = {str(d["key"]) for d in _FLAG_DEFS}
    special_by_key = {str(d["key"]): d for d in _SPECIAL_PROCESS_DEFS}
    catalog_keys = {str(d["key"]) for d in ORDER_PROCESS_CATALOG}

    for k, v in raw.items():
        if not v:
            continue
        key = str(k).strip()
        if not key or key in _SMT_FACE_STEP_KEYS:
            continue
        ku = key.upper()
        if key in flag_keys or ku.lower() in flag_keys:
            flags[key if key in flag_keys else ku.lower()] = True
            continue
        spec = special_by_key.get(key) or special_by_key.get(ku)
        if spec:
            route_no = spec.get("route_no")
            if route_no:
                plant = to_plant_station(str(route_no)) or str(route_no).strip().lower()
                if plant:
                    enabled_plant[plant] = True
            else:
                flags[spec["key"]] = True
            continue
        # 本厂站 / 清单 key / 历史 Wxx → 统一落本厂站
        plant = to_plant_station(key)
        if plant and (is_plant_station(key) or plant in PLANT_STATIONS or key in catalog_keys):
            enabled_plant[plant] = True
            continue
        if ku.startswith("W") and ku[1:].isdigit():
            plant = to_plant_station(ku)
            if plant:
                enabled_plant[plant] = True
            continue

    if required and not enabled_plant:
        raise ValueError("请至少勾选一道过站工序")

    mrs = mrs_from_enabled_map(enabled_plant, source="so_order") if enabled_plant else {
        "version": 1,
        "source": "so_order",
        "steps": [],
    }
    flags["catalog_pack"] = True
    mrs["special_flags"] = {k: v for k, v in flags.items() if v}
    mrs = ensure_dip_plugin_scan_in_mrs(mrs) or mrs
    mrs = attach_smt_faces(mrs, faces_in, require_when_smt=bool(enabled_plant.get("smt")))
    so.eng_process_json = dumps_route_steps(mrs)
    if confirm and enabled_plant:
        so.eng_process_confirmed = True
        so.eng_process_confirmed_by = (user or "").strip()[:64]
        so.eng_process_confirmed_at = datetime.utcnow()
    elif not confirm and (getattr(so, "status", "") or "") == "draft":
        # 草稿改工序：清除已确认痕迹，审核时再确认
        so.eng_process_confirmed = False
        so.eng_process_confirmed_by = ""
        so.eng_process_confirmed_at = None


def _is_mrs_blob(data: dict) -> bool:
    steps = data.get("steps")
    if not isinstance(steps, list) or not steps:
        return False
    return any(isinstance(s, dict) and (s.get("route_no") or "").strip() for s in steps)


def _legacy_bool_dict(data: dict) -> dict:
    """归一旧版 boolean 工序 dict。"""
    base = default_steps()
    for k, v in data.items():
        if k == "conformal" and isinstance(v, dict):
            base["conformal"] = {
                "enabled": bool(v.get("enabled")),
                "type": (v.get("type") or "普通三防"),
            }
        elif k in base and k != "conformal":
            base[k] = bool(v)
        elif isinstance(k, str) and k.upper().startswith("W") and k[1:].isdigit():
            # 已是 W 站键：稍后由 mrs_from_enabled_map 处理
            pass
    return base


def _any_legacy_on(steps: dict) -> bool:
    for k, v in (steps or {}).items():
        if k == "conformal":
            if isinstance(v, dict) and v.get("enabled"):
                return True
            continue
        if k == "potting":
            continue
        if v:
            return True
    return False


def mrs_from_enabled_map(enabled: dict[str, bool], *, source: str = "so_eng") -> dict[str, Any]:
    """勾选站 → 本厂 route_steps（顺序按工序清单）。"""
    on_plant: set[str] = set()
    for k, v in (enabled or {}).items():
        if not v or not str(k).strip():
            continue
        key = str(k).strip()
        if key in _SMT_FACE_STEP_KEYS:
            continue
        plant = to_plant_station(key)
        if plant and plant not in _SMT_FACE_STEP_KEYS and not str(plant).startswith("smt_face"):
            on_plant.add(plant)
    steps_out: list[dict[str, Any]] = []
    seq = 0
    seen: set[str] = set()
    for d in ORDER_PROCESS_CATALOG:
        no = to_plant_station(str(d.get("route_no") or "")) or str(d.get("route_no") or "")
        if not no or no not in on_plant:
            continue
        seq += 1
        seen.add(no)
        steps_out.append(
            {
                "seq": seq,
                "route_no": no,
                "route_name": d.get("label") or PLANT_STATION_LABELS.get(no, no),
                "type": d.get("type") or "",
                "enabled": True,
                "smt_bind": no == "smt_bind",
                "test": no in ("ict", "ate", "assy_fct"),
                "repair": no in ("repair", "repair_qa"),
            }
        )
    for no in sorted(on_plant):
        if no in seen:
            continue
        seq += 1
        steps_out.append(
            {
                "seq": seq,
                "route_no": no,
                "route_name": PLANT_STATION_LABELS.get(no, no),
                "type": "",
                "enabled": True,
                "smt_bind": no == "smt_bind",
                "test": no in ("ict", "ate", "assy_fct"),
                "repair": no in ("repair", "repair_qa"),
            }
        )
    return normalize_route_steps_to_plant(
        {"version": 1, "source": source, "steps": steps_out, "station_scheme": "plant"}
    ) or {"version": 1, "source": source, "steps": steps_out, "station_scheme": "plant"}


def mrs_from_legacy_bool(legacy: dict, *, source: str = "so_eng_legacy") -> dict[str, Any]:
    enabled: dict[str, bool] = {}
    for key, stations in _LEGACY_TO_MRS.items():
        if legacy.get(key):
            for st in stations:
                enabled[st] = True
    conf = legacy.get("conformal") or {}
    if isinstance(conf, dict) and conf.get("enabled"):
        enabled["coating"] = True
    elif conf and not isinstance(conf, dict):
        enabled["coating"] = True
    # 历史 W / 本厂键均可混入；conformal 已在上面按 enabled 处理，
    # 勿把 {enabled:false} 这种真值 dict 再映射成 coating（否则点掉涂覆保存又勾回来）
    for k, v in (legacy or {}).items():
        key = str(k).strip()
        if not key or key == "conformal":
            continue
        if isinstance(v, dict):
            if not v.get("enabled"):
                continue
        elif not v:
            continue
        plant = to_plant_station(key)
        if plant:
            enabled[plant] = True
    return mrs_from_enabled_map(enabled, source=source)


def legacy_bool_from_mrs(route: dict[str, Any] | None) -> dict:
    """本厂/历史路线 → 旧 boolean，供 resolve_scan_gate_steps / 机型对照兼容。"""
    base = default_steps()
    for s in enabled_steps(route):
        no = to_plant_station(str(s.get("route_no") or "")) or normalize_station_code(
            str(s.get("route_no") or "")
        )
        leg = _MRS_TO_LEGACY.get(no) or _MRS_TO_LEGACY.get(str(no).upper())
        if not leg:
            continue
        if leg == "conformal":
            base["conformal"] = {"enabled": True, "type": "普通三防"}
        else:
            base[leg] = True
    return base


def enabled_map_from_mrs(route: dict[str, Any] | None) -> dict[str, bool]:
    """前端勾选态：过站清单每一站 → bool；SMT 附带 smt_face_t / smt_face_b。"""
    on = {
        to_plant_station(str(s.get("route_no") or "")) or normalize_station_code(str(s.get("route_no") or ""))
        for s in enabled_steps(route)
    }
    flags = route.get("special_flags") if isinstance(route, dict) else {}
    if not isinstance(flags, dict):
        flags = {}
    out: dict[str, bool] = {}
    for d in order_pass_station_defs():
        key = str(d.get("key") or "")
        route_no = to_plant_station(str(d.get("route_no") or "")) or str(d.get("route_no") or "")
        if route_no:
            out[key] = route_no in on
        else:
            out[key] = bool(flags.get(key))
    faces = smt_faces_from_mrs(route)
    out["smt_face_t"] = "T" in faces
    out["smt_face_b"] = "B" in faces
    return out


def ensure_dip_plugin_scan_in_mrs(mrs: dict[str, Any] | None) -> dict[str, Any] | None:
    """保留函数名兼容旧调用；归一本厂码，不强制补插件。"""
    return normalize_route_steps_to_plant(mrs) if mrs else mrs


def parse_so_mrs_route(so: ErpSalesOrder) -> Optional[dict[str, Any]]:
    """读本单路线；旧 boolean / W JSON 自动升级为本厂码。"""
    raw = (getattr(so, "eng_process_json", None) or "").strip()
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    if _is_mrs_blob(data):
        return ensure_dip_plugin_scan_in_mrs(data)
    # 旧版 boolean / 或 {W01: true} 扁平
    flat_w = {
        str(k): bool(v)
        for k, v in data.items()
        if isinstance(k, str) and k.upper().startswith("W") and str(k)[1:].isdigit()
    }
    if flat_w and not any(k in data for k in ("smt", "insert", "test", "prep", "laser_label")):
        return ensure_dip_plugin_scan_in_mrs(mrs_from_enabled_map(flat_w, source="so_eng"))
    legacy = _legacy_bool_dict(data)
    if not _any_legacy_on(legacy) and not flat_w:
        return None
    if flat_w:
        for k, v in flat_w.items():
            if v:
                legacy[k] = True
    return ensure_dip_plugin_scan_in_mrs(mrs_from_legacy_bool(legacy))


def parse_so_process_steps(so: ErpSalesOrder) -> dict:
    """兼容旧调用：返回 boolean 工序 dict（由 MRS 反推，无则默认全关）。"""
    mrs = parse_so_mrs_route(so)
    if mrs and enabled_steps(mrs):
        return legacy_bool_from_mrs(mrs)
    return default_steps()


def _any_step_on(steps: dict) -> bool:
    """兼容：boolean dict 或扁平 W 键。"""
    if not steps:
        return False
    if any(
        isinstance(k, str) and k.upper().startswith("W") and k[1:].isdigit() and steps.get(k)
        for k in steps
    ):
        return True
    return _any_legacy_on(steps)


def _route_display(route: dict[str, Any] | None) -> str:
    faces = smt_faces_from_mrs(route)
    parts = []
    for s in enabled_steps(route):
        name = (s.get("route_name") or s.get("route_no") or "").strip()
        no = (s.get("route_no") or "").strip()
        plant = to_plant_station(no) or no
        if plant == "smt":
            name = format_smt_process_label(faces)
            parts.append(name)
            continue
        parts.append(f"{no} {name}".strip() if name != no else no)
    return " → ".join(parts)


def so_eng_process_payload(so: ErpSalesOrder) -> dict[str, Any]:
    mrs = parse_so_mrs_route(so)
    if isinstance(mrs, dict):
        flags = parse_special_flags(so)
        if flags:
            mrs = {**mrs, "special_flags": {k: v for k, v in flags.items() if v}}
    confirmed = bool(getattr(so, "eng_process_confirmed", False))
    defs = process_step_defs()
    step_map = enabled_map_from_mrs(mrs) if mrs else {d["key"]: False for d in defs}
    if not mrs:
        step_map["smt_face_t"] = False
        step_map["smt_face_b"] = False
    faces = smt_faces_from_mrs(mrs)
    selected: list[str] = []
    for d in defs:
        if not step_map.get(d["key"]):
            continue
        if d["key"] == "smt":
            selected.append(format_smt_process_label(faces))
        else:
            selected.append(d["label"])
    st = (so.status or "").strip()
    editable = st not in ("draft", "void", "closed")
    return {
        "schema": "mrs",
        "defs": defs,
        "steps": step_map,
        "smt_faces": faces,
        "mrs_route": mrs or {"version": 1, "source": "so_eng", "steps": []},
        "confirmed": confirmed,
        "confirmed_by": getattr(so, "eng_process_confirmed_by", "") or "",
        "confirmed_at": (
            so.eng_process_confirmed_at.isoformat()
            if getattr(so, "eng_process_confirmed_at", None)
            else ""
        ),
        "route_display": _route_display(mrs) if (confirmed or selected) else "",
        "selected_labels": selected,
        "editable": editable,
    }


def so_needs_eng_process(
    so: ErpSalesOrder,
    *,
    has_plan: bool,
    has_mo: bool,
    has_shipped: bool = False,
) -> bool:
    """是否还需要工程确认工序后才能跑 MRP。已有计划/加工单/发货或已进入执行的历史单不卡。"""
    if so.status not in ("confirmed", "planning"):
        return False
    if bool(getattr(so, "eng_process_confirmed", False)):
        return False
    if has_plan or has_mo or has_shipped:
        return False
    return True


def _coerce_input_to_mrs(steps: dict) -> dict[str, Any]:
    """确认入参 → MRS route（面别键已剥离，由 confirm 再 attach）。"""
    if not steps:
        raise ValueError("请至少勾选一道工序后再确认")
    if _is_mrs_blob(steps):
        # 规范化 enabled
        raw_steps = []
        seq = 0
        for s in steps.get("steps") or []:
            if not isinstance(s, dict):
                continue
            if s.get("enabled") is False:
                continue
            no = normalize_station_code(str(s.get("route_no") or ""))
            if not no or no in _SMT_FACE_STEP_KEYS or str(no).startswith("smt_face"):
                continue
            plant = to_plant_station(no) or no
            if plant in _SMT_FACE_STEP_KEYS:
                continue
            seq += 1
            raw_steps.append({**s, "seq": seq, "enabled": True, "route_no": no})
        if not raw_steps:
            raise ValueError("请至少勾选一道工序后再确认")
        out = {"version": 1, "source": "so_eng", "steps": raw_steps}
        if isinstance(steps.get("smt_faces"), (list, tuple, str)):
            out["smt_faces"] = normalize_smt_faces(steps.get("smt_faces"))
        return out

    clean = strip_smt_face_keys(steps)
    # 扁平 W01:true 或旧 boolean
    flat_w = {
        str(k): bool(v)
        for k, v in clean.items()
        if isinstance(k, str) and k.upper().startswith("W") and str(k)[1:].isdigit()
    }
    if flat_w and sum(1 for v in flat_w.values() if v) > 0:
        # 若同时还有旧键，合并
        legacy = _legacy_bool_dict(clean)
        if _any_legacy_on(legacy):
            mrs = mrs_from_legacy_bool(legacy)
            # 再并上显式 W
            on = {s["route_no"].upper() for s in enabled_steps(mrs)}
            for k, v in flat_w.items():
                if v:
                    on.add(k.upper())
            return mrs_from_enabled_map({x: True for x in on}, source="so_eng")
        return mrs_from_enabled_map(flat_w, source="so_eng")

    # 本厂站扁平勾选（prep/smt/plugin…）优先走 enabled_map，避免旧 boolean 丢站
    catalog_keys = {str(d["key"]) for d in ORDER_PROCESS_CATALOG}
    plant_flat: dict[str, bool] = {}
    for k, v in clean.items():
        if not isinstance(k, str) or k in _SMT_FACE_STEP_KEYS:
            continue
        if k in catalog_keys or to_plant_station(k) in {str(d["route_no"]) for d in ORDER_PROCESS_CATALOG}:
            plant_flat[k] = bool(v)
    if plant_flat and sum(1 for v in plant_flat.values() if v) > 0:
        # 工程面板已是本厂站勾选：只认 plant_flat 显式 true。
        # 不再并入 legacy_bool——其中 conformal:{enabled:false} 曾被误映射成涂覆，导致点掉又勾回。
        on: set[str] = set()
        for k, v in plant_flat.items():
            if not v:
                continue
            p = to_plant_station(k) or k
            if p:
                on.add(p)
        return mrs_from_enabled_map({x: True for x in on if x}, source="so_eng")

    legacy = _legacy_bool_dict(clean)
    if not _any_legacy_on(legacy):
        raise ValueError("请至少勾选一道工序后再确认")
    return mrs_from_legacy_bool(legacy, source="so_eng")


def confirm_so_eng_process(
    db: Session,
    so_id: int,
    steps: dict,
    *,
    user: str = "",
) -> ErpSalesOrder:
    """首次确认或再次更改工序（本厂站码）；同步到关联在制加工单 route_steps。"""
    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
    if not so:
        raise ValueError("销售订单不存在")
    if so.status == "draft":
        raise ValueError("请先完成财务审核，再由工程核对订单工序")
    if so.status in ("void", "closed"):
        raise ValueError("订单已关闭，不能再改工序")

    raw_steps = steps or {}
    faces_in = extract_smt_faces_from_steps(raw_steps if isinstance(raw_steps, dict) else {})
    mrs = ensure_dip_plugin_scan_in_mrs(_coerce_input_to_mrs(raw_steps)) or {}
    # MRS blob 自带 smt_faces 时，入参未声明则沿用
    if faces_in is None and isinstance(raw_steps, dict) and _is_mrs_blob(raw_steps):
        if "smt_faces" in mrs:
            faces_in = normalize_smt_faces(mrs.get("smt_faces"))
    # 硬规则：入参里明确 false 的本厂站，最终路线必须去掉（点掉涂覆不得再被其它路径并回来）
    if isinstance(raw_steps, dict) and not _is_mrs_blob(raw_steps):
        explicit_off: set[str] = set()
        for k, v in raw_steps.items():
            if not isinstance(k, str) or k in _SMT_FACE_STEP_KEYS:
                continue
            if v is not False:
                continue
            plant = to_plant_station(k) or normalize_station_code(k).lower()
            if plant:
                explicit_off.add(plant)
        if explicit_off:
            kept = []
            for s in mrs.get("steps") or []:
                if not isinstance(s, dict):
                    continue
                plant = to_plant_station(str(s.get("route_no") or "")) or normalize_station_code(
                    str(s.get("route_no") or "")
                ).lower()
                if plant in explicit_off:
                    continue
                kept.append(s)
            for i, s in enumerate(kept, start=1):
                s["seq"] = i
            mrs["steps"] = kept
    flags = {
        d["key"]: True
        for d in _FLAG_DEFS
        if isinstance(raw_steps, dict) and raw_steps.get(d["key"])
    }
    # 标记本单已含「包装」勾选清单，供包装扫码卡控识别（旧单无此标记则不拦）
    flags["catalog_pack"] = True
    mrs["special_flags"] = {k: v for k, v in flags.items() if v}
    # 勾了 SMT 也不强制 T/B；显式未选面别存空（UI 两面灰），机台仍计双面
    mrs = attach_smt_faces(mrs, faces_in, require_when_smt=False)
    if not enabled_steps(mrs):
        raise ValueError("请至少勾选一道过站工序后再确认")

    so.eng_process_json = dumps_route_steps(mrs)
    so.eng_process_confirmed = True
    so.eng_process_confirmed_by = (user or "").strip()[:64]
    so.eng_process_confirmed_at = datetime.utcnow()
    so.updated_at = datetime.utcnow()

    lines = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id == so_id)
        .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
        .all()
    )
    # 单料号若行上尚无细站，先用本次核对路线落成 plants（绝不能 dumps_major_processes 冲掉细站）
    if len(lines) <= 1:
        on_plant = {
            to_plant_station(str(s.get("route_no") or ""))
            or normalize_station_code(str(s.get("route_no") or ""))
            for s in enabled_steps(mrs)
        }
        on_plant = {p for p in on_plant if p}
        for ln in lines:
            raw = getattr(ln, "major_process_json", None) or ""
            if loads_explicit_line_plants(raw):
                continue
            if on_plant:
                ln.major_process_json = dumps_line_process_payload(
                    majors_from_plants(on_plant), on_plant
                )
    # 扫码真理：各料号按自己的细站 plants 写加工单；禁止整单并集刷全料号
    synced = sync_mo_routes_from_so_lines(db, so_id)
    if synced <= 0:
        mos = (
            db.query(ProductionOrder)
            .filter(
                ProductionOrder.source_so_id == so_id,
                ~ProductionOrder.status.in_(("void", "closed", "fg_done")),
            )
            .all()
        )
        if len(lines) <= 1:
            # 单料号/历史：才允许用本次核对路线兜底写加工单
            for mo in mos:
                mo.route_steps = dumps_route_steps({**mrs, "source": "so_eng"})
                mo.updated_at = datetime.utcnow()
        else:
            # 多料号：只写能对齐到本料号行工序的加工单，绝不整单并集刷全料号
            for mo in mos:
                mc = (getattr(mo, "material_code", None) or "").strip()
                if not mc:
                    continue
                ln = find_so_line_for_material(db, so_id, mc)
                line_mrs = parse_so_line_mrs_route(ln) if ln else None
                if not line_mrs or not enabled_steps(line_mrs):
                    continue
                mo.route_steps = dumps_route_steps({**line_mrs, "source": "so_line"})
                mo.updated_at = datetime.utcnow()

    cust = (so.customer_code or "").strip().upper() or "ERP"
    multi = len(lines) > 1
    for ln in lines:
        code = (ln.material_code or "").strip()
        if not code:
            continue
        line_mrs = parse_so_line_mrs_route(ln)
        if not line_mrs or not enabled_steps(line_mrs):
            # 多料号禁止用整单并集污染机型对照；单料号才允许回落本次核对路线
            if multi:
                continue
            line_mrs = mrs
        legacy = legacy_bool_from_mrs(line_mrs)
        name = (ln.material_name or "").strip() or code
        try:
            save_route(
                db,
                cust,
                code,
                legacy,
                model_name=name,
                remark=f"销售单料号工序 {so.so_no}/{code}",
                operator=user or None,
                source="so_line",
            )
        except Exception:
            pass

    db.flush()
    try:
        from progress_bridge_service import ensure_progress_for_so

        ensure_progress_for_so(db, so)
    except Exception:
        pass
    return so
