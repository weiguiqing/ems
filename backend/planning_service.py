"""阶段3：MPS/MRP 计划中枢 — 需求收集、单层 BOM 展开、三类计划草案"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from business_rules import SUPPLY_SOURCE_CUSTOMER, SUPPLY_SOURCE_PURCHASE
from doc_number import next_doc_number
from engineering_service import find_bom_models_by_code
from models import (
    BomLine,
    BomModel,
    CustomerForecast,
    CustomerForecastLine,
    ErpSalesOrder,
    ErpSalesOrderLine,
    ErpStockOrder,
    ErpStockOrderLine,
    ErpStockProduct,
    MrpRun,
    OutsourcePlan,
    OutsourcePlanLine,
    PreProductionPlan,
    PreProductionPlanLine,
    ProductionOrder,
    ProductionPlan,
    ProductionPlanLine,
    PurchaseForecast,
    PurchaseForecastLine,
    PurchasePlan,
    PurchasePlanLine,
    WarehouseMaterial,
)

PLAN_TRANSITIONS = {
    "draft": frozenset({"confirmed", "void"}),
    "confirmed": frozenset({"released", "void", "draft"}),  # draft=反审
    "released": frozenset({"void"}),  # 无下游采购单时可作废
    "void": frozenset(),
}

OUTSOURCE_HINTS = ("委外", "外协", "outsource", "OS")

SUPPLY_PURCHASE = "purchase"
SUPPLY_CUSTOMER = "customer"
SUPPLY_NONE = "none"
MAKE_MAKE = "make"
MAKE_OUTSOURCE = "outsource"


def _normalize_plan_supply_source(raw: str | None) -> str:
    """统一采购计划行来源码：customer / 客供 → customer_supply。"""
    v = (raw or "").strip().lower()
    if v in ("customer_supply", "customer", "cust", "客供"):
        return SUPPLY_SOURCE_CUSTOMER
    if v in ("purchase", "buy", "采购"):
        return SUPPLY_SOURCE_PURCHASE
    return SUPPLY_SOURCE_PURCHASE


def _so_material_source_override(demand: dict) -> str | None:
    """销售单「物料来源」覆盖 BOM 元件供料方式。返回 purchase/customer/None(部分采购不覆盖)。"""
    src = (demand.get("material_source") or "").strip()
    if src in ("客供", "customer", "customer_supply", "cust"):
        return SUPPLY_CUSTOMER
    if src in ("采购", "purchase", "buy"):
        return SUPPLY_PURCHASE
    # 部分采购 / 空：按物料主数据
    return None


def _now() -> datetime:
    return datetime.utcnow()


def _touch(row: Any) -> None:
    if hasattr(row, "updated_at"):
        row.updated_at = _now()


def _is_outsource_process(process: str | None) -> bool:
    p = (process or "").strip()
    if not p:
        return False
    low = p.lower()
    return any(h.lower() in low or h in p for h in OUTSOURCE_HINTS)


def _material_modes(db: Session, material_code: str) -> tuple[str, str]:
    """返回 (supply_mode, make_mode)。无主数据时默认 采购 + 自制。"""
    code = (material_code or "").strip()
    if not code:
        return SUPPLY_PURCHASE, MAKE_MAKE
    row = (
        db.query(ErpStockProduct)
        .filter(ErpStockProduct.material_code == code, ErpStockProduct.is_active.is_(True))
        .first()
    )
    if not row:
        return SUPPLY_PURCHASE, MAKE_MAKE
    supply = (getattr(row, "supply_mode", None) or SUPPLY_PURCHASE).strip().lower() or SUPPLY_PURCHASE
    make = (getattr(row, "make_mode", None) or MAKE_MAKE).strip().lower() or MAKE_MAKE
    if supply not in (SUPPLY_PURCHASE, SUPPLY_CUSTOMER, SUPPLY_NONE):
        supply = SUPPLY_PURCHASE
    if make not in (MAKE_MAKE, MAKE_OUTSOURCE):
        make = MAKE_MAKE
    return supply, make


def _resolve_bom_id(db: Session, *, bom_model_id: Optional[int], material_code: str) -> Optional[int]:
    if bom_model_id:
        bom = db.query(BomModel).filter(BomModel.id == bom_model_id, BomModel.is_active.is_(True)).first()
        return bom.id if bom else None
    code = (material_code or "").strip()
    if not code:
        return None
    found = find_bom_models_by_code(db, code)
    return found[0].id if found else None


def _available_qty(
    db: Session,
    material_code: str,
    *,
    owners: list[str] | tuple[str, ...] | None = None,
) -> float:
    """可用库存。owners 为空则跨货主汇总（兼容旧调用）；有值则只统计这些货主。

    未指定 owners 时仍排除线边（采购/MRP 不把部门线边当厂内可用）；
    指定 owners 含本单线边货主时，齐套运算可计入线边结存。
    """
    code = (material_code or "").strip()
    if not code:
        return 0.0
    q = db.query(WarehouseMaterial).filter(WarehouseMaterial.material_code == code)
    own = []
    if owners:
        own = [o.strip().lower() for o in owners if (o or "").strip()]
        if not own:
            return 0.0
    rows = q.all()
    total = 0.0
    from master_data_service import is_line_side_owner

    for r in rows:
        cid = (r.customer_id or "").strip()
        if own:
            if cid.strip().lower() not in own:
                continue
        elif is_line_side_owner(cid):
            # 无货主范围：排除线边，避免采购把线边当厂内库存
            continue
        total += max(0.0, float(r.qty or 0) - float(r.locked_qty or 0))
    return round(total, 4)


# —— 需求收集 ——


def collect_demands(
    db: Session,
    *,
    so_ids: list[int] | None = None,
    stock_ids: list[int] | None = None,
    include_forecasts: bool = True,
) -> list[dict]:
    """收集可进计划的需求行。

    Sprint-4：必须指定 so_ids 和/或 stock_ids，禁止无范围扫全库开放单。
    行数据一次 IN 查询，避免按单 N+1。
    """
    demands: list[dict] = []
    scoped = so_ids is not None or stock_ids is not None
    if not scoped:
        raise ValueError("请指定销售订单或备货单后再跑 MRP（禁止无筛选全量，以免卡死）")

    if so_ids is not None:
        id_list = [int(x) for x in (so_ids or []) if x]
        if id_list:
            sos = (
                db.query(ErpSalesOrder)
                .filter(
                    ErpSalesOrder.id.in_(id_list),
                    ErpSalesOrder.status.in_(("confirmed", "planning", "executing", "partial_shipped")),
                )
                .order_by(ErpSalesOrder.id)
                .all()
            )
            so_by = {int(s.id): s for s in sos}
            lines = (
                db.query(ErpSalesOrderLine)
                .filter(ErpSalesOrderLine.so_id.in_(list(so_by.keys())))
                .order_by(ErpSalesOrderLine.so_id, ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
                .all()
            )
            # 分批工程核对：partial 快照只收已核行
            conf_by_so: dict[int, set[int] | None] = {}
            try:
                from sales_service import eng_confirmed_line_id_set

                for so in sos:
                    conf_by_so[int(so.id)] = eng_confirmed_line_id_set(so)
            except Exception:
                conf_by_so = {}
            for ln in lines:
                so = so_by.get(int(ln.so_id))
                if not so:
                    continue
                conf_ids = conf_by_so.get(int(so.id))
                if conf_ids is not None and int(ln.id or 0) not in conf_ids:
                    continue
                demands.append(
                    {
                        "source_type": "sales",
                        "source_id": so.id,
                        "source_no": so.so_no,
                        "source_line_id": ln.id,
                        "customer_name": so.customer_name or "",
                        "customer_code": (so.customer_code or "").strip(),
                        "material_code": ln.material_code or "",
                        "material_name": ln.material_name or "",
                        "qty": float(ln.qty or 0),
                        "unit": ln.unit or "PCS",
                        "due_date": (ln.due_date or so.delivery_date or "").strip(),
                        "bom_model_id": ln.bom_model_id,
                        # 录单四项来源：物料来源驱动采购计划行客供/采购
                        "material_source": (getattr(so, "material_source", None) or "").strip(),
                        "stencil_source": (getattr(so, "stencil_source", None) or "").strip(),
                        "wave_fixture_source": (getattr(so, "wave_fixture_source", None) or "").strip(),
                        "test_fixture_source": (getattr(so, "test_fixture_source", None) or "").strip(),
                    }
                )

    if stock_ids is not None:
        id_list = [int(x) for x in (stock_ids or []) if x]
        if id_list:
            sts = (
                db.query(ErpStockOrder)
                .filter(
                    ErpStockOrder.id.in_(id_list),
                    ErpStockOrder.status.in_(("confirmed", "planning")),
                )
                .order_by(ErpStockOrder.id)
                .all()
            )
            st_by = {int(s.id): s for s in sts}
            lines = (
                db.query(ErpStockOrderLine)
                .filter(ErpStockOrderLine.stock_id.in_(list(st_by.keys())))
                .order_by(ErpStockOrderLine.stock_id, ErpStockOrderLine.sort_order, ErpStockOrderLine.id)
                .all()
            )
            for ln in lines:
                st = st_by.get(int(ln.stock_id))
                if not st:
                    continue
                demands.append(
                    {
                        "source_type": "stock",
                        "source_id": st.id,
                        "source_no": st.stock_no,
                        "source_line_id": ln.id,
                        "customer_name": st.customer_name or "",
                        "material_code": ln.material_code or "",
                        "material_name": ln.material_name or "",
                        "qty": float(ln.qty or 0),
                        "unit": ln.unit or "PCS",
                        "due_date": ln.due_date or "",
                        "bom_model_id": ln.bom_model_id,
                    }
                )

    # 预告仅在「显式只要预告」场景不再默认全量；scoped 下忽略 include_forecasts 全表扫
    if include_forecasts and so_ids is None and stock_ids is None:
        for fc in db.query(CustomerForecast).filter(CustomerForecast.status == "confirmed").all():
            lines = (
                db.query(CustomerForecastLine)
                .filter(CustomerForecastLine.forecast_id == fc.id)
                .order_by(CustomerForecastLine.sort_order, CustomerForecastLine.id)
                .all()
            )
            for ln in lines:
                demands.append(
                    {
                        "source_type": "customer_forecast",
                        "source_id": fc.id,
                        "source_no": fc.forecast_no,
                        "source_line_id": ln.id,
                        "customer_name": fc.customer_name or "",
                        "material_code": ln.material_code or "",
                        "material_name": ln.material_name or "",
                        "qty": float(ln.qty or 0),
                        "unit": ln.unit or "PCS",
                        "due_date": ln.due_date or "",
                        "bom_model_id": ln.bom_model_id,
                    }
                )

    kept = [d for d in demands if d["qty"] > 0 and (d["material_code"] or d["material_name"])]
    _attach_issued_sets(db, kept)
    return kept


def _issued_sets_by_so_material(db: Session, so_ids: list[int]) -> dict[tuple[int, str], float]:
    """销售订单 + 成品料号 → 已确认领料套数。加工单作废不计入。"""
    ids = [int(i) for i in so_ids if i]
    if not ids:
        return {}
    rows = (
        db.query(ProductionOrder)
        .filter(ProductionOrder.source_so_id.in_(ids), ProductionOrder.status != "void")
        .all()
    )
    out: dict[tuple[int, str], float] = {}
    for mo in rows:
        key = (int(mo.source_so_id or 0), (mo.material_code or "").strip().lower())
        out[key] = round(out.get(key, 0.0) + float(mo.issued_sets or 0), 4)
    return out


def _attach_issued_sets(db: Session, demands: list[dict]) -> None:
    """把加工单已领套数挂到对应销售需求上。同一单同一成品多行时按行顺序分，不重复占用。"""
    so_ids = [int(d["source_id"]) for d in demands if d.get("source_type") == "sales" and d.get("source_id")]
    left = _issued_sets_by_so_material(db, so_ids)
    for d in demands:
        if d.get("source_type") != "sales":
            d["issued_sets"] = 0.0
            continue
        key = (int(d["source_id"]), (d.get("material_code") or "").strip().lower())
        have = float(left.get(key) or 0)
        take = round(min(have, float(d.get("qty") or 0)), 4)
        d["issued_sets"] = take
        left[key] = round(have - take, 4)


OWN_STOCK_OWNERS = ("internal", "kgw")

_CUSTOMER_BASE_RE = re.compile(r"^(A\d{2,4})(?:-\d+)?$", re.IGNORECASE)
_CODE_RE = re.compile(r"^A\d{2,4}$", re.IGNORECASE)


def resolve_stock_owner_code(customer_key: str) -> str:
    """入库落账货主：统一为客户码（如 A061 / A123），不用 feilisi 等内部 id。"""
    raw = (customer_key or "").strip()
    if not raw:
        return ""
    if raw.lower().startswith("ems:"):
        raw = raw.split(":", 1)[1].strip()
    try:
        from config import get_engineering_customers

        for c in get_engineering_customers():
            cid = (c.get("customer_id") or "").strip()
            name = (c.get("name") or "").strip()
            aliases = [str(a).strip() for a in (c.get("customer_id_aliases") or []) if str(a).strip()]
            keys = {x for x in (cid, name, *aliases) if x}
            keys_u = {x.upper() for x in keys}
            if raw not in keys and raw.upper() not in keys_u:
                continue
            if _CODE_RE.match(name):
                return name.upper()
            if _CODE_RE.match(cid):
                return cid.upper()
            for a in aliases:
                if _CODE_RE.match(a):
                    return a.upper()
            return name or cid or raw
    except Exception:
        pass
    if _CODE_RE.match(raw):
        return raw.upper()
    m = _CUSTOMER_BASE_RE.match(raw)
    if m:
        return m.group(1).upper()
    return raw


def stock_owner_aliases(customer_code: str) -> list[str]:
    """订单/BOM 客户码 → 库存货主候选（不含厂内仓）。

    WarehouseMaterial.customer_id 存的是仓码字符串（如 A096、internal），
    不是 ErpCustomer 表主键。订单常见 A096-1，同步仓名解析多为 A096。
    """
    raw = (customer_code or "").strip()
    if not raw:
        return []
    # 去掉工程前缀 ems:xxx
    if raw.lower().startswith("ems:"):
        raw = raw.split(":", 1)[1].strip()
    out: list[str] = [raw]
    code = resolve_stock_owner_code(raw)
    if code and code not in out:
        out.append(code)
    m = _CUSTOMER_BASE_RE.match(raw)
    if m:
        base = m.group(1).upper()
        out.append(base)
        # 若订单是主码，同步若曾落成 A096-1 也能命中（查询侧用 ilike 前缀时另议）
        if raw.upper() == base:
            out.append(f"{base}-1")
    # 工程客户：A123 ↔ feilisi 等同组互查
    try:
        from config import get_engineering_customers

        for c in get_engineering_customers():
            cid = (c.get("customer_id") or "").strip()
            name = (c.get("name") or "").strip()
            aliases = [str(a).strip() for a in (c.get("customer_id_aliases") or []) if str(a).strip()]
            group = [x for x in (cid, name, *aliases) if x]
            group_u = {x.upper() for x in group}
            if raw.upper() in group_u or (code and code.upper() in group_u):
                out.extend(group)
    except Exception:
        pass
    seen: set[str] = set()
    uniq: list[str] = []
    for o in out:
        k = o.lower()
        if not o or k in seen:
            continue
        seen.add(k)
        uniq.append(o)
    return uniq


def kitting_stock_owners(
    customer_code: str,
    *,
    include_plant: bool = True,
    so_no: str = "",
    include_line_side: bool = True,
) -> list[str]:
    """齐套用货主列表：厂内自购 + 客户码别名 + 本单线边仓。

    线边按工序×客户×订单分仓（LS-SMT|客户|订单号）；计入后订单进度不再把「已在本单线边」判成缺料。
    未分单裸仓（只有 LS-SMT / LS-DIP / LS-ASSY）不参与任何销售订单的欠料覆盖。
    """
    owners: list[str] = []
    if include_plant:
        owners.extend(OWN_STOCK_OWNERS)
    aliases = stock_owner_aliases(customer_code)
    owners.extend(aliases)
    if include_line_side:
        from master_data_service import LINE_SIDE_OWNERS, build_line_side_owner

        so = (so_no or "").strip()
        custs = [c for c in aliases if (c or "").strip()] or (
            [(customer_code or "").strip()] if (customer_code or "").strip() else []
        )
        for bin_u in LINE_SIDE_OWNERS:
            # 裸仓没有客户|订单，不能抵任意销售订单的欠料
            for cust in custs:
                try:
                    if so:
                        owners.append(
                            build_line_side_owner(bin_code=bin_u, customer_code=cust, so_no=so)
                        )
                    owners.append(build_line_side_owner(bin_code=bin_u, customer_code=cust, so_no=""))
                except ValueError:
                    continue
    seen: set[str] = set()
    uniq: list[str] = []
    for o in owners:
        k = (o or "").strip().lower()
        if not k or k in seen:
            continue
        seen.add(k)
        uniq.append(o.strip())
    return uniq


def owner_stock_coverage(db: Session, customer_code: str) -> dict:
    """客户货主下正库存行数（用于齐套页提示仓未同步）。"""
    aliases = stock_owner_aliases(customer_code)
    rows = 0
    by_owner: dict[str, int] = {}
    if aliases:
        q = (
            db.query(WarehouseMaterial.customer_id, func.count(WarehouseMaterial.id))
            .filter(
                WarehouseMaterial.customer_id.in_(aliases),
                WarehouseMaterial.qty > 0,
            )
            .group_by(WarehouseMaterial.customer_id)
            .all()
        )
        for cid, n in q:
            by_owner[str(cid)] = int(n or 0)
            rows += int(n or 0)
    hint = ""
    if customer_code and rows < 5:
        hint = (
            f"客户货主 {','.join(aliases) or customer_code} 正库存仅 {rows} 行；"
            "请核对库管王仓名是否含客户码（如 A001物料仓）。无客户码的仓会落入 internal。"
        )
    return {
        "customer_code": (customer_code or "").strip(),
        "owners": aliases,
        "positive_rows": rows,
        "by_owner": by_owner,
        "hint": hint,
    }


def _owner_buckets(db: Session, material_code: str) -> dict[str, float]:
    """料号下各货主剩余可用量（含线边；是否计入由 kitting_stock_owners / owners 过滤）。"""
    code = (material_code or "").strip()
    buckets: dict[str, float] = {}
    if not code:
        return buckets

    rows = db.query(WarehouseMaterial).filter(WarehouseMaterial.material_code == code).all()
    for r in rows:
        cid_raw = (r.customer_id or "").strip()
        if not cid_raw:
            continue
        cid = cid_raw.lower()
        qty = max(0.0, float(r.qty or 0) - float(r.locked_qty or 0))
        buckets[cid] = round(buckets.get(cid, 0.0) + qty, 4)
    return buckets


def _location_key_label(owner: str) -> tuple[str, str]:
    """货主 → (仓码, 展示名)：主仓 / SMT线边仓 / DIP线边仓 / 组装线边仓。"""
    from master_data_service import LINE_SIDE_LABELS, is_line_side_owner, line_side_bin

    raw = (owner or "").strip()
    if is_line_side_owner(raw):
        bin_u = line_side_bin(raw)
        return bin_u, LINE_SIDE_LABELS.get(bin_u, bin_u or "线边仓")
    return "WH", "主仓"


def _summarize_stock_locations(used_by_owner: dict[str, float]) -> tuple[list[dict], str]:
    """占用来源汇总为仓别明细 + 一行文案（如「主仓 100 / SMT线边仓 500」）。"""
    buckets: dict[str, float] = {}
    labels: dict[str, str] = {}
    for owner, qty in (used_by_owner or {}).items():
        q = round(float(qty or 0), 4)
        if q <= 1e-9:
            continue
        key, lab = _location_key_label(owner)
        buckets[key] = round(buckets.get(key, 0.0) + q, 4)
        labels[key] = lab
    order = ("WH", "LS-SMT", "LS-DIP", "LS-ASSY")
    locs: list[dict] = []
    for k in order:
        if k in buckets:
            locs.append({"code": k, "label": labels[k], "qty": buckets[k]})
    for k, q in buckets.items():
        if k not in order:
            locs.append({"code": k, "label": labels.get(k, k), "qty": q})
    text = " / ".join(f"{x['label']} {float(x['qty']):g}" for x in locs)
    return locs, text


def _alloc_stock(
    db: Session,
    pool: dict[str, dict[str, float]],
    material_code: str,
    owners: list[str],
    required: float,
) -> tuple[float, dict[str, float]]:
    """按交期先后占用库存。返回 (本行可用量, 各货主扣减量)，并从池里扣掉。"""
    code = (material_code or "").strip()
    if not code:
        return 0.0, {}
    if code not in pool:
        pool[code] = _owner_buckets(db, code)
    buckets = pool[code]
    own = [o.strip().lower() for o in owners if (o or "").strip()]
    avail = round(sum(float(buckets.get(o) or 0) for o in own), 4)
    take = round(min(max(float(required or 0), 0.0), avail), 4)
    left = take
    used: dict[str, float] = {}
    for o in own:
        if left <= 1e-9:
            break
        have = float(buckets.get(o) or 0)
        use = min(have, left)
        if use > 1e-9:
            buckets[o] = round(have - use, 4)
            used[o] = round(float(used.get(o) or 0) + use, 4)
            left = round(left - use, 4)
    return take, used


def _supply_mode_label(mode: str) -> str:
    if mode == SUPPLY_CUSTOMER:
        return "客供"
    if mode == SUPPLY_NONE:
        return "不采购"
    return "自购"


KIT_FLOW_LABELS = {
    "ready": "齐料",
    "partial": "部分缺料",
    "shortage": "缺料",
    "no_bom": "无BOM",
    "empty_bom": "BOM为空",
    "empty": "无需求行",
}


def summarize_kitting_from_exploded(exploded: list[dict], *, include_lines: bool = False) -> dict:
    """把 MRP 展开结果收成一单齐料结论。include_lines 才带全表明细。"""
    shortages: list[dict] = []
    lines: list[dict] = []
    line_statuses: list[str] = []
    component_count = 0
    for ex in exploded or []:
        st = str(ex.get("kitting_status") or "no_bom")
        line_statuses.append(st)
        demand = ex.get("demand") or {}
        fg = (demand.get("material_code") or "").strip()
        comps = ex.get("components") or []
        component_count += len(comps)
        for c in comps:
            gap = round(float(c.get("shortage_qty") or 0), 4)
            sm = str(c.get("supply_mode") or "")
            short = gap > 1e-9
            row = {
                "fg_code": fg,
                "material_code": (c.get("material_code") or "").strip(),
                "material_name": c.get("material_name") or "",
                "spec": (c.get("spec") or "").strip(),
                "required_qty": round(float(c.get("required_qty") or 0), 4),
                "available_qty": round(float(c.get("available_qty") or 0), 4),
                "shortage_qty": gap if short else 0.0,
                "unit": c.get("unit") or "PCS",
                "supply_mode": sm,
                "supply_label": _supply_mode_label(sm),
                "line_status": "shortage" if short else "ready",
                "line_status_label": "缺料" if short else "齐料",
            }
            if include_lines:
                lines.append(row)
            if short:
                shortages.append(row)
    if not exploded:
        overall = "empty"
    elif all(s == "ready" for s in line_statuses) and component_count:
        overall = "ready"
    elif all(s in ("no_bom", "empty_bom") for s in line_statuses):
        overall = line_statuses[0]
    elif shortages and any(s == "ready" for s in line_statuses):
        overall = "partial"
    elif shortages:
        overall = "shortage" if len(shortages) >= max(component_count, 1) else "partial"
    elif component_count:
        overall = "ready"
    else:
        overall = line_statuses[0] if line_statuses else "empty"

    ready = overall == "ready"
    label = KIT_FLOW_LABELS.get(overall, overall)
    if ready:
        message = f"齐料（BOM {component_count} 项库存均够）"
    elif overall in ("no_bom", "empty_bom"):
        message = "未齐料：本单没有可用 BOM，无法对照库存"
    elif overall == "empty":
        message = "未齐料：订单没有可运算的明细行"
    else:
        message = f"{label}：缺 {len(shortages)} 项（需 {component_count} 项）"
    result = {
        "ready": ready,
        "status": overall,
        "status_label": label,
        "component_count": component_count,
        "shortage_count": len(shortages),
        "message": message,
    }
    if include_lines:
        result["lines"] = lines
        result["shortages"] = shortages
    else:
        result["shortages"] = shortages[:40]
    return result


def compute_so_kitting(db: Session, so_id: int, *, include_lines: bool = False) -> dict:
    """按当前库存重算一单齐料（与 MRP 同一套展开规则）。"""
    demands = collect_demands(db, so_ids=[int(so_id)], stock_ids=None, include_forecasts=False)
    if not demands:
        kit = summarize_kitting_from_exploded([], include_lines=include_lines)
        kit["so_id"] = int(so_id)
        return kit
    demands.sort(
        key=lambda d: (
            d.get("due_date") or "9999-99-99",
            int(d.get("source_id") or 0),
            int(d.get("source_line_id") or 0),
        )
    )
    stock_pool: dict[str, dict[str, float]] = {}
    exploded = [explode_demand(db, d, stock_pool=stock_pool) for d in demands]
    kit = summarize_kitting_from_exploded(exploded, include_lines=include_lines)
    kit["so_id"] = int(so_id)
    kit["so_no"] = demands[0].get("source_no") or ""
    kit["customer_name"] = demands[0].get("customer_name") or ""
    return kit


def latest_mrp_run_for_so(db: Session, so_id: int) -> MrpRun | None:
    sid = str(int(so_id))
    return (
        db.query(MrpRun)
        .filter(
            MrpRun.status != "void",
            or_(
                MrpRun.source_so_ids == sid,
                MrpRun.source_so_ids.like(f"{sid},%"),
                MrpRun.source_so_ids.like(f"%,{sid}"),
                MrpRun.source_so_ids.like(f"%,{sid},%"),
            ),
        )
        .order_by(MrpRun.id.desc())
        .first()
    )


def explode_demand(db: Session, demand: dict, stock_pool: dict[str, dict[str, float]] | None = None) -> dict:
    """单层 BOM：成品进生产/委外；元件缺口按 MC 供料 + PC 制造方式分流。"""
    qty = float(demand["qty"] or 0)
    bom_id = _resolve_bom_id(db, bom_model_id=demand.get("bom_model_id"), material_code=demand["material_code"])
    fg_supply, fg_make = _material_modes(db, demand["material_code"])
    demand_customer = (demand.get("customer_code") or "").strip()
    production = None
    outsource_fg = None
    base_fg = {
        "material_code": demand["material_code"],
        "material_name": demand["material_name"],
        "qty": qty,
        "unit": demand.get("unit") or "PCS",
        "due_date": demand.get("due_date") or "",
        "bom_model_id": bom_id,
        "source_type": demand["source_type"],
        "source_no": demand["source_no"],
        "source_so_id": demand["source_id"] if demand["source_type"] == "sales" else None,
    }
    if fg_make == MAKE_OUTSOURCE:
        outsource_fg = {
            **base_fg,
            "process": "整单委外",
            "remark": f"成品委外 {demand['source_no']}（PC）",
        }
    else:
        production = {
            **base_fg,
            "remark": f"成品自制 {demand['source_no']}",
        }

    purchase: list[dict] = []
    outsource: list[dict] = []
    if outsource_fg:
        outsource.append(outsource_fg)
    kit_status = "no_bom"
    kit_details: list[dict] = []

    if bom_id:
        lines = (
            db.query(BomLine)
            .filter(BomLine.bom_model_id == bom_id, BomLine.is_active.is_(True))
            .order_by(BomLine.sort_order, BomLine.id)
            .all()
        )
        kit_status = "ready" if lines else "empty_bom"
        shortage_n = 0
        issued_sets = min(max(float(demand.get("issued_sets") or 0), 0.0), qty)
        for line in lines:
            qty_per = float(line.qty_per or 0)
            required = round(qty_per * qty, 4)
            # 已领套数已从仓库扣走，不再拿仓库剩余去判欠料。只对还没领的套数占库存。
            covered = round(min(required, qty_per * issued_sets), 4)
            need_stock = round(max(0.0, required - covered), 4)
            supply_mode, make_mode = _material_modes(db, line.material_code or "")
            # 销售单「物料来源=客供/采购」优先于物料主数据；部分采购仍看主数据
            so_override = _so_material_source_override(demand)
            if so_override:
                supply_mode = so_override
            process = line.process or ""
            if make_mode != MAKE_OUTSOURCE and _is_outsource_process(process):
                make_mode = MAKE_OUTSOURCE
            # 厂内库存 + 客户码别名 + 本单线边仓。纯客供料不掺 internal。
            owners: list[str] = []
            avail = 0.0
            used_by_owner: dict[str, float] = {}
            if supply_mode == SUPPLY_NONE:
                avail = 0.0
            else:
                owners = kitting_stock_owners(
                    demand_customer,
                    include_plant=(supply_mode != SUPPLY_CUSTOMER),
                    so_no=(demand.get("source_no") or demand.get("external_po_no") or ""),
                )
                if need_stock <= 1e-9:
                    avail = 0.0
                elif stock_pool is not None:
                    avail, used_by_owner = _alloc_stock(
                        db, stock_pool, line.material_code or "", owners, need_stock
                    )
                elif owners:
                    # 无共享池时仍按货主顺序「虚拟占库」，以便明细标仓
                    tmp_pool: dict[str, dict[str, float]] = {}
                    avail, used_by_owner = _alloc_stock(
                        db, tmp_pool, line.material_code or "", owners, need_stock
                    )
            stock_locations, stock_location_label = _summarize_stock_locations(used_by_owner)
            shortage = round(max(0.0, need_stock - avail), 4) if need_stock > 1e-9 else 0.0
            detail = {
                "material_code": line.material_code or "",
                "material_name": line.material_name or "",
                "spec": (getattr(line, "spec", None) or "").strip(),
                "qty_per": qty_per,
                "required_qty": required,
                "issued_qty": covered,
                "available_qty": avail,
                "shortage_qty": shortage,
                "unit": line.unit or "PCS",
                "process": process,
                "supply_mode": supply_mode,
                "make_mode": make_mode,
                "stock_owners": owners,
                "stock_locations": stock_locations,
                "stock_location_label": stock_location_label,
            }
            kit_details.append(detail)
            if shortage <= 0:
                continue
            if supply_mode == SUPPLY_NONE:
                continue
            shortage_n += 1
            row = {
                "material_code": detail["material_code"],
                "material_name": detail["material_name"],
                "qty": shortage,
                "unit": detail["unit"],
                "due_date": demand.get("due_date") or "",
                "source_type": demand["source_type"],
                "source_no": demand["source_no"],
                "source_so_id": demand["source_id"] if demand["source_type"] == "sales" else None,
                "process": detail["process"],
                "remark": f"缺口来自 {demand['source_no']} / {demand['material_code']}",
            }
            if make_mode == MAKE_OUTSOURCE:
                outsource.append({**row, "remark": row["remark"] + "（PC委外）"})
            elif supply_mode == SUPPLY_CUSTOMER:
                # 客供：不进采购计划、不下推采购单
                continue
            else:
                purchase.append(
                    {
                        **row,
                        "supply_source": SUPPLY_SOURCE_PURCHASE,
                        "remark": row["remark"] + "（MC采购）",
                    }
                )
        if shortage_n == 0 and lines:
            kit_status = "ready"
        elif shortage_n == len(lines):
            kit_status = "shortage"
        elif shortage_n > 0:
            kit_status = "partial"

    return {
        "demand": demand,
        "bom_model_id": bom_id,
        "kitting_status": kit_status,
        "production": production,
        "purchase": purchase,
        "outsource": outsource,
        "component_count": len(kit_details),
        "components": kit_details,
        "fg_supply_mode": fg_supply,
        "fg_make_mode": fg_make,
    }


def preview_mrp(
    db: Session,
    *,
    so_ids: list[int] | None = None,
    stock_ids: list[int] | None = None,
    include_forecasts: bool = False,
) -> dict:
    demands = collect_demands(db, so_ids=so_ids, stock_ids=stock_ids, include_forecasts=include_forecasts)
    if not demands:
        if so_ids:
            raise ValueError("没有可进计划的需求：订单没有明细行（料号/数量）。请先同步库管王明细，或在订单资料补行后再跑 MRP")
        raise ValueError("没有可进计划的需求（请先确认销售订单/备货单）")
    demands.sort(
        key=lambda d: (
            d.get("due_date") or "9999-99-99",
            int(d.get("source_id") or 0),
            int(d.get("source_line_id") or 0),
        )
    )
    stock_pool: dict[str, dict[str, float]] = {}
    exploded = [explode_demand(db, d, stock_pool=stock_pool) for d in demands]
    purchase_agg: dict[str, dict] = {}
    outsource_agg: dict[str, dict] = {}
    production_rows = []
    for ex in exploded:
        if ex.get("production"):
            production_rows.append(ex["production"])
        for p in ex["purchase"]:
            src = _normalize_plan_supply_source(p.get("supply_source"))
            p = {**p, "supply_source": src}
            key = f"{p['material_code']}|{src}"
            if key not in purchase_agg:
                purchase_agg[key] = {**p}
            else:
                purchase_agg[key]["qty"] = round(purchase_agg[key]["qty"] + p["qty"], 4)
        for o in ex["outsource"]:
            key = o["material_code"]
            if key not in outsource_agg:
                outsource_agg[key] = {**o}
            else:
                outsource_agg[key]["qty"] = round(outsource_agg[key]["qty"] + o["qty"], 4)
    return {
        "demand_count": len(demands),
        "demands": demands,
        "exploded": exploded,
        "production_lines": production_rows,
        "purchase_lines": list(purchase_agg.values()),
        "outsource_lines": list(outsource_agg.values()),
        "aps_note": "APS 一期：排产计划生成后，请到 SMT/DIP 排产挂单（产能日历二期加深）",
    }


def generate_mrp(
    db: Session,
    *,
    so_ids: list[int] | None = None,
    stock_ids: list[int] | None = None,
    include_forecasts: bool = False,
    advance_status: bool = True,
    user: str = "",
) -> dict:
    if so_ids:
        from so_eng_process_service import so_needs_eng_process

        for sid in so_ids:
            so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == int(sid)).first()
            if not so:
                continue
            plans_chk = {
                "purchase": db.query(PurchasePlanLine.id)
                .filter(PurchasePlanLine.source_so_id == so.id)
                .limit(1)
                .first(),
                "production": db.query(ProductionPlanLine.id)
                .filter(ProductionPlanLine.source_so_id == so.id)
                .limit(1)
                .first(),
                "outsource": db.query(OutsourcePlanLine.id)
                .filter(OutsourcePlanLine.source_so_id == so.id)
                .limit(1)
                .first(),
            }
            has_plan = bool(plans_chk["purchase"] or plans_chk["production"] or plans_chk["outsource"])
            has_mo = (
                db.query(ProductionOrder.id)
                .filter(ProductionOrder.source_so_id == so.id, ProductionOrder.status != "void")
                .limit(1)
                .first()
                is not None
            )
            lines = (
                db.query(ErpSalesOrderLine)
                .filter(ErpSalesOrderLine.so_id == so.id)
                .all()
            )
            has_shipped = any(float(ln.shipped_qty or 0) > 0 for ln in lines)
            if so_needs_eng_process(so, has_plan=has_plan, has_mo=has_mo, has_shipped=has_shipped):
                raise ValueError(f"销售单 {so.so_no} 请先由工程完成 BOM 与生产工艺核对，再跑 MRP")

    preview = preview_mrp(db, so_ids=so_ids, stock_ids=stock_ids, include_forecasts=include_forecasts)

    # 客供订单无采购缺口时不生成采购计划（不推采购）
    pur: PurchasePlan | None = None
    if preview["purchase_lines"]:
        pur = PurchasePlan(
            plan_no=next_doc_number(db, "purchase_plan"),
            status="draft",
            remark="MRP 生成",
            created_by=user,
        )
        db.add(pur)
        db.flush()
        for i, ln in enumerate(preview["purchase_lines"]):
            db.add(
                PurchasePlanLine(
                    plan_id=pur.id,
                    sort_order=i,
                    material_code=ln["material_code"],
                    material_name=ln.get("material_name") or "",
                    qty=ln["qty"],
                    unit=ln.get("unit") or "PCS",
                    due_date=ln.get("due_date") or "",
                    source_type=ln.get("source_type") or "",
                    source_no=ln.get("source_no") or "",
                    source_so_id=ln.get("source_so_id"),
                    supply_source=_normalize_plan_supply_source(ln.get("supply_source")),
                    promise_date=(ln.get("promise_date") or ln.get("due_date") or "").strip()[:16],
                    remark=ln.get("remark") or "",
                )
            )

    prod: ProductionPlan | None = None
    if preview["production_lines"]:
        prod = ProductionPlan(
            plan_no=next_doc_number(db, "production_plan"),
            status="draft",
            remark="MRP 生成",
            created_by=user,
        )
        db.add(prod)
        db.flush()
        for i, ln in enumerate(preview["production_lines"]):
            db.add(
                ProductionPlanLine(
                    plan_id=prod.id,
                    sort_order=i,
                    material_code=ln["material_code"],
                    material_name=ln.get("material_name") or "",
                    qty=ln["qty"],
                    unit=ln.get("unit") or "PCS",
                    due_date=ln.get("due_date") or "",
                    bom_model_id=ln.get("bom_model_id"),
                    source_type=ln.get("source_type") or "",
                    source_no=ln.get("source_no") or "",
                    source_so_id=ln.get("source_so_id"),
                    remark=ln.get("remark") or "",
                )
            )

    outs: OutsourcePlan | None = None
    if preview["outsource_lines"]:
        outs = OutsourcePlan(
            plan_no=next_doc_number(db, "outsource_plan"),
            status="draft",
            remark="MRP 生成",
            created_by=user,
        )
        db.add(outs)
        db.flush()
        for i, ln in enumerate(preview["outsource_lines"]):
            db.add(
                OutsourcePlanLine(
                    plan_id=outs.id,
                    sort_order=i,
                    material_code=ln["material_code"],
                    material_name=ln.get("material_name") or "",
                    qty=ln["qty"],
                    unit=ln.get("unit") or "PCS",
                    due_date=ln.get("due_date") or "",
                    process=ln.get("process") or "",
                    source_type=ln.get("source_type") or "",
                    source_no=ln.get("source_no") or "",
                    source_so_id=ln.get("source_so_id"),
                    remark=ln.get("remark") or "",
                )
            )

    kit = summarize_kitting_from_exploded(preview.get("exploded") or [])

    if not pur and not prod and not outs:
        if not kit.get("ready"):
            tips = []
            for s in (kit.get("shortages") or [])[:6]:
                tips.append(
                    f"{s.get('material_code')} 需{s.get('required_qty')} 有{s.get('available_qty')} 缺{s.get('shortage_qty')}"
                )
            extra = "；".join(tips) if tips else (kit.get("message") or "未齐料")
            raise ValueError(f"MRP 未产生计划且未齐料：{extra}")

    so_id_set = sorted(
        {
            d["source_id"]
            for d in preview["demands"]
            if d["source_type"] == "sales"
        }
    )
    stock_id_set = sorted(
        {
            d["source_id"]
            for d in preview["demands"]
            if d["source_type"] == "stock"
        }
    )

    run = MrpRun(
        run_no=next_doc_number(db, "mrp_run"),
        status="generated",
        source_so_ids=",".join(str(i) for i in so_id_set),
        source_stock_ids=",".join(str(i) for i in stock_id_set),
        demand_count=preview["demand_count"],
        purchase_plan_id=pur.id if pur else None,
        production_plan_id=prod.id if prod else None,
        outsource_plan_id=outs.id if outs else None,
        summary=json.dumps(
            {
                "purchase": len(preview["purchase_lines"]),
                "production": len(preview["production_lines"]),
                "outsource": len(preview["outsource_lines"]),
                "skip_purchase": "客供无采购计划" if not preview["purchase_lines"] else "",
                "kitting": {
                    "ready": bool(kit.get("ready")),
                    "status": kit.get("status"),
                    "status_label": kit.get("status_label"),
                    "component_count": kit.get("component_count"),
                    "shortage_count": kit.get("shortage_count"),
                    "message": kit.get("message"),
                    "shortages": (kit.get("shortages") or [])[:40],
                },
            },
            ensure_ascii=False,
        ),
        created_by=user,
    )
    db.add(run)
    db.flush()
    if pur:
        pur.mrp_run_id = run.id
    if prod:
        prod.mrp_run_id = run.id
    if outs:
        outs.mrp_run_id = run.id

    if advance_status:
        for sid in so_id_set:
            so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == sid).first()
            if so and so.status == "confirmed":
                so.status = "planning"
                try:
                    from sales_service import apply_so_status_name

                    apply_so_status_name(so)
                except Exception:
                    so.status_name = "计划中"
                _touch(so)
        for sid in stock_id_set:
            st = db.query(ErpStockOrder).filter(ErpStockOrder.id == sid).first()
            if st and st.status == "confirmed":
                st.status = "planning"
                _touch(st)

    db.flush()
    return {
        "run": mrp_run_to_dict(run),
        "purchase_plan": plan_header_dict(pur, "purchase") if pur else None,
        "production_plan": plan_header_dict(prod, "production") if prod else None,
        "outsource_plan": plan_header_dict(outs, "outsource") if outs else None,
        "preview": {
            "demand_count": preview["demand_count"],
            "purchase_lines": preview["purchase_lines"],
            "production_lines": preview["production_lines"],
            "outsource_lines": preview["outsource_lines"],
            "aps_note": preview["aps_note"],
        },
        "kitting": kit,
    }


def mrp_run_to_dict(row: MrpRun) -> dict:
    return {
        "id": row.id,
        "run_no": row.run_no,
        "status": row.status,
        "source_so_ids": row.source_so_ids or "",
        "source_stock_ids": row.source_stock_ids or "",
        "demand_count": row.demand_count,
        "purchase_plan_id": row.purchase_plan_id,
        "production_plan_id": row.production_plan_id,
        "outsource_plan_id": row.outsource_plan_id,
        "summary": row.summary or "",
        "created_by": row.created_by or "",
        "created_at": row.created_at,
    }


def plan_header_dict(row: Any, kind: str) -> dict:
    return {
        "id": row.id,
        "plan_no": row.plan_no,
        "kind": kind,
        "mrp_run_id": row.mrp_run_id,
        "status": row.status,
        "remark": row.remark or "",
        "created_by": row.created_by or "",
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _set_plan_status(row: Any, status: str) -> None:
    target = (status or "").strip()
    allowed = PLAN_TRANSITIONS.get(row.status, frozenset())
    if target not in allowed:
        raise ValueError(f"计划状态不可从 {row.status} → {target}")
    row.status = target
    _touch(row)


# —— 三类计划查询 ——


def list_purchase_plans(db: Session, *, limit: int = 100) -> list[PurchasePlan]:
    return db.query(PurchasePlan).order_by(PurchasePlan.id.desc()).limit(limit).all()


def get_purchase_plan(db: Session, pid: int) -> tuple[PurchasePlan, list[PurchasePlanLine]]:
    row = db.query(PurchasePlan).filter(PurchasePlan.id == pid).first()
    if not row:
        raise ValueError("采购计划不存在")
    lines = (
        db.query(PurchasePlanLine)
        .filter(PurchasePlanLine.plan_id == pid)
        .order_by(PurchasePlanLine.sort_order, PurchasePlanLine.id)
        .all()
    )
    return row, lines


def purchase_plan_to_dict(row: PurchasePlan, lines: list[PurchasePlanLine] | None = None) -> dict:
    d = plan_header_dict(row, "purchase")
    if lines is not None:
        d["lines"] = [
            {
                "id": ln.id,
                "material_code": ln.material_code,
                "material_name": ln.material_name,
                "qty": ln.qty,
                "unit": ln.unit,
                "due_date": ln.due_date,
                "supply_source": _normalize_plan_supply_source(getattr(ln, "supply_source", None)),
                "promise_date": getattr(ln, "promise_date", None) or "",
                "source_type": ln.source_type,
                "source_no": ln.source_no,
                "source_so_id": ln.source_so_id,
                "remark": ln.remark,
            }
            for ln in lines
        ]
        d["line_count"] = len(lines)
        d["total_qty"] = round(sum(float(ln.qty or 0) for ln in lines), 4)
        d["so_nos"] = sorted({(ln.source_no or "") for ln in lines if ln.source_no})
    return d


def set_purchase_plan_status(db: Session, pid: int, status: str) -> PurchasePlan:
    row, lines = get_purchase_plan(db, pid)
    target = (status or "").strip()
    if target == "confirmed":
        from business_rules import PURCHASE_REQUIRE_PROMISE_DATE

        bad = []
        for ln in lines:
            src = _normalize_plan_supply_source(getattr(ln, "supply_source", None))
            ln.supply_source = src
            if src == SUPPLY_SOURCE_PURCHASE and PURCHASE_REQUIRE_PROMISE_DATE:
                promise = (getattr(ln, "promise_date", None) or ln.due_date or "").strip()
                if not promise:
                    bad.append(ln.material_code or f"行{ln.id}")
                else:
                    ln.promise_date = promise
                    if not ln.due_date:
                        ln.due_date = promise
        if bad:
            raise ValueError(
                "采购计划含采购项但未填预计到货交期："
                + "、".join(bad[:12])
                + ("…" if len(bad) > 12 else "")
                + "。请补 promise_date/交期后再确认（客供项可标 supply_source=customer_supply）"
            )
    if target == "draft" and row.status == "confirmed":
        from models import PurchaseOrder

        if (
            db.query(PurchaseOrder.id)
            .filter(PurchaseOrder.source_plan_id == pid, PurchaseOrder.status != "void")
            .first()
        ):
            raise ValueError("已下推采购单，请先作废采购单后再反审计划")
    if target == "void" and row.status in ("confirmed", "released"):
        from models import PurchaseOrder

        if (
            db.query(PurchaseOrder.id)
            .filter(PurchaseOrder.source_plan_id == pid, PurchaseOrder.status != "void")
            .first()
        ):
            raise ValueError("已下推采购单，请先作废采购单后再删除/作废计划")
    _set_plan_status(row, target)
    db.flush()
    return row


def delete_purchase_plan(db: Session, pid: int) -> dict:
    """草稿/已作废：物理删除；已确认：作废（有未作废采购单则拒绝）。"""
    row, _ = get_purchase_plan(db, pid)
    plan_no = row.plan_no
    status = (row.status or "").strip()
    if status in ("draft", "void"):
        db.query(PurchasePlanLine).filter(PurchasePlanLine.plan_id == pid).delete()
        db.delete(row)
        db.flush()
        return {"action": "deleted", "plan_no": plan_no, "message": f"已删除 {plan_no}"}
    if status in ("confirmed", "released"):
        set_purchase_plan_status(db, pid, "void")
        return {"action": "voided", "plan_no": plan_no, "message": f"已作废 {plan_no}"}
    raise ValueError(f"当前状态 {status} 不可删除")


def update_purchase_plan_lines(db: Session, pid: int, lines_patch: list[dict]) -> PurchasePlan:
    """草稿采购计划：改行来源(客供|采购)与预计交期。"""
    row, lines = get_purchase_plan(db, pid)
    if row.status != "draft":
        raise ValueError("仅草稿采购计划可改明细")
    by_id = {ln.id: ln for ln in lines}
    from business_rules import SUPPLY_SOURCE_CUSTOMER, SUPPLY_SOURCE_PURCHASE

    allowed = {SUPPLY_SOURCE_CUSTOMER, SUPPLY_SOURCE_PURCHASE}
    for raw in lines_patch or []:
        lid = int(raw.get("id") or 0)
        ln = by_id.get(lid)
        if not ln:
            continue
        if "supply_source" in raw:
            src = (raw.get("supply_source") or "").strip() or SUPPLY_SOURCE_PURCHASE
            if src not in allowed:
                raise ValueError(f"supply_source 须为 {SUPPLY_SOURCE_PURCHASE} 或 {SUPPLY_SOURCE_CUSTOMER}")
            ln.supply_source = src
        if "promise_date" in raw:
            ln.promise_date = (raw.get("promise_date") or "").strip()[:16]
            if ln.promise_date and not ln.due_date:
                ln.due_date = ln.promise_date
        if "due_date" in raw:
            ln.due_date = (raw.get("due_date") or "").strip()[:16]
        if "remark" in raw:
            ln.remark = (raw.get("remark") or "").strip()[:256]
    db.flush()
    return row


def assert_kitting_gate_for_mo(
    db: Session, *, material_code: str, qty: float, bom_model_id: Optional[int], stock_owner: str = "kgw"
) -> None:
    """齐套强制卡关开启时：BOM 元件可用库存不足则禁止下推/建单。"""
    from business_rules import KITTING_FORCE_GATE

    if not KITTING_FORCE_GATE:
        return
    if not bom_model_id:
        raise ValueError("齐套卡关已开启：生产行须绑定 BOM")
    from models import BomLine, WarehouseMaterial

    blines = db.query(BomLine).filter(BomLine.bom_model_id == bom_model_id).all()
    if not blines:
        raise ValueError("齐套卡关已开启：BOM 无元件行")
    short = []
    owner = (stock_owner or "kgw").strip() or "kgw"
    for bl in blines:
        code = (bl.material_code or "").strip()
        need = round(float(bl.qty_per or 0) * float(qty or 0), 4)
        if not code or need <= 0:
            continue
        mat = (
            db.query(WarehouseMaterial)
            .filter(WarehouseMaterial.customer_id == owner, WarehouseMaterial.material_code == code)
            .first()
        )
        if not mat:
            mat = (
                db.query(WarehouseMaterial)
                .filter(WarehouseMaterial.customer_id == "kgw", WarehouseMaterial.material_code == code)
                .first()
            )
        avail = round(float(mat.qty or 0) - float(mat.locked_qty or 0), 4) if mat else 0.0
        if need > avail + 1e-9:
            short.append(f"{code} 需 {need:g} 可用 {avail:g}")
    if short:
        raise ValueError("齐套卡关：缺料不可下推加工单 — " + "；".join(short[:8]))


def heal_empty_production_plans(db: Session) -> int:
    """销售单级联删明细后留下的空表头：自动作废，避免列表出现空白计划。"""
    empty_ids = [
        r[0]
        for r in (
            db.query(ProductionPlan.id)
            .outerjoin(ProductionPlanLine, ProductionPlanLine.plan_id == ProductionPlan.id)
            .filter(ProductionPlan.status != "void")
            .group_by(ProductionPlan.id)
            .having(func.count(ProductionPlanLine.id) == 0)
            .all()
        )
    ]
    if not empty_ids:
        return 0
    n = 0
    for row in db.query(ProductionPlan).filter(ProductionPlan.id.in_(empty_ids)).all():
        row.status = "void"
        row.updated_at = datetime.utcnow()
        remark = (row.remark or "").strip()
        if "无明细自动作废" not in remark:
            row.remark = f"{remark} · 无明细自动作废".strip(" ·")
        n += 1
    if n:
        db.flush()
    return n


def list_production_plans(db: Session, *, so_no: str = "", limit: int = 100) -> list[ProductionPlan]:
    so = (so_no or "").strip()
    # 列表默认不展示已作废（含空表明细自愈后）
    base = db.query(ProductionPlan).filter(ProductionPlan.status != "void")
    if not so:
        return base.order_by(ProductionPlan.id.desc()).limit(limit).all()
    plan_ids = [
        r[0]
        for r in (
            db.query(ProductionPlanLine.plan_id)
            .filter(
                or_(
                    ProductionPlanLine.source_no == so,
                    ProductionPlanLine.remark.ilike(f"%{so}%"),
                )
            )
            .distinct()
            .all()
        )
    ]
    # 也匹配备注含预生产/销售单号
    remark_ids = [
        r.id
        for r in db.query(ProductionPlan)
        .filter(ProductionPlan.remark.ilike(f"%{so}%"), ProductionPlan.status != "void")
        .all()
    ]
    ids = sorted(set(plan_ids) | set(remark_ids), reverse=True)[:limit]
    if not ids:
        return []
    rows = base.filter(ProductionPlan.id.in_(ids)).all()
    by_id = {r.id: r for r in rows}
    return [by_id[i] for i in ids if i in by_id]


def get_production_plan(db: Session, pid: int) -> tuple[ProductionPlan, list[ProductionPlanLine]]:
    row = db.query(ProductionPlan).filter(ProductionPlan.id == pid).first()
    if not row:
        raise ValueError("排产计划不存在")
    lines = (
        db.query(ProductionPlanLine)
        .filter(ProductionPlanLine.plan_id == pid)
        .order_by(ProductionPlanLine.sort_order, ProductionPlanLine.id)
        .all()
    )
    return row, lines


def production_plan_to_dict(row: ProductionPlan, lines: list[ProductionPlanLine] | None = None) -> dict:
    d = plan_header_dict(row, "production")
    d["status_label"] = {
        "draft": "草稿",
        "confirmed": "已确认",
        "released": "已下达",
        "void": "作废",
    }.get(row.status, row.status)
    if lines is not None:
        d["lines"] = [
            {
                "id": ln.id,
                "material_code": ln.material_code,
                "material_name": ln.material_name,
                "qty": ln.qty,
                "unit": ln.unit,
                "due_date": ln.due_date,
                "bom_model_id": ln.bom_model_id,
                "source_type": ln.source_type,
                "source_no": ln.source_no,
                "source_so_id": ln.source_so_id,
                "source_so_line_id": getattr(ln, "source_so_line_id", None),
                "remark": ln.remark,
            }
            for ln in lines
        ]
        d["line_count"] = len(lines)
        d["total_qty"] = round(sum(float(ln.qty or 0) for ln in lines), 4)
        so_nos = sorted({(ln.source_no or "") for ln in lines if (ln.source_type == "sales" and ln.source_no)})
        d["so_nos"] = so_nos
    return d


def _match_so_line(
    so_lines: list[ErpSalesOrderLine],
    *,
    material_code: str,
    bom_model_id: Optional[int],
) -> Optional[ErpSalesOrderLine]:
    code = (material_code or "").strip().upper()
    if bom_model_id:
        for ln in so_lines:
            if getattr(ln, "bom_model_id", None) == bom_model_id:
                return ln
    if code:
        for ln in so_lines:
            if (ln.material_code or "").strip().upper() == code:
                return ln
    return so_lines[0] if so_lines else None


def enrich_production_plans_with_sales(db: Session, plans: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """为排产计划明细挂上销售订单表头+匹配行，便于列表与销售订单同列展示。"""
    from sales_service import sales_line_to_dict, sales_order_to_dict

    so_ids: set[int] = set()
    so_nos: set[str] = set()
    for p in plans:
        for ln in p.get("lines") or []:
            sid = ln.get("source_so_id")
            if sid:
                so_ids.add(int(sid))
            sno = (ln.get("source_no") or "").strip()
            if sno:
                so_nos.add(sno)

    so_by_id: dict[int, ErpSalesOrder] = {}
    if so_ids:
        for so in db.query(ErpSalesOrder).filter(ErpSalesOrder.id.in_(list(so_ids))).all():
            so_by_id[int(so.id)] = so
    so_by_no: dict[str, ErpSalesOrder] = {}
    if so_nos:
        for so in db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no.in_(list(so_nos))).all():
            so_by_no[(so.so_no or "").strip()] = so
            so_by_id.setdefault(int(so.id), so)

    all_ids = list(so_by_id.keys())
    lines_by_so: dict[int, list[ErpSalesOrderLine]] = {}
    if all_ids:
        for ln in (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.so_id.in_(all_ids))
            .order_by(ErpSalesOrderLine.so_id, ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
            .all()
        ):
            lines_by_so.setdefault(int(ln.so_id), []).append(ln)

    so_dict_cache: dict[int, dict[str, Any]] = {}
    for sid, so in so_by_id.items():
        so_dict_cache[sid] = sales_order_to_dict(so, lines_by_so.get(sid, []))

    for p in plans:
        for ln in p.get("lines") or []:
            so: Optional[ErpSalesOrder] = None
            sid = ln.get("source_so_id")
            if sid and int(sid) in so_by_id:
                so = so_by_id[int(sid)]
            else:
                sno = (ln.get("source_no") or "").strip()
                if sno:
                    so = so_by_no.get(sno)
            if not so:
                ln["so"] = None
                ln["so_line"] = None
                continue
            sid = int(so.id)
            so_d = so_dict_cache.get(sid) or sales_order_to_dict(so, lines_by_so.get(sid, []))
            matched = _match_so_line(
                lines_by_so.get(sid, []),
                material_code=str(ln.get("material_code") or ""),
                bom_model_id=ln.get("bom_model_id"),
            )
            ln["so"] = so_d
            ln["so_line"] = sales_line_to_dict(matched) if matched else None
            if matched and not ln.get("source_so_id"):
                ln["source_so_id"] = sid

    # 计划级：已下推加工单张数 + 行级已下推/剩余数量（列表控制「下达」按钮）
    from models import ProductionOrder
    from production_service import _pushed_qty_by_plan_line

    plan_ids = [int(p["id"]) for p in plans if p.get("id")]
    mo_count_by: dict[int, int] = {}
    if plan_ids:
        for pid, cnt in (
            db.query(ProductionOrder.source_plan_id, func.count(ProductionOrder.id))
            .filter(
                ProductionOrder.source_plan_id.in_(plan_ids),
                ProductionOrder.status != "void",
            )
            .group_by(ProductionOrder.source_plan_id)
            .all()
        ):
            if pid is not None:
                mo_count_by[int(pid)] = int(cnt)
    for p in plans:
        pid = int(p["id"])
        p["mo_count"] = mo_count_by.get(pid, 0)
        # 列表自愈：已下达但已无有效加工单 → 回已确认（与作废工单时回写一致）
        if (p.get("status") or "") == "released" and p["mo_count"] <= 0:
            row = db.query(ProductionPlan).filter(ProductionPlan.id == pid).first()
            if row and (row.status or "") == "released":
                row.status = "confirmed"
                row.updated_at = datetime.utcnow()
                p["status"] = "confirmed"
                p["status_label"] = "已确认"
        pushed_map = _pushed_qty_by_plan_line(db, pid) if pid else {}
        pushed_total = 0.0
        remain_total = 0.0
        for ln in p.get("lines") or []:
            lid = int(ln.get("id") or 0)
            plan_qty = float(ln.get("qty") or 0)
            done = float(pushed_map.get(lid, 0) or 0) if lid else 0.0
            remain = round(max(0.0, plan_qty - done), 4)
            ln["pushed_qty"] = done
            ln["remain_qty"] = remain
            pushed_total = round(pushed_total + done, 4)
            remain_total = round(remain_total + remain, 4)
        p["pushed_qty"] = pushed_total
        p["remain_qty"] = remain_total
    # 自愈写库在请求内提交由路由层 commit
    db.flush()
    return plans


def create_production_from_pre(db: Session, pre_plan_id: int, *, user: str = "", remark: str = "") -> ProductionPlan:
    """由已确认的预生产计划下推正式排产计划（工序6）"""
    pre = db.query(PreProductionPlan).filter(PreProductionPlan.id == pre_plan_id).first()
    if not pre:
        raise ValueError("预生产计划不存在")
    if pre.status != "confirmed":
        raise ValueError(f"预生产计划须为已确认状态，当前: {pre.status}")

    # 防重复：同一预生产未作废排产计划
    like = f"%{pre.plan_no}%"
    dup = (
        db.query(ProductionPlan)
        .filter(
            ProductionPlan.remark.ilike(like),
            ProductionPlan.status.in_(("draft", "confirmed", "released")),
        )
        .first()
    )
    if dup:
        raise ValueError(f"该预生产计划已下推排产计划 {dup.plan_no}")

    lines = (
        db.query(PreProductionPlanLine)
        .filter(PreProductionPlanLine.plan_id == pre.id)
        .order_by(PreProductionPlanLine.sort_order, PreProductionPlanLine.id)
        .all()
    )
    if not lines:
        raise ValueError("预生产计划无明细行")

    prod = ProductionPlan(
        plan_no=next_doc_number(db, "production_plan"),
        status="draft",
        remark=(remark or "").strip() or f"由预生产计划 {pre.plan_no} / {pre.so_no} 下推",
        created_by=user or "",
    )
    db.add(prod)
    db.flush()

    added = 0
    for i, ln in enumerate(lines):
        qty = float(ln.qty or 0)
        if qty <= 0:
            continue
        db.add(
            ProductionPlanLine(
                plan_id=prod.id,
                sort_order=i,
                material_code=ln.material_code or "",
                material_name=ln.material_name or "",
                qty=qty,
                unit=(ln.unit or "PCS").strip() or "PCS",
                due_date=ln.due_date or "",
                bom_model_id=ln.bom_model_id,
                source_type="sales",
                source_no=pre.so_no or "",
                source_so_id=pre.so_id,
                remark=f"pre={pre.plan_no}",
            )
        )
        added += 1
    if added <= 0:
        db.delete(prod)
        db.flush()
        raise ValueError("预生产计划明细数量均为 0，无法下推排产计划")

    # 预生产 → released
    pre.status = "released"
    pre.updated_at = _now()
    if remark:
        pre.remark = ((pre.remark or "") + f" → {prod.plan_no}").strip()
    else:
        pre.remark = ((pre.remark or "") + f" →排产计划 {prod.plan_no}").strip()
    db.flush()
    return prod


def _planned_qty_by_so_material(db: Session, so_id: int) -> dict[str, float]:
    """销售单下未作废排产计划，按成品料号汇总已计划数量（兼容旧逻辑/报表）。"""
    from engineering_service import normalize_code

    rows = (
        db.query(ProductionPlanLine)
        .join(ProductionPlan, ProductionPlan.id == ProductionPlanLine.plan_id)
        .filter(
            ProductionPlanLine.source_so_id == int(so_id),
            ProductionPlan.status.in_(("draft", "confirmed", "released")),
        )
        .all()
    )
    out: dict[str, float] = {}
    for ln in rows:
        key = normalize_code(ln.material_code or "")
        if not key:
            continue
        out[key] = round(float(out.get(key) or 0) + float(ln.qty or 0), 4)
    return out


def _planned_qty_by_so_line(db: Session, so_id: int) -> dict[int, float]:
    """按销售订单行汇总已计划数量（同单同料多行各自独立）。"""
    rows = (
        db.query(ProductionPlanLine)
        .join(ProductionPlan, ProductionPlan.id == ProductionPlanLine.plan_id)
        .filter(
            ProductionPlanLine.source_so_id == int(so_id),
            ProductionPlan.status.in_(("draft", "confirmed", "released")),
            ProductionPlanLine.source_so_line_id.isnot(None),
        )
        .all()
    )
    out: dict[int, float] = {}
    for ln in rows:
        lid = int(ln.source_so_line_id or 0)
        if lid <= 0:
            continue
        out[lid] = round(float(out.get(lid) or 0) + float(ln.qty or 0), 4)
    return out


def _planned_qty_legacy_unbound_by_material(db: Session, so_id: int) -> dict[str, float]:
    """无 source_so_line_id 的历史计划行，仍按料号汇总（仅用于旧数据 remain）。"""
    from engineering_service import normalize_code

    rows = (
        db.query(ProductionPlanLine)
        .join(ProductionPlan, ProductionPlan.id == ProductionPlanLine.plan_id)
        .filter(
            ProductionPlanLine.source_so_id == int(so_id),
            ProductionPlan.status.in_(("draft", "confirmed", "released")),
            ProductionPlanLine.source_so_line_id.is_(None),
        )
        .all()
    )
    out: dict[str, float] = {}
    for ln in rows:
        key = normalize_code(ln.material_code or "")
        if not key:
            continue
        out[key] = round(float(out.get(key) or 0) + float(ln.qty or 0), 4)
    return out


def _so_line_planned_remain(
    *,
    so_line_id: int,
    material_code: str,
    order_qty: float,
    planned_by_line: dict[int, float],
    legacy_by_mat: dict[str, float],
    legacy_claimed: dict[str, float],
) -> tuple[float, float]:
    """本行已计划 / 剩余可计划。历史无行 id 的计划按料号扣到尚未认领的行（优先数量一致）。"""
    from engineering_service import normalize_code

    own = round(float(planned_by_line.get(int(so_line_id)) or 0), 4)
    code = normalize_code(material_code or "")
    legacy_total = round(float(legacy_by_mat.get(code) or 0), 4)
    claimed = round(float(legacy_claimed.get(code) or 0), 4)
    legacy_left = round(max(0.0, legacy_total - claimed), 4)
    # 本行尚未有按行计划时，才用历史无行计划抵扣（避免同料第二行被第一行计划吃光）
    take_legacy = 0.0
    if own <= 1e-9 and legacy_left > 1e-9:
        # 优先按本行订单数量认领；不够则认领剩余
        take_legacy = round(min(float(order_qty or 0), legacy_left), 4)
        legacy_claimed[code] = round(claimed + take_legacy, 4)
    planned = round(own + take_legacy, 4)
    remain = round(max(0.0, float(order_qty or 0) - planned), 4)
    return planned, remain


def _so_kit_soft_gate_warnings(db: Session, so: ErpSalesOrder) -> list[str]:
    """入库/客供支线再建排产计划时的软闸提示（不阻断，仅预警）。"""
    warnings: list[str] = []
    mat_src = (getattr(so, "material_source", None) or "").strip().lower()
    so_is_cs = mat_src in ("客供", "customer", "customer_supply")
    from models import CustomerSupplyOrder

    has_pur_line = bool(
        db.query(PurchasePlanLine.id)
        .filter(
            PurchasePlanLine.source_so_id == so.id,
            PurchasePlanLine.supply_source == SUPPLY_PURCHASE,
        )
        .first()
    )
    has_cs = bool(
        db.query(CustomerSupplyOrder.id)
        .filter(CustomerSupplyOrder.so_id == so.id, CustomerSupplyOrder.status != "void")
        .first()
    )
    needs_gate = so_is_cs or has_pur_line or has_cs
    if not needs_gate:
        return warnings

    try:
        from material_inbound_service import list_material_inbounds

        hub = list_material_inbounds(db, so_no=so.so_no or "")
        if hub.get("hub_status") != "ready":
            warnings.append("物料入库尚未汇合完成，建议先到物料入库汇合核对到料。")
    except Exception:
        pass

    # 对齐 456：主链走齐套 → PMC 排产计划，预生产不再作为进入排产计划的建议前置
    # 齐套锁料+齐料已改为硬卡关（assert_so_kit_locked_ready_for_plan），此处不再软提示
    return warnings


def assert_so_kit_locked_ready_for_plan(
    db: Session,
    so: ErpSalesOrder,
    *,
    so_line_ids: list[int] | None = None,
    require_ready: bool = True,
) -> None:
    """进入排产计划硬卡关：指定机型行须已锁料；默认还须齐套。

    require_ready=False：指挥台欠料下达场景，仅要求已锁料。
    so_line_ids 空：检查该单全部有效成品行（兼容旧整单卡关）。
    """
    from mc_kitting_lock import mc_kit_column_status_by_line

    by_line = mc_kit_column_status_by_line(db, [int(so.id)])
    q = db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.so_id == int(so.id))
    focus = {int(x) for x in (so_line_ids or []) if int(x or 0) > 0}
    if focus:
        q = q.filter(ErpSalesOrderLine.id.in_(focus))
    lines = q.order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id).all()
    if not lines:
        raise ValueError(f"订单 {so.so_no or so.id} 无有效成品行，无法进入排产计划")
    not_locked: list[str] = []
    not_ready: list[str] = []
    for ln in lines:
        if float(ln.qty or 0) <= 0:
            continue
        code = (ln.material_code or "").strip() or f"行{ln.id}"
        cell = by_line.get(int(ln.id)) or {}
        if cell.get("material_lock_status") != "posted":
            not_locked.append(code)
            continue
        if require_ready and str(cell.get("mc_kit_status") or "") != "ready":
            not_ready.append(f"{code}({cell.get('mc_kit_status_label') or cell.get('mc_kit_status') or '未齐套'})")
    if not_locked:
        raise ValueError(
            f"订单 {so.so_no or so.id} 机型未锁料：{', '.join(not_locked[:8])}；须齐套运算并锁料后才能进入排产计划"
        )
    if not_ready:
        raise ValueError(
            f"订单 {so.so_no or so.id} 机型未齐套：{', '.join(not_ready[:8])}；须齐料（齐套）后才能进入排产计划"
        )


def preview_production_from_so(
    db: Session,
    *,
    so_id: int | None = None,
    so_no: str = "",
    require_ready: bool = True,
) -> dict[str, Any]:
    """按销售单预览可再建排产计划的数量（订单数 − 已有未作废计划数）。

    require_ready=False：已锁料即可纳入（欠料下达）；默认仍须齐套。
    """
    so: ErpSalesOrder | None = None
    if so_id:
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == int(so_id)).first()
    elif (so_no or "").strip():
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == so_no.strip()).first()
    if not so:
        raise ValueError("销售订单不存在")
    if (so.status or "") in ("void", "closed", "done"):
        raise ValueError(f"订单状态 {so.status} 不可再建排产计划")

    from mc_kitting_lock import mc_kit_column_status_by_line
    from sales_service import eng_confirmed_line_id_set

    planned_by_line = _planned_qty_by_so_line(db, so.id)
    legacy_by_mat = _planned_qty_legacy_unbound_by_material(db, so.id)
    legacy_claimed: dict[str, float] = {}
    by_line = mc_kit_column_status_by_line(db, [int(so.id)])
    eng_conf = eng_confirmed_line_id_set(so)
    so_lines = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id == so.id)
        .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
        .all()
    )
    # 同料多行：先让订单 qty 与历史无行计划总量对齐的行认领 legacy，再按顺序
    items_by_id: dict[int, dict[str, Any]] = {}
    pending_lines = [
        ln
        for ln in so_lines
        if not (eng_conf is not None and int(ln.id or 0) not in eng_conf)
    ]

    def _append_item(ln: ErpSalesOrderLine) -> None:
        code = (ln.material_code or "").strip()
        order_qty = round(float(ln.qty or 0), 4)
        if order_qty <= 0 or not code:
            return
        planned, remain = _so_line_planned_remain(
            so_line_id=int(ln.id),
            material_code=code,
            order_qty=order_qty,
            planned_by_line=planned_by_line,
            legacy_by_mat=legacy_by_mat,
            legacy_claimed=legacy_claimed,
        )
        cell = by_line.get(int(ln.id)) or {}
        locked = cell.get("material_lock_status") == "posted"
        ready = str(cell.get("mc_kit_status") or "") == "ready"
        kit_ok = locked and (ready if require_ready else True)
        items_by_id[int(ln.id)] = {
            "so_line_id": ln.id,
            "material_code": code,
            "material_name": (ln.material_name or "").strip(),
            "unit": (ln.unit or "PCS").strip() or "PCS",
            "due_date": (ln.due_date or so.delivery_date or "").strip(),
            "bom_model_id": ln.bom_model_id,
            "order_qty": order_qty,
            "planned_qty": planned,
            "remain_qty": remain,
            "qty": remain if kit_ok else 0,
            "kit_locked_ready": kit_ok,
            "mc_kit_status": cell.get("mc_kit_status") or "pending",
            "mc_kit_status_label": cell.get("mc_kit_status_label") or "未运算",
            "material_lock_status": cell.get("material_lock_status") or "none",
        }

    from engineering_service import normalize_code

    # 第一遍：订单 qty 与某段未认领 legacy 总量相等的行优先认领（510 对 510）
    for ln in pending_lines:
        code = normalize_code(ln.material_code or "")
        oq = round(float(ln.qty or 0), 4)
        left = round(
            float(legacy_by_mat.get(code) or 0) - float(legacy_claimed.get(code) or 0),
            4,
        )
        if oq > 1e-9 and abs(oq - left) <= 1e-6 and int(ln.id) not in items_by_id:
            _append_item(ln)
    for ln in pending_lines:
        if int(ln.id) not in items_by_id:
            _append_item(ln)
    items = [items_by_id[int(ln.id)] for ln in so_lines if int(ln.id) in items_by_id]
    planable = [x for x in items if x.get("kit_locked_ready") and float(x["remain_qty"] or 0) > 1e-9]
    remain_total = round(sum(float(x["remain_qty"] or 0) for x in planable), 4)
    soft_warnings = _so_kit_soft_gate_warnings(db, so)
    if require_ready and any(not x.get("kit_locked_ready") for x in items):
        soft_warnings = list(soft_warnings) + ["仅「已锁料且齐套」的机型可纳入排产计划；其它机型请先运算锁料。"]
    elif (not require_ready) and any(
        (x.get("material_lock_status") or "") != "posted" for x in items
    ):
        soft_warnings = list(soft_warnings) + ["指挥台下达：须先锁料；欠料也可下达并通知 MC。"]
    return {
        "so_id": so.id,
        "so_no": so.so_no or "",
        "customer_name": so.customer_name or "",
        "status": so.status or "",
        "remain_total": remain_total,
        "items": items,
        "hint": (
            "分批生产：已锁料即可建计划（欠料下达将通知 MC）；数量默认=剩余可计划数。"
            if not require_ready
            else "分批生产：仅已锁料且齐套的机型可建计划；数量默认=剩余可计划数。"
        ),
        "warnings": soft_warnings,
        "soft_gate": bool(soft_warnings),
        "require_ready": require_ready,
    }


def create_production_from_so(
    db: Session,
    *,
    so_id: int | None = None,
    so_no: str = "",
    lines: list[dict] | None = None,
    user: str = "",
    remark: str = "",
    require_ready: bool = True,
) -> ProductionPlan:
    """按销售单再建一张排产计划（分批）：数量不超过订单剩余可计划量。

    硬卡关：纳入的机型行须已锁料；默认还须齐套。
    require_ready=False：指挥台欠料下达允许已锁未齐套。
    """
    preview = preview_production_from_so(
        db, so_id=so_id, so_no=so_no, require_ready=require_ready
    )
    if not preview["items"]:
        raise ValueError("订单无有效成品行")
    if float(preview["remain_total"] or 0) <= 1e-9:
        need = "需已锁料且齐套" if require_ready else "需已锁料"
        raise ValueError(
            f"订单 {preview['so_no']} 没有可建计划数量（{need}，且尚有剩余可计划量）"
        )

    by_code = {(x["material_code"] or "").strip().upper(): x for x in preview["items"]}
    by_line_id = {int(x.get("so_line_id") or 0): x for x in preview["items"] if int(x.get("so_line_id") or 0) > 0}
    picked: list[dict[str, Any]] = []
    if lines:
        for raw in lines:
            lid = int(raw.get("so_line_id") or 0)
            code = (raw.get("material_code") or "").strip()
            base = by_line_id.get(lid) if lid > 0 else None
            if base is None and code:
                base = by_code.get(code.upper())
            if not base:
                raise ValueError(f"料号不在订单中：{code or lid}")
            if not base.get("kit_locked_ready"):
                if require_ready:
                    raise ValueError(
                        f"{base['material_code']} 须先齐套运算并锁料，且为齐套后才能纳入排产计划"
                    )
                raise ValueError(f"{base['material_code']} 须先锁料后才能下达（欠料也可下达）")
            qty = round(float(raw.get("qty") if raw.get("qty") is not None else base["remain_qty"]), 4)
            if qty <= 1e-9:
                continue
            remain = float(base["remain_qty"] or 0)
            if qty > remain + 1e-6:
                raise ValueError(f"{base['material_code']} 本次 {qty:g} 超过剩余可计划 {remain:g}")
            picked.append({**base, "qty": qty})
    else:
        picked = [
            {**x, "qty": float(x["remain_qty"])}
            for x in preview["items"]
            if x.get("kit_locked_ready") and float(x["remain_qty"] or 0) > 1e-9
        ]

    if not picked:
        raise ValueError(
            "请填写本次计划数量（须大于 0，且机型已锁料齐套）"
            if require_ready
            else "请填写本次计划数量（须大于 0，且机型已锁料）"
        )

    so_row = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == int(preview["so_id"])).first()
    if not so_row:
        raise ValueError("销售订单不存在")
    assert_so_kit_locked_ready_for_plan(
        db,
        so_row,
        so_line_ids=[int(x.get("so_line_id") or 0) for x in picked if int(x.get("so_line_id") or 0) > 0],
        require_ready=require_ready,
    )

    so_no_val = preview["so_no"]
    prod = ProductionPlan(
        plan_no=next_doc_number(db, "production_plan"),
        status="draft",
        remark=(remark or "").strip() or f"销售单 {so_no_val} 分批新增排产计划",
        created_by=user or "",
    )
    db.add(prod)
    db.flush()
    for i, ln in enumerate(picked):
        db.add(
            ProductionPlanLine(
                plan_id=prod.id,
                sort_order=i,
                material_code=ln["material_code"],
                material_name=ln.get("material_name") or "",
                qty=float(ln["qty"]),
                unit=(ln.get("unit") or "PCS").strip() or "PCS",
                due_date=ln.get("due_date") or "",
                bom_model_id=ln.get("bom_model_id"),
                source_type="sales",
                source_no=so_no_val,
                source_so_id=int(preview["so_id"]),
                source_so_line_id=int(ln.get("so_line_id") or 0) or None,
                remark=f"分批新增 · 订单 {float(ln['order_qty']):g} · 已计划 {float(ln['planned_qty']):g}",
            )
        )
    db.flush()
    return prod


def ensure_draft_production_after_kit_lock(
    db: Session,
    *,
    so_id: int,
    so_line_ids: list[int],
    kit_items: list[dict] | None = None,
    lock_no: str = "",
    user: str = "",
    overall_ready: bool = False,
) -> dict[str, Any] | None:
    """锁料成功后：对「本批已锁且齐套」的机型自动生成排产计划草稿（有剩余可计划量时）。

    返回 {plan_id, plan_no, line_count, so_line_ids}；无可建则 None。
    """
    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == int(so_id)).first()
    if not so:
        return None
    if (so.status or "") in ("void", "closed", "done"):
        return None

    scope = [int(x) for x in (so_line_ids or []) if int(x or 0) > 0]
    if not scope:
        return None
    scope_set = set(scope)

    # 逐行判断齐套：优先用锁帐快照；整批齐套则本批行全部纳入
    ready_ids: set[int] = set()
    if overall_ready:
        ready_ids = set(scope_set)
    for it in kit_items or []:
        lid = int(it.get("line_id") or 0)
        if lid <= 0 or lid not in scope_set:
            continue
        st = str(it.get("kitting_status") or "").strip()
        short = int(it.get("shortage_count") or 0)
        if st in ("partial", "shortage", "no_bom", "empty_bom") or short > 0:
            ready_ids.discard(lid)
            continue
        if st == "ready" or short <= 0:
            ready_ids.add(lid)
    if not ready_ids:
        return None

    planned_by_line = _planned_qty_by_so_line(db, int(so.id))
    legacy_by_mat = _planned_qty_legacy_unbound_by_material(db, int(so.id))
    legacy_claimed: dict[str, float] = {}
    lines = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id == int(so.id), ErpSalesOrderLine.id.in_(sorted(ready_ids)))
        .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
        .all()
    )
    from engineering_service import normalize_code

    picked: list[dict[str, Any]] = []
    # 优先让 qty 对齐历史无行计划的行认领 legacy
    ordered: list[ErpSalesOrderLine] = []
    rest: list[ErpSalesOrderLine] = []
    for ln in lines:
        code = normalize_code(ln.material_code or "")
        oq = round(float(ln.qty or 0), 4)
        left = round(
            float(legacy_by_mat.get(code) or 0) - float(legacy_claimed.get(code) or 0),
            4,
        )
        if oq > 1e-9 and abs(oq - left) <= 1e-6:
            ordered.append(ln)
        else:
            rest.append(ln)
    for ln in ordered + rest:
        code = (ln.material_code or "").strip()
        order_qty = round(float(ln.qty or 0), 4)
        if order_qty <= 0 or not code:
            continue
        planned, remain = _so_line_planned_remain(
            so_line_id=int(ln.id),
            material_code=code,
            order_qty=order_qty,
            planned_by_line=planned_by_line,
            legacy_by_mat=legacy_by_mat,
            legacy_claimed=legacy_claimed,
        )
        if remain <= 1e-9:
            continue
        picked.append(
            {
                "so_line_id": ln.id,
                "material_code": code,
                "material_name": (ln.material_name or "").strip(),
                "unit": (ln.unit or "PCS").strip() or "PCS",
                "due_date": (ln.due_date or so.delivery_date or "").strip(),
                "bom_model_id": ln.bom_model_id,
                "order_qty": order_qty,
                "planned_qty": planned,
                "qty": remain,
            }
        )
    if not picked:
        return None

    lock_tag = (lock_no or "").strip()
    remark = f"销售单 {so.so_no} 齐套锁料后自动生成草稿"
    if lock_tag:
        remark += f" · {lock_tag}"
    prod = ProductionPlan(
        plan_no=next_doc_number(db, "production_plan"),
        status="draft",
        remark=remark,
        created_by=user or "system",
    )
    db.add(prod)
    db.flush()
    for i, ln in enumerate(picked):
        db.add(
            ProductionPlanLine(
                plan_id=prod.id,
                sort_order=i,
                material_code=ln["material_code"],
                material_name=ln.get("material_name") or "",
                qty=float(ln["qty"]),
                unit=(ln.get("unit") or "PCS").strip() or "PCS",
                due_date=ln.get("due_date") or "",
                bom_model_id=ln.get("bom_model_id"),
                source_type="sales",
                source_no=so.so_no or "",
                source_so_id=int(so.id),
                source_so_line_id=int(ln.get("so_line_id") or 0) or None,
                remark=(
                    f"齐套锁料自动 · 订单 {float(ln['order_qty']):g} · 已计划 {float(ln['planned_qty']):g}"
                    + (f" · {lock_tag}" if lock_tag else "")
                ),
            )
        )
    db.flush()
    return {
        "plan_id": prod.id,
        "plan_no": prod.plan_no,
        "line_count": len(picked),
        "so_id": int(so.id),
        "so_no": so.so_no or "",
        "so_line_ids": [int(x["so_line_id"]) for x in picked],
        "material_codes": [x["material_code"] for x in picked],
    }


def set_production_plan_status(db: Session, pid: int, status: str) -> ProductionPlan:
    row, lines = get_production_plan(db, pid)
    target = (status or "").strip()
    if target == "draft" and row.status == "confirmed":
        from models import ProductionOrder

        if (
            db.query(ProductionOrder.id)
            .filter(ProductionOrder.source_plan_id == pid, ProductionOrder.status != "void")
            .first()
        ):
            raise ValueError("已下推加工单，请先作废加工单后再反审排产计划")
    # 审核/下达前：关联销售单须已确认（草稿仅可齐套预演）
    if target in ("confirmed", "released"):
        block = frozenset({"draft", "pending_finance", "pending_eng", "void"})
        labels = {
            "draft": "草稿",
            "pending_finance": "待财务审核",
            "pending_eng": "待工程核对",
            "void": "作废",
        }
        so_ids = {int(ln.source_so_id) for ln in lines if ln.source_so_id}
        if so_ids:
            for so in db.query(ErpSalesOrder).filter(ErpSalesOrder.id.in_(list(so_ids))).all():
                st = (so.status or "").strip()
                if st in block:
                    raise ValueError(
                        f"销售单 {so.so_no or so.id} 仍为「{labels.get(st, st)}」，"
                        f"请先完成确认后再审核/下达排产计划"
                    )
    _set_plan_status(row, target)
    db.flush()
    return row


def list_outsource_plans(db: Session, *, limit: int = 100) -> list[OutsourcePlan]:
    return db.query(OutsourcePlan).order_by(OutsourcePlan.id.desc()).limit(limit).all()


def get_outsource_plan(db: Session, pid: int) -> tuple[OutsourcePlan, list[OutsourcePlanLine]]:
    row = db.query(OutsourcePlan).filter(OutsourcePlan.id == pid).first()
    if not row:
        raise ValueError("委外计划不存在")
    lines = (
        db.query(OutsourcePlanLine)
        .filter(OutsourcePlanLine.plan_id == pid)
        .order_by(OutsourcePlanLine.sort_order, OutsourcePlanLine.id)
        .all()
    )
    return row, lines


def outsource_plan_to_dict(row: OutsourcePlan, lines: list[OutsourcePlanLine] | None = None) -> dict:
    d = plan_header_dict(row, "outsource")
    if lines is not None:
        d["lines"] = [
            {
                "id": ln.id,
                "material_code": ln.material_code,
                "material_name": ln.material_name,
                "qty": ln.qty,
                "unit": ln.unit,
                "due_date": ln.due_date,
                "process": ln.process,
                "source_type": ln.source_type,
                "source_no": ln.source_no,
                "source_so_id": ln.source_so_id,
                "remark": ln.remark,
            }
            for ln in lines
        ]
    return d


def set_outsource_plan_status(db: Session, pid: int, status: str) -> OutsourcePlan:
    row, _ = get_outsource_plan(db, pid)
    _set_plan_status(row, status)
    db.flush()
    return row


def list_mrp_runs(db: Session, *, limit: int = 50) -> list[MrpRun]:
    return db.query(MrpRun).order_by(MrpRun.id.desc()).limit(limit).all()


# —— 库存预警 ——


def stock_warnings(db: Session, *, limit: int = 200) -> list[dict]:
    products = (
        db.query(ErpStockProduct)
        .filter(ErpStockProduct.is_active.is_(True), ErpStockProduct.safety_qty > 0)
        .order_by(ErpStockProduct.material_code)
        .limit(limit)
        .all()
    )
    codes = [(p.material_code or "").strip() for p in products if (p.material_code or "").strip()]
    avail_map: dict[str, float] = {c: 0.0 for c in codes}
    if codes:
        from master_data_service import is_line_side_owner

        for r in db.query(WarehouseMaterial).filter(WarehouseMaterial.material_code.in_(codes)).all():
            code = (r.material_code or "").strip()
            if not code or is_line_side_owner(r.customer_id or ""):
                continue
            avail_map[code] = avail_map.get(code, 0.0) + max(
                0.0, float(r.qty or 0) - float(r.locked_qty or 0)
            )
    out = []
    for p in products:
        code = (p.material_code or "").strip()
        avail = round(float(avail_map.get(code, 0.0)), 4)
        safety = float(p.safety_qty or 0)
        gap = round(safety - avail, 4)
        if gap > 0:
            out.append(
                {
                    "material_code": p.material_code,
                    "material_name": p.material_name,
                    "safety_qty": safety,
                    "available_qty": avail,
                    "gap_qty": gap,
                    "unit": p.unit or "PCS",
                }
            )
    return out


# —— 客户/采购预告 ——


def create_customer_forecast(db: Session, data: dict, *, user: str) -> CustomerForecast:
    lines = data.get("lines") or []
    if not lines:
        raise ValueError("客户预告至少一行")
    row = CustomerForecast(
        forecast_no=next_doc_number(db, "customer_forecast"),
        customer_id=data.get("customer_id"),
        customer_name=(data.get("customer_name") or "").strip(),
        status="draft",
        remark=(data.get("remark") or "").strip(),
        created_by=user,
    )
    db.add(row)
    db.flush()
    for i, raw in enumerate(lines):
        db.add(
            CustomerForecastLine(
                forecast_id=row.id,
                sort_order=i,
                material_code=(raw.get("material_code") or "").strip(),
                material_name=(raw.get("material_name") or "").strip(),
                qty=float(raw.get("qty") or 0),
                unit=(raw.get("unit") or "PCS").strip() or "PCS",
                due_date=(raw.get("due_date") or "").strip(),
                bom_model_id=raw.get("bom_model_id"),
                remark=(raw.get("remark") or "").strip(),
            )
        )
    db.flush()
    return row


def set_customer_forecast_status(db: Session, fid: int, status: str) -> CustomerForecast:
    row = db.query(CustomerForecast).filter(CustomerForecast.id == fid).first()
    if not row:
        raise ValueError("客户预告不存在")
    target = (status or "").strip()
    allowed = {"draft": frozenset({"confirmed", "void"}), "confirmed": frozenset({"void"}), "void": frozenset()}
    if target not in allowed.get(row.status, frozenset()):
        raise ValueError(f"预告状态不可从 {row.status} → {target}")
    row.status = target
    _touch(row)
    db.flush()
    return row


def customer_forecast_to_dict(row: CustomerForecast, lines: list[CustomerForecastLine] | None = None) -> dict:
    d = {
        "id": row.id,
        "forecast_no": row.forecast_no,
        "customer_id": row.customer_id,
        "customer_name": row.customer_name,
        "status": row.status,
        "remark": row.remark,
        "created_by": row.created_by,
        "created_at": row.created_at,
    }
    if lines is not None:
        d["lines"] = [
            {
                "id": ln.id,
                "material_code": ln.material_code,
                "material_name": ln.material_name,
                "qty": ln.qty,
                "unit": ln.unit,
                "due_date": ln.due_date,
                "bom_model_id": ln.bom_model_id,
            }
            for ln in lines
        ]
    return d


def list_customer_forecasts(db: Session, *, limit: int = 100) -> list[CustomerForecast]:
    return db.query(CustomerForecast).order_by(CustomerForecast.id.desc()).limit(limit).all()


def create_purchase_forecast(db: Session, data: dict, *, user: str) -> PurchaseForecast:
    lines = data.get("lines") or []
    if not lines:
        raise ValueError("采购预告至少一行")
    row = PurchaseForecast(
        forecast_no=next_doc_number(db, "purchase_forecast"),
        supplier_name=(data.get("supplier_name") or "").strip(),
        status="draft",
        remark=(data.get("remark") or "").strip(),
        created_by=user,
    )
    db.add(row)
    db.flush()
    for i, raw in enumerate(lines):
        db.add(
            PurchaseForecastLine(
                forecast_id=row.id,
                sort_order=i,
                material_code=(raw.get("material_code") or "").strip(),
                material_name=(raw.get("material_name") or "").strip(),
                qty=float(raw.get("qty") or 0),
                unit=(raw.get("unit") or "PCS").strip() or "PCS",
                due_date=(raw.get("due_date") or "").strip(),
                remark=(raw.get("remark") or "").strip(),
            )
        )
    db.flush()
    return row


def set_purchase_forecast_status(db: Session, fid: int, status: str) -> PurchaseForecast:
    row = db.query(PurchaseForecast).filter(PurchaseForecast.id == fid).first()
    if not row:
        raise ValueError("采购预告不存在")
    target = (status or "").strip()
    allowed = {"draft": frozenset({"confirmed", "void"}), "confirmed": frozenset({"void"}), "void": frozenset()}
    if target not in allowed.get(row.status, frozenset()):
        raise ValueError(f"预告状态不可从 {row.status} → {target}")
    row.status = target
    _touch(row)
    db.flush()
    return row


def purchase_forecast_to_dict(row: PurchaseForecast, lines: list[PurchaseForecastLine] | None = None) -> dict:
    d = {
        "id": row.id,
        "forecast_no": row.forecast_no,
        "supplier_name": row.supplier_name,
        "status": row.status,
        "remark": row.remark,
        "created_by": row.created_by,
        "created_at": row.created_at,
    }
    if lines is not None:
        d["lines"] = [
            {
                "id": ln.id,
                "material_code": ln.material_code,
                "material_name": ln.material_name,
                "qty": ln.qty,
                "unit": ln.unit,
                "due_date": ln.due_date,
            }
            for ln in lines
        ]
    return d


def list_purchase_forecasts(db: Session, *, limit: int = 100) -> list[PurchaseForecast]:
    return db.query(PurchaseForecast).order_by(PurchaseForecast.id.desc()).limit(limit).all()


# —— PMC 看板 ——


def pmc_board(db: Session, *, limit: int = 50) -> list[dict]:
    """销售订单全程催办：计划三线 + 执行单据 + 出货进度。"""
    from models import DeliveryNote, ProductionOrder, SalesIssue

    sos = (
        db.query(ErpSalesOrder)
        .filter(ErpSalesOrder.status.notin_(("void", "draft")))
        .order_by(ErpSalesOrder.id.desc())
        .limit(limit)
        .all()
    )
    out = []
    for so in sos:
        lines = (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.so_id == so.id)
            .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
            .all()
        )
        qty = sum(float(ln.qty or 0) for ln in lines)
        shipped = sum(float(ln.shipped_qty or 0) for ln in lines)
        pur_n = (
            db.query(func.count(PurchasePlanLine.id)).filter(PurchasePlanLine.source_so_id == so.id).scalar() or 0
        )
        prod_n = (
            db.query(func.count(ProductionPlanLine.id)).filter(ProductionPlanLine.source_so_id == so.id).scalar()
            or 0
        )
        outs_n = (
            db.query(func.count(OutsourcePlanLine.id)).filter(OutsourcePlanLine.source_so_id == so.id).scalar() or 0
        )
        mo_rows = (
            db.query(ProductionOrder)
            .filter(ProductionOrder.source_so_id == so.id, ProductionOrder.status != "void")
            .all()
        )
        issue_n = db.query(func.count(SalesIssue.id)).filter(SalesIssue.so_id == so.id).scalar() or 0
        deli_n = db.query(func.count(DeliveryNote.id)).filter(DeliveryNote.so_id == so.id).scalar() or 0

        alerts: list[str] = []
        if so.status in ("confirmed",) and pur_n + prod_n + outs_n == 0:
            alerts.append("待跑 MRP/下推计划")
        if so.status in ("planning", "executing") and not mo_rows and prod_n > 0:
            alerts.append("排产计划未下推生产单")
        if float(shipped) + 1e-6 < float(qty) and so.status not in ("done", "closed"):
            if issue_n == 0 and so.status in ("executing", "partial_shipped", "planning"):
                alerts.append("待销售出库")
            elif float(shipped) > 0:
                alerts.append("部分出货未完成")
        if so.status == "done" and deli_n == 0:
            alerts.append("已出库待发货确认")

        urgency = "high" if alerts else ("medium" if so.status in ("confirmed", "planning", "executing") else "low")
        out.append(
            {
                "so_id": so.id,
                "so_no": so.so_no,
                "customer_name": so.customer_name,
                "status": so.status,
                "qty": qty,
                "shipped_qty": shipped,
                "ship_progress": f"{shipped:g}/{qty:g}",
                "purchase_plan_lines": int(pur_n),
                "production_plan_lines": int(prod_n),
                "outsource_plan_lines": int(outs_n),
                "purchase_lines": int(pur_n),
                "production_lines": int(prod_n),
                "outsource_lines": int(outs_n),
                "mo_count": len(mo_rows),
                "mo_status": ",".join(sorted({m.status for m in mo_rows})) if mo_rows else "",
                "sales_issue_count": int(issue_n),
                "delivery_count": int(deli_n),
                "alerts": alerts,
                "urgency": urgency,
                "urge_hint": "；".join(alerts) if alerts else "进度正常",
            }
        )
    out.sort(key=lambda x: {"high": 0, "medium": 1, "low": 2}.get(x["urgency"], 9))
    return out


def pmc_urge(db: Session, so_id: int, *, user: str, note: str = "") -> dict:
    """催办记录（写销售单备注尾注，供审计）。"""
    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
    if not so:
        raise ValueError("销售订单不存在")
    stamp = _now().strftime("%Y-%m-%d %H:%M")
    tip = (note or "请跟进三线/出货").strip()
    so.remark = ((so.remark or "") + f"\n[催办 {stamp} by {user}] {tip}").strip()
    _touch(so)
    db.flush()
    return {"so_id": so.id, "so_no": so.so_no, "urged_at": stamp, "note": tip, "remark": so.remark}


KIT_STATUS_LABELS = {
    "ready": "齐套",
    "partial": "部分齐",
    "shortage": "欠料",
    "no_bom": "无BOM",
    "empty_bom": "BOM空",
    "pending": "未运算",
}

# 齐套运算/预览：强制订单上限，避免打开页面或无筛选时全量展开 BOM
MC_KITTING_ORDER_CAP = 40
_MC_KIT_CACHE: dict[str, tuple[str, dict]] = {}
_MC_KIT_CACHE_MAX = 32


def _mc_open_so_query(
    db: Session,
    *,
    so_ids: list[int] | None = None,
    q: str = "",
    statuses: list[str] | None = None,
):
    # 指定 so_id 时不按状态过滤（生产进度点锁料要能算草稿/本单）
    if so_ids:
        so_q = db.query(ErpSalesOrder).filter(ErpSalesOrder.id.in_([int(x) for x in so_ids if int(x or 0) > 0]))
    else:
        allow = statuses or ["confirmed", "planning", "executing", "partial_shipped"]
        so_q = db.query(ErpSalesOrder).filter(ErpSalesOrder.status.in_(tuple(allow)))
    qq = (q or "").strip()
    if qq:
        like = f"%{qq}%"
        so_q = so_q.filter(
            or_(
                ErpSalesOrder.so_no.ilike(like),
                ErpSalesOrder.customer_name.ilike(like),
                ErpSalesOrder.customer_code.ilike(like),
                ErpSalesOrder.external_po_no.ilike(like),
            )
        )
    return so_q, qq



def _mc_kitting_stock_version(db: Session) -> str:
    """库存指纹：行数 + 数量合计 + 最近更新，用于齐套结果缓存失效。"""
    row = db.query(
        func.count(WarehouseMaterial.id),
        func.coalesce(func.sum(WarehouseMaterial.qty), 0.0),
        func.max(WarehouseMaterial.updated_at),
    ).one()
    mx = row[2]
    mx_s = mx.isoformat() if hasattr(mx, "isoformat") and mx else str(mx or "")
    return f"{int(row[0] or 0)}:{float(row[1] or 0):.4f}:{mx_s}"


def list_mc_kitting_preview(
    db: Session,
    *,
    so_ids: list[int] | None = None,
    q: str = "",
    statuses: list[str] | None = None,
    limit: int | None = None,
) -> dict:
    """轻量列表：最近未结案销售行汇总，不展开 BOM、不算库存。"""
    cap = max(1, min(int(limit or MC_KITTING_ORDER_CAP), MC_KITTING_ORDER_CAP))
    so_q, qq = _mc_open_so_query(db, so_ids=so_ids, q=q, statuses=statuses)
    order_rows = so_q.order_by(ErpSalesOrder.id.desc()).limit(cap + 1).all()
    truncated = len(order_rows) > cap
    orders = order_rows[:cap]
    so_status = {so.id: so.status or "" for so in orders}
    so_po = {so.id: so.external_po_no or "" for so in orders}
    so_cc = {so.id: (so.customer_code or "").strip() for so in orders}
    items: list[dict] = []
    if orders:
        order_ids = [so.id for so in orders]
        lines = (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.so_id.in_(order_ids))
            .order_by(ErpSalesOrderLine.so_id.desc(), ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
            .all()
        )
        so_map = {so.id: so for so in orders}
        for ln in lines:
            so = so_map.get(ln.so_id)
            if not so:
                continue
            qty = float(ln.qty or 0)
            if qty <= 0:
                continue
            cc = so_cc.get(so.id, "")
            items.append(
                {
                    "so_id": so.id,
                    "so_no": so.so_no or "",
                    "so_status": so_status.get(so.id, ""),
                    "customer_name": so.customer_name or "",
                    "customer_code": cc,
                    "external_po_no": so_po.get(so.id, ""),
                    "line_id": ln.id,
                    "material_code": ln.material_code or "",
                    "material_name": ln.material_name or "",
                    "qty": qty,
                    "unit": ln.unit or "PCS",
                    "due_date": (ln.due_date or so.delivery_date or "").strip(),
                    "bom_model_id": ln.bom_model_id,
                    "kitting_status": "pending",
                    "kitting_status_label": KIT_STATUS_LABELS["pending"],
                    "component_count": 0,
                    "shortage_count": 0,
                    "purchase_shortage_qty": 0.0,
                    "outsource_shortage_qty": 0.0,
                    "stock_owners": kitting_stock_owners(
                        cc, so_no=(so.so_no or so_po.get(so.id, "") or "")
                    )
                    if cc
                    else list(OWN_STOCK_OWNERS),
                    "owner_positive_rows": 0,
                    "owner_stock_hint": "",
                    "components": [],
                    "computed": False,
                }
            )
    attach_material_lock_status(db, items)
    return {
        "mode": "preview",
        "run_at": _now().isoformat(),
        "order_count": len(orders),
        "line_count": len(items),
        "ready_count": 0,
        "shortage_count": 0,
        "items": items,
        "owner_hints": [],
        "status_labels": KIT_STATUS_LABELS,
        "truncated": truncated,
        "order_cap": cap,
        "filtered": bool(so_ids or qq),
        "hint": (
            "列表仅为最近未结案订单汇总，未做齐套运算。输入单号/客户后点「开始运算」，"
            f"或直接运算（最多 {cap} 张单）。"
        ),
    }


def run_mc_kitting(
    db: Session,
    *,
    so_ids: list[int] | None = None,
    so_line_ids: list[int] | None = None,
    q: str = "",
    statuses: list[str] | None = None,
    limit: int | None = None,
    use_cache: bool = True,
) -> dict:
    """MC 齐套运算：按销售订单行展开 BOM，对照库存算缺料。强制订单上限。

    so_line_ids 有值时：只运算这些销售订单行（勾选几行算几行 / 行内单机型），
    不会因为同属一张销售单就把其它机型一并展开。
    """
    cap = max(1, min(int(limit or MC_KITTING_ORDER_CAP), MC_KITTING_ORDER_CAP))
    line_id_set = {int(x) for x in (so_line_ids or []) if int(x or 0) > 0}
    so_q, qq = _mc_open_so_query(db, so_ids=so_ids, q=q, statuses=statuses)
    stock_ver = _mc_kitting_stock_version(db)
    id_key = ",".join(str(i) for i in sorted(so_ids or []))
    line_key = ",".join(str(i) for i in sorted(line_id_set)) if line_id_set else "*"
    cache_key = f"run|{id_key}|L{line_key}|{qq}|{cap}|{stock_ver}"
    if use_cache and cache_key in _MC_KIT_CACHE:
        ver, cached = _MC_KIT_CACHE[cache_key]
        if ver == stock_ver:
            out = dict(cached)
            out["cached"] = True
            out["stock_version"] = stock_ver
            items = list(out.get("items") or [])
            attach_material_lock_status(db, items)
            out["items"] = items
            return out

    order_rows = so_q.order_by(ErpSalesOrder.id.desc()).limit(cap + 1).all()
    truncated = len(order_rows) > cap
    orders = order_rows[:cap]
    so_status = {so.id: so.status or "" for so in orders}
    so_po = {so.id: so.external_po_no or "" for so in orders}
    if not orders:
        empty = {
            "mode": "run",
            "run_at": _now().isoformat(),
            "order_count": 0,
            "line_count": 0,
            "ready_count": 0,
            "shortage_count": 0,
            "items": [],
            "owner_hints": [],
            "status_labels": KIT_STATUS_LABELS,
            "truncated": False,
            "order_cap": cap,
            "filtered": bool(so_ids or qq or line_id_set),
            "cached": False,
            "stock_version": stock_ver,
        }
        return empty

    pending: list[dict] = []
    for so in orders:
        lines = (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.so_id == so.id)
            .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
            .all()
        )
        for ln in lines:
            if line_id_set and int(ln.id) not in line_id_set:
                continue
            demand = {
                "source_type": "sales",
                "source_id": so.id,
                "source_no": so.so_no,
                "source_line_id": ln.id,
                "customer_name": so.customer_name or "",
                "customer_code": (so.customer_code or "").strip(),
                "material_code": ln.material_code or "",
                "material_name": ln.material_name or "",
                "qty": float(ln.qty or 0),
                "unit": ln.unit or "PCS",
                "due_date": (ln.due_date or so.delivery_date or "").strip(),
                "bom_model_id": ln.bom_model_id,
            }
            if demand["qty"] <= 0:
                continue
            pending.append(demand)
    _attach_issued_sets(db, pending)
    # 交期早的先占用库存，同一批料不能两张单都算齐套
    pending.sort(key=lambda d: (d["due_date"] or "9999-99-99", int(d["source_id"] or 0), int(d["source_line_id"] or 0)))
    stock_pool: dict[str, dict[str, float]] = {}

    items: list[dict] = []
    ready_n = 0
    shortage_n = 0
    coverage_cache: dict[str, dict] = {}
    for demand in pending:
        ex = explode_demand(db, demand, stock_pool=stock_pool)
        st = ex.get("kitting_status") or "no_bom"
        if st == "ready":
            ready_n += 1
        elif st in ("shortage", "partial", "no_bom", "empty_bom"):
            shortage_n += 1
        cc = (demand.get("customer_code") or "").strip()
        if cc not in coverage_cache:
            coverage_cache[cc] = owner_stock_coverage(db, cc)
        cov = coverage_cache[cc]
        items.append(
            {
                "so_id": demand["source_id"],
                "so_no": demand["source_no"],
                "so_status": so_status.get(demand["source_id"], ""),
                "customer_name": demand["customer_name"],
                "customer_code": cc,
                "external_po_no": so_po.get(demand["source_id"], ""),
                "line_id": demand["source_line_id"],
                "material_code": demand["material_code"],
                "material_name": demand["material_name"],
                "qty": demand["qty"],
                "unit": demand["unit"],
                "due_date": demand["due_date"],
                "bom_model_id": ex.get("bom_model_id"),
                "kitting_status": st,
                "kitting_status_label": KIT_STATUS_LABELS.get(st, st),
                "component_count": ex.get("component_count") or 0,
                "shortage_count": sum(1 for c in (ex.get("components") or []) if float(c.get("shortage_qty") or 0) > 0),
                "purchase_shortage_qty": round(sum(float(p.get("qty") or 0) for p in ex.get("purchase") or []), 4),
                "outsource_shortage_qty": round(sum(float(o.get("qty") or 0) for o in ex.get("outsource") or []), 4),
                "stock_owners": kitting_stock_owners(
                    cc, so_no=(demand.get("source_no") or so_po.get(demand["source_id"], "") or "")
                ),
                "owner_positive_rows": int(cov.get("positive_rows") or 0),
                "owner_stock_hint": cov.get("hint") or "",
                "components": ex.get("components") or [],
                "computed": True,
            }
        )

    # 指定 so_id 且未限定行时：即使无需求行也写占位，方便列表齐套列不再一直「未运算」
    # 已传 so_line_ids 时不占位（勾选/本行运算以实际命中行为准）
    if so_ids and not line_id_set:
        have = {int(it.get("so_id") or 0) for it in items}
        order_by_id = {int(so.id): so for so in orders}
        for raw_sid in so_ids:
            sid = int(raw_sid or 0)
            if sid <= 0 or sid in have:
                continue
            so = order_by_id.get(sid)
            if so is None:
                items.append(
                    {
                        "so_id": sid,
                        "so_no": "",
                        "so_status": "",
                        "customer_name": "",
                        "customer_code": "",
                        "external_po_no": "",
                        "line_id": 0,
                        "material_code": "",
                        "material_name": "",
                        "qty": 0,
                        "unit": "PCS",
                        "due_date": "",
                        "bom_model_id": None,
                        "kitting_status": "no_bom",
                        "kitting_status_label": "无订单",
                        "component_count": 0,
                        "shortage_count": 0,
                        "purchase_shortage_qty": 0.0,
                        "outsource_shortage_qty": 0.0,
                        "stock_owners": [],
                        "owner_positive_rows": 0,
                        "owner_stock_hint": "",
                        "components": [],
                        "computed": True,
                    }
                )
            else:
                items.append(
                    {
                        "so_id": int(so.id),
                        "so_no": so.so_no or "",
                        "so_status": so_status.get(so.id, so.status or ""),
                        "customer_name": so.customer_name or "",
                        "customer_code": (so.customer_code or "").strip(),
                        "external_po_no": so_po.get(so.id, so.external_po_no or ""),
                        "line_id": 0,
                        "material_code": "",
                        "material_name": "",
                        "qty": 0,
                        "unit": "PCS",
                        "due_date": "",
                        "bom_model_id": None,
                        "kitting_status": "no_bom",
                        "kitting_status_label": "无运算行",
                        "component_count": 0,
                        "shortage_count": 0,
                        "purchase_shortage_qty": 0.0,
                        "outsource_shortage_qty": 0.0,
                        "stock_owners": [],
                        "owner_positive_rows": 0,
                        "owner_stock_hint": "",
                        "components": [],
                        "computed": True,
                    }
                )
            shortage_n += 1

    owner_hints = [v for v in coverage_cache.values() if (v.get("hint") or "").strip()]
    result = {
        "mode": "run",
        "run_at": _now().isoformat(),
        "order_count": len(orders),
        "line_count": len(items),
        "ready_count": ready_n,
        "shortage_count": shortage_n,
        "items": items,
        "owner_hints": owner_hints,
        "status_labels": KIT_STATUS_LABELS,
        "truncated": truncated,
        "order_cap": cap,
        "filtered": bool(so_ids or qq or line_id_set),
        "cached": False,
        "stock_version": stock_ver,
        "so_line_ids": sorted(line_id_set) if line_id_set else [],
        "hint": (
            (
                f"已按所选 {len(items)} 个机型行运算。"
                if line_id_set
                else f"已按上限 {cap} 张单运算"
                + ("（结果已截断，请缩小单号/客户筛选）" if truncated else "")
                + "。"
            )
        ),
    }
    attach_material_lock_status(db, items)
    if use_cache:
        while len(_MC_KIT_CACHE) >= _MC_KIT_CACHE_MAX:
            oldest = next(iter(_MC_KIT_CACHE))
            _MC_KIT_CACHE.pop(oldest, None)
        _MC_KIT_CACHE[cache_key] = (stock_ver, dict(result))
        # 仅整单运算时按 so_id 缓存；行级运算不覆盖整单缓存，避免误展示其它机型
        for it in items:
            if line_id_set:
                break
            sid = int(it.get("so_id") or 0)
            if sid <= 0:
                continue
            while len(_MC_KIT_CACHE) >= _MC_KIT_CACHE_MAX:
                oldest = next(iter(_MC_KIT_CACHE))
                _MC_KIT_CACHE.pop(oldest, None)
            _MC_KIT_CACHE[f"so|{sid}"] = (
                stock_ver,
                {"mode": "run", "items": [it], "run_at": result.get("run_at")},
            )
    return result


def attach_material_lock_status(db: Session, items: list[dict]) -> None:
    """给齐套结果行打上锁料状态（按销售订单行；未锁机型行保持未锁）。"""
    so_ids = sorted({int(it.get("so_id") or 0) for it in items if it.get("so_id")})
    if not so_ids:
        for it in items:
            it["material_lock_status"] = "none"
            it["material_lock_status_label"] = "未锁"
            it["material_lock_no"] = ""
            it["material_lock_id"] = None
        return
    from mc_kitting_lock import mc_kit_column_status_by_line

    by_line = mc_kit_column_status_by_line(db, so_ids)
    for it in items:
        lid = int(it.get("line_id") or 0)
        cell = by_line.get(lid) if lid > 0 else None
        if cell and cell.get("material_lock_status") == "posted":
            it["material_lock_status"] = "posted"
            it["material_lock_status_label"] = cell.get("material_lock_status_label") or "已锁料"
            it["material_lock_no"] = cell.get("material_lock_no") or ""
            it["material_lock_id"] = cell.get("material_lock_id")
        else:
            it["material_lock_status"] = "none"
            it["material_lock_status_label"] = "未锁"
            it["material_lock_no"] = ""
            it["material_lock_id"] = None

