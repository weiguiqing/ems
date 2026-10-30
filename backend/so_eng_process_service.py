"""销售订单工程工序确认 — 以 MRS（W 站）为唯一路线。

eng_process_json 存与加工单 route_steps 同构的 MRS 路线；
旧版 boolean 勾选（laser_label/smt/…）读入时自动映射到 W 站。
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from models import ErpSalesOrder, ErpSalesOrderLine, ProductionOrder
from mrs_route_exec import dumps_route_steps, enabled_steps, normalize_station_code
from mrs_master_service import list_process_routes
from process_route_service import default_steps, save_route

# 旧工程勾选 → MRS 站（可一对多）
_LEGACY_TO_MRS: dict[str, tuple[str, ...]] = {
    "prep": ("W01",),
    "smt": ("W04", "W07"),
    "pre_oven_aoi": ("W05",),
    "insert": ("W10",),
    "post_solder": ("W14",),
    "post_oven_label": ("W10", "W14"),
    "test": ("W13",),
    "burn": ("W15",),
    "assy": ("W21",),
    "assy_fct": ("W24",),
}

# MRS → 旧 boolean（给扫码旧闸门 / 机型工艺对照兼容）
_MRS_TO_LEGACY: dict[str, str] = {
    "W01": "prep",
    "W04": "smt",
    "W05": "pre_oven_aoi",
    "W07": "smt",
    "W10": "insert",
    "W13": "test",
    "W14": "post_solder",
    "W15": "burn",
    "W17": "conformal",
    "W21": "assy",
    "W24": "assy_fct",
}


# 工程/下单勾选清单：顺序与名称对齐《工艺.xlsx》；表外工序不出现。
# key=route_no；勾选=本单必须过该站。
# 对齐桌面《工艺(1).xlsx》共 28 项
ORDER_PROCESS_CATALOG: tuple[dict[str, Any], ...] = (
    {"key": "W01", "label": "SMT上板", "route_no": "W01", "type": "SMT", "type_label": "SMT", "default_on": True},
    {"key": "W03", "label": "SPI检测", "route_no": "W03", "type": "SMT", "type_label": "SMT", "default_on": False},
    {"key": "W04", "label": "SMT绑料过站", "route_no": "W04", "type": "SMT", "type_label": "SMT", "default_on": True},
    {"key": "W30", "label": "SMT绑料过站T", "route_no": "W30", "type": "SMT", "type_label": "SMT", "default_on": False},
    {"key": "W31", "label": "SMT绑料过站B", "route_no": "W31", "type": "SMT", "type_label": "SMT", "default_on": False},
    {"key": "W06", "label": "AOI检验—T", "route_no": "W06", "type": "SMT", "type_label": "SMT", "default_on": False},
    {"key": "W05", "label": "AOI检验—B", "route_no": "W05", "type": "SMT", "type_label": "SMT", "default_on": False},
    {"key": "W07", "label": "AOI检验", "route_no": "W07", "type": "SMT", "type_label": "SMT", "default_on": True},
    {"key": "W08", "label": "DIP上板", "route_no": "W08", "type": "DIP", "type_label": "DIP", "default_on": False},
    {"key": "W09", "label": "DIP插件绑料", "route_no": "W09", "type": "DIP", "type_label": "DIP", "default_on": True},
    {"key": "W10", "label": "DIP插件扫码", "route_no": "W10", "type": "DIP", "type_label": "DIP", "default_on": True},
    {"key": "W42", "label": "DIP-炉前AOI", "route_no": "W42", "type": "DIP", "type_label": "DIP", "default_on": False},
    {"key": "W44", "label": "DIP-炉后AOI", "route_no": "W44", "type": "DIP", "type_label": "DIP", "default_on": False},
    {"key": "W13", "label": "ICT测试", "route_no": "W13", "type": "DIP", "type_label": "DIP", "default_on": True},
    {"key": "W14", "label": "执锡QC检验", "route_no": "W14", "type": "DIP", "type_label": "DIP", "default_on": True},
    {"key": "W12", "label": "执锡检验(绑定小板)", "route_no": "W12", "type": "DIP", "type_label": "DIP", "default_on": False},
    {"key": "W15", "label": "软件烧录", "route_no": "W15", "type": "ATE", "type_label": "ATE", "default_on": False},
    {"key": "W16", "label": "ATE测试", "route_no": "W16", "type": "ATE", "type_label": "ATE", "default_on": False},
    {"key": "W17", "label": "涂覆上板", "route_no": "W17", "type": "TF", "type_label": "涂覆", "default_on": False},
    {"key": "W18", "label": "涂覆后点胶", "route_no": "W18", "type": "TF", "type_label": "涂覆", "default_on": False},
    {"key": "W19", "label": "涂覆QC检验", "route_no": "W19", "type": "TF", "type_label": "涂覆", "default_on": False},
    {"key": "W26", "label": "QA检验", "route_no": "W26", "type": "BZ", "type_label": "包装", "default_on": True},
    {"key": "W28", "label": "内箱包装", "route_no": "W28", "type": "BZ", "type_label": "包装", "default_on": False},
    {"key": "W29", "label": "栈板包装", "route_no": "W29", "type": "BZ", "type_label": "包装", "default_on": False},
    {"key": "W22", "label": "组装上料", "route_no": "W22", "type": "ZZ", "type_label": "成品组装", "default_on": True},
    {"key": "W24", "label": "组装ATE测试", "route_no": "W24", "type": "ZZ", "type_label": "成品组装", "default_on": False},
    {"key": "W46", "label": "组装老化", "route_no": "W46", "type": "ZZ", "type_label": "成品组装", "default_on": False},
    {"key": "W45", "label": "组装内箱包装", "route_no": "W45", "type": "ZZ", "type_label": "成品组装", "default_on": False},
    {"key": "W43", "label": "组装成品包装", "route_no": "W43", "type": "ZZ", "type_label": "成品组装", "default_on": False},
)
_DEFAULT_ON_ROUTE_NOS = tuple(str(d["route_no"]) for d in ORDER_PROCESS_CATALOG if d.get("default_on"))

# 商务录单大工序（按型号/订单行勾选；映射到 MRS W 站供过站与来源校验）
MAJOR_PROCESS_DEFS: tuple[dict[str, Any], ...] = (
    {"code": "SMT", "label": "SMT", "route_nos": ("W01", "W04", "W07"), "source": "smt"},
    {"code": "DIP", "label": "DIP", "route_nos": ("W09", "W10", "W14"), "source": "wave"},
    {"code": "ICT", "label": "ICT测试", "route_nos": ("W13",), "source": "test"},
    {"code": "ATE", "label": "ATE测试", "route_nos": ("W15", "W16"), "source": "test"},
    {"code": "CONFORMAL", "label": "三防涂覆", "route_nos": ("W17", "W18", "W19"), "source": ""},
    {"code": "ASSY", "label": "组装", "route_nos": ("W22", "W24", "W46", "W45", "W43"), "source": ""},
    {"code": "FCT", "label": "整机测试", "route_nos": ("W24",), "source": "test"},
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
    # 按主数据顺序输出
    order = {str(d["code"]): i for i, d in enumerate(MAJOR_PROCESS_DEFS)}
    codes.sort(key=lambda c: order.get(c, 999))
    return codes


def dumps_major_processes(codes: list[str] | None) -> str:
    cleaned = normalize_major_processes(codes or [])
    return json.dumps(cleaned, ensure_ascii=False) if cleaned else ""


def loads_major_processes(raw: str | None) -> list[str]:
    return normalize_major_processes(raw or "")


def major_processes_to_process_steps(codes: list[str] | None) -> dict[str, bool]:
    """大工序 → 过站勾选态（Wxx）。"""
    steps: dict[str, bool] = {}
    for code in normalize_major_processes(codes or []):
        d = _MAJOR_BY_CODE.get(code)
        if not d:
            continue
        for no in d.get("route_nos") or ():
            steps[str(no).upper()] = True
    return steps


def union_major_processes_to_steps(lines_majors: list[list[str] | None]) -> dict[str, bool]:
    """多型号大工序并集 → 本单过站勾选。"""
    merged: dict[str, bool] = {}
    for majors in lines_majors:
        for k, v in major_processes_to_process_steps(majors).items():
            if v:
                merged[k] = True
    return merged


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
    {"key": "W17", "label": "涂覆上板", "route_no": "W17"},
    {"key": "aging", "label": "老化", "route_no": None},
    {"key": "bga", "label": "BGA", "route_no": None},
    {"key": "W15", "label": "软件烧录", "route_no": "W15"},
    {"key": "W16", "label": "ATE测试", "route_no": "W16"},
)
_NORMAL_ROUTE_NOS = _DEFAULT_ON_ROUTE_NOS


def _is_repair_route(row: dict[str, Any]) -> bool:
    return str(row.get("repair") or "0").strip().lower() in ("1", "true")


def order_pass_station_defs() -> list[dict[str, Any]]:
    """下单/工程勾选：仅《工艺.xlsx》清单，顺序与名称一致。勾选 = 本单必须过。"""
    out: list[dict[str, Any]] = []
    for d in ORDER_PROCESS_CATALOG:
        out.append(
            {
                "key": d["key"],
                "label": d["label"],
                "route_no": d["route_no"],
                "type": d.get("type") or "",
                "type_label": d.get("type_label") or "",
                "kind": "station",
                "default_on": bool(d.get("default_on")),
            }
        )
    return out


def process_step_defs() -> list[dict[str, Any]]:
    """工程勾选 = 本单必须过的站（与现场过站同一套 MRS）。"""
    return [
        {
            "key": d["key"],
            "label": d["label"],
            "type_label": d.get("type_label") or "",
            "kind": d.get("kind") or "station",
        }
        for d in order_pass_station_defs()
    ]


def order_process_options() -> dict[str, Any]:
    """新建/编辑销售单：一张过站清单（工艺表顺序）。"""
    stations = order_pass_station_defs()
    # 旧前端仍读 normal/special；新前端用 stations
    normal = [s for s in stations if s.get("default_on")]
    special = [s for s in stations if s.get("key") in ("W15", "W16", "W17", "W18", "W19", "W24", "W46")]
    return {"stations": stations, "normal": normal, "special": special}


def default_order_process_steps() -> dict[str, bool]:
    """脚本/导入兜底：默认勾选主链过站。"""
    return {no: True for no in _DEFAULT_ON_ROUTE_NOS}


_TEST_ROUTE_NOS = frozenset({"W13", "W16", "W24"})
_SMT_ROUTE_NOS = frozenset({"W02", "W03", "W04", "W05", "W06", "W07", "W30", "W31", "W34", "W35"})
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
            route_no = normalize_station_code(str(d.get("route_no") or "")).upper()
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
    on = {normalize_station_code(str(s.get("route_no") or "")).upper() for s in enabled_steps(mrs)}
    flags = parse_special_flags(so)
    out: dict[str, bool] = {}
    for d in opts:
        key = str(d["key"])
        route_no = d.get("route_no")
        if route_no:
            out[key] = str(route_no).upper() in on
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
    """下单时写入/更新本单必须过站路线（可含无站标记）。"""
    raw = steps if isinstance(steps, dict) else {}
    enabled_w: dict[str, bool] = {}
    flags: dict[str, bool] = {}

    flag_keys = {str(d["key"]) for d in _FLAG_DEFS}
    special_by_key = {str(d["key"]): d for d in _SPECIAL_PROCESS_DEFS}

    for k, v in raw.items():
        if not v:
            continue
        key = str(k).strip()
        if not key:
            continue
        ku = key.upper()
        if key in flag_keys or ku.lower() in flag_keys:
            flags[key if key in flag_keys else ku.lower()] = True
            continue
        if ku.startswith("W") and ku[1:].isdigit():
            enabled_w[ku] = True
            continue
        spec = special_by_key.get(key) or special_by_key.get(ku)
        if spec:
            route_no = spec.get("route_no")
            if route_no:
                enabled_w[str(route_no).upper()] = True
            else:
                flags[spec["key"]] = True
            continue
        if ku.startswith("W"):
            enabled_w[ku] = True

    if required and not enabled_w:
        raise ValueError("请至少勾选一道过站工序")

    mrs = mrs_from_enabled_map(enabled_w, source="so_order") if enabled_w else {
        "version": 1,
        "source": "so_order",
        "steps": [],
    }
    if flags:
        mrs["special_flags"] = flags
    mrs = ensure_dip_plugin_scan_in_mrs(mrs) or mrs
    so.eng_process_json = dumps_route_steps(mrs)
    if confirm and enabled_w:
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
    """勾选的 W 站 → MRS route_steps（顺序按《工艺.xlsx》清单）。"""
    on = {normalize_station_code(k).upper() for k, v in (enabled or {}).items() if v and str(k).strip()}
    by_no = {
        normalize_station_code(str(row.get("route_no") or "")).upper(): row
        for row in list_process_routes()
        if (row.get("route_no") or "").strip()
    }
    steps_out: list[dict[str, Any]] = []
    seq = 0
    seen: set[str] = set()
    # 先按工艺表顺序
    for d in ORDER_PROCESS_CATALOG:
        no = normalize_station_code(str(d.get("route_no") or "")).upper()
        if not no or no not in on:
            continue
        seq += 1
        seen.add(no)
        row = by_no.get(no) or {}
        steps_out.append(
            {
                "seq": seq,
                "route_no": (row.get("route_no") if row else None) or d.get("route_no") or no,
                "route_name": d.get("label") or (row.get("route_name") if row else None) or no,
                "type": d.get("type") or (row.get("type") if row else "") or "",
                "enabled": True,
                "smt_bind": str((row or {}).get("smt_bind") or "0") == "1",
                "test": str((row or {}).get("test") or "0") == "1",
                "repair": str((row or {}).get("repair") or "0") == "1",
            }
        )
    # 历史勾选中仍有的表外站，挂到末尾以免丢数据
    for no in sorted(on):
        if no in seen or not no.startswith("W"):
            continue
        seq += 1
        row = by_no.get(no) or {}
        steps_out.append(
            {
                "seq": seq,
                "route_no": (row.get("route_no") if row else None) or no,
                "route_name": (row.get("route_name") if row else None) or no,
                "type": (row.get("type") if row else "") or "",
                "enabled": True,
                "smt_bind": str((row or {}).get("smt_bind") or "0") == "1",
                "test": str((row or {}).get("test") or "0") == "1",
                "repair": str((row or {}).get("repair") or "0") == "1",
            }
        )
    return {"version": 1, "source": source, "steps": steps_out}


def mrs_from_legacy_bool(legacy: dict, *, source: str = "so_eng_legacy") -> dict[str, Any]:
    enabled: dict[str, bool] = {}
    for key, stations in _LEGACY_TO_MRS.items():
        if legacy.get(key):
            for st in stations:
                enabled[st] = True
    conf = legacy.get("conformal") or {}
    if isinstance(conf, dict) and conf.get("enabled"):
        enabled["W17"] = True
    # 纯 W 键也可混入
    for k, v in (legacy or {}).items():
        ku = str(k).strip().upper()
        if ku.startswith("W") and ku[1:].isdigit() and v:
            enabled[ku] = True
    return mrs_from_enabled_map(enabled, source=source)


def legacy_bool_from_mrs(route: dict[str, Any] | None) -> dict:
    """MRS → 旧 boolean，供 resolve_scan_gate_steps / 机型对照兼容。"""
    base = default_steps()
    for s in enabled_steps(route):
        no = normalize_station_code(str(s.get("route_no") or "")).upper()
        leg = _MRS_TO_LEGACY.get(no)
        if not leg:
            continue
        if leg == "conformal":
            base["conformal"] = {"enabled": True, "type": "普通三防"}
        else:
            base[leg] = True
    return base


def enabled_map_from_mrs(route: dict[str, Any] | None) -> dict[str, bool]:
    """前端勾选态：过站清单每一站 → bool。"""
    on = {normalize_station_code(str(s.get("route_no") or "")).upper() for s in enabled_steps(route)}
    flags = route.get("special_flags") if isinstance(route, dict) else {}
    if not isinstance(flags, dict):
        flags = {}
    out: dict[str, bool] = {}
    for d in order_pass_station_defs():
        key = str(d.get("key") or "")
        route_no = d.get("route_no")
        if route_no:
            out[key] = str(route_no).upper() in on
        else:
            out[key] = bool(flags.get(key))
    return out


# 勾了这些 DIP 相关站时，现场扫码页用的是 W10，须自动带上
_DIP_IMPLIES_W10 = frozenset({"W08", "W09", "W12", "W13", "W14", "W42", "W44"})


def ensure_dip_plugin_scan_in_mrs(mrs: dict[str, Any] | None) -> dict[str, Any] | None:
    """勾了 DIP 相关站但未勾 W10 时，自动补上「DIP插件扫码」（与插件扫码页一致）。"""
    if not mrs or not isinstance(mrs, dict):
        return mrs
    on = {
        normalize_station_code(str(s.get("route_no") or "")).upper()
        for s in enabled_steps(mrs)
    }
    if "W10" in on or not (on & _DIP_IMPLIES_W10):
        return mrs
    on.add("W10")
    out = mrs_from_enabled_map({k: True for k in on}, source=str(mrs.get("source") or "so_eng"))
    flags = mrs.get("special_flags")
    if isinstance(flags, dict) and flags:
        out["special_flags"] = flags
    return out


def parse_so_mrs_route(so: ErpSalesOrder) -> Optional[dict[str, Any]]:
    """读本单 MRS 路线；旧 boolean JSON 自动升级映射。"""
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
    parts = []
    for s in enabled_steps(route):
        name = (s.get("route_name") or s.get("route_no") or "").strip()
        no = (s.get("route_no") or "").strip()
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
    selected = [d["label"] for d in defs if step_map.get(d["key"])]
    st = (so.status or "").strip()
    editable = st not in ("draft", "void", "closed")
    return {
        "schema": "mrs",
        "defs": defs,
        "steps": step_map,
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
    """确认入参 → MRS route。"""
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
            if not no:
                continue
            seq += 1
            raw_steps.append({**s, "seq": seq, "enabled": True, "route_no": no})
        if not raw_steps:
            raise ValueError("请至少勾选一道工序后再确认")
        return {"version": 1, "source": "so_eng", "steps": raw_steps}

    # 扁平 W01:true 或旧 boolean
    flat_w = {
        str(k): bool(v)
        for k, v in steps.items()
        if isinstance(k, str) and k.upper().startswith("W") and str(k)[1:].isdigit()
    }
    if flat_w and sum(1 for v in flat_w.values() if v) > 0:
        # 若同时还有旧键，合并
        legacy = _legacy_bool_dict(steps)
        if _any_legacy_on(legacy):
            mrs = mrs_from_legacy_bool(legacy)
            # 再并上显式 W
            on = {s["route_no"].upper() for s in enabled_steps(mrs)}
            for k, v in flat_w.items():
                if v:
                    on.add(k.upper())
            return mrs_from_enabled_map({x: True for x in on}, source="so_eng")
        return mrs_from_enabled_map(flat_w, source="so_eng")

    legacy = _legacy_bool_dict(steps)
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
    """首次确认或再次更改工序（MRS W 站）；同步到关联在制加工单 route_steps。"""
    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
    if not so:
        raise ValueError("销售订单不存在")
    if so.status == "draft":
        raise ValueError("请先完成财务审核，再由工程核对订单工序")
    if so.status in ("void", "closed"):
        raise ValueError("订单已关闭，不能再改工序")

    raw_steps = steps or {}
    mrs = ensure_dip_plugin_scan_in_mrs(_coerce_input_to_mrs(raw_steps)) or {}
    flags = {
        d["key"]: True
        for d in _FLAG_DEFS
        if isinstance(raw_steps, dict) and raw_steps.get(d["key"])
    }
    if flags:
        mrs["special_flags"] = flags
    if not enabled_steps(mrs):
        raise ValueError("请至少勾选一道过站工序后再确认")

    so.eng_process_json = dumps_route_steps(mrs)
    so.eng_process_confirmed = True
    so.eng_process_confirmed_by = (user or "").strip()[:64]
    so.eng_process_confirmed_at = datetime.utcnow()
    so.updated_at = datetime.utcnow()

    # 同步在制/已下达加工单路线（同一套真理）
    mos = (
        db.query(ProductionOrder)
        .filter(
            ProductionOrder.source_so_id == so_id,
            ~ProductionOrder.status.in_(("void", "closed", "fg_done")),
        )
        .all()
    )
    for mo in mos:
        mo.route_steps = dumps_route_steps({**mrs, "source": "so_eng"})
        mo.updated_at = datetime.utcnow()

    # 机型工艺对照：写兼容旧 boolean，供未上 MRS 的旧路径兜底
    legacy = legacy_bool_from_mrs(mrs)
    lines = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id == so_id)
        .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
        .all()
    )
    codes: list[str] = []
    for ln in lines:
        code = (ln.material_code or "").strip()
        if code and code not in codes:
            codes.append(code)
    cust = (so.customer_code or "").strip().upper() or "ERP"
    for code in codes:
        name = next(
            ((ln.material_name or "").strip() for ln in lines if (ln.material_code or "").strip() == code),
            "",
        ) or code
        try:
            save_route(
                db,
                cust,
                code,
                legacy,
                model_name=name,
                remark=f"销售单MRS工序 {so.so_no}",
                operator=user or None,
                source="so_eng",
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
