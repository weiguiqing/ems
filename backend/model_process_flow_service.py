"""机型工艺流程图（工程主数据；扫码过站闸门唯一真理）。

对齐工艺表大类/细工序；站码复用 plant_station。
过站顺序 / 单码绑料只认本表已保存机型；不再回落订单工艺或加工单 route_steps。
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from engineering_service import normalize_code
from models import BomModel, ModelProcessFlow
from plant_station import plant_label, to_plant_station

# 流程图展示目录：按工艺表大类；插件/后焊/组装用「单码|绑料」模式，不单独列绑料站
FLOW_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "major": "SMT",
        "label": "SMT",
        "steps": (
            "smt_load",
            "spi",
            "smt_bind",
            "smt_bind_t",
            "smt_bind_b",
            "smt_t",
            "smt_b",
            "smt",
        ),
    },
    {
        "major": "FORM",
        "label": "成型",
        "steps": ("prep",),
    },
    {
        "major": "DIP",
        "label": "DIP",
        "steps": (
            "dip_load",
            "plugin",
            "pre_oven",
            "post_oven",
            "ict",
            "post_solder",
        ),
    },
    {
        "major": "ATE",
        "label": "ATE",
        "steps": ("burn", "ate"),
    },
    {
        "major": "TF",
        "label": "涂覆",
        "steps": ("coating_load", "coating_pre", "coating_post", "coating"),
    },
    {
        "major": "BZ",
        "label": "包装",
        "steps": ("qa", "packing", "pallet_pack"),
    },
    {
        "major": "ZZ",
        "label": "成品组装",
        "steps": ("assy", "assy_fct", "assy_aging", "assy_pack", "assy_pallet"),
    },
)

# 仅流程图文案（短名对齐订单进度列；扫码台仍可读 plant_station）
FLOW_LABEL_OVERRIDES: dict[str, str] = {
    "plugin": "插件",
    "post_solder": "后焊",
    "assy": "组装",
    "qa": "QA",
    "packing": "包装",
    "assy_pack": "整机包装",
}

# 可配单码/绑料的工序 → 绑料时对应的本厂站码（组装无独立绑料站，仍写 assy）
SCAN_MODE_BIND_CODE: dict[str, str] = {
    "plugin": "plugin_bind",
    "post_solder": "post_solder_bind",
    "assy": "assy",
}
SCAN_MODE_STEPS: frozenset[str] = frozenset(SCAN_MODE_BIND_CODE)
# 旧数据里单独勾选的绑料站 → 折叠回主站 + bind 模式
LEGACY_BIND_TO_BASE: dict[str, str] = {
    "plugin_bind": "plugin",
    "post_solder_bind": "post_solder",
}

FLOW_STEP_ORDER: tuple[str, ...] = tuple(
    code for g in FLOW_CATALOG for code in g["steps"]
)
FLOW_STEP_SET: frozenset[str] = frozenset(FLOW_STEP_ORDER) | frozenset(LEGACY_BIND_TO_BASE)
FLOW_STEP_MAJOR: dict[str, str] = {
    code: str(g["major"]) for g in FLOW_CATALOG for code in g["steps"]
}


def flow_step_label(code: str) -> str:
    c = (code or "").strip().lower()
    if c in FLOW_LABEL_OVERRIDES:
        return FLOW_LABEL_OVERRIDES[c]
    return plant_label(c)


def flow_catalog() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for g in FLOW_CATALOG:
        out.append(
            {
                "major": g["major"],
                "label": g["label"],
                "steps": [
                    {
                        "code": code,
                        "label": flow_step_label(code),
                        "has_scan_mode": code in SCAN_MODE_STEPS,
                    }
                    for code in g["steps"]
                ],
            }
        )
    return out


def default_enabled_steps() -> list[str]:
    """新建默认：不含面别细分的本厂主路线（面别由工程按需勾选）。"""
    skip = {"smt_bind_t", "smt_bind_b", "smt_t", "smt_b"}
    return [c for c in FLOW_STEP_ORDER if c not in skip]


def default_modes(steps: list[str] | None = None) -> dict[str, str]:
    enabled = set(steps or [])
    return {c: "single" for c in SCAN_MODE_STEPS if c in enabled}


def normalize_mode(raw: Any) -> str:
    t = str(raw or "").strip().lower()
    if t in ("bind", "绑料", "binding", "pair"):
        return "bind"
    return "single"


def normalize_modes(raw: Any, steps: list[str]) -> dict[str, str]:
    enabled = set(steps or [])
    out: dict[str, str] = {}
    src: dict[str, Any] = {}
    if isinstance(raw, dict):
        src = raw
    for code in SCAN_MODE_STEPS:
        if code not in enabled:
            continue
        out[code] = normalize_mode(src.get(code)) if code in src else "single"
    return out


def normalize_steps(raw: Any) -> list[str]:
    if raw is None:
        return []
    codes: list[str] = []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            raw = [x.strip() for x in raw.replace("，", ",").split(",") if x.strip()]
    # 新格式 {"steps":[...], "modes":{...}}
    if isinstance(raw, dict) and "steps" in raw:
        return normalize_steps(raw.get("steps"))
    if isinstance(raw, dict):
        # {code: true/false} → 按目录顺序取 true
        enabled = {str(k).strip().lower() for k, v in raw.items() if v and k not in ("modes", "steps")}
        codes = list(enabled)
    elif isinstance(raw, (list, tuple)):
        for item in raw:
            if isinstance(item, dict):
                code = str(item.get("code") or item.get("station") or "").strip().lower()
                on = item.get("enabled", True)
                if code and on:
                    codes.append(code)
            else:
                code = str(item or "").strip().lower()
                if code:
                    codes.append(code)
    # 旧绑料站折叠到主站（模式在 parse_payload 另取）
    folded: list[str] = []
    for c in codes:
        base = LEGACY_BIND_TO_BASE.get(c, c)
        folded.append(base)
    seen: set[str] = set()
    for c in folded:
        if c not in FLOW_STEP_ORDER or c in seen:
            continue
        seen.add(c)
    return [c for c in FLOW_STEP_ORDER if c in seen]


def _modes_from_legacy_steps(raw_codes: list[str], steps: list[str]) -> dict[str, str]:
    """从旧 steps 列表推断单码/绑料。"""
    raw_set = {str(c or "").strip().lower() for c in raw_codes}
    modes = default_modes(steps)
    for bind_code, base in LEGACY_BIND_TO_BASE.items():
        if bind_code in raw_set and base in modes:
            modes[base] = "bind"
        elif base in raw_set and bind_code not in raw_set and base in modes:
            modes[base] = "single"
    return modes


def parse_steps_payload(raw: Any) -> tuple[list[str], dict[str, str]]:
    """解析库内/入参 → (展示用 steps, modes)。"""
    parsed: Any = raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except Exception:
            parsed = raw
    modes_in: Any = None
    legacy_codes: list[str] = []
    if isinstance(parsed, dict) and "steps" in parsed:
        modes_in = parsed.get("modes")
        steps = normalize_steps(parsed.get("steps"))
        if isinstance(parsed.get("steps"), (list, tuple)):
            for item in parsed.get("steps") or []:
                if isinstance(item, dict):
                    legacy_codes.append(str(item.get("code") or "").strip().lower())
                else:
                    legacy_codes.append(str(item or "").strip().lower())
    elif isinstance(parsed, dict) and "modes" not in parsed and "steps" not in parsed:
        steps = normalize_steps(parsed)
        legacy_codes = [str(k).strip().lower() for k, v in parsed.items() if v]
    else:
        steps = normalize_steps(parsed)
        if isinstance(parsed, (list, tuple)):
            for item in parsed:
                if isinstance(item, dict):
                    legacy_codes.append(str(item.get("code") or "").strip().lower())
                else:
                    legacy_codes.append(str(item or "").strip().lower())
    if modes_in is not None:
        modes = normalize_modes(modes_in, steps)
    else:
        modes = _modes_from_legacy_steps(legacy_codes, steps)
    return steps, modes


def plant_codes_for_sync(steps: list[str], modes: dict[str, str] | None = None) -> list[str]:
    """后续同步到订单/MO：按单码/绑料展开本厂站，面别折叠，去重保序。"""
    mode_map = modes or {}
    expanded: list[str] = []
    for code in steps or []:
        c = str(code or "").strip().lower()
        if c in SCAN_MODE_STEPS and normalize_mode(mode_map.get(c)) == "bind":
            expanded.append(SCAN_MODE_BIND_CODE[c])
        else:
            expanded.append(c)
    out: list[str] = []
    seen: set[str] = set()
    for code in expanded:
        plant = to_plant_station(code)
        if not plant or plant in seen:
            continue
        seen.add(plant)
        out.append(plant)
    return out


def _dumps_steps(steps: list[str], modes: dict[str, str] | None = None) -> str:
    enabled = normalize_steps(steps)
    payload = {
        "steps": enabled,
        "modes": normalize_modes(modes or {}, enabled),
    }
    return json.dumps(payload, ensure_ascii=False)


def _loads_steps(raw: Optional[str]) -> list[str]:
    steps, _modes = parse_steps_payload(raw)
    return steps


def _loads_modes(raw: Optional[str], steps: list[str]) -> dict[str, str]:
    _steps, modes = parse_steps_payload(raw)
    return normalize_modes(modes, steps)


def _route_display(steps: list[str], modes: dict[str, str] | None = None) -> str:
    mode_map = modes or {}
    parts: list[str] = []
    for c in steps:
        label = flow_step_label(c)
        if c in SCAN_MODE_STEPS:
            label = f"{label}({'绑料' if normalize_mode(mode_map.get(c)) == 'bind' else '单码'})"
        parts.append(label)
    return " → ".join(parts)


# 订单进度「工序产出」列展示映射（仅展示，不参与扫码闸门）
# 流程图细站 → 列表 qty 列；同列多站时去重保序
FLOW_DISPLAY_COL_BY_STEP: dict[str, str] = {
    "smt_t": "aoi_t_qty",
    "smt_b": "aoi_b_qty",
    "smt": "aoi_t_qty",
    "prep": "prep_qty",
    "plugin": "plugin_qty",
    "plugin_bind": "plugin_qty",
    "pre_oven": "pre_oven_aoi_qty",
    "post_oven": "post_oven_aoi_qty",
    "post_solder": "post_solder_qty",
    "post_solder_bind": "post_solder_qty",
    "ict": "ict_test_qty",
    "burn": "burn_qty",
    "ate": "ate_test_qty",
    "coating_load": "coating_load_qty",
    "coating_pre": "coating_qty",
    "coating_post": "coating_qty",
    "coating": "coating_qty",
    "qa": "qa_qty",
    "packing": "packing_qty",
    "pallet_pack": "packing_qty",
    "assy": "assy_qty",
    "assy_fct": "assy_fct_qty",
    "assy_aging": "assy_aging_qty",
    "assy_pack": "pending_ship_qty",
    "assy_pallet": "pending_ship_qty",
}


def display_col_keys_for_steps(steps: list[str] | None) -> list[str]:
    """流程图站序 → 订单进度工序列 key（去重保序）。"""
    out: list[str] = []
    seen: set[str] = set()
    for code in steps or []:
        col = FLOW_DISPLAY_COL_BY_STEP.get(str(code or "").strip().lower())
        if not col or col in seen:
            continue
        seen.add(col)
        out.append(col)
    return out


def _flow_rank(row: ModelProcessFlow) -> tuple:
    """同料号多条时择优：非 KGW 占位 > 更新时间 > id。"""
    ic = (row.internal_code or "").strip().upper()
    is_placeholder = 1 if ic in ("", "KGW") else 0
    updated = row.updated_at or row.created_at or datetime.min
    return (is_placeholder, -(updated.timestamp() if updated else 0), -int(row.id or 0))


def get_flow_row_by_model(db: Session, model_code: str) -> Optional[ModelProcessFlow]:
    """按料号唯一取流程图行（忽略客户内部码）。"""
    mc = (model_code or "").strip()
    if not mc:
        return None
    norm = normalize_code(mc)
    rows = db.query(ModelProcessFlow).order_by(ModelProcessFlow.id.desc()).limit(2000).all()
    hits = [r for r in rows if normalize_code(r.model_code) == norm]
    if not hits:
        return None
    hits.sort(key=_flow_rank)
    return hits[0]


def dedupe_flows_by_model(db: Session) -> dict[str, Any]:
    """同料号只留一套；删掉其余。返回统计。"""
    rows = db.query(ModelProcessFlow).order_by(ModelProcessFlow.id.asc()).all()
    by_norm: dict[str, list[ModelProcessFlow]] = {}
    for row in rows:
        norm = normalize_code(row.model_code)
        if not norm:
            continue
        by_norm.setdefault(norm, []).append(row)
    kept = 0
    deleted = 0
    samples: list[dict[str, Any]] = []
    for norm, group in by_norm.items():
        if len(group) <= 1:
            kept += len(group)
            continue
        group.sort(key=_flow_rank)
        winner = group[0]
        kept += 1
        for loser in group[1:]:
            if len(samples) < 20:
                samples.append(
                    {
                        "model": winner.model_code,
                        "keep_id": winner.id,
                        "keep_ic": winner.internal_code,
                        "drop_id": loser.id,
                        "drop_ic": loser.internal_code,
                    }
                )
            db.delete(loser)
            deleted += 1
    if deleted:
        db.flush()
    return {"kept": kept, "deleted": deleted, "dup_models": sum(1 for g in by_norm.values() if len(g) > 1), "samples": samples}


def batch_saved_flows(
    db: Session,
    pairs: list[tuple[str, str]],
) -> dict[tuple[str, str], dict[str, Any]]:
    """批量取已保存机型流程图（不含默认模板）。只认料号；返回 key 仍兼容 (internal_code, model)。"""
    want_pairs: list[tuple[str, str]] = []
    want_models: set[str] = set()
    for ic, mc in pairs or []:
        a = (ic or "").strip().upper()
        b = normalize_code(mc)
        if not b:
            continue
        want_models.add(b)
        want_pairs.append((a, b))
    if not want_models:
        return {}
    rows = db.query(ModelProcessFlow).order_by(ModelProcessFlow.id.desc()).limit(2000).all()
    grouped: dict[str, list[ModelProcessFlow]] = {}
    for row in rows:
        norm = normalize_code(row.model_code)
        if norm not in want_models:
            continue
        grouped.setdefault(norm, []).append(row)
    by_model: dict[str, dict[str, Any]] = {}
    for norm, group in grouped.items():
        group.sort(key=_flow_rank)
        data = _row_dict(group[0])
        data["col_keys"] = display_col_keys_for_steps(data.get("steps") or [])
        by_model[norm] = data
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for a, b in want_pairs:
        flow = by_model.get(b)
        if flow:
            out[(a, b)] = flow
    return out


def _row_dict(row: ModelProcessFlow) -> dict[str, Any]:
    steps, modes = parse_steps_payload(row.steps_json)
    return {
        "id": row.id,
        "internal_code": row.internal_code,
        "model_code": row.model_code,
        "model_name": row.model_name,
        "bom_model_id": row.bom_model_id,
        "steps": steps,
        "modes": modes,
        "plant_steps": plant_codes_for_sync(steps, modes),
        "route_display": _route_display(steps, modes),
        "remark": row.remark,
        "updated_by": row.updated_by,
        "updated_at": row.updated_at,
        "created_at": row.created_at,
    }


def _empty_dict(
    *,
    internal_code: str,
    model_code: str,
    model_name: Optional[str] = None,
    bom_model_id: Optional[int] = None,
) -> dict[str, Any]:
    steps = default_enabled_steps()
    modes = default_modes(steps)
    return {
        "id": 0,
        "internal_code": internal_code,
        "model_code": model_code,
        "model_name": model_name,
        "bom_model_id": bom_model_id,
        "steps": steps,
        "modes": modes,
        "plant_steps": plant_codes_for_sync(steps, modes),
        "route_display": _route_display(steps, modes),
        "remark": None,
        "updated_by": None,
        "updated_at": None,
        "created_at": None,
    }


def list_model_picks(
    db: Session,
    internal_code: str = "",
    keyword: str = "",
    limit: int = 300,
) -> list[dict[str, Any]]:
    """左侧机型候选：直接读 BOM 机型库（不依赖在制订单，避免空列表）。"""
    q = db.query(BomModel).filter(BomModel.is_active.is_(True))
    ic = (internal_code or "").strip().upper()
    if ic:
        q = q.filter(BomModel.internal_code == ic)
    kw = (keyword or "").strip()
    if kw:
        like = f"%{kw}%"
        q = q.filter(
            (BomModel.model_code.like(like))
            | (BomModel.model_name.like(like))
            | (BomModel.internal_code.like(like))
            | (BomModel.purchase_no.like(like))
            | (BomModel.customer_name.like(like))
        )
    rows = (
        q.order_by(BomModel.internal_code.asc(), BomModel.model_code.asc(), BomModel.id.desc())
        .limit(max(1, min(int(limit or 300), 800)))
        .all()
    )
    # 同客户+机型去重，保留最新一条
    seen: set[tuple[str, str]] = set()
    out: list[dict[str, Any]] = []
    for row in rows:
        key = ((row.internal_code or "").strip().upper(), normalize_code(row.model_code))
        if not key[0] or not key[1] or key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "id": row.id,
                "bom_model_id": row.id,
                "internal_code": row.internal_code,
                "model_code": row.model_code,
                "model_name": row.model_name,
                "customer_name": row.customer_name or "",
                "purchase_no": row.purchase_no or "",
            }
        )
    return out


def list_flows(
    db: Session,
    internal_code: str = "",
    keyword: str = "",
) -> list[dict[str, Any]]:
    q = db.query(ModelProcessFlow)
    ic = (internal_code or "").strip().upper()
    if ic:
        q = q.filter(ModelProcessFlow.internal_code == ic)
    kw = (keyword or "").strip()
    if kw:
        like = f"%{kw}%"
        q = q.filter(
            (ModelProcessFlow.model_code.like(like))
            | (ModelProcessFlow.model_name.like(like))
            | (ModelProcessFlow.internal_code.like(like))
        )
    rows = q.order_by(ModelProcessFlow.internal_code, ModelProcessFlow.model_code).limit(500).all()
    return [_row_dict(r) for r in rows]


def get_flow(db: Session, internal_code: str, model_code: str) -> Optional[dict[str, Any]]:
    """按料号取流程图；internal_code 仅兼容旧调用，不参与匹配。"""
    row = get_flow_row_by_model(db, model_code)
    return _row_dict(row) if row else None


def lookup_flow(db: Session, internal_code: str, model_code: str) -> dict[str, Any]:
    found = get_flow(db, internal_code, model_code)
    if found:
        return found
    ic = (internal_code or "").strip().upper()
    mc = (model_code or "").strip()
    model_name = None
    bom_id = None
    if mc:
        norm = normalize_code(mc)
        boms = db.query(BomModel).order_by(BomModel.id.desc()).all()
        for bom in boms:
            if normalize_code(bom.model_code) != norm:
                continue
            model_name = bom.model_name
            bom_id = bom.id
            if not ic:
                ic = (bom.internal_code or "").strip().upper()
            break
    return _empty_dict(
        internal_code=ic,
        model_code=mc,
        model_name=model_name,
        bom_model_id=bom_id,
    )


def save_flow(
    db: Session,
    *,
    internal_code: str,
    model_code: str,
    steps: Any,
    modes: Any = None,
    model_name: Optional[str] = None,
    bom_model_id: Optional[int] = None,
    remark: Optional[str] = None,
    operator: str = "",
) -> dict[str, Any]:
    ic = (internal_code or "").strip().upper()
    mc = (model_code or "").strip()
    if not mc:
        raise ValueError("机型料号必填")
    if not ic:
        # 只认料号：内部码可从 BOM 补，仍缺则占位，不影响按料号唯一
        bom_row = None
        norm = normalize_code(mc)
        for bom in db.query(BomModel).order_by(BomModel.id.desc()).all():
            if normalize_code(bom.model_code) == norm:
                bom_row = bom
                break
        if bom_row is not None:
            ic = (bom_row.internal_code or "").strip().upper()
            if model_name is None:
                model_name = bom_row.model_name
            if bom_model_id is None:
                bom_model_id = bom_row.id
        if not ic:
            ic = "GEN"
    enabled = normalize_steps(steps)
    if not enabled:
        raise ValueError("请至少勾选一道工序")
    mode_map = normalize_modes(modes, enabled)
    now = datetime.utcnow()
    row = get_flow_row_by_model(db, mc)
    if not row:
        row = ModelProcessFlow(
            internal_code=ic,
            model_code=mc,
            created_at=now,
        )
        db.add(row)
    row.internal_code = ic
    row.model_code = mc
    if model_name is not None:
        row.model_name = (model_name or "").strip() or None
    if bom_model_id is not None:
        row.bom_model_id = int(bom_model_id) if bom_model_id else None
    if remark is not None:
        row.remark = (remark or "").strip() or None
    row.steps_json = _dumps_steps(enabled, mode_map)
    row.updated_by = (operator or "").strip() or None
    row.updated_at = now
    db.flush()
    # 同料号其它客户码行一并清掉，保证唯一
    norm = normalize_code(mc)
    extras = [
        r
        for r in db.query(ModelProcessFlow).filter(ModelProcessFlow.id != int(row.id)).all()
        if normalize_code(r.model_code) == norm
    ]
    for extra in extras:
        db.delete(extra)
    if extras:
        db.flush()
    return _row_dict(row)


def delete_flow(db: Session, flow_id: int) -> dict[str, Any]:
    row = db.query(ModelProcessFlow).filter(ModelProcessFlow.id == int(flow_id)).first()
    if not row:
        raise ValueError("工艺流程图不存在")
    info = {
        "id": row.id,
        "internal_code": row.internal_code,
        "model_code": row.model_code,
    }
    db.delete(row)
    db.flush()
    return info


def _resolve_internal_code(
    db: Session,
    *,
    internal_code: str = "",
    customer_id: str = "",
    so_no: str = "",
    so_id: int | None = None,
) -> str:
    ic = (internal_code or "").strip().upper()
    if ic:
        return ic
    cid = (customer_id or "").strip()
    if cid:
        try:
            from config import get_engineering_customer_by_srm_id

            eng = get_engineering_customer_by_srm_id(cid)
            if eng and (eng.get("internal_code") or "").strip():
                return str(eng.get("internal_code") or "").strip().upper()
        except Exception:
            pass
        # 常见：customer_code 直接就是内部码 Axxx
        if len(cid) <= 16 and cid[:1].upper() == "A":
            return cid.upper()
    so = None
    try:
        from models import ErpSalesOrder

        if so_id:
            so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == int(so_id)).first()
        elif (so_no or "").strip():
            so = (
                db.query(ErpSalesOrder)
                .filter(ErpSalesOrder.so_no == (so_no or "").strip())
                .order_by(ErpSalesOrder.id.desc())
                .first()
            )
        if so is not None:
            cc = (getattr(so, "customer_code", None) or "").strip().upper()
            if cc:
                return cc
            cid2 = (getattr(so, "customer_id", None) or "").strip()
            if cid2:
                return _resolve_internal_code(db, customer_id=cid2)
    except Exception:
        pass
    return ""


def flow_to_mrs_route(flow: dict[str, Any] | None, *, source: str = "model_process_flow") -> Optional[dict[str, Any]]:
    """已维护流程图 → 本厂 route_steps 结构（顺序卡控用；绑料模式挂 scan_modes）。"""
    if not flow or not int(flow.get("id") or 0):
        return None
    steps = list(flow.get("steps") or [])
    modes = dict(flow.get("modes") or {})
    if not steps:
        return None
    # 顺序用主站（plugin/assy…），绑料由 scan_modes 另卡，避免 plugin_bind 与扫码站码错位
    enabled = {str(c).strip().lower(): True for c in steps if str(c).strip()}
    try:
        from so_eng_process_service import mrs_from_enabled_map

        mrs = mrs_from_enabled_map(enabled, source=source)
    except Exception:
        from plant_station import PLANT_STATION_LABELS

        seq = 0
        out_steps: list[dict[str, Any]] = []
        for code in FLOW_STEP_ORDER:
            if code not in enabled:
                continue
            plant = to_plant_station(code) or code
            seq += 1
            out_steps.append(
                {
                    "seq": seq,
                    "route_no": plant,
                    "route_name": plant_label(plant) or PLANT_STATION_LABELS.get(plant, plant),
                    "type": FLOW_STEP_MAJOR.get(code, ""),
                    "enabled": True,
                }
            )
        mrs = {"version": 1, "source": source, "steps": out_steps, "station_scheme": "plant"}
    if not mrs:
        return None
    mrs = dict(mrs)
    mrs["source"] = source
    mrs["scan_modes"] = normalize_modes(modes, steps)
    mrs["flow_id"] = int(flow.get("id") or 0)
    mrs["flow_steps"] = steps
    return mrs


def get_saved_flow(
    db: Session,
    *,
    model_code: str,
    internal_code: str = "",
    customer_id: str = "",
    so_no: str = "",
    so_id: int | None = None,
) -> Optional[dict[str, Any]]:
    """只取已保存流程图（无默认模板）。只认料号，客户内部码参数忽略。"""
    _ = (internal_code, customer_id, so_no, so_id)  # 兼容旧调用签名
    row = get_flow_row_by_model(db, model_code)
    return _row_dict(row) if row else None


def resolve_flow_mrs_route(
    db: Session,
    *,
    model_code: str,
    internal_code: str = "",
    customer_id: str = "",
    so_no: str = "",
    so_id: int | None = None,
) -> Optional[dict[str, Any]]:
    """扫码闸门：已维护机型流程图 → mrs route；未维护返回 None（不拦顺序）。"""
    flow = get_saved_flow(
        db,
        model_code=model_code,
        internal_code=internal_code,
        customer_id=customer_id,
        so_no=so_no,
        so_id=so_id,
    )
    return flow_to_mrs_route(flow)


def resolve_flow_scan_mode(
    db: Session,
    *,
    model_code: str,
    station: str,
    internal_code: str = "",
    customer_id: str = "",
    so_no: str = "",
    so_id: int | None = None,
) -> Optional[str]:
    """流程图设定的单码/绑料；未维护或该站无模式 → None。"""
    plant = to_plant_station(station) or (station or "").strip().lower()
    if plant not in SCAN_MODE_STEPS and plant not in SCAN_MODE_BIND_CODE:
        # plugin_bind → plugin
        plant = LEGACY_BIND_TO_BASE.get(plant, plant)
    if plant not in SCAN_MODE_STEPS:
        return None
    flow = get_saved_flow(
        db,
        model_code=model_code,
        internal_code=internal_code,
        customer_id=customer_id,
        so_no=so_no,
        so_id=so_id,
    )
    if not flow:
        return None
    modes = normalize_modes(flow.get("modes") or {}, flow.get("steps") or [])
    if plant not in modes:
        return None
    return normalize_mode(modes.get(plant))
