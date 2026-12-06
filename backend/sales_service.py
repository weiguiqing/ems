"""阶段2：销售订单 / 打样订单 / 备货单生命周期、BOM 绑定、旧 PO 导入"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from doc_number import next_doc_number
from models import (
    BomModel,
    ErpCustomer,
    ErpSalesOrder,
    ErpSalesOrderLine,
    ErpStockOrder,
    ErpStockOrderLine,
    ErpStockProduct,
    ProdMaterialDoc,
    ProductionOrder,
    SampleOrder,
    SrmOrder,
    WarehouseMaterial,
)

_CUSTOMER_WO_TOKEN_RE = re.compile(r"^[A-Za-z][A-Za-z0-9._\-]{3,63}$")


def parse_customer_wo_from_remark(remark: str | None) -> str:
    """从行备注提取客户工单号。

    A103 常见：``WWGD80-260912003，100kvar …`` / ``WWGD80-261123001 灌胶``。
    """
    text = (remark or "").strip()
    if not text:
        return ""
    for sep in ("，", ",", "；", ";", "\n", "\t"):
        if sep in text:
            text = text.split(sep, 1)[0].strip()
            break
    cand = (text.split() or [""])[0].strip()
    if not cand or re.search(r"[\u4e00-\u9fff]", cand):
        return ""
    if cand.upper().startswith("WW") or _CUSTOMER_WO_TOKEN_RE.match(cand):
        return cand[:64]
    return ""


def resolve_customer_wo_no(*, customer_wo_no: str | None = None, remark: str | None = None) -> str:
    """优先显式客户工单号；空则尝试从备注解析。"""
    explicit = (customer_wo_no or "").strip()
    if explicit:
        return explicit[:64]
    return parse_customer_wo_from_remark(remark)


# 销售订单状态转移（白名单边）
# 录单 → 提交财务 → 财务通过 → 工程核对 → 已确认 → …
SO_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"pending_finance", "void"}),
    "pending_finance": frozenset({"pending_eng", "draft", "void"}),  # draft=财务驳回
    "pending_eng": frozenset({"confirmed", "draft", "void"}),  # draft=退回改单
    "confirmed": frozenset({"planning", "executing", "void", "draft"}),  # draft=反审
    "planning": frozenset({"executing", "void", "confirmed", "draft"}),  # draft=反审回草稿（改来源等）
    "executing": frozenset({"partial_shipped", "done", "closed"}),
    "partial_shipped": frozenset({"done", "closed", "executing"}),
    "done": frozenset({"closed", "partial_shipped", "executing"}),
    "closed": frozenset(),
    "void": frozenset(),
}

SAMPLE_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"confirmed", "void"}),
    "confirmed": frozenset({"in_progress", "void"}),
    "in_progress": frozenset({"done", "void"}),
    "done": frozenset(),
    "void": frozenset(),
}

STOCK_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"confirmed", "void"}),
    "confirmed": frozenset({"planning", "void"}),
    "planning": frozenset({"done", "closed", "void"}),
    "done": frozenset({"closed"}),
    "closed": frozenset(),
    "void": frozenset(),
}

# 录单来源确认：物料 / 钢网 / 波峰治具 / 测试治具（空值默认客供）
SO_SOURCE_OPTIONS = ("客供", "采购", "部分采购")
DEFAULT_SO_SOURCE = "客供"
SO_SOURCE_FIELDS = (
    ("material_source", "物料"),
    ("stencil_source", "钢网"),
    ("wave_fixture_source", "波峰治具"),
    ("test_fixture_source", "测试治具"),
)


def normalize_so_source(value: Any) -> str:
    v = str(value or "").strip()
    if v in ("物料客供", "钢网客供", "波峰治具客供", "测试治具客供", "customer", "cust"):
        return "客供"
    if v in ("purchase", "buy", "自购"):
        return "采购"
    if v in ("partial", "part"):
        return "部分采购"
    return v


def fill_default_so_sources(
    data: dict,
    *,
    required_fields: set[str] | frozenset[str] | None = None,
) -> dict[str, Any]:
    """必填来源若为空，填默认「客供」。"""
    must = (
        set(required_fields)
        if required_fields is not None
        else {field for field, _ in SO_SOURCE_FIELDS}
    )
    out = dict(data or {})
    for field, _ in SO_SOURCE_FIELDS:
        if field not in must:
            continue
        if not normalize_so_source(out.get(field)):
            out[field] = DEFAULT_SO_SOURCE
    return out


def assert_so_sources(
    data: dict,
    *,
    required: bool = True,
    required_fields: set[str] | frozenset[str] | None = None,
    default_empty: bool = True,
) -> dict[str, str]:
    """校验并规范化四项来源。

    required=True 时：required_fields 指定的项必填（默认四项全要）；
    未列入 required_fields 的项允许为空。
    default_empty=True 时：必填项空值自动落成「客供」。
    """
    must = (
        set(required_fields)
        if required_fields is not None
        else {field for field, _ in SO_SOURCE_FIELDS}
    )
    payload = fill_default_so_sources(data, required_fields=must) if (required and default_empty) else dict(data or {})
    out: dict[str, str] = {}
    missing: list[str] = []
    bad: list[str] = []
    for field, label in SO_SOURCE_FIELDS:
        raw = payload.get(field, None)
        if raw is None and not required and field not in must:
            continue
        val = normalize_so_source(raw)
        if not val:
            if required and field in must:
                missing.append(label)
            else:
                out[field] = ""
            continue
        if val not in SO_SOURCE_OPTIONS:
            bad.append(label)
            continue
        out[field] = val
    if missing:
        raise ValueError(f"请确认来源：{'、'.join(missing)}（客供 / 采购 / 部分采购）")
    if bad:
        raise ValueError(f"{'、'.join(bad)} 来源只能是：客供 / 采购 / 部分采购")
    return out


def _process_aware_source_fields(process_steps: dict | None, *, category: str) -> set[str] | None:
    """单板/成品：按工序勾选决定必填来源；其它类型仍四项全要。"""
    cat = (category or "").strip()
    if cat not in ("board", "finished"):
        return None
    from so_eng_process_service import source_requirements_from_process_steps

    req = source_requirements_from_process_steps(process_steps)
    return {k for k, on in req.items() if on}

EDITABLE_SO = frozenset({"draft"})
EDITABLE_SAMPLE = frozenset({"draft"})
EDITABLE_STOCK = frozenset({"draft"})

SO_STATUS_LABELS: dict[str, str] = {
    "draft": "草稿",
    "pending_finance": "待财务审核",
    "pending_eng": "待工程核对",
    "confirmed": "已确认",
    "planning": "计划中",
    "executing": "执行中",
    "partial_shipped": "部分出货",
    "done": "已完成",
    "closed": "已关闭",
    "void": "作废",
}

SO_STATUS_RANK: dict[str, int] = {
    "draft": 0,
    "pending_finance": 1,
    "pending_eng": 2,
    "confirmed": 3,
    "planning": 4,
    "executing": 5,
    "partial_shipped": 6,
    "done": 7,
    "closed": 8,
    "void": -1,
}

# 业务分类：单板 / 组装成品 / 返修 / 自购料
SO_CATEGORIES = frozenset({"board", "finished", "repair", "self_purchase"})
SO_CATEGORY_LABELS: dict[str, str] = {
    "board": "单板订单",
    "finished": "成品订单",
    "repair": "返修订单",
    "self_purchase": "自购料订单",
}

# 订单类型 → 成品仓编码（出入库默认仓）
# PCBA → PCBA半成品仓；整机/自购 → 整机成品仓
SO_CATEGORY_WAREHOUSE: dict[str, str] = {
    "board": "FG_PCBA",
    "finished": "FG_SELF",
    "repair": "FG_PCBA",
    "self_purchase": "FG_SELF",
}


def normalize_so_category(raw: Any, *, default: str = "board") -> str:
    v = (str(raw or "").strip().lower())
    aliases = {
        "board": "board",
        "单板": "board",
        "单板订单": "board",
        "pcba": "board",
        "finished": "finished",
        "成品": "finished",
        "成品订单": "finished",
        "成品类": "finished",
        "组装": "finished",
        "组装成品": "finished",
        "repair": "repair",
        "返修": "repair",
        "返修订单": "repair",
        "返工": "repair",
        "维修": "repair",
        "self_purchase": "self_purchase",
        "self-purchase": "self_purchase",
        "selfbuy": "self_purchase",
        "自购": "self_purchase",
        "自购料": "self_purchase",
        "自购料订单": "self_purchase",
    }
    out = aliases.get(v) or (v if v in SO_CATEGORIES else "")
    return out or (default if default in SO_CATEGORIES else "board")


def map_goods_category_to_so(raw: Any) -> str:
    """行「货品类别」→ 订单模块。只认明确取值，避免品名含「组装」误判成品。"""
    v = str(raw or "").strip()
    if not v:
        return ""
    # 类别字面含「成品板」优先单板（库管王偶发把板卡建在成品类目录）
    if any(k in v for k in ("成品板", "半成品板", "PCB板", "PCBA板")):
        return "board"
    n = normalize_so_category(v, default="")
    if n in SO_CATEGORIES:
        return n
    low = v.lower()
    if v in ("PCBA", "单板") or low == "pcba":
        return "board"
    if v == "成品类" or "成品类" in v or low in ("finished", "fg", "assembly"):
        return "finished"
    if v in ("成品", "组装", "整机", "组装成品"):
        return "finished"
    if any(k in v for k in ("返修", "维修", "返工")):
        return "repair"
    if "自购" in v:
        return "self_purchase"
    return ""


def _name_suggests_board(name: Any) -> bool:
    """品名强信号：成品板/半成品板/制程半成品 → PCBA 单板，不被「成品类」目录带偏。"""
    n = str(name or "").strip()
    if not n:
        return False
    # 成品板优先于「整机/成品板」混写
    if any(k in n for k in ("成品板", "半成品板", "PCB板", "PCBA板", "单板", "电容板", "功能板", "控制板")):
        return True
    if "整机" in n or "成品机" in n:
        return False
    low = n.lower()
    if "pcba" in low:
        return True
    # 半成品 + 板级制程
    if "半成品" in n:
        return True
    # 名称带「板」且含 SMT/DIP/贴片/插件/三防 → 板卡而非整机
    if "板" in n and any(k in n for k in ("SMT", "DIP", "贴片", "插件", "三防", "炉前", "炉后", "AOI")):
        return True
    return False


def _name_suggests_finished(name: Any) -> bool:
    """品名强信号：整机/成品机组装包装 → 成品订单。成品板不算。"""
    n = str(name or "").strip()
    if not n or _name_suggests_board(n):
        return False
    return any(k in n for k in ("整机", "成品机", "整机组装", "成品组装", "成品包装", "组装成品"))


def _text_suggests_so_category(*parts: Any) -> str:
    """备注/单号弱推断。成品只认强信号，避免 PCBA 单因「组装」二字进成品。"""
    blob = " ".join(str(p or "") for p in parts).strip()
    if not blob:
        return ""
    low = blob.lower()
    if any(k in blob for k in ("返修", "维修", "返工")) or any(k in low for k in ("fx", "rw")):
        return "repair"
    if "自购" in blob or "self" in low or "zg" in low:
        return "self_purchase"
    if _name_suggests_board(blob):
        return "board"
    if any(k in blob for k in ("成品订单", "组装成品", "整机成品", "整机")):
        return "finished"
    if "pcba" in low or "单板" in blob or "PCBA订单" in blob:
        return "board"
    return ""


def _classify_line_so_category(goods_category: Any, material_name: Any) -> str:
    """单行判定：品名「成品板」等覆盖货品类别「成品类」。"""
    name = str(material_name or "")
    cat_raw = str(goods_category or "")
    blob = f"{cat_raw} {name}"
    if any(k in blob for k in ("返修", "维修", "返工")):
        return "repair"
    if "自购" in blob:
        return "self_purchase"
    if _name_suggests_board(name) or _name_suggests_board(cat_raw):
        return "board"
    mapped = map_goods_category_to_so(cat_raw)
    if mapped:
        return mapped
    if _name_suggests_finished(name):
        return "finished"
    return ""


def infer_so_category(
    *,
    remark: str = "",
    so_no: str = "",
    goods_categories: list[str] | None = None,
    material_names: list[str] | None = None,
    default: str = "board",
) -> str:
    """归类：行货品类别 + 品名强信号（成品板→PCBA；整机→成品）。"""
    cats = list(goods_categories or [])
    names = list(material_names or [])
    n = max(len(cats), len(names))
    mapped: list[str] = []
    if n > 0:
        for i in range(n):
            g = cats[i] if i < len(cats) else ""
            m = names[i] if i < len(names) else ""
            hit = _classify_line_so_category(g, m)
            if hit:
                mapped.append(hit)
    else:
        mapped = [c for c in (map_goods_category_to_so(g) for g in cats) if c]

    if mapped:
        for pref in ("repair", "self_purchase"):
            if pref in mapped:
                return pref
        finished_n = sum(1 for c in mapped if c == "finished")
        board_n = sum(1 for c in mapped if c == "board")
        if finished_n and not board_n:
            return "finished"
        if board_n and not finished_n:
            return "board"
        if finished_n and board_n:
            # 同单混装：板卡行多于成品行则归 PCBA（常见「成品类」目录下的成品板）
            return "finished" if finished_n > board_n else "board"
        return mapped[0]

    hit = _text_suggests_so_category(remark, so_no, *names)
    if hit:
        return hit
    return default if default in SO_CATEGORIES else "board"


def apply_so_category_from_lines(db: Session, so: ErpSalesOrder, *, default: str = "board") -> str:
    """根据订单行货品类别+品名写回 order_category，供列表分到对应模块。"""
    lines = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id == so.id)
        .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
        .all()
    )
    cat = infer_so_category(
        remark=so.remark or "",
        so_no=so.so_no or "",
        goods_categories=[getattr(ln, "goods_category", "") or "" for ln in lines],
        material_names=[getattr(ln, "material_name", "") or "" for ln in lines],
        default=default,
    )
    so.order_category = cat
    return cat


def reclassify_sales_orders_by_lines(db: Session) -> dict[str, int]:
    """全量按行货品类别+品名重分单板/成品/返修/自购。"""
    counts = {
        "board": 0,
        "finished": 0,
        "repair": 0,
        "self_purchase": 0,
        "changed": 0,
        "total": 0,
        "finished_to_board": 0,
        "board_to_finished": 0,
    }
    rows = db.query(ErpSalesOrder).all()
    for so in rows:
        counts["total"] += 1
        before = normalize_so_category(getattr(so, "order_category", None), default="board")
        after = apply_so_category_from_lines(db, so, default="board")
        counts[after] = counts.get(after, 0) + 1
        if before != after:
            counts["changed"] += 1
            if before == "finished" and after == "board":
                counts["finished_to_board"] += 1
            elif before == "board" and after == "finished":
                counts["board_to_finished"] += 1
            so.updated_at = _now()
    db.flush()
    return counts


def warehouse_code_for_so_category(category: Any) -> str:
    cat = normalize_so_category(category, default="board")
    return SO_CATEGORY_WAREHOUSE.get(cat, "GOOD")


def apply_so_status_name(so: ErpSalesOrder) -> None:
    """状态码与中文状态名始终对齐（避免库管王 status_name 覆盖流程状态）。"""
    so.status_name = SO_STATUS_LABELS.get((so.status or "").strip(), so.status or "")


# 库管王历史单常见「已完结」中文状态名（仅作辅助信号；行出齐优先）
KGW_SHIP_DONE_STATUS_NAMES = frozenset(
    {"已出库", "已完成", "结案", "已关闭", "完成", "关闭", "已结案"}
)


def qty_fully_shipped(qty: float, shipped: float) -> bool:
    return float(qty or 0) > 0 and float(shipped or 0) + 1e-6 >= float(qty or 0)


def is_so_ship_complete(
    so: ErpSalesOrder,
    *,
    qty: float,
    shipped: float,
) -> bool:
    """是否视为出货完成：行数量已出齐，或库管王已出库且无未出齐行。"""
    if qty_fully_shipped(qty, shipped):
        return True
    name = (getattr(so, "status_name", None) or "").strip()
    if name not in KGW_SHIP_DONE_STATUS_NAMES:
        return False
    # 有行但未出齐：不信状态名（避免部分出货误关）
    if float(qty or 0) > 0 and not qty_fully_shipped(qty, shipped):
        return False
    return bool(getattr(so, "order_kind", None) == "kgw_import" or getattr(so, "kgw_id", None))


def ensure_so_customer_code(db: Session, so: ErpSalesOrder) -> bool:
    """列表/详情展示前：缺客户代码则从主数据补写（库管王 sales 常无 companySerial）。"""
    if (getattr(so, "customer_code", None) or "").strip():
        return False
    cust = None
    if so.customer_id:
        cust = db.query(ErpCustomer).filter(ErpCustomer.id == so.customer_id).first()
    if cust is None and (so.customer_name or "").strip():
        cust = (
            db.query(ErpCustomer)
            .filter(ErpCustomer.name == so.customer_name.strip())
            .first()
        )
    if not cust or not (cust.code or "").strip():
        return False
    so.customer_code = (cust.code or "").strip()
    if not so.customer_id:
        so.customer_id = cust.id
    if not (so.customer_name or "").strip() and cust.name:
        so.customer_name = cust.name
    return True


def apply_customer_from_code(db: Session, data: dict) -> None:
    """录单：有客户代码则从主数据带出 customer_id / 名称（支持 061→A061 模糊）。"""
    from master_data_service import last_tax_rate_for_customer, resolve_customer_by_code

    code = (data.get("customer_code") or "").strip()
    if not code:
        return
    cust, _err = resolve_customer_by_code(db, code)
    if not cust:
        return
    data["customer_id"] = cust.id
    data["customer_code"] = (cust.code or "").strip()
    name = (cust.name or "").strip()
    if name:
        data["customer_name"] = name
    # 新建未填税率时：带出该客户最近一单税率
    try:
        cur = float(data.get("tax_rate") or 0)
    except (TypeError, ValueError):
        cur = 0
    if cur <= 0:
        last = last_tax_rate_for_customer(db, cust.code or "")
        if last is not None:
            data["tax_rate"] = float(last)


def _strip_major_name_suffix(name: str) -> str:
    import re

    s = (name or "").strip()
    s = re.sub(r"（[^）]*）\s*$", "", s)
    s = re.sub(r"\([^)]*\)\s*$", "", s)
    return s.strip()


def apply_material_from_code(db: Session, raw: dict) -> None:
    """订单行：有货品编号则从货品档案/仓账带出标准编码与名称（名称基段空时补全）。"""
    from master_data_service import resolve_stock_product_by_code

    code = (raw.get("material_code") or "").strip()
    if not code:
        return
    hit, _err = resolve_stock_product_by_code(db, code)
    if not hit:
        return
    canon = (hit.get("material_code") or "").strip()
    if canon:
        raw["material_code"] = canon
    catalog_name = (hit.get("material_name") or "").strip()
    if catalog_name and not _strip_major_name_suffix(str(raw.get("material_name") or "")):
        # 保留大工序后缀：空基名 → 档案名；仅有（SMT-…）时拼回
        cur = (raw.get("material_name") or "").strip()
        if cur.startswith("（") or cur.startswith("("):
            raw["material_name"] = f"{catalog_name}{cur}"
        else:
            raw["material_name"] = catalog_name
    if not (raw.get("spec") or "").strip() and (hit.get("spec") or "").strip():
        raw["spec"] = (hit.get("spec") or "").strip()
    if not (raw.get("unit") or "").strip() and (hit.get("unit") or "").strip():
        raw["unit"] = (hit.get("unit") or "").strip()


def _now() -> datetime:
    return datetime.utcnow()


def _normalize_line_viewer(v: Any) -> dict[str, str] | None:
    """行核对人：{by, at}；兼容旧版纯字符串姓名。"""
    if isinstance(v, dict):
        by = str(v.get("by") or "").strip()[:64]
        at = str(v.get("at") or "").strip()[:19]
        if by:
            return {"by": by, "at": at}
        return None
    s = str(v or "").strip()
    if s:
        return {"by": s[:64], "at": ""}
    return None


def _parse_eng_bom_check(raw: str) -> dict[str, Any]:
    out: dict[str, Any] = {
        "bom_detail": False,
        "placement": False,
        "gerber": False,
        "line_viewers": {},
    }
    try:
        data = json.loads(raw or "") if raw else {}
    except Exception:
        data = {}
    if isinstance(data, dict):
        for k in ("bom_detail", "placement", "gerber"):
            out[k] = bool(data.get(k))
        viewers = data.get("line_viewers")
        if isinstance(viewers, dict):
            cleaned: dict[str, dict[str, str]] = {}
            for k, v in viewers.items():
                nv = _normalize_line_viewer(v)
                if nv:
                    cleaned[str(k)] = nv
            out["line_viewers"] = cleaned
    return out


def apply_eng_bom_check(
    so: ErpSalesOrder,
    check: dict | None,
    *,
    user: str = "",
    confirm: bool = True,
    require_placement_gerber: bool = True,
) -> None:
    """记录工程 BOM 核对勾选；confirm=True 时视为完成本步。"""
    parsed = _parse_eng_bom_check("")
    src = check if isinstance(check, dict) else {}
    for k in ("bom_detail", "placement", "gerber"):
        parsed[k] = bool(src.get(k))
    if not require_placement_gerber:
        parsed["placement"] = True
        parsed["gerber"] = True
    viewers = src.get("line_viewers")
    if isinstance(viewers, dict):
        cleaned: dict[str, dict[str, str]] = {}
        for k, v in viewers.items():
            nv = _normalize_line_viewer(v)
            if nv:
                cleaned[str(k)] = nv
        parsed["line_viewers"] = cleaned
    so.eng_bom_check_json = json.dumps(parsed, ensure_ascii=False)
    if confirm:
        if not require_placement_gerber:
            if not parsed.get("bom_detail"):
                raise ValueError("请核对并勾选：BOM明细")
        elif not all(bool(parsed.get(k)) for k in ("bom_detail", "placement", "gerber")):
            raise ValueError("请核对并勾选：BOM明细、坐标文件、Gerber文件")
        so.eng_bom_checked = True
        so.eng_bom_checked_by = (user or "").strip()[:64]
        so.eng_bom_checked_at = _now()


def clear_eng_bom_check(so: ErpSalesOrder) -> None:
    so.eng_bom_checked = False
    so.eng_bom_checked_by = ""
    so.eng_bom_checked_at = None
    so.eng_bom_check_json = ""


def _iso_snap(v: Any) -> str:
    if v is None:
        return ""
    if hasattr(v, "isoformat"):
        try:
            return v.isoformat()
        except Exception:
            return str(v)
    return str(v or "")


def build_finance_confirm_snapshot(
    so: ErpSalesOrder,
    lines: list[ErpSalesOrderLine],
    *,
    user: str = "",
    saved_at: Any = None,
    backfilled: bool = False,
) -> dict[str, Any]:
    """财务确认当时订单头+明细留存（后续改单不影响本快照）。"""
    by = (user or getattr(so, "finance_approved_by", "") or "").strip()[:64]
    at = saved_at if saved_at is not None else getattr(so, "finance_approved_at", None) or _now()
    return {
        "gate": "finance_approve",
        "saved_at": _iso_snap(at),
        "saved_by": by,
        "backfilled": bool(backfilled),
        "so_id": so.id,
        "so_no": so.so_no or "",
        "customer_name": so.customer_name or "",
        "customer_code": getattr(so, "customer_code", "") or "",
        "external_po_no": getattr(so, "external_po_no", "") or "",
        "doc_date": getattr(so, "doc_date", "") or "",
        "delivery_date": getattr(so, "delivery_date", "") or "",
        "salesperson": getattr(so, "salesperson", "") or "",
        "tax_method": getattr(so, "tax_method", "") or "",
        "tax_rate": float(getattr(so, "tax_rate", 0) or 0),
        "total_amount": float(getattr(so, "total_amount", 0) or 0),
        "order_category": getattr(so, "order_category", "") or "",
        "material_source": getattr(so, "material_source", "") or "",
        "stencil_source": getattr(so, "stencil_source", "") or "",
        "wave_fixture_source": getattr(so, "wave_fixture_source", "") or "",
        "test_fixture_source": getattr(so, "test_fixture_source", "") or "",
        "remark": (so.remark or "")[:500],
        "lines": [
            {
                "line_id": ln.id,
                "material_code": ln.material_code or "",
                "material_name": ln.material_name or "",
                "spec": ln.spec or "",
                "qty": float(ln.qty or 0),
                "unit": ln.unit or "PCS",
                "unit_price": float(ln.unit_price or 0),
                "engineering_fee": float(ln.engineering_fee or 0),
                "amount": float(ln.amount or 0),
                "due_date": ln.due_date or "",
                "bom_model_id": ln.bom_model_id,
                "bom_no": ln.bom_no or "",
                "goods_category": getattr(ln, "goods_category", "") or "",
                "tax_rate": float(getattr(ln, "tax_rate", 0) or 0),
            }
            for ln in lines
        ],
    }


def build_eng_confirm_snapshot(
    so: ErpSalesOrder,
    lines: list[ErpSalesOrderLine],
    *,
    user: str = "",
    saved_at: Any = None,
    backfilled: bool = False,
    confirmed_line_ids: list[int] | None = None,
    pending_line_ids: list[int] | None = None,
    confirm_mode: str | None = None,
) -> dict[str, Any]:
    """工程核对当时：物料来源、BOM 绑定、工序、BOM 勾选留存。

    confirm_mode=partial：仅部分行已核；PMC 只吃 confirmed_line_ids。
    confirm_mode=full / 缺省：整单已核（兼容旧快照）。
    """
    process_steps: dict[str, Any] = {}
    try:
        from so_eng_process_service import order_process_selection

        process_steps = order_process_selection(so) or {}
    except Exception:
        process_steps = {}
    line_process_steps: dict[str, Any] = {}
    staged = getattr(so, "_eng_line_process_steps", None)
    if isinstance(staged, dict) and staged:
        line_process_steps = {
            str(k): dict(v) for k, v in staged.items() if isinstance(v, dict)
        }
        try:
            delattr(so, "_eng_line_process_steps")
        except Exception:
            so._eng_line_process_steps = None  # type: ignore[attr-defined]
    else:
        try:
            from so_eng_process_service import (
                loads_explicit_line_plants,
                loads_line_plants,
                process_steps_payload_from_raw,
            )

            for ln in lines:
                if not ln.id:
                    continue
                raw = getattr(ln, "major_process_json", "") or ""
                plants = loads_explicit_line_plants(raw) or loads_line_plants(raw)
                if plants:
                    line_process_steps[str(int(ln.id))] = process_steps_payload_from_raw(raw)
        except Exception:
            line_process_steps = {}
    by = (
        (user or "").strip()
        or (getattr(so, "eng_bom_checked_by", "") or "").strip()
        or (getattr(so, "so_confirmed_by", "") or "").strip()
        or (getattr(so, "eng_process_confirmed_by", "") or "").strip()
    )[:64]
    at = (
        saved_at
        if saved_at is not None
        else getattr(so, "eng_bom_checked_at", None)
        or getattr(so, "so_confirmed_at", None)
        or getattr(so, "eng_process_confirmed_at", None)
        or _now()
    )
    all_ids = [int(ln.id) for ln in lines if ln.id]
    if confirmed_line_ids is None and pending_line_ids is None:
        # 默认整单
        conf_ids = list(all_ids)
        pend_ids: list[int] = []
        mode = "full"
    else:
        conf_ids = sorted({int(x) for x in (confirmed_line_ids or []) if int(x) > 0})
        if pending_line_ids is None:
            pend_ids = [i for i in all_ids if i not in set(conf_ids)]
        else:
            pend_ids = sorted({int(x) for x in pending_line_ids if int(x) > 0})
        mode = (confirm_mode or ("partial" if pend_ids else "full")).strip() or "full"
        if mode not in ("partial", "full"):
            mode = "partial" if pend_ids else "full"
    return {
        "gate": "engineering_confirm",
        "saved_at": _iso_snap(at),
        "saved_by": by,
        "backfilled": bool(backfilled),
        "so_id": so.id,
        "so_no": so.so_no or "",
        "order_category": getattr(so, "order_category", "") or "",
        "material_source": getattr(so, "material_source", "") or "",
        "stencil_source": getattr(so, "stencil_source", "") or "",
        "wave_fixture_source": getattr(so, "wave_fixture_source", "") or "",
        "test_fixture_source": getattr(so, "test_fixture_source", "") or "",
        "eng_process_json": (getattr(so, "eng_process_json", "") or "")[:2048],
        "process_steps": process_steps,
        "line_process_steps": line_process_steps,
        "eng_bom_check": _parse_eng_bom_check(getattr(so, "eng_bom_check_json", "") or ""),
        "confirm_mode": mode,
        "confirmed_line_ids": conf_ids,
        "pending_line_ids": pend_ids,
        "lines": [
            {
                "line_id": ln.id,
                "material_code": ln.material_code or "",
                "material_name": ln.material_name or "",
                "spec": ln.spec or "",
                "qty": float(ln.qty or 0),
                "unit": ln.unit or "PCS",
                "bom_model_id": ln.bom_model_id,
                "bom_no": ln.bom_no or "",
                "eng_confirmed": int(ln.id) in set(conf_ids) if ln.id else False,
            }
            for ln in lines
        ],
    }


def save_finance_confirm_snapshot(
    so: ErpSalesOrder,
    lines: list[ErpSalesOrderLine],
    *,
    user: str = "",
    saved_at: Any = None,
    backfilled: bool = False,
) -> None:
    snap = build_finance_confirm_snapshot(
        so, lines, user=user, saved_at=saved_at, backfilled=backfilled
    )
    so.finance_confirm_snapshot_json = json.dumps(snap, ensure_ascii=False)


def save_eng_confirm_snapshot(
    so: ErpSalesOrder,
    lines: list[ErpSalesOrderLine],
    *,
    user: str = "",
    saved_at: Any = None,
    backfilled: bool = False,
    confirmed_line_ids: list[int] | None = None,
    pending_line_ids: list[int] | None = None,
    confirm_mode: str | None = None,
    merge_previous: bool = False,
) -> None:
    prev = _parse_confirm_snapshot(getattr(so, "eng_confirm_snapshot_json", "") or "") or {}
    conf = confirmed_line_ids
    pend = pending_line_ids
    mode = confirm_mode
    if merge_previous and prev:
        prev_conf = {int(x) for x in (prev.get("confirmed_line_ids") or []) if int(x or 0) > 0}
        if conf is not None:
            conf = sorted(prev_conf | {int(x) for x in conf if int(x) > 0})
        elif prev_conf:
            conf = sorted(prev_conf)
    # set_sales_order_status 默认路径：若调用方挂了分批参数则用之
    partial = getattr(so, "_eng_confirm_partial", None)
    if isinstance(partial, dict):
        conf = partial.get("confirmed_line_ids", conf)
        pend = partial.get("pending_line_ids", pend)
        mode = partial.get("confirm_mode", mode)
        try:
            delattr(so, "_eng_confirm_partial")
        except Exception:
            so._eng_confirm_partial = None  # type: ignore[attr-defined]
    snap = build_eng_confirm_snapshot(
        so,
        lines,
        user=user,
        saved_at=saved_at,
        backfilled=backfilled,
        confirmed_line_ids=conf,
        pending_line_ids=pend,
        confirm_mode=mode,
    )
    so.eng_confirm_snapshot_json = json.dumps(snap, ensure_ascii=False)


def eng_confirmed_line_id_set(so: ErpSalesOrder) -> set[int] | None:
    """PMC/计划用：返回已核行 id；None=旧快照/整单，不过滤。"""
    snap = _parse_confirm_snapshot(getattr(so, "eng_confirm_snapshot_json", "") or "")
    if not snap:
        return None
    mode = (snap.get("confirm_mode") or "").strip()
    raw = snap.get("confirmed_line_ids")
    if raw is None and mode != "partial":
        return None
    ids = {int(x) for x in (raw or []) if int(x or 0) > 0}
    if mode == "partial":
        return ids
    if raw is not None and ids:
        return ids
    return None


def backfill_so_confirm_snapshots(db: Session) -> dict[str, int]:
    """为历史已财务通过 / 已工程确认订单补写留存快照（仅空快照，不覆盖已有）。"""
    FINANCE_STATUSES = (
        "pending_eng",
        "confirmed",
        "planning",
        "executing",
        "partial_shipped",
        "done",
        "closed",
    )
    ENG_STATUSES = (
        "confirmed",
        "planning",
        "executing",
        "partial_shipped",
        "done",
        "closed",
    )
    finance_n = 0
    eng_n = 0

    # 财务：已通过财务门（有审核时间或状态已过财务）且快照为空
    fin_rows = (
        db.query(ErpSalesOrder)
        .filter(
            or_(
                ErpSalesOrder.finance_approved_at.isnot(None),
                ErpSalesOrder.status.in_(FINANCE_STATUSES),
            ),
            or_(
                ErpSalesOrder.finance_confirm_snapshot_json.is_(None),
                ErpSalesOrder.finance_confirm_snapshot_json == "",
            ),
        )
        .order_by(ErpSalesOrder.id.asc())
        .all()
    )
    for so in fin_rows:
        lines = (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.so_id == so.id)
            .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
            .all()
        )
        save_finance_confirm_snapshot(
            so,
            lines,
            user=getattr(so, "finance_approved_by", "") or "",
            saved_at=getattr(so, "finance_approved_at", None),
            backfilled=True,
        )
        finance_n += 1

    eng_rows = (
        db.query(ErpSalesOrder)
        .filter(
            or_(
                ErpSalesOrder.so_confirmed_at.isnot(None),
                ErpSalesOrder.eng_bom_checked.is_(True),
                ErpSalesOrder.eng_process_confirmed.is_(True),
                ErpSalesOrder.status.in_(ENG_STATUSES),
            ),
            or_(
                ErpSalesOrder.eng_confirm_snapshot_json.is_(None),
                ErpSalesOrder.eng_confirm_snapshot_json == "",
            ),
        )
        .order_by(ErpSalesOrder.id.asc())
        .all()
    )
    for so in eng_rows:
        # 仅草稿/待财务的不算工程已核对（除非有明确核对痕迹）
        st = (so.status or "").strip()
        if st in ("draft", "pending_finance", "void") and not (
            getattr(so, "so_confirmed_at", None)
            or getattr(so, "eng_bom_checked", False)
            or getattr(so, "eng_process_confirmed", False)
        ):
            continue
        lines = (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.so_id == so.id)
            .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
            .all()
        )
        save_eng_confirm_snapshot(
            so,
            lines,
            user=(
                getattr(so, "eng_bom_checked_by", "")
                or getattr(so, "so_confirmed_by", "")
                or getattr(so, "eng_process_confirmed_by", "")
                or ""
            ),
            saved_at=(
                getattr(so, "eng_bom_checked_at", None)
                or getattr(so, "so_confirmed_at", None)
                or getattr(so, "eng_process_confirmed_at", None)
            ),
            backfilled=True,
        )
        eng_n += 1

    if finance_n or eng_n:
        db.flush()
    return {"finance": finance_n, "eng": eng_n}


def _parse_confirm_snapshot(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        data = json.loads(text)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _touch(row: Any) -> None:
    if hasattr(row, "updated_at"):
        row.updated_at = _now()


def _line_amount(qty: float, price: float, engineering_fee: float = 0) -> float:
    """行金额 = 成交单价 × 数量 + 工程费。工程费按行计，不乘数量。"""
    return round(float(qty or 0) * float(price or 0) + float(engineering_fee or 0), 4)


def _get_bom(db: Session, bom_model_id: int) -> BomModel:
    bom = db.query(BomModel).filter(BomModel.id == bom_model_id).first()
    if not bom:
        raise ValueError("工程 BOM 不存在")
    if not bom.is_active:
        raise ValueError("工程 BOM 已停用")
    return bom


def resolve_bom_ref(
    db: Session,
    *,
    bom_model_id: Optional[int] = None,
    bom_no: str = "",
    material_code: str = "",
) -> tuple[Optional[int], str]:
    """按 ID / BOM编号 / 成品料号解析工程 BOM，返回 (bom_model_id, bom_no)。"""
    pn = (bom_no or "").strip()
    code = (material_code or "").strip()

    bom: Optional[BomModel] = None
    if bom_model_id:
        bom = (
            db.query(BomModel)
            .filter(BomModel.id == int(bom_model_id), BomModel.is_active.is_(True))
            .first()
        )

    if bom is None and pn:
        bom = (
            db.query(BomModel)
            .filter(BomModel.is_active.is_(True), BomModel.purchase_no == pn)
            .order_by(BomModel.id.desc())
            .first()
        )
        if bom is None:
            bom = (
                db.query(BomModel)
                .filter(BomModel.is_active.is_(True), BomModel.model_code == pn)
                .order_by(BomModel.id.desc())
                .first()
            )
        if bom is None and "-" in pn:
            head = pn.split("-", 1)[0].strip()
            if head:
                candidates = (
                    db.query(BomModel)
                    .filter(BomModel.is_active.is_(True), BomModel.model_code == head)
                    .order_by(BomModel.id.desc())
                    .all()
                )
                if len(candidates) == 1:
                    bom = candidates[0]
                elif candidates:
                    for c in candidates:
                        if (c.purchase_no or "").strip() == pn:
                            bom = c
                            break
                    if bom is None:
                        for c in candidates:
                            if pn in (c.purchase_no or "") or pn in (c.folder_name or ""):
                                bom = c
                                break
                    if bom is None:
                        bom = candidates[0]

    if bom is None and code:
        bom = (
            db.query(BomModel)
            .filter(BomModel.is_active.is_(True), BomModel.model_code == code)
            .order_by(BomModel.id.desc())
            .first()
        )

    # 后补/文件名证据：机型号不一致时，用 source_file/folder/purchase_no 含料号再匹配
    if bom is None and code:
        try:
            from bom_erp_service import bom_evidence_codes
            from engineering_service import normalize_code

            needle = normalize_code(code)
            # 收窄候选：文件名/编号含料号片段，避免全表扫
            like = f"%{code}%"
            candidates = (
                db.query(BomModel)
                .filter(
                    BomModel.is_active.is_(True),
                    or_(
                        BomModel.source_file.ilike(like),
                        BomModel.folder_name.ilike(like),
                        BomModel.purchase_no.ilike(like),
                        BomModel.remark.ilike(like),
                    ),
                )
                .order_by(BomModel.id.desc())
                .limit(50)
                .all()
            )
            hits = [c for c in candidates if needle in bom_evidence_codes(c)]
            if len(hits) == 1:
                bom = hits[0]
            elif hits:
                # 优先客户非 internal、最近更新
                hits.sort(
                    key=lambda r: (
                        0 if (r.customer_id or "") not in ("", "internal") else 1,
                        -(r.id or 0),
                    )
                )
                bom = hits[0]
        except Exception:
            pass

    if bom is None:
        return None, pn

    out_no = pn or (bom.purchase_no or "").strip() or (bom.model_code or "").strip()
    return int(bom.id), out_no


def auto_bind_so_line_boms(db: Session, so_id: int) -> int:
    """把订单行上仅有 bom_no/料号、尚未绑 ID 的行自动引用工程 BOM；已绑缺编号的一并补齐。返回变更行数。"""
    lines = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id == so_id)
        .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
        .all()
    )
    changed = fill_missing_line_bom_nos(db, lines)
    for ln in lines:
        if ln.bom_model_id:
            continue
        bid, bno = resolve_bom_ref(
            db,
            bom_model_id=None,
            bom_no=getattr(ln, "bom_no", "") or "",
            material_code=ln.material_code or "",
        )
        if not bid:
            continue
        ln.bom_model_id = bid
        if bno:
            ln.bom_no = bno
        changed += 1
    if changed:
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
        if so:
            _touch(so)
        db.flush()
    return changed


def _assert_transition(current: str, target: str, table: dict[str, frozenset[str]], label: str) -> None:
    allowed = table.get(current, frozenset())
    if target not in allowed:
        raise ValueError(f"{label}状态不可从 {current} → {target}")


# —— 销售订单 ——


def lookup_inventory_specs(db: Session, codes: list[str]) -> dict[str, str]:
    """按料号取库存物料规格：仓账优先，其次货品档案（与货品库存一致）。"""
    want = sorted({(c or "").strip() for c in codes if (c or "").strip()})
    if not want:
        return {}
    out: dict[str, str] = {}
    for code, spec in (
        db.query(WarehouseMaterial.material_code, WarehouseMaterial.spec)
        .filter(WarehouseMaterial.material_code.in_(want))
        .all()
    ):
        s = (spec or "").strip()
        if code and s and code not in out:
            out[code] = s
    missing = [c for c in want if c not in out]
    if missing:
        for code, spec in (
            db.query(ErpStockProduct.material_code, ErpStockProduct.spec)
            .filter(ErpStockProduct.material_code.in_(missing))
            .all()
        ):
            s = (spec or "").strip()
            if code and s and code not in out:
                out[code] = s
    return out


def sync_so_line_specs_from_inventory(db: Session, lines: list[ErpSalesOrderLine]) -> int:
    """将订单行规格写成库存物料规格（有库存规格才覆盖）。返回改写行数。"""
    specs = lookup_inventory_specs(db, [ln.material_code or "" for ln in lines])
    n = 0
    for ln in lines:
        inv = specs.get((ln.material_code or "").strip())
        if not inv:
            continue
        if (ln.spec or "").strip() != inv:
            ln.spec = inv[:512] if hasattr(ln, "spec") else inv
            n += 1
    return n


def overlay_inventory_specs_on_line_dicts(db: Session, line_dicts: list[dict]) -> None:
    """展示用：明细 dict 的规格覆盖为库存规格。"""
    specs = lookup_inventory_specs(db, [d.get("material_code") or "" for d in line_dicts])
    for d in line_dicts:
        inv = specs.get((d.get("material_code") or "").strip())
        if inv:
            d["spec"] = inv


def _bom_display_no(bom: BomModel | None) -> str:
    if not bom:
        return ""
    return ((bom.purchase_no or "").strip() or (bom.model_code or "").strip())[:64]


def overlay_bom_nos_on_line_dicts(db: Session, line_dicts: list[dict]) -> None:
    """展示用：已绑 bom_model_id 但 bom_no 为空时，用工程 BOM 编号回填列表显示。"""
    need_ids = sorted(
        {
            int(d.get("bom_model_id") or 0)
            for d in line_dicts
            if int(d.get("bom_model_id") or 0) > 0 and not (d.get("bom_no") or "").strip()
        }
    )
    if not need_ids:
        return
    bom_by_id = {
        int(b.id): b
        for b in db.query(BomModel).filter(BomModel.id.in_(need_ids)).all()
    }
    for d in line_dicts:
        if (d.get("bom_no") or "").strip():
            continue
        bid = int(d.get("bom_model_id") or 0)
        if bid <= 0:
            continue
        no = _bom_display_no(bom_by_id.get(bid))
        if no:
            d["bom_no"] = no


def fill_missing_line_bom_nos(db: Session, lines: list[ErpSalesOrderLine]) -> int:
    """库内回填：有 bom_model_id、无 bom_no 的销售行补编号。返回回填行数。"""
    need = [ln for ln in lines if int(ln.bom_model_id or 0) > 0 and not (ln.bom_no or "").strip()]
    if not need:
        return 0
    ids = sorted({int(ln.bom_model_id) for ln in need})
    bom_by_id = {
        int(b.id): b
        for b in db.query(BomModel).filter(BomModel.id.in_(ids)).all()
    }
    n = 0
    for ln in need:
        no = _bom_display_no(bom_by_id.get(int(ln.bom_model_id)))
        if not no:
            continue
        ln.bom_no = no
        n += 1
    if n:
        db.flush()
    return n


_NAME_MAJOR_ALIASES: dict[str, str] = {
    "SMT": "SMT",
    "DIP": "DIP",
    "ICT": "ICT",
    "ATE": "ATE",
    "FCT": "FCT",
    "PACK": "PACK",
    "包装": "PACK",
    "三防": "CONFORMAL",
    "三防涂覆": "CONFORMAL",
    "组装": "ASSY",
    "测试": "ATE",
    "ICT测试": "ICT",
    "ATE测试": "ATE",
    "整机测试": "FCT",
}


def _majors_from_material_name(name: str) -> list[str]:
    """从历史货品名称后缀解析大工序，如「xxx（SMT-DIP-测试-三防-包装）」。"""
    from so_eng_process_service import normalize_major_processes

    text = (name or "").strip()
    if not text:
        return []
    m = re.search(r"[（(]([^）)]+)[）)]\s*$", text)
    if not m:
        return []
    parts = [p.strip() for p in re.split(r"[-–—+/、，,\s]+", m.group(1)) if p.strip()]
    mapped: list[str] = []
    for p in parts:
        code = _NAME_MAJOR_ALIASES.get(p) or _NAME_MAJOR_ALIASES.get(p.upper())
        mapped.append(code or p)
    return normalize_major_processes(mapped)


def find_so_line_history_hint(
    db: Session,
    *,
    material_code: str,
    customer_code: str = "",
) -> dict[str, Any]:
    """录单：按货品编号从历史销售订单行带出单价/大工序。

    优先同客户同料号最近一笔非作废；无则回退同料号任意客户最近一笔。
    有 major_process_json 的行优先；JSON 空时从名称后缀解析。
    无历史时返回空 dict。
    """
    from sqlalchemy import case, and_

    from so_eng_process_service import loads_major_processes

    code = (material_code or "").strip()
    if not code:
        return {}
    cust = (customer_code or "").strip()

    def _pick(*, require_customer: bool) -> Optional[tuple[ErpSalesOrder, ErpSalesOrderLine]]:
        q = (
            db.query(ErpSalesOrder, ErpSalesOrderLine)
            .join(ErpSalesOrderLine, ErpSalesOrderLine.so_id == ErpSalesOrder.id)
            .filter(
                ErpSalesOrder.status != "void",
                ErpSalesOrderLine.material_code == code,
            )
        )
        if require_customer:
            if not cust:
                return None
            q = q.filter(ErpSalesOrder.customer_code == cust)
        # 优先有大工序 JSON 的行，其次有单价，再按订单新旧
        mp = ErpSalesOrderLine.major_process_json
        has_mp = case(
            (and_(mp.isnot(None), mp != "", mp != "[]"), 0),
            else_=1,
        )
        has_price = case((ErpSalesOrderLine.unit_price > 0, 0), else_=1)
        row = q.order_by(has_mp.asc(), has_price.asc(), ErpSalesOrder.id.desc(), ErpSalesOrderLine.id.desc()).first()
        return row

    hit = _pick(require_customer=True)
    scope = "customer"
    if hit is None:
        hit = _pick(require_customer=False)
        scope = "material"
    if hit is None:
        return {}
    so, ln = hit
    majors = loads_major_processes(getattr(ln, "major_process_json", "") or "")
    if not majors:
        majors = _majors_from_material_name(ln.material_name or "")
    # 单价为 0 时，同范围内再找一笔有单价的历史（不破坏已选中的大工序行）
    price = float(ln.unit_price or 0)
    if price <= 0:
        pq = (
            db.query(ErpSalesOrderLine.unit_price)
            .join(ErpSalesOrder, ErpSalesOrder.id == ErpSalesOrderLine.so_id)
            .filter(
                ErpSalesOrder.status != "void",
                ErpSalesOrderLine.material_code == code,
                ErpSalesOrderLine.unit_price > 0,
            )
        )
        if scope == "customer" and cust:
            pq = pq.filter(ErpSalesOrder.customer_code == cust)
        priced = pq.order_by(ErpSalesOrder.id.desc()).first()
        if priced is not None:
            price = float(priced[0] or 0)
    return {
        "material_code": (ln.material_code or "").strip() or code,
        "material_name": (ln.material_name or "").strip(),
        "unit_price": price,
        "major_processes": majors,
        "so_no": (so.so_no or "").strip(),
        "match_scope": scope,
    }


def sales_line_to_dict(ln: ErpSalesOrderLine) -> dict:
    from so_eng_process_service import (
        loads_explicit_line_plants,
        loads_line_plants,
        loads_major_processes,
        major_process_options,
        majors_from_plants,
        plant_labels_ordered,
        process_steps_payload_from_raw,
    )

    qty = float(ln.qty or 0)
    shipped = float(getattr(ln, "shipped_qty", 0) or 0)
    shipped_total = float(getattr(ln, "shipped_total", 0) or 0)
    return_qty = float(getattr(ln, "return_qty", 0) or 0)
    raw = getattr(ln, "major_process_json", "") or ""
    plants = loads_explicit_line_plants(raw) or loads_line_plants(raw)
    majors = majors_from_plants(plants) if plants else loads_major_processes(raw)
    label_map = {o["code"]: o["label"] for o in major_process_options()}
    return {
        "id": ln.id,
        "sort_order": ln.sort_order,
        "goods_category": getattr(ln, "goods_category", "") or "",
        "material_code": ln.material_code,
        "material_name": ln.material_name,
        "spec": ln.spec,
        "qty": qty,
        "unit": ln.unit,
        "unit_price": ln.unit_price,
        "engineering_fee": float(getattr(ln, "engineering_fee", 0) or 0),
        "amount": ln.amount,
        "due_date": ln.due_date or "",
        "shipped_qty": shipped,
        "shipped_total": shipped_total,
        "return_qty": return_qty,
        "unshipped_qty": round(max(0.0, qty - shipped), 4),
        "tax_rate": float(getattr(ln, "tax_rate", 0) or 0),
        "bom_model_id": getattr(ln, "bom_model_id", None),
        "bom_no": getattr(ln, "bom_no", "") or "",
        "major_processes": majors,
        "major_process_labels": [label_map.get(c, c) for c in majors],
        "plant_labels": plant_labels_ordered(plants),
        "process_steps": process_steps_payload_from_raw(raw),
        "customer_wo_no": resolve_customer_wo_no(
            customer_wo_no=getattr(ln, "customer_wo_no", None),
            remark=ln.remark or "",
        ),
        "remark": ln.remark or "",
    }


def sales_order_to_dict(
    row: ErpSalesOrder,
    lines: list[ErpSalesOrderLine] | None = None,
    *,
    db: Session | None = None,
) -> dict:
    d = {
        "id": row.id,
        "so_no": row.so_no,
        "order_kind": row.order_kind,
        "order_category": normalize_so_category(getattr(row, "order_category", None), default="board"),
        "order_category_name": SO_CATEGORY_LABELS.get(
            normalize_so_category(getattr(row, "order_category", None), default="board"), "单板订单"
        ),
        "inquiry_id": row.inquiry_id,
        "quote_id": row.quote_id,
        "sample_order_id": getattr(row, "sample_order_id", None),
        "customer_id": row.customer_id,
        "customer_name": row.customer_name or "",
        "customer_code": getattr(row, "customer_code", "") or "",
        "external_po_no": (getattr(row, "external_po_no", "") or "") or (row.so_no or ""),
        "source_srm_line_key": getattr(row, "source_srm_line_key", "") or "",
        "doc_date": getattr(row, "doc_date", "") or "",
        "delivery_date": getattr(row, "delivery_date", "") or "",
        "salesperson": getattr(row, "salesperson", "") or "",
        "tax_method": getattr(row, "tax_method", "") or "",
        "tax_rate": float(getattr(row, "tax_rate", 0) or 0),
        "status_name": getattr(row, "status_name", "") or "",
        "total_amount": float(getattr(row, "total_amount", 0) or 0),
        "kgw_id": getattr(row, "kgw_id", None),
        "require_bom": bool(getattr(row, "require_bom", False)),
        "material_source": getattr(row, "material_source", "") or "",
        "stencil_source": getattr(row, "stencil_source", "") or "",
        "wave_fixture_source": getattr(row, "wave_fixture_source", "") or "",
        "test_fixture_source": getattr(row, "test_fixture_source", "") or "",
        "status": row.status,
        "remark": row.remark or "",
        "created_by": row.created_by or "",
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "eng_process_confirmed": bool(getattr(row, "eng_process_confirmed", False)),
        "eng_bom_checked": bool(getattr(row, "eng_bom_checked", False)),
        "eng_bom_checked_by": getattr(row, "eng_bom_checked_by", "") or "",
        "eng_bom_checked_at": getattr(row, "eng_bom_checked_at", None),
        "eng_bom_check": _parse_eng_bom_check(getattr(row, "eng_bom_check_json", "") or ""),
        "finance_approved_by": getattr(row, "finance_approved_by", "") or "",
        "finance_approved_at": getattr(row, "finance_approved_at", None),
        "finance_submitted_by": getattr(row, "finance_submitted_by", "") or "",
        "finance_submitted_at": getattr(row, "finance_submitted_at", None),
        "so_confirmed_by": getattr(row, "so_confirmed_by", "") or "",
        "so_confirmed_at": getattr(row, "so_confirmed_at", None),
        "finance_confirm_snapshot": _parse_confirm_snapshot(
            getattr(row, "finance_confirm_snapshot_json", "") or ""
        ),
        "eng_confirm_snapshot": _parse_confirm_snapshot(
            getattr(row, "eng_confirm_snapshot_json", "") or ""
        ),
        "has_finance_confirm_snapshot": bool(
            (getattr(row, "finance_confirm_snapshot_json", "") or "").strip()
        ),
        "has_eng_confirm_snapshot": bool(
            (getattr(row, "eng_confirm_snapshot_json", "") or "").strip()
        ),
    }
    snap = d.get("eng_confirm_snapshot") or {}
    if isinstance(snap, dict) and snap:
        d["eng_confirm_mode"] = (snap.get("confirm_mode") or "").strip() or (
            "full" if d["has_eng_confirm_snapshot"] else ""
        )
        d["eng_confirmed_line_ids"] = [
            int(x) for x in (snap.get("confirmed_line_ids") or []) if int(x or 0) > 0
        ]
        conf_set = set(d["eng_confirmed_line_ids"])
        # 现算待补：快照未确认的行（含后来才绑上 BOM 的行），避免状态已 executing 时按钮消失
        if lines is not None and conf_set:
            live_pending = sorted(
                {
                    int(ln.id)
                    for ln in lines
                    if int(getattr(ln, "id", 0) or 0) > 0 and int(ln.id) not in conf_set
                }
            )
            d["eng_pending_line_ids"] = live_pending
            d["eng_confirm_partial"] = bool(live_pending) or d["eng_confirm_mode"] == "partial"
            if live_pending:
                d["eng_confirm_mode"] = "partial"
        else:
            d["eng_pending_line_ids"] = [
                int(x) for x in (snap.get("pending_line_ids") or []) if int(x or 0) > 0
            ]
            d["eng_confirm_partial"] = d["eng_confirm_mode"] == "partial" or bool(
                d["eng_pending_line_ids"]
            )
    else:
        d["eng_confirm_mode"] = ""
        d["eng_confirmed_line_ids"] = []
        d["eng_pending_line_ids"] = []
        d["eng_confirm_partial"] = False
    # 明细打开时才挂工序勾选；列表不重复算选项
    if lines is not None:
        try:
            from so_eng_process_service import order_process_options, order_process_selection

            d["process_options"] = order_process_options()
            d["process_steps"] = order_process_selection(row)
        except Exception:
            d["process_options"] = {"stations": [], "normal": [], "special": []}
            d["process_steps"] = {}
        line_dicts = [sales_line_to_dict(ln) for ln in lines]
        # 未显式传 db 时从 ORM 对象取 Session，保证财务/工程核对规格对齐库存
        session = db
        if session is None:
            from sqlalchemy.orm import object_session

            session = object_session(lines[0]) if lines else object_session(row)
        if session is not None:
            overlay_inventory_specs_on_line_dicts(session, line_dicts)
            overlay_bom_nos_on_line_dicts(session, line_dicts)
        d["lines"] = line_dicts
    return d


def _so_date_column(date_field: str = "delivery"):
    """销售订单日期筛选：delivery=交期，doc=单据日期。"""
    field = (date_field or "delivery").strip().lower()
    if field in ("doc", "doc_date", "order"):
        return ErpSalesOrder.doc_date
    return ErpSalesOrder.delivery_date


def _sales_order_query(
    db: Session,
    *,
    q: str = "",
    status: str = "",
    order_category: str = "",
    date_from: str = "",
    date_to: str = "",
    date_field: str = "delivery",
    finance_scope: str = "",
    eng_scope: str = "",
):
    from sqlalchemy import func

    query = db.query(ErpSalesOrder)
    fin_scope = (finance_scope or "").strip().lower()
    e_scope = (eng_scope or "").strip().lower()
    if fin_scope == "pending":
        query = query.filter(ErpSalesOrder.status == "pending_finance")
    elif fin_scope == "retained":
        snap = func.coalesce(ErpSalesOrder.finance_confirm_snapshot_json, "")
        query = query.filter(
            ErpSalesOrder.status != "pending_finance",
            or_(snap != "", ErpSalesOrder.finance_approved_at.isnot(None)),
        )
    elif e_scope == "pending":
        query = query.filter(ErpSalesOrder.status == "pending_eng")
    elif e_scope == "retained":
        snap = func.coalesce(ErpSalesOrder.eng_confirm_snapshot_json, "")
        query = query.filter(
            ErpSalesOrder.status != "pending_eng",
            or_(
                snap != "",
                ErpSalesOrder.so_confirmed_at.isnot(None),
                ErpSalesOrder.eng_bom_checked.is_(True),
                ErpSalesOrder.eng_process_confirmed.is_(True),
                ErpSalesOrder.status.in_(
                    ("confirmed", "planning", "executing", "partial_shipped", "done", "closed")
                ),
            ),
        )
    elif status.strip():
        query = query.filter(ErpSalesOrder.status == status.strip())
    cat = normalize_so_category(order_category, default="") if order_category.strip() else ""
    if cat == "board":
        # 单板页：含历史空类别（默认单板）；成品页绝不放空类别
        query = query.filter(
            or_(
                ErpSalesOrder.order_category == "board",
                ErpSalesOrder.order_category.is_(None),
                ErpSalesOrder.order_category == "",
            )
        )
    elif cat:
        query = query.filter(ErpSalesOrder.order_category == cat)
    date_col = _so_date_column(date_field)
    df = (date_from or "").strip()
    dt = (date_to or "").strip()
    if df:
        query = query.filter(date_col.isnot(None), date_col != "", date_col >= df)
    if dt:
        query = query.filter(date_col.isnot(None), date_col != "", date_col <= dt)
    if q.strip():
        like = f"%{q.strip()}%"
        cust_ids = [
            r.id
            for r in db.query(ErpCustomer.id)
            .filter(or_(ErpCustomer.code.like(like), ErpCustomer.name.like(like)))
            .limit(500)
            .all()
        ]
        line_so_ids = [
            r.so_id
            for r in db.query(ErpSalesOrderLine.so_id)
            .filter(
                or_(
                    ErpSalesOrderLine.material_code.like(like),
                    ErpSalesOrderLine.material_name.like(like),
                    ErpSalesOrderLine.spec.like(like),
                )
            )
            .distinct()
            .limit(5000)
            .all()
        ]
        conds = [
            ErpSalesOrder.so_no.like(like),
            ErpSalesOrder.customer_name.like(like),
            ErpSalesOrder.external_po_no.like(like),
            ErpSalesOrder.remark.like(like),
        ]
        if cust_ids:
            conds.append(ErpSalesOrder.customer_id.in_(cust_ids))
        if line_so_ids:
            conds.append(ErpSalesOrder.id.in_(line_so_ids))
        query = query.filter(or_(*conds))
    return query


def list_sales_orders(
    db: Session,
    *,
    q: str = "",
    status: str = "",
    order_category: str = "",
    date_from: str = "",
    date_to: str = "",
    date_field: str = "delivery",
    finance_scope: str = "",
    eng_scope: str = "",
    limit: int = 50,
    offset: int = 0,
) -> list[ErpSalesOrder]:
    query = _sales_order_query(
        db,
        q=q,
        status=status,
        order_category=order_category,
        date_from=date_from,
        date_to=date_to,
        date_field=date_field,
        finance_scope=finance_scope,
        eng_scope=eng_scope,
    )
    page_size = max(1, min(int(limit or 50), 200))
    start = max(0, int(offset or 0))
    return query.order_by(ErpSalesOrder.id.desc()).offset(start).limit(page_size).all()


def count_sales_orders(
    db: Session,
    *,
    q: str = "",
    status: str = "",
    order_category: str = "",
    date_from: str = "",
    date_to: str = "",
    date_field: str = "delivery",
    finance_scope: str = "",
    eng_scope: str = "",
) -> int:
    """与 list_sales_orders 相同筛选条件的总数（不受 limit）。"""
    return int(
        _sales_order_query(
            db,
            q=q,
            status=status,
            order_category=order_category,
            date_from=date_from,
            date_to=date_to,
            date_field=date_field,
            finance_scope=finance_scope,
            eng_scope=eng_scope,
        ).count()
    )


def list_sales_orders_page(
    db: Session,
    *,
    q: str = "",
    status: str = "",
    order_category: str = "",
    date_from: str = "",
    date_to: str = "",
    date_field: str = "delivery",
    finance_scope: str = "",
    eng_scope: str = "",
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict], int]:
    """列表页专用：批量查明细、内存补客户代码/状态名，不写库。"""
    total = count_sales_orders(
        db,
        q=q,
        status=status,
        order_category=order_category,
        date_from=date_from,
        date_to=date_to,
        date_field=date_field,
        finance_scope=finance_scope,
        eng_scope=eng_scope,
    )
    headers = list_sales_orders(
        db,
        q=q,
        status=status,
        order_category=order_category,
        date_from=date_from,
        date_to=date_to,
        date_field=date_field,
        finance_scope=finance_scope,
        eng_scope=eng_scope,
        limit=limit,
        offset=offset,
    )
    if not headers:
        return [], total

    ids = [int(h.id) for h in headers]
    lines = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id.in_(ids))
        .order_by(ErpSalesOrderLine.so_id, ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
        .all()
    )
    lines_by_so: dict[int, list[ErpSalesOrderLine]] = {}
    for ln in lines:
        lines_by_so.setdefault(int(ln.so_id), []).append(ln)
    # 列表展示前补齐「已绑缺编号」，写回库便于导出/下次直接显示
    fill_missing_line_bom_nos(db, lines)

    need_cust_ids = {
        int(h.customer_id)
        for h in headers
        if h.customer_id and not (getattr(h, "customer_code", None) or "").strip()
    }
    cust_by_id: dict[int, ErpCustomer] = {}
    if need_cust_ids:
        for c in db.query(ErpCustomer).filter(ErpCustomer.id.in_(list(need_cust_ids))).all():
            cust_by_id[int(c.id)] = c

    kw = (q or "").strip()
    kw_l = kw.lower()

    def _header_hit(h: ErpSalesOrder) -> bool:
        """单号/客户/备注命中 → 展示整单；仅料号命中 → 只留命中行。"""
        if not kw_l:
            return True
        for v in (
            getattr(h, "so_no", None),
            getattr(h, "external_po_no", None),
            getattr(h, "customer_name", None),
            getattr(h, "customer_code", None),
            getattr(h, "remark", None),
        ):
            if v and kw_l in str(v).lower():
                return True
        return False

    def _line_hit(ln: ErpSalesOrderLine) -> bool:
        if not kw_l:
            return True
        for v in (
            getattr(ln, "material_code", None),
            getattr(ln, "material_name", None),
            getattr(ln, "spec", None),
        ):
            if v and kw_l in str(v).lower():
                return True
        return False

    items: list[dict] = []
    for h in headers:
        so_lines = lines_by_so.get(int(h.id), [])
        # 搜料号：只出命中行，避免同单其它机型「全部跳出来」
        if kw and not _header_hit(h):
            matched = [ln for ln in so_lines if _line_hit(ln)]
            if matched:
                so_lines = matched
        d = sales_order_to_dict(h, so_lines)
        if not (d.get("customer_code") or "").strip() and h.customer_id:
            cust = cust_by_id.get(int(h.customer_id))
            if cust and (cust.code or "").strip():
                d["customer_code"] = (cust.code or "").strip()
        if not (d.get("external_po_no") or "").strip():
            d["external_po_no"] = d.get("so_no") or ""
        st = (d.get("status") or "").strip()
        d["status_name"] = SO_STATUS_LABELS.get(st, d.get("status_name") or st)
        if not (d.get("order_category") or "").strip():
            d["order_category"] = "board"
            d["order_category_name"] = SO_CATEGORY_LABELS["board"]
        items.append(d)
    attach_so_process_pick_status(db, items)
    return items, total


def attach_so_process_pick_status(db: Session, items: list[dict]) -> None:
    """业务订单列表：按关联加工单工序发料汇总领料状态（未领料/部分领料/已领料）。"""
    from collections import defaultdict

    so_ids = [int(d["id"]) for d in items if d.get("id")]
    if not so_ids:
        return
    mos = (
        db.query(ProductionOrder)
        .filter(
            ProductionOrder.source_so_id.in_(so_ids),
            ProductionOrder.status != "void",
        )
        .all()
    )
    by_so: dict[int, list[ProductionOrder]] = defaultdict(list)
    for m in mos:
        if m.source_so_id:
            by_so[int(m.source_so_id)].append(m)

    mo_ids = [int(m.id) for m in mos]
    confirmed_mo: set[int] = set()
    if mo_ids:
        for (mid,) in (
            db.query(ProdMaterialDoc.mo_id)
            .filter(
                ProdMaterialDoc.mo_id.in_(mo_ids),
                ProdMaterialDoc.kind == "issue",
                ProdMaterialDoc.status == "confirmed",
            )
            .distinct()
            .all()
        ):
            if mid:
                confirmed_mo.add(int(mid))

    def _mo_picked(m: ProductionOrder) -> bool:
        st = (m.status or "").strip()
        if st in ("fg_done", "closed", "in_process", "qa", "issuing"):
            return True
        if float(getattr(m, "issued_sets", 0) or 0) > 1e-6:
            return True
        return int(m.id) in confirmed_mo

    for d in items:
        sid = int(d.get("id") or 0)
        linked = by_so.get(sid) or []
        if not linked:
            d["process_pick_status"] = ""
            d["process_pick_label"] = "—"
            continue
        n_pick = sum(1 for m in linked if _mo_picked(m))
        if n_pick <= 0:
            d["process_pick_status"] = "none"
            d["process_pick_label"] = "未领料"
        elif n_pick >= len(linked):
            d["process_pick_status"] = "done"
            d["process_pick_label"] = "已领料"
        else:
            d["process_pick_status"] = "partial"
            d["process_pick_label"] = "部分领料"


def get_sales_order(db: Session, so_id: int) -> tuple[ErpSalesOrder, list[ErpSalesOrderLine]]:
    row = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
    if not row:
        raise ValueError("销售订单不存在")
    lines = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id == so_id)
        .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
        .all()
    )
    return row, lines


def _replace_so_lines(db: Session, so_id: int, lines_data: list[dict]) -> list[ErpSalesOrderLine]:
    db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.so_id == so_id).delete()
    so = db.get(ErpSalesOrder, so_id)
    header_due = ((so.delivery_date if so else "") or "").strip()[:16]
    out: list[ErpSalesOrderLine] = []
    for i, raw in enumerate(lines_data or []):
        qty = float(raw.get("qty") or 0)
        price = float(raw.get("unit_price") or 0)
        engineering_fee = float(raw.get("engineering_fee") or 0)
        shipped = float(raw.get("shipped_qty") or 0)
        shipped_total = float(raw.get("shipped_total") if raw.get("shipped_total") is not None else shipped)
        return_qty = float(raw.get("return_qty") or 0)
        bom_raw = raw.get("bom_model_id")
        bom_id = int(bom_raw) if bom_raw not in (None, "", 0, "0") else None
        bom_no = (raw.get("bom_no") or "").strip()
        apply_material_from_code(db, raw)
        mat_code = (raw.get("material_code") or "").strip()
        bom_id, bom_no = resolve_bom_ref(
            db,
            bom_model_id=bom_id,
            bom_no=bom_no,
            material_code=mat_code,
        )
        from so_eng_process_service import dumps_major_processes, normalize_major_processes

        majors_raw = raw.get("major_processes")
        if majors_raw is None:
            majors_raw = raw.get("major_process_json")
        majors = normalize_major_processes(majors_raw)
        spec_val = (raw.get("spec") or "").strip()
        ln = ErpSalesOrderLine(
            so_id=so_id,
            sort_order=int(raw.get("sort_order") if raw.get("sort_order") is not None else i),
            goods_category=(raw.get("goods_category") or "").strip(),
            material_code=mat_code,
            material_name=(raw.get("material_name") or "").strip(),
            spec=spec_val,
            qty=qty,
            unit=(raw.get("unit") or "PCS").strip() or "PCS",
            unit_price=price,
            engineering_fee=engineering_fee,
            amount=_line_amount(qty, price, engineering_fee),
            due_date=(raw.get("due_date") or header_due or "").strip()[:16],
            shipped_qty=shipped,
            shipped_total=shipped_total,
            return_qty=return_qty,
            tax_rate=float(raw.get("tax_rate") or 0),
            bom_model_id=bom_id,
            bom_no=bom_no,
            major_process_json=dumps_major_processes(majors),
            customer_wo_no=resolve_customer_wo_no(
                customer_wo_no=raw.get("customer_wo_no"),
                remark=raw.get("remark"),
            ),
            remark=(raw.get("remark") or "").strip(),
        )
        db.add(ln)
        out.append(ln)
    db.flush()
    # 有库存规格时覆盖行规格，保证财务核对与货品库存一致
    sync_so_line_specs_from_inventory(db, out)
    db.flush()
    return out


def create_sales_order(db: Session, data: dict, *, user: str) -> ErpSalesOrder:
    category = normalize_so_category(data.get("order_category"), default="")
    if not category:
        raise ValueError("请选择订单类型：单板订单 / 成品订单 / 返修订单 / 自购料订单")
    so_no = (data.get("so_no") or data.get("external_po_no") or "").strip()
    if not so_no:
        raise ValueError("请填写PCBA订单号")
    existed = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == so_no).first()
    if existed:
        raise ValueError(f"PCBA订单号已存在：{so_no}")
    # 手工录单须确认来源；单板/成品按工序勾选决定必填项。转单/测试脚本未传时默认「采购」
    kind = (data.get("order_kind") or "sales").strip() or "sales"
    salesperson = (data.get("salesperson") or "").strip()
    if kind == "sales" and not data.get("auto_source") and not salesperson:
        raise ValueError("请填写业务员")
    import os

    from so_eng_process_service import (
        apply_so_order_process,
        default_order_process_steps,
        normalize_major_processes,
        union_major_processes_to_steps,
    )

    steps = data.get("process_steps") if isinstance(data.get("process_steps"), dict) else {}
    is_sales = kind == "sales" and not data.get("auto_source")
    auto_fill = (
        kind != "sales" or os.environ.get("EMS_ALLOW_DEV_DB") == "1" or data.get("auto_source")
    )
    needs_process = category in ("board", "finished")
    lines_in = data.get("lines") or []
    # 商务不再强制勾大工序；若仍传入则并集映射（兼容旧单/脚本）。
    # 单板/成品过站工序以「工程核对按机型勾选」为准，录单允许空。
    line_majors = [
        normalize_major_processes(ln.get("major_processes") if isinstance(ln, dict) else None)
        for ln in lines_in
        if isinstance(ln, dict)
    ]
    majors_steps = union_major_processes_to_steps(line_majors)
    if majors_steps:
        steps = majors_steps
    # 转单/脚本未勾工序时用默认主链，避免卡死
    if auto_fill and needs_process and not any(steps.values() if steps else []):
        steps = default_order_process_steps()
    has_source = any(str(data.get(f) or "").strip() for f, _ in SO_SOURCE_FIELDS)
    if not has_source and auto_fill:
        for field, _ in SO_SOURCE_FIELDS:
            data.setdefault(field, "采购")
    # 商务录单（工序待工程确认）：钢网/波峰/测试工装仍必填，空则默认客供
    if is_sales and needs_process and not auto_fill:
        must_fields = {field for field, _ in SO_SOURCE_FIELDS}
        for field, _ in SO_SOURCE_FIELDS:
            if not str(data.get(field) or "").strip():
                data[field] = "客供"
    else:
        must_fields = _process_aware_source_fields(steps, category=category)
        if must_fields is None and not auto_fill:
            must_fields = {field for field, _ in SO_SOURCE_FIELDS}
    sources = assert_so_sources(data, required=True, required_fields=must_fields)
    if must_fields is not None:
        for field, _ in SO_SOURCE_FIELDS:
            if field not in must_fields:
                sources[field] = ""
    apply_customer_from_code(db, data)
    so = ErpSalesOrder(
        so_no=so_no,
        order_kind=kind,
        order_category=category,
        inquiry_id=data.get("inquiry_id"),
        quote_id=data.get("quote_id"),
        sample_order_id=data.get("sample_order_id"),
        customer_id=data.get("customer_id"),
        customer_name=(data.get("customer_name") or "").strip(),
        customer_code=(data.get("customer_code") or "").strip(),
        external_po_no=(data.get("external_po_no") or so_no).strip() or so_no,
        source_srm_line_key=(data.get("source_srm_line_key") or "").strip(),
        doc_date=(data.get("doc_date") or "").strip() or _now().strftime("%Y-%m-%d"),
        delivery_date=(data.get("delivery_date") or "").strip(),
        salesperson=salesperson,
        tax_method=(data.get("tax_method") or "").strip(),
        tax_rate=float(data.get("tax_rate") or 0),
        require_bom=True if "require_bom" not in data else bool(data.get("require_bom")),
        material_source=sources.get("material_source", ""),
        stencil_source=sources.get("stencil_source", ""),
        wave_fixture_source=sources.get("wave_fixture_source", ""),
        test_fixture_source=sources.get("test_fixture_source", ""),
        status="draft",
        remark=(data.get("remark") or "").strip(),
        created_by=user,
    )
    apply_so_status_name(so)
    db.add(so)
    db.flush()
    if not (so.external_po_no or "").strip():
        so.external_po_no = so.so_no
    lines = lines_in
    if not lines:
        raise ValueError("销售订单至少一行")
    _replace_so_lines(db, so.id, lines)
    so.total_amount = round(sum(float(ln.amount or 0) for ln in get_sales_order(db, so.id)[1]), 4)

    # 单板/成品：录单可不落过站；工程核对按机型写入。转单/测试仍给默认以免卡死。
    if is_sales and needs_process and not auto_fill:
        apply_so_order_process(so, steps or {}, required=False, user=user)
    elif is_sales and not needs_process and not auto_fill:
        apply_so_order_process(so, steps or {}, required=False, user=user)
    else:
        if not steps:
            steps = default_order_process_steps()
        apply_so_order_process(so, steps, required=True, user=user)

    _touch(so)
    return so


def update_sales_order(db: Session, so_id: int, data: dict, *, user: str) -> ErpSalesOrder:
    so, _ = get_sales_order(db, so_id)
    if so.status not in EDITABLE_SO:
        raise ValueError(f"仅草稿可编辑（当前 {so.status}）")
    apply_customer_from_code(db, data)
    for field in (
        "customer_id",
        "customer_name",
        "customer_code",
        "external_po_no",
        "doc_date",
        "delivery_date",
        "salesperson",
        "tax_method",
        "tax_rate",
        "remark",
        "require_bom",
        "order_kind",
        "order_category",
        "material_source",
        "stencil_source",
        "wave_fixture_source",
        "test_fixture_source",
    ):
        if field in data:
            val = data[field]
            if field == "order_category":
                val = normalize_so_category(val, default=so.order_category or "board")
            elif field in (
                "customer_name",
                "customer_code",
                "external_po_no",
                "delivery_date",
                "salesperson",
                "tax_method",
                "remark",
                "order_kind",
            ) and val is not None:
                val = str(val).strip()
            if field in (
                "material_source",
                "stencil_source",
                "wave_fixture_source",
                "test_fixture_source",
            ):
                val = normalize_so_source(val)
                if val and val not in SO_SOURCE_OPTIONS:
                    label = dict(SO_SOURCE_FIELDS).get(field, field)
                    raise ValueError(f"{label}来源只能是：客供 / 采购 / 部分采购")
            if field == "require_bom":
                val = bool(val)
            if field == "tax_rate":
                val = float(val or 0)
            setattr(so, field, val)
    if not (getattr(so, "salesperson", "") or "").strip():
        raise ValueError("请填写业务员")
    steps = data.get("process_steps") if isinstance(data.get("process_steps"), dict) else None
    cat = (getattr(so, "order_category", None) or "board").strip()
    from so_eng_process_service import (
        apply_so_order_process,
        normalize_major_processes,
        order_process_selection,
        union_major_processes_to_steps,
    )

    lines_payload = data.get("lines")
    if isinstance(lines_payload, list) and cat in ("board", "finished"):
        line_majors = [
            normalize_major_processes(ln.get("major_processes") if isinstance(ln, dict) else None)
            for ln in lines_payload
            if isinstance(ln, dict)
        ]
        # 商务可不勾大工序；有传入则兼容并集（工程未确认前才可写回整单过站）
        majors_steps = union_major_processes_to_steps(line_majors)
        if majors_steps and not bool(getattr(so, "eng_process_confirmed", False)):
            steps = majors_steps

    if (
        steps is not None
        and cat in ("board", "finished")
        and not bool(getattr(so, "eng_process_confirmed", False))
    ):
        # 允许空工序，待工程按机型确认
        apply_so_order_process(so, steps or {}, required=False, user=user)
    else:
        steps = order_process_selection(so)
    # 草稿录单：四项来源始终保留（默认客供）；工程确认后再按工序裁剪
    if cat in ("board", "finished") and not bool(getattr(so, "eng_process_confirmed", False)):
        must_fields = {field for field, _ in SO_SOURCE_FIELDS}
    else:
        must_fields = _process_aware_source_fields(steps, category=cat)
    src_payload = {
        "material_source": getattr(so, "material_source", "") or "",
        "stencil_source": getattr(so, "stencil_source", "") or "",
        "wave_fixture_source": getattr(so, "wave_fixture_source", "") or "",
        "test_fixture_source": getattr(so, "test_fixture_source", "") or "",
    }
    for field, _ in SO_SOURCE_FIELDS:
        if field in (must_fields or set()) and not str(src_payload.get(field) or "").strip():
            src_payload[field] = "客供"
            if field in data:
                data[field] = "客供"
    sources = assert_so_sources(src_payload, required=True, required_fields=must_fields)
    if must_fields is not None:
        for field, _ in SO_SOURCE_FIELDS:
            if field not in must_fields:
                sources[field] = ""
            setattr(so, field, sources.get(field, ""))
    if "lines" in data:
        if not data["lines"]:
            raise ValueError("销售订单至少一行")
        lines = _replace_so_lines(db, so.id, data["lines"])
        so.total_amount = round(sum(float(ln.amount or 0) for ln in lines), 4)
    _touch(so)
    db.flush()
    return so


def set_sales_order_status(db: Session, so_id: int, status: str, *, user: str = "") -> ErpSalesOrder:
    so, lines = get_sales_order(db, so_id)
    target = (status or "").strip()
    _assert_transition(so.status, target, SO_TRANSITIONS, "销售订单")
    if target == "confirmed" and not lines:
        raise ValueError("无明细行不可确认")
    if target == "confirmed":
        from so_eng_process_service import (
            enabled_steps,
            order_process_selection,
            parse_so_mrs_route,
        )

        mrs = parse_so_mrs_route(so)
        if not mrs or not enabled_steps(mrs):
            raise ValueError("请先选定过站工序后再确认")
        must_fields = _process_aware_source_fields(
            order_process_selection(so),
            category=(getattr(so, "order_category", None) or ""),
        )
        sources = assert_so_sources(
            {
                "material_source": getattr(so, "material_source", "") or "",
                "stencil_source": getattr(so, "stencil_source", "") or "",
                "wave_fixture_source": getattr(so, "wave_fixture_source", "") or "",
                "test_fixture_source": getattr(so, "test_fixture_source", "") or "",
            },
            required=True,
            required_fields=must_fields,
        )
        if must_fields is not None:
            for field, _ in SO_SOURCE_FIELDS:
                setattr(so, field, sources.get(field, "") if field in must_fields else "")
        # 下单已选定工序 → 确认时一并确认，流程不再重勾
        if not bool(getattr(so, "eng_process_confirmed", False)):
            so.eng_process_confirmed = True
            so.eng_process_confirmed_by = (user or "").strip()[:64]
            so.eng_process_confirmed_at = _now()
    # 确认 / 进入计划前：按行上 BOM编号或成品料号自动引用
    if target in ("confirmed", "planning"):
        auto_bind_so_line_boms(db, so_id)
        so, lines = get_sales_order(db, so_id)
    if target == "planning" and so.require_bom:
        conf_ids = eng_confirmed_line_id_set(so)
        check_lines = (
            lines
            if conf_ids is None
            else [ln for ln in lines if int(ln.id or 0) in conf_ids]
        )
        missing = [
            ln.material_code or ln.material_name or str(ln.id)
            for ln in check_lines
            if not ln.bom_model_id
        ]
        if missing:
            raise ValueError(f"require_bom=是，以下已核行未绑定工程 BOM：{', '.join(missing)}")
    # 首次确认：记人记时（流程窗口展示；已确认过的不覆盖）
    if target == "confirmed" and not (getattr(so, "so_confirmed_at", None)):
        so.so_confirmed_by = (user or "").strip()[:64]
        so.so_confirmed_at = _now()
    if target == "draft" and so.status in ("confirmed", "planning"):
        from models import (
            CustomerSupplyOrder,
            OutsourcePlan,
            OutsourcePlanLine,
            ProductionOrder,
            ProductionPlan,
            ProductionPlanLine,
            PurchasePlan,
            PurchasePlanLine,
        )

        if (
            db.query(ProductionOrder.id)
            .filter(ProductionOrder.source_so_id == so_id, ProductionOrder.status != "void")
            .first()
        ):
            raise ValueError("下游已有加工单，请先作废后再反审销售订单")
        # 客供发料已确认及以后不可反审（客供改自购须先清客供单）
        if (
            db.query(CustomerSupplyOrder.id)
            .filter(
                CustomerSupplyOrder.so_id == so_id,
                CustomerSupplyOrder.status.in_(("confirmed", "judged", "closed")),
            )
            .first()
        ):
            raise ValueError("下游已有客供发料单，请先作废后再反审销售订单（客供改自购须先清客供单）")
        # 有效计划明细挂了本销售单
        if (
            db.query(PurchasePlanLine.id)
            .join(PurchasePlan, PurchasePlan.id == PurchasePlanLine.plan_id)
            .filter(
                PurchasePlanLine.source_so_id == so_id,
                PurchasePlan.status != "void",
            )
            .first()
        ):
            raise ValueError("下游已有采购计划，请先反审或作废计划后再反审销售订单")
        if (
            db.query(ProductionPlanLine.id)
            .join(ProductionPlan, ProductionPlan.id == ProductionPlanLine.plan_id)
            .filter(
                ProductionPlanLine.source_so_id == so_id,
                ProductionPlan.status != "void",
            )
            .first()
        ):
            raise ValueError("下游已有排产计划，请先反审或作废计划后再反审销售订单")
        if (
            db.query(OutsourcePlanLine.id)
            .join(OutsourcePlan, OutsourcePlan.id == OutsourcePlanLine.plan_id)
            .filter(
                OutsourcePlanLine.source_so_id == so_id,
                OutsourcePlan.status != "void",
            )
            .first()
        ):
            raise ValueError("下游已有委外计划，请先反审或作废计划后再反审销售订单")
        so.so_confirmed_by = ""
        so.so_confirmed_at = None
        # 反审回草稿：保留已选工序，但需重新审核确认
        so.eng_process_confirmed = False
        so.eng_process_confirmed_by = ""
        so.eng_process_confirmed_at = None
        clear_eng_bom_check(so)
        if hasattr(so, "finance_approved_by"):
            so.finance_approved_by = ""
            so.finance_approved_at = None
    if target == "pending_eng" and hasattr(so, "finance_approved_by"):
        so.finance_approved_by = (user or "").strip()[:64]
        so.finance_approved_at = _now()
        # 财务通过前：规格对齐库存物料，再留存快照
        sync_so_line_specs_from_inventory(db, lines)
        db.flush()
        # 财务通过：留存当时订单头+明细快照（后续改单不覆盖历史；再次财务通过会重写）
        save_finance_confirm_snapshot(so, lines, user=user)
    if target == "confirmed":
        # 工程核对完成（或流程确认）：留存 BOM/工序/来源快照
        save_eng_confirm_snapshot(so, lines, user=user)
    if target == "draft" and so.status in ("pending_finance", "pending_eng") and hasattr(so, "finance_approved_by"):
        so.finance_approved_by = ""
        so.finance_approved_at = None
        # 待工程核对退回草稿：清财务留存，避免仍挂在「已确认留存」
        if so.status == "pending_eng" and hasattr(so, "finance_confirm_snapshot_json"):
            so.finance_confirm_snapshot_json = ""
        if so.status == "pending_eng" and hasattr(so, "eng_confirm_snapshot_json"):
            so.eng_confirm_snapshot_json = ""
    # 回到财务门前：清掉工程确认残留，避免流程图显示「工序已确认 / BOM已核对」
    if target in ("draft", "pending_finance"):
        so.eng_process_confirmed = False
        so.eng_process_confirmed_by = ""
        so.eng_process_confirmed_at = None
        clear_eng_bom_check(so)
        if target == "pending_finance":
            so.so_confirmed_by = ""
            so.so_confirmed_at = None
            if hasattr(so, "finance_approved_by"):
                so.finance_approved_by = ""
                so.finance_approved_at = None
            # 商务提交财务：记下提交人/时间（录单节点展示）
            if hasattr(so, "finance_submitted_by"):
                so.finance_submitted_by = (user or "").strip()[:64]
                so.finance_submitted_at = _now()
    so.status = target
    apply_so_status_name(so)
    _touch(so)
    db.flush()
    # 作废：联动清生产进度 / 加工单 / 过板，不得残留
    if target == "void":
        try:
            from so_cascade_purge import purge_sales_order_downstream

            purge_sales_order_downstream(db, so, remove_header=False)
        except Exception:
            pass
    # 反审回草稿/财务门前：进度板只认最新确认版，先清掉旧投影
    if target in ("draft", "pending_finance", "pending_eng"):
        try:
            from progress_bridge_service import clear_progress_for_so

            clear_progress_for_so(db, so)
        except Exception:
            pass
    # 确认及以后：投影到一单到底（销售单为唯一订单真相；顺带清过期行）
    if target in ("confirmed", "planning", "executing", "partial_shipped", "done", "closed"):
        try:
            from progress_bridge_service import ensure_progress_for_so

            ensure_progress_for_so(db, so)
        except Exception:
            pass
    return so


def submit_so_for_finance(db: Session, so_id: int, *, user: str = "") -> ErpSalesOrder:
    """销售提交：草稿 → 待财务审核。金额允许为 0。"""
    so, lines = get_sales_order(db, so_id)
    if (so.status or "").strip() != "draft":
        raise ValueError("仅草稿订单可提交财务审核")
    if not lines:
        raise ValueError("无明细行不可提交")
    if not (so.customer_name or "").strip() and not so.customer_id:
        raise ValueError("请先填写客户再提交财务审核")
    if not (getattr(so, "salesperson", "") or "").strip():
        raise ValueError("请先填写业务员再提交财务审核")
    return set_sales_order_status(db, so_id, "pending_finance", user=user)


def update_so_remark(db: Session, so_id: int, remark: str, *, user: str = "") -> ErpSalesOrder:
    """流程录单节点：允许改订单备注（非作废/关闭）。"""
    so, _ = get_sales_order(db, so_id)
    st = (so.status or "").strip()
    if st in ("void", "closed"):
        raise ValueError("作废/关闭订单不可改备注")
    so.remark = (remark or "").strip()[:512]
    _touch(so)
    db.flush()
    return so


def finance_approve_so(db: Session, so_id: int, *, user: str = "") -> ErpSalesOrder:
    """财务通过：待财务审核 → 待工程核对。金额允许为 0。"""
    so, lines = get_sales_order(db, so_id)
    if (so.status or "").strip() != "pending_finance":
        raise ValueError("仅「待财务审核」订单可通过")
    if not (so.customer_name or "").strip() and not so.customer_id:
        raise ValueError("缺少客户，无法确认")
    if not lines:
        raise ValueError("无订单明细，无法确认")
    # total_amount 可为 0（样机/免费等），不做金额下限拦截
    return set_sales_order_status(db, so_id, "pending_eng", user=user)


def finance_reject_so(db: Session, so_id: int, *, user: str = "", remark: str = "") -> ErpSalesOrder:
    """财务驳回：待财务审核 → 草稿。"""
    so, _ = get_sales_order(db, so_id)
    if (so.status or "").strip() != "pending_finance":
        raise ValueError("仅「待财务审核」订单可驳回")
    note = (remark or "").strip()
    if note:
        prev = (so.remark or "").strip()
        tag = f"[财务驳回] {note}"
        so.remark = f"{prev}\n{tag}".strip() if prev else tag
    return set_sales_order_status(db, so_id, "draft", user=user)


def _append_so_remark(so: ErpSalesOrder, tag: str) -> None:
    note = (tag or "").strip()
    if not note:
        return
    prev = (so.remark or "").strip()
    so.remark = f"{prev}\n{note}".strip() if prev else note


def _clear_finance_confirm_mark(so: ErpSalesOrder) -> None:
    """退回/取消后清财务确认痕迹，避免仍挂在「已确认留存」。"""
    if hasattr(so, "finance_approved_by"):
        so.finance_approved_by = ""
        so.finance_approved_at = None
    if hasattr(so, "finance_confirm_snapshot_json"):
        so.finance_confirm_snapshot_json = ""


def finance_rollback_so(db: Session, so_id: int, *, user: str = "", remark: str = "") -> ErpSalesOrder:
    """财务确认后回退改单：待工程核对/已确认/计划中 → 草稿（可改数量后再提审）。"""
    so, _ = get_sales_order(db, so_id)
    st = (so.status or "").strip()
    allowed = ("pending_eng", "confirmed", "planning")
    if st not in allowed:
        raise ValueError("仅财务已确认（待工程核对/已确认/计划中）的订单可退回改单")
    note = (remark or "").strip()
    if note:
        _append_so_remark(so, f"[财务退回改单] {note}")
    else:
        _append_so_remark(so, "[财务退回改单] 退回草稿，可改数量后重新提交")
    so = set_sales_order_status(db, so_id, "draft", user=user)
    _clear_finance_confirm_mark(so)
    # 工程留存一并清，改单后需重新核对
    if hasattr(so, "eng_confirm_snapshot_json"):
        so.eng_confirm_snapshot_json = ""
    clear_eng_bom_check(so)
    so.so_confirmed_by = ""
    so.so_confirmed_at = None
    db.flush()
    return so


def finance_void_so(db: Session, so_id: int, *, user: str = "", remark: str = "") -> ErpSalesOrder:
    """财务确认后取消订单：待工程核对等 → 作废。"""
    so, _ = get_sales_order(db, so_id)
    st = (so.status or "").strip()
    if st == "void":
        raise ValueError("订单已作废")
    if st == "closed":
        raise ValueError("已关闭订单不可取消")
    if "void" not in SO_TRANSITIONS.get(st, frozenset()):
        raise ValueError(f"当前状态 {st} 不可取消，请先退回改单或联系管理员")
    note = (remark or "").strip()
    if note:
        _append_so_remark(so, f"[财务取消订单] {note}")
    else:
        _append_so_remark(so, "[财务取消订单]")
    so = set_sales_order_status(db, so_id, "void", user=user)
    _clear_finance_confirm_mark(so)
    db.flush()
    return so


def advance_so_status_to(db: Session, so_id: int, target: str, *, user: str = "") -> ErpSalesOrder:
    """按白名单边向前推进到目标状态（已达或更前则仅对齐中文名）。

    待财务/待工程属于人工门，流程推导不得自动跨过。
    """
    so, _ = get_sales_order(db, so_id)
    target = (target or "").strip()
    if not target or so.status in ("void", "closed"):
        apply_so_status_name(so)
        db.flush()
        return so
    # 财务/工程门：禁止由流程派生状态自动推进（须财务通过 / 工程核对）
    if so.status in ("pending_finance", "pending_eng"):
        apply_so_status_name(so)
        db.flush()
        return so
    cur_rank = SO_STATUS_RANK.get(so.status, 0)
    tgt_rank = SO_STATUS_RANK.get(target, cur_rank)
    if tgt_rank <= cur_rank:
        apply_so_status_name(so)
        db.flush()
        return so
    path_order = [
        "draft",
        "pending_finance",
        "pending_eng",
        "confirmed",
        "planning",
        "executing",
        "partial_shipped",
        "done",
        "closed",
    ]
    try:
        start_i = path_order.index(so.status) if so.status in path_order else 0
        end_i = path_order.index(target)
    except ValueError:
        apply_so_status_name(so)
        db.flush()
        return so
    for nxt in path_order[start_i + 1 : end_i + 1]:
        allowed = SO_TRANSITIONS.get(so.status, frozenset())
        if nxt not in allowed:
            if so.status == "confirmed" and "executing" in allowed and tgt_rank >= SO_STATUS_RANK["executing"]:
                try:
                    set_sales_order_status(db, so_id, "executing", user=user)
                    so, _ = get_sales_order(db, so_id)
                except ValueError:
                    break
                if so.status == target or SO_STATUS_RANK.get(so.status, 0) >= tgt_rank:
                    break
                continue
            break
        try:
            set_sales_order_status(db, so_id, nxt, user=user)
        except ValueError:
            break
        so, _ = get_sales_order(db, so_id)
        if so.status == target:
            break
    apply_so_status_name(so)
    db.flush()
    return so


def delete_sales_order(db: Session, so_id: int, *, user: str = "") -> dict:
    """彻底删除销售订单：下游（进度/加工单/过板/计划/出入库等）一并物理清除，含单头行。

    任意状态均可删（业务勾选删除）；不可恢复。
    """
    so, _ = get_sales_order(db, so_id)
    so_no = so.so_no
    from customer_supply_service import delete_supplies_for_so
    from so_cascade_purge import purge_sales_order_downstream

    delete_supplies_for_so(db, so_id)
    purge_sales_order_downstream(db, so, remove_header=True)
    db.flush()
    return {"action": "deleted", "so_no": so_no, "message": f"已彻底删除 {so_no}"}


def bind_sales_line_bom(db: Session, so_id: int, line_id: int, bom_model_id: Optional[int]) -> ErpSalesOrderLine:
    so, _ = get_sales_order(db, so_id)
    if so.status in ("void", "closed", "done"):
        raise ValueError(f"订单状态 {so.status} 不可绑定 BOM")
    ln = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.id == line_id, ErpSalesOrderLine.so_id == so_id)
        .first()
    )
    if not ln:
        raise ValueError("订单行不存在")
    if bom_model_id is None:
        ln.bom_model_id = None
    else:
        bom = _get_bom(db, int(bom_model_id))
        ln.bom_model_id = int(bom_model_id)
        if not (getattr(ln, "bom_no", "") or "").strip():
            ln.bom_no = (bom.purchase_no or bom.model_code or "").strip()
    _touch(so)
    db.flush()
    return ln


def create_sales_order_from_srm(
    db: Session,
    *,
    line_key: str = "",
    purchase_no: str = "",
    order_category: str = "",
    user: str,
) -> ErpSalesOrder:
    """旧客户 PO 导入为销售订单草稿（并存期工具）。"""
    q = db.query(SrmOrder)
    if line_key.strip():
        rows = q.filter(SrmOrder.line_key == line_key.strip()).all()
    elif purchase_no.strip():
        rows = q.filter(SrmOrder.purchase_no == purchase_no.strip()).order_by(SrmOrder.id).all()
    else:
        raise ValueError("请提供 line_key 或 purchase_no")
    # 有子单时不把母单 PO80 无 -N 写成销售单外部单号（那会变成发料/齐套键）。母单只展示。
    if rows:
        from engineering_service import _is_bare_po80_parent, prefer_child_issue_key

        parent_pn = (rows[0].purchase_no or "").strip()
        model_hint = (rows[0].product_goods_no or "").strip() if len(rows) == 1 else ""
        preferred = prefer_child_issue_key(db, parent_pn, model_code=model_hint)
        if _is_bare_po80_parent(parent_pn) and not preferred:
            raise ValueError("母单仅展示，不能作为发料/齐套键。请指定子单 PO80-…-N 再导入")
        if preferred and preferred != parent_pn:
            rows = (
                db.query(SrmOrder)
                .filter(SrmOrder.purchase_no == preferred)
                .order_by(SrmOrder.id)
                .all()
            )
            if not rows:
                raise ValueError(f"子单 {preferred} 不存在，不能用母单 {parent_pn} 导入")
    if not rows:
        raise ValueError("未找到对应PCBA订单")
    first = rows[0]
    # 避免重复导入同一行
    if line_key.strip():
        existed = (
            db.query(ErpSalesOrder)
            .filter(ErpSalesOrder.source_srm_line_key == first.line_key)
            .first()
        )
        if existed:
            raise ValueError(f"该 PO 行已导入为 {existed.so_no}")
    category = normalize_so_category(order_category, default="board")
    so = ErpSalesOrder(
        so_no=next_doc_number(db, "sales_order"),
        order_kind="srm_import",
        order_category=category,
        customer_name=first.customer_name or "",
        external_po_no=first.purchase_no or "",
        source_srm_line_key=first.line_key if len(rows) == 1 else "",
        require_bom=True,
        status="draft",
        remark=f"导入自PCBA订单 {first.purchase_no}",
        created_by=user,
    )
    db.add(so)
    db.flush()
    for i, r in enumerate(rows):
        qty = float(r.batch_pur_qty or 0)
        price = float(r.tax_amount or 0)
        db.add(
            ErpSalesOrderLine(
                so_id=so.id,
                sort_order=i,
                material_code=r.product_goods_no or "",
                material_name=r.product_goods_name or "",
                spec=r.product_spec or "",
                qty=qty,
                unit="PCS",
                unit_price=price,
                amount=_line_amount(qty, price),
                due_date=(r.expect_arrival_date or "")[:16],
                bom_model_id=r.bom_model_id,
                remark=r.line_key or "",
            )
        )
    db.flush()
    return so


def ensure_sales_order_for_purchase(
    db: Session,
    purchase_no: str,
    *,
    user: str = "system-so-backfill",
) -> dict:
    """为仅有加工单/进度、缺销售订单的生产单号补建销售草稿并回绑加工单。

    典型场景：AOI/SRM 已有 SHXxx，加工单已建，但 ErpSalesOrder 缺失导致齐套无法锁定。
    草稿状态即可参与齐套锁定（非作废/关闭即可）。
    """
    from models import ProductionOrder
    from progress_bridge_service import ensure_progress_for_so, upsert_progress_from_mo

    po = (purchase_no or "").strip()
    if not po:
        raise ValueError("请提供生产单号 / 销售单号")
    # 补建销售单会变成齐套锁定键。有子单时落到子单，母单不新建为发料键。
    from engineering_service import _is_bare_po80_parent, prefer_child_issue_key

    preferred = prefer_child_issue_key(db, po)
    if _is_bare_po80_parent(po) and not preferred:
        raise ValueError("母单仅展示，不能作为发料/齐套键。请按子单 PO80-…-N 补建")
    if preferred and preferred != po:
        po = preferred

    existing = (
        db.query(ErpSalesOrder)
        .filter(
            or_(
                ErpSalesOrder.so_no == po,
                ErpSalesOrder.external_po_no == po,
            )
        )
        .order_by(ErpSalesOrder.id.desc())
        .first()
    )
    if existing and (existing.status or "") != "void":
        mos = (
            db.query(ProductionOrder)
            .filter(
                ProductionOrder.status != "void",
                or_(
                    ProductionOrder.source_so_no == po,
                    ProductionOrder.source_so_id == existing.id,
                ),
            )
            .all()
        )
        for mo in mos:
            if not mo.source_so_id:
                mo.source_so_id = existing.id
                mo.source_so_no = existing.so_no or po
            upsert_progress_from_mo(db, mo)
        ensure_progress_for_so(db, existing.id)
        return {
            "created": False,
            "so_id": existing.id,
            "so_no": existing.so_no,
            "status": existing.status,
            "bound_mo_nos": [m.mo_no for m in mos],
            "message": "销售订单已存在，已回绑加工单",
        }

    mos = (
        db.query(ProductionOrder)
        .filter(
            ProductionOrder.status != "void",
            ProductionOrder.source_so_no == po,
        )
        .order_by(ProductionOrder.id.asc())
        .all()
    )
    srm = (
        db.query(SrmOrder)
        .filter(SrmOrder.purchase_no == po)
        .order_by(SrmOrder.id.desc())
        .first()
    )
    if not mos and not srm:
        raise ValueError(f"未找到生产单号 {po} 对应的加工单或进度行，无法补建销售订单")

    mo0 = mos[0] if mos else None
    material_code = (
        (mo0.material_code if mo0 else "")
        or (srm.product_goods_no if srm else "")
        or ""
    ).strip()
    material_name = (
        (mo0.material_name if mo0 else "")
        or (srm.product_goods_name if srm else "")
        or material_code
    ).strip()
    qty = float((mo0.qty if mo0 else None) or (srm.batch_pur_qty if srm else None) or 0)
    if qty <= 0:
        qty = 1.0
    bom_model_id = (mo0.bom_model_id if mo0 else None) or (srm.bom_model_id if srm else None)
    customer_code = ""
    customer_name = ""
    if bom_model_id:
        bom = db.query(BomModel).filter(BomModel.id == int(bom_model_id)).first()
        if bom:
            customer_code = (bom.customer_id or "").strip()
            customer_name = (bom.customer_name or "").strip()
            if not material_code:
                material_code = (bom.model_code or "").strip()
            if not material_name or material_name == material_code:
                material_name = (bom.model_name or material_code).strip()

    if not material_code:
        raise ValueError(f"{po} 缺少成品料号，无法补建销售订单")

    doc_date = (
        (srm.doc_date if srm else "")
        or (mo0.due_date if mo0 else "")
        or datetime.utcnow().strftime("%Y-%m-%d")
    )
    delivery_date = (mo0.due_date if mo0 else "") or (srm.expect_arrival_date if srm else "") or doc_date

    so = create_sales_order(
        db,
        {
            "so_no": po,
            "external_po_no": po,
            "customer_code": customer_code or None,
            "customer_name": customer_name or "EMS补建",
            "doc_date": str(doc_date)[:32],
            "delivery_date": str(delivery_date)[:32] if delivery_date else None,
            "salesperson": "系统补建",
            "order_category": "board",
            "material_source": "采购",
            "stencil_source": "采购",
            "wave_fixture_source": "采购",
            "test_fixture_source": "采购",
            "auto_source": True,
            "remark": f"缺销售订单自动补建（来源加工单/进度 {po}）",
            "lines": [
                {
                    "material_code": material_code,
                    "material_name": material_name,
                    "qty": qty,
                    "unit": "PCS",
                    "bom_model_id": bom_model_id,
                }
            ],
        },
        user=user,
    )

    bound = []
    for mo in mos:
        mo.source_so_id = so.id
        mo.source_so_no = so.so_no or po
        upsert_progress_from_mo(db, mo)
        bound.append(mo.mo_no)

    ensure_progress_for_so(db, so.id)

    return {
        "created": True,
        "so_id": so.id,
        "so_no": so.so_no,
        "status": so.status,
        "bound_mo_nos": bound,
        "material_code": material_code,
        "qty": qty,
        "bom_model_id": bom_model_id,
        "message": "已补建销售订单并回绑加工单",
    }


# —— 打样订单 ——


def sample_order_to_dict(row: SampleOrder) -> dict:
    return {
        "id": row.id,
        "sample_no": row.sample_no,
        "inquiry_id": row.inquiry_id,
        "quote_id": row.quote_id,
        "design_id": row.design_id,
        "customer_id": row.customer_id,
        "customer_name": row.customer_name or "",
        "product_code": row.product_code or "",
        "product_name": row.product_name or "",
        "qty": row.qty,
        "unit": getattr(row, "unit", None) or "PCS",
        "unit_price": getattr(row, "unit_price", 0) or 0,
        "due_date": getattr(row, "due_date", "") or "",
        "sample_attr": getattr(row, "sample_attr", None) or "new_product",
        "bom_model_id": getattr(row, "bom_model_id", None),
        "status": row.status,
        "remark": row.remark or "",
        "created_by": row.created_by or "",
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def list_sample_orders(db: Session, *, q: str = "", status: str = "", limit: int = 200) -> list[SampleOrder]:
    query = db.query(SampleOrder)
    if status.strip():
        query = query.filter(SampleOrder.status == status.strip())
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(
                SampleOrder.sample_no.like(like),
                SampleOrder.customer_name.like(like),
                SampleOrder.product_code.like(like),
            )
        )
    return query.order_by(SampleOrder.id.desc()).limit(limit).all()


def get_sample_order(db: Session, sid: int) -> SampleOrder:
    row = db.query(SampleOrder).filter(SampleOrder.id == sid).first()
    if not row:
        raise ValueError("打样订单不存在")
    return row


def update_sample_order(db: Session, sid: int, data: dict, *, user: str) -> SampleOrder:
    row = get_sample_order(db, sid)
    if row.status not in EDITABLE_SAMPLE:
        raise ValueError(f"仅草稿可编辑（当前 {row.status}）")
    for field in (
        "customer_id",
        "customer_name",
        "product_code",
        "product_name",
        "qty",
        "unit",
        "unit_price",
        "due_date",
        "sample_attr",
        "bom_model_id",
        "remark",
    ):
        if field not in data:
            continue
        val = data[field]
        if field in ("customer_name", "product_code", "product_name", "unit", "due_date", "sample_attr", "remark"):
            val = (val or "").strip() if val is not None else ""
        if field in ("qty", "unit_price"):
            val = float(val or 0)
        setattr(row, field, val)
    _touch(row)
    db.flush()
    return row


def set_sample_order_status(db: Session, sid: int, status: str, *, user: str = "") -> SampleOrder:
    row = get_sample_order(db, sid)
    target = (status or "").strip()
    _assert_transition(row.status, target, SAMPLE_TRANSITIONS, "打样订单")
    row.status = target
    _touch(row)
    db.flush()
    return row


def bind_sample_bom(db: Session, sid: int, bom_model_id: Optional[int]) -> SampleOrder:
    row = get_sample_order(db, sid)
    if row.status in ("void", "done"):
        raise ValueError(f"打样单状态 {row.status} 不可绑定 BOM")
    if bom_model_id is None:
        row.bom_model_id = None
    else:
        _get_bom(db, int(bom_model_id))
        row.bom_model_id = int(bom_model_id)
    _touch(row)
    db.flush()
    return row


def sample_to_sales_order(db: Session, sid: int, *, user: str) -> ErpSalesOrder:
    """打样完成（或确认后）转量产销售单。"""
    row = get_sample_order(db, sid)
    if row.status not in ("confirmed", "in_progress", "done"):
        raise ValueError("仅已确认/执行中/完成的打样单可转量产销售单")
    so = create_sales_order(
        db,
        {
            "order_kind": "sample_convert",
            "sample_order_id": row.id,
            "inquiry_id": row.inquiry_id,
            "quote_id": row.quote_id,
            "customer_id": row.customer_id,
            "customer_name": row.customer_name,
            "remark": f"打样转量产 {row.sample_no}",
            "lines": [
                {
                    "material_code": row.product_code,
                    "material_name": row.product_name,
                    "qty": row.qty or 1,
                    "unit": getattr(row, "unit", None) or "PCS",
                    "unit_price": getattr(row, "unit_price", 0) or 0,
                    "due_date": getattr(row, "due_date", "") or "",
                    "bom_model_id": getattr(row, "bom_model_id", None),
                }
            ],
        },
        user=user,
    )
    return so


# —— 备货单 ——


def stock_line_to_dict(ln: ErpStockOrderLine) -> dict:
    return {
        "id": ln.id,
        "sort_order": ln.sort_order,
        "material_code": ln.material_code,
        "material_name": ln.material_name,
        "qty": ln.qty,
        "unit": ln.unit,
        "due_date": ln.due_date or "",
        "bom_model_id": ln.bom_model_id,
        "remark": ln.remark or "",
    }


def stock_order_to_dict(row: ErpStockOrder, lines: list[ErpStockOrderLine] | None = None) -> dict:
    d = {
        "id": row.id,
        "stock_no": row.stock_no,
        "stock_kind": row.stock_kind,
        "customer_id": row.customer_id,
        "customer_name": row.customer_name or "",
        "warehouse_code": row.warehouse_code or "GOOD",
        "status": row.status,
        "remark": row.remark or "",
        "created_by": row.created_by or "",
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }
    if lines is not None:
        d["lines"] = [stock_line_to_dict(ln) for ln in lines]
    return d


def list_stock_orders(db: Session, *, q: str = "", status: str = "", limit: int = 200) -> list[ErpStockOrder]:
    query = db.query(ErpStockOrder)
    if status.strip():
        query = query.filter(ErpStockOrder.status == status.strip())
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(ErpStockOrder.stock_no.like(like), ErpStockOrder.customer_name.like(like))
        )
    return query.order_by(ErpStockOrder.id.desc()).limit(limit).all()


def get_stock_order(db: Session, sid: int) -> tuple[ErpStockOrder, list[ErpStockOrderLine]]:
    row = db.query(ErpStockOrder).filter(ErpStockOrder.id == sid).first()
    if not row:
        raise ValueError("备货单不存在")
    lines = (
        db.query(ErpStockOrderLine)
        .filter(ErpStockOrderLine.stock_id == sid)
        .order_by(ErpStockOrderLine.sort_order, ErpStockOrderLine.id)
        .all()
    )
    return row, lines


def _replace_stock_lines(db: Session, stock_id: int, lines_data: list[dict]) -> list[ErpStockOrderLine]:
    db.query(ErpStockOrderLine).filter(ErpStockOrderLine.stock_id == stock_id).delete()
    out: list[ErpStockOrderLine] = []
    for i, raw in enumerate(lines_data or []):
        ln = ErpStockOrderLine(
            stock_id=stock_id,
            sort_order=int(raw.get("sort_order") if raw.get("sort_order") is not None else i),
            material_code=(raw.get("material_code") or "").strip(),
            material_name=(raw.get("material_name") or "").strip(),
            qty=float(raw.get("qty") or 0),
            unit=(raw.get("unit") or "PCS").strip() or "PCS",
            due_date=(raw.get("due_date") or "").strip(),
            bom_model_id=raw.get("bom_model_id"),
            remark=(raw.get("remark") or "").strip(),
        )
        db.add(ln)
        out.append(ln)
    db.flush()
    return out


def create_stock_order(db: Session, data: dict, *, user: str) -> ErpStockOrder:
    lines = data.get("lines") or []
    if not lines:
        raise ValueError("备货单至少一行")
    kind = (data.get("stock_kind") or "internal").strip() or "internal"
    row = ErpStockOrder(
        stock_no=next_doc_number(db, "stock_order"),
        stock_kind=kind,
        customer_id=data.get("customer_id"),
        customer_name=(data.get("customer_name") or "").strip(),
        warehouse_code=(data.get("warehouse_code") or "GOOD").strip() or "GOOD",
        status="draft",
        remark=(data.get("remark") or "").strip(),
        created_by=user,
    )
    db.add(row)
    db.flush()
    _replace_stock_lines(db, row.id, lines)
    return row


def update_stock_order(db: Session, sid: int, data: dict, *, user: str) -> ErpStockOrder:
    row, _ = get_stock_order(db, sid)
    if row.status not in EDITABLE_STOCK:
        raise ValueError(f"仅草稿可编辑（当前 {row.status}）")
    for field in ("stock_kind", "customer_id", "customer_name", "warehouse_code", "remark"):
        if field in data:
            val = data[field]
            if field in ("stock_kind", "customer_name", "warehouse_code", "remark") and val is not None:
                val = str(val).strip()
            setattr(row, field, val)
    if "lines" in data:
        if not data["lines"]:
            raise ValueError("备货单至少一行")
        _replace_stock_lines(db, row.id, data["lines"])
    _touch(row)
    db.flush()
    return row


def set_stock_order_status(db: Session, sid: int, status: str, *, user: str = "") -> ErpStockOrder:
    row, lines = get_stock_order(db, sid)
    target = (status or "").strip()
    _assert_transition(row.status, target, STOCK_TRANSITIONS, "备货单")
    if target == "confirmed" and not lines:
        raise ValueError("无明细行不可确认")
    row.status = target
    _touch(row)
    db.flush()
    return row
