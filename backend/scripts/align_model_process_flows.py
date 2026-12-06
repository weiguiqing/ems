"""对齐写入机型工艺流程图（只写 model_process_flows，不碰扫码闸门）。

数据源优先级（均为本系统已落库的智硕风格工序，非空壳默认模板）：
1) 销售明细行 major_process_json.plants（细站）
2) 加工单 route_steps 启用站
3) 机型工序对照 model_process_routes（粗勾选展开）

用法：
  python scripts/align_model_process_flows.py            # 执行写入
  python scripts/align_model_process_flows.py --dry-run  # 只统计
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from database import SessionLocal  # noqa: E402
from engineering_service import normalize_code  # noqa: E402
from model_process_flow_service import (  # noqa: E402
    FLOW_STEP_SET,
    LEGACY_BIND_TO_BASE,
    normalize_mode,
    normalize_modes,
    normalize_steps,
    save_flow,
)
from models import BomModel, ErpSalesOrder, ErpSalesOrderLine, ModelProcessRoute, ProductionOrder  # noqa: E402
from plant_station import to_plant_station  # noqa: E402
from process_route_service import _parse_steps_json  # noqa: E402
from so_eng_process_service import (  # noqa: E402
    _LEGACY_TO_MRS,
    loads_explicit_line_plants,
    loads_line_scan_modes,
)
from sqlalchemy import text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

OPERATOR = "align_mrs"
REMARK = "对齐智硕迁移后订单/加工单工序"


def _plant_to_flow_codes(plants: list[str] | set[str]) -> tuple[list[str], dict[str, str]]:
    """本厂站 → 流程图 steps + modes。"""
    raw_codes: list[str] = []
    modes_hint: dict[str, str] = {}
    for p in plants or []:
        plant = to_plant_station(str(p)) or str(p or "").strip().lower()
        if not plant:
            continue
        if plant in LEGACY_BIND_TO_BASE:
            base = LEGACY_BIND_TO_BASE[plant]
            raw_codes.append(base)
            modes_hint[base] = "bind"
            continue
        # 组装绑料站在本厂仍是 assy；若源站含 bind/routeBind 语义已在上层处理
        if plant in FLOW_STEP_SET or plant in LEGACY_BIND_TO_BASE:
            raw_codes.append(plant)
        else:
            # 未进流程图目录的站：尽量映射常见别名
            alias = {
                "insert": "plugin",
                "pre_oven_aoi": "pre_oven",
                "post_oven_aoi": "post_oven",
                "conformal": "coating",
                "test": "ict",
            }.get(plant)
            if alias:
                raw_codes.append(alias)
    steps = normalize_steps(raw_codes)
    modes = normalize_modes(modes_hint, steps)
    # 绑料站已折叠；保证 modes 默认 single
    for code in steps:
        if code in modes and code in modes_hint:
            modes[code] = normalize_mode(modes_hint[code])
    return steps, modes


def _merge_modes(base: dict[str, str], extra: dict[str, str] | None, steps: list[str]) -> dict[str, str]:
    out = normalize_modes(base or {}, steps)
    for k, v in (extra or {}).items():
        plant = to_plant_station(str(k)) or str(k).strip().lower()
        if plant in out:
            out[plant] = normalize_mode(v)
    return out


def _score(steps: list[str]) -> int:
    return len(steps or [])


def _ic_placeholder(ic: str) -> bool:
    return (ic or "").strip().upper() in ("", "KGW", "GEN")


def _pick_better(
    cur: Optional[dict[str, Any]],
    cand: dict[str, Any],
) -> dict[str, Any]:
    if not cur:
        return cand
    if _score(cand.get("steps") or []) > _score(cur.get("steps") or []):
        return cand
    if _score(cand.get("steps") or []) < _score(cur.get("steps") or []):
        return cur
    # 同分：非占位客户码优先，再比来源 id
    cur_ph = _ic_placeholder(str(cur.get("internal_code") or ""))
    cand_ph = _ic_placeholder(str(cand.get("internal_code") or ""))
    if cur_ph and not cand_ph:
        return cand
    if cand_ph and not cur_ph:
        return cur
    return cand if int(cand.get("src_id") or 0) >= int(cur.get("src_id") or 0) else cur


def collect_from_so_lines(db: Session) -> dict[str, dict[str, Any]]:
    """只认料号：key = normalize_code(model_code)。"""
    out: dict[str, dict[str, Any]] = {}
    rows = (
        db.query(ErpSalesOrderLine, ErpSalesOrder)
        .join(ErpSalesOrder, ErpSalesOrder.id == ErpSalesOrderLine.so_id)
        .filter(ErpSalesOrderLine.major_process_json.isnot(None))
        .filter(ErpSalesOrderLine.major_process_json != "")
        .order_by(ErpSalesOrderLine.id.asc())
        .all()
    )
    for line, so in rows:
        plants = loads_explicit_line_plants(getattr(line, "major_process_json", None))
        if not plants:
            continue
        ic = (getattr(so, "customer_code", None) or "").strip().upper()
        mc = (getattr(line, "material_code", None) or "").strip()
        if not mc:
            continue
        if not ic:
            ic = "GEN"
        steps, modes = _plant_to_flow_codes(plants)
        scan_modes = loads_line_scan_modes(getattr(line, "major_process_json", None))
        modes = _merge_modes(modes, scan_modes, steps)
        if not steps:
            continue
        key = normalize_code(mc)
        cand = {
            "internal_code": ic,
            "model_code": mc,
            "model_name": getattr(line, "material_name", None) or getattr(line, "product_name", None),
            "bom_model_id": None,
            "steps": steps,
            "modes": modes,
            "source": "so_line",
            "src_id": int(line.id or 0),
        }
        out[key] = _pick_better(out.get(key), cand)
    return out


def collect_from_mo(db: Session) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    # bom_model_id → internal_code / model_name
    bom_map: dict[int, BomModel] = {}
    for bom in db.query(BomModel).all():
        bom_map[int(bom.id)] = bom

    rows = (
        db.query(ProductionOrder)
        .filter(ProductionOrder.route_steps.isnot(None))
        .filter(ProductionOrder.route_steps != "")
        .order_by(ProductionOrder.id.asc())
        .all()
    )
    for mo in rows:
        try:
            parsed = json.loads(mo.route_steps or "")
        except Exception:
            continue
        enabled = []
        for s in parsed.get("steps") or []:
            if not s.get("enabled", True):
                continue
            no = str(s.get("route_no") or "").strip()
            if no:
                enabled.append(no)
        if not enabled:
            continue
        steps, modes = _plant_to_flow_codes(enabled)
        if not steps:
            continue
        mc = (mo.material_code or "").strip()
        if not mc:
            continue
        ic = ""
        model_name = mo.material_name
        bom_id = mo.bom_model_id
        if bom_id and int(bom_id) in bom_map:
            bom = bom_map[int(bom_id)]
            ic = (bom.internal_code or "").strip().upper()
            model_name = model_name or bom.model_name
        if not ic:
            # 回退：同料号 BOM 最新一条（优先非 KGW）
            norm = normalize_code(mc)
            candidates = [
                bom
                for bom in bom_map.values()
                if normalize_code(bom.model_code) == norm and (bom.internal_code or "").strip()
            ]
            candidates.sort(key=lambda b: (1 if _ic_placeholder(b.internal_code or "") else 0, -int(b.id or 0)))
            if candidates:
                bom = candidates[0]
                ic = (bom.internal_code or "").strip().upper()
                model_name = model_name or bom.model_name
                bom_id = bom.id
        if not ic:
            ic = "GEN"
        key = normalize_code(mc)
        cand = {
            "internal_code": ic,
            "model_code": mc,
            "model_name": model_name,
            "bom_model_id": int(bom_id) if bom_id else None,
            "steps": steps,
            "modes": modes,
            "source": f"mo:{parsed.get('source') or ''}",
            "src_id": int(mo.id or 0),
        }
        out[key] = _pick_better(out.get(key), cand)
    return out


def collect_from_routes(db: Session) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    rows = db.query(ModelProcessRoute).order_by(ModelProcessRoute.id.asc()).all()
    for row in rows:
        steps_bool = _parse_steps_json(row.steps_json)
        plants: list[str] = []
        for key, on in steps_bool.items():
            if key == "conformal":
                conf = steps_bool.get("conformal") or {}
                if isinstance(conf, dict) and conf.get("enabled"):
                    plants.append("coating")
                continue
            if not on:
                continue
            for plant in _LEGACY_TO_MRS.get(key, ()):
                plants.append(plant)
        steps, modes = _plant_to_flow_codes(plants)
        if not steps:
            continue
        ic = (row.internal_code or "").strip().upper() or "GEN"
        mc = (row.model_code or "").strip()
        if not mc:
            continue
        key = normalize_code(mc)
        cand = {
            "internal_code": ic,
            "model_code": mc,
            "model_name": row.model_name,
            "bom_model_id": row.bom_model_id,
            "steps": steps,
            "modes": modes,
            "source": f"route:{row.source or ''}",
            "src_id": int(row.id or 0),
        }
        out[key] = _pick_better(out.get(key), cand)
    return out


def merge_sources(
    *maps: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """按料号合并；调用顺序后者仅在前者无/更粗时补齐；前者优先。"""
    out: dict[str, dict[str, Any]] = {}
    for mp in maps:
        for key, cand in mp.items():
            cur = out.get(key)
            if not cur:
                out[key] = cand
                continue
            # 已有来源优先 so_line > mo > route；同分取更细
            cur_r = 3 if str(cur.get("source") or "").startswith("so_line") else (
                2 if str(cur.get("source") or "").startswith("mo") else 1
            )
            cand_r = 3 if str(cand.get("source") or "").startswith("so_line") else (
                2 if str(cand.get("source") or "").startswith("mo") else 1
            )
            if cand_r > cur_r:
                out[key] = cand
            elif cand_r == cur_r:
                out[key] = _pick_better(cur, cand)
    return out


def enrich_bom(db: Session, items: dict[str, dict[str, Any]]) -> None:
    boms = db.query(BomModel).filter(BomModel.is_active.is_(True)).all()
    by_model: dict[str, BomModel] = {}
    for bom in boms:
        norm = normalize_code(bom.model_code)
        if not norm:
            continue
        cur = by_model.get(norm)
        if not cur:
            by_model[norm] = bom
            continue
        # 同料号优先非占位内部码
        if _ic_placeholder(cur.internal_code or "") and not _ic_placeholder(bom.internal_code or ""):
            by_model[norm] = bom
    for key, item in items.items():
        bom = by_model.get(key)
        if not bom:
            continue
        if not item.get("bom_model_id"):
            item["bom_model_id"] = bom.id
        if not item.get("model_name"):
            item["model_name"] = bom.model_name
        if _ic_placeholder(str(item.get("internal_code") or "")) and (bom.internal_code or "").strip():
            item["internal_code"] = (bom.internal_code or "").strip().upper()


def run(*, dry_run: bool = False) -> dict[str, Any]:
    db = SessionLocal()
    try:
        so_map = collect_from_so_lines(db)
        mo_map = collect_from_mo(db)
        route_map = collect_from_routes(db)
        # 优先细站：so_line → mo → route
        merged = merge_sources(route_map, mo_map, so_map)
        enrich_bom(db, merged)

        saved = 0
        skipped = 0
        errors: list[str] = []
        by_source: dict[str, int] = defaultdict(int)
        samples: list[dict[str, Any]] = []

        for key, item in sorted(merged.items(), key=lambda x: x[0]):
            steps = item.get("steps") or []
            if not steps:
                skipped += 1
                continue
            src = str(item.get("source") or "")
            by_source[src.split(":")[0]] += 1
            if len(samples) < 12:
                samples.append(
                    {
                        "internal_code": item["internal_code"],
                        "model_code": item["model_code"],
                        "steps": steps,
                        "modes": item.get("modes"),
                        "source": src,
                    }
                )
            if dry_run:
                saved += 1
                continue
            try:
                save_flow(
                    db,
                    internal_code=item["internal_code"],
                    model_code=item["model_code"],
                    steps=steps,
                    modes=item.get("modes"),
                    model_name=item.get("model_name"),
                    bom_model_id=item.get("bom_model_id"),
                    remark=f"{REMARK}|{src}",
                    operator=OPERATOR,
                )
                saved += 1
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{key}: {exc}")

        dedupe_info: dict[str, Any] = {"kept": 0, "deleted": 0, "dup_models": 0}
        if not dry_run:
            from model_process_flow_service import dedupe_flows_by_model

            dedupe_info = dedupe_flows_by_model(db)
            db.commit()

        # 无真实工序的 BOM 机型不硬标已维护
        bom_distinct = db.execute(
            text(
                "select count(*) from ("
                " select distinct upper(trim(internal_code)), upper(trim(model_code))"
                " from bom_models where coalesce(is_active, true)"
                ") t"
            )
        ).scalar()
        flow_count = db.execute(text("select count(*) from model_process_flows")).scalar()

        summary = {
            "dry_run": dry_run,
            "candidates": len(merged),
            "saved": saved,
            "skipped_empty": skipped,
            "errors": errors[:30],
            "error_count": len(errors),
            "by_source": dict(by_source),
            "source_counts": {
                "so_line": len(so_map),
                "mo": len(mo_map),
                "route": len(route_map),
            },
            "bom_distinct": int(bom_distinct or 0),
            "flow_count_after": int(flow_count or 0),
            "unaligned_bom_estimate": max(0, int(bom_distinct or 0) - len(merged)),
            "dedupe": dedupe_info,
            "samples": samples,
            "at": datetime.now().isoformat(timespec="seconds"),
        }
        return summary
    finally:
        db.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    summary = run(dry_run=bool(args.dry_run))
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
