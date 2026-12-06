"""景立 ERP 阶段 0：主数据种子与通用读写辅助"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional, Type, TypeVar

from sqlalchemy.orm import Session

from doc_number import ensure_doc_number_defaults
from models import ErpCustomer, ErpSupplier, ErpWarehouse

T = TypeVar("T")

DEFAULT_WAREHOUSES = [
    ("RAW", "原料仓", "raw", 5),
    ("CUS", "客供仓", "customer", 8),
    ("GOOD", "成品仓", "fg", 10),
    ("FG_PCBA", "PCBA半成品仓", "fg", 12),
    ("FG_SELF", "整机成品仓", "fg", 15),
    ("INSPECT", "待检仓", "inspect", 20),
    ("RETURN", "退货仓", "return", 30),
    ("WIP", "在制仓", "wip", 40),
    ("LS-SMT", "SMT线边仓", "line", 50),
    ("LS-DIP", "DIP线边仓", "line", 51),
    ("LS-ASSY", "组装线边仓", "line", 52),
]

LINE_SIDE_OWNERS = ("LS-SMT", "LS-DIP", "LS-ASSY")
LINE_SIDE_LABELS = {
    "LS-SMT": "SMT线边仓",
    "LS-DIP": "DIP线边仓",
    "LS-ASSY": "组装线边仓",
}
LINE_SIDE_BY_MOUNT = {"SMT": "LS-SMT", "DIP": "LS-DIP", "ASSY": "LS-ASSY"}
LINE_SIDE_PROCESS_LABELS = {"LS-SMT": "SMT", "LS-DIP": "DIP", "LS-ASSY": "组装"}


def line_side_bin(owner: str) -> str:
    """从货主键取出工序仓码 LS-SMT / LS-DIP / LS-ASSY。"""
    raw = (owner or "").strip().upper()
    if not raw:
        return ""
    head = raw.split("|", 1)[0].strip().upper()
    return head if head in LINE_SIDE_OWNERS else ""


def is_line_side_owner(owner: str) -> bool:
    return bool(line_side_bin(owner))


def build_line_side_owner(*, bin_code: str, customer_code: str = "", so_no: str = "") -> str:
    """线边仓货主：LS-SMT|客户码|订单号（按工序×客户×订单分仓）。"""
    bin_u = line_side_bin(bin_code) or (bin_code or "").strip().upper()
    if bin_u not in LINE_SIDE_OWNERS:
        raise ValueError("线边仓须为 LS-SMT / LS-DIP / LS-ASSY")
    cust = (customer_code or "").strip().upper()[:24]
    so = (so_no or "").strip()[:32]
    if cust and so:
        key = f"{bin_u}|{cust}|{so}"
    elif so:
        key = f"{bin_u}||{so}"
    elif cust:
        key = f"{bin_u}|{cust}"
    else:
        key = bin_u
    return key[:64]


def parse_line_side_owner(owner: str) -> dict[str, str]:
    """解析线边货主键 → bin / customer_code / so_no / 展示名。"""
    raw = (owner or "").strip()
    bin_u = line_side_bin(raw)
    if not bin_u:
        return {
            "bin": "",
            "customer_code": "",
            "so_no": "",
            "bin_name": "",
            "process_label": "",
            "label": raw,
        }
    parts = raw.split("|")
    cust = (parts[1] if len(parts) > 1 else "").strip()
    so = (parts[2] if len(parts) > 2 else "").strip()
    proc = LINE_SIDE_PROCESS_LABELS.get(bin_u, bin_u)
    bin_name = LINE_SIDE_LABELS.get(bin_u, bin_u)
    bits = [bin_name]
    if cust:
        bits.append(cust)
    if so:
        bits.append(so)
    if not cust and not so and "|" not in raw:
        bits = [bin_name, "未分单"]
    return {
        "bin": bin_u,
        "customer_code": cust,
        "so_no": so,
        "bin_name": bin_name,
        "process_label": proc,
        "label": " · ".join(bits),
    }


def line_side_owner_label(owner: str) -> str:
    return parse_line_side_owner(owner).get("label") or (owner or "")


def exclude_line_side_stock_sql(column):
    """仓库库存查询排除线边仓货主（线边属各部门，不计入仓库结存）。"""
    from sqlalchemy import and_, not_, or_

    return not_(
        or_(
            column.in_(list(LINE_SIDE_OWNERS)),
            and_(column.isnot(None), column.like("LS-SMT|%")),
            and_(column.isnot(None), column.like("LS-DIP|%")),
            and_(column.isnot(None), column.like("LS-ASSY|%")),
            and_(column.isnot(None), column.ilike("ls-smt%")),
            and_(column.isnot(None), column.ilike("ls-dip%")),
            and_(column.isnot(None), column.ilike("ls-assy%")),
        )
    )

# 仓类型展示名（前端/文档）
WAREHOUSE_TYPE_LABELS = {
    "raw": "原料",
    "customer": "客供",
    "fg": "成品",
    "good": "良品",
    "inspect": "待检",
    "return": "退货",
    "wip": "在制",
    "line": "线边",
    "other": "其他",
}

# 自购可用货主（MRP 算采购缺口）
OWN_STOCK_OWNERS = ("internal", "kgw")


def ensure_master_defaults(db: Session) -> dict[str, int]:
    wh_n = 0
    for code, name, wh_type, sort_no in DEFAULT_WAREHOUSES:
        row = db.query(ErpWarehouse).filter(ErpWarehouse.code == code).first()
        if row:
            # 补齐类型/名称（不覆盖用户改过的自定义名以外的标准仓）
            if code in ("RAW", "CUS") and (not row.wh_type or row.wh_type == "other"):
                row.wh_type = wh_type
            if code == "GOOD" and (row.name or "") in ("良品仓", ""):
                row.name = name
                row.wh_type = wh_type
            # 自购成品仓 → 整机成品仓；缺省/旧名对齐标准仓名
            if code == "FG_SELF" and (row.name or "") in ("自购成品仓", "成品仓", ""):
                row.name = name
                row.wh_type = wh_type
            if code == "FG_PCBA" and (row.name or "") in ("", "PCBA入库", "半成品仓"):
                row.name = name
                row.wh_type = wh_type
            continue
        db.add(
            ErpWarehouse(
                code=code,
                name=name,
                wh_type=wh_type,
                sort_no=sort_no,
                is_active=True,
                remark="仓位货主方案默认仓",
            )
        )
        wh_n += 1
    doc_n = ensure_doc_number_defaults(db)
    db.flush()
    return {"warehouses": wh_n, "doc_rules": doc_n}


def _now() -> datetime:
    return datetime.utcnow()


def get_by_code(db: Session, model: Type[T], code: str) -> Optional[T]:
    return db.query(model).filter(model.code == code.strip()).first()  # type: ignore[attr-defined]


def strip_customer_code_prefix(code: str) -> str:
    """去掉客户代码前缀字母：A061 → 061；A061-1 → 061-1。"""
    s = (code or "").strip()
    i = 0
    while i < len(s) and s[i].isalpha():
        i += 1
    return s[i:]


def resolve_customer_by_code(db: Session, code: str) -> tuple[Optional[ErpCustomer], str]:
    """录单客户代码：精确优先；否则去前缀字母模糊（061→A061）。

    返回 (客户, 错误文案)。多匹配时返回错误，避免误认。
    """
    from sqlalchemy import func

    key = (code or "").strip()
    if not key:
        return None, "请输入客户代码"

    exact = (
        db.query(ErpCustomer)
        .filter(func.lower(ErpCustomer.code) == key.lower())
        .order_by(ErpCustomer.is_active.desc(), ErpCustomer.id.asc())
        .first()
    )
    if exact:
        return exact, ""

    # 模糊：输入无前缀或仅数字段时，按「去掉前缀字母后完全相等」匹配
    # A061 / A061-1 不会互相误伤（061 ≠ 061-1）
    needle = strip_customer_code_prefix(key).lower() or key.lower()
    candidates: list[ErpCustomer] = []
    rows = (
        db.query(ErpCustomer)
        .filter(ErpCustomer.is_active.is_(True))
        .order_by(ErpCustomer.code.asc())
        .limit(2000)
        .all()
    )
    for row in rows:
        stripped = strip_customer_code_prefix(row.code or "").lower()
        if stripped == needle or (row.code or "").lower() == needle:
            candidates.append(row)
    if not candidates:
        # 再扫一遍含停用，便于提示
        rows_all = db.query(ErpCustomer).order_by(ErpCustomer.code.asc()).limit(2000).all()
        for row in rows_all:
            stripped = strip_customer_code_prefix(row.code or "").lower()
            if stripped == needle or (row.code or "").lower() == needle:
                candidates.append(row)
    if not candidates:
        return None, f"未找到客户代码：{key}"
    if len(candidates) > 1:
        codes = "、".join((c.code or "").strip() for c in candidates[:8])
        return None, f"客户代码 {key} 匹配到多个（{codes}），请输入完整代码"
    return candidates[0], ""


def last_tax_rate_for_customer(db: Session, customer_code: str) -> Optional[float]:
    """同客户最近一单税率（头或行），供新建单默认带出。"""
    from models import ErpSalesOrder, ErpSalesOrderLine

    code = (customer_code or "").strip()
    if not code:
        return None
    so = (
        db.query(ErpSalesOrder)
        .filter(ErpSalesOrder.customer_code == code)
        .filter(ErpSalesOrder.status != "void")
        .order_by(ErpSalesOrder.id.desc())
        .first()
    )
    if not so:
        return None
    rate = float(getattr(so, "tax_rate", 0) or 0)
    if rate > 0:
        return rate
    line = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id == so.id)
        .filter(ErpSalesOrderLine.tax_rate > 0)
        .order_by(ErpSalesOrderLine.id.asc())
        .first()
    )
    if line:
        return float(line.tax_rate or 0)
    return rate  # 含 0：表示该客户有历史单且税率为 0


def _stock_hit_from_product(row: Any) -> dict[str, Any]:
    return {
        "id": int(getattr(row, "id", 0) or 0),
        "material_code": (getattr(row, "material_code", None) or "").strip(),
        "material_name": (getattr(row, "material_name", None) or "").strip(),
        "spec": (getattr(row, "spec", None) or "").strip(),
        "unit": ((getattr(row, "unit", None) or "").strip() or "PCS"),
        "in_catalog": True,
    }


def _stock_hit_from_warehouse(code: str, name: str, spec: str, unit: str) -> dict[str, Any]:
    return {
        "id": 0,
        "material_code": (code or "").strip(),
        "material_name": (name or "").strip(),
        "spec": (spec or "").strip(),
        "unit": ((unit or "").strip() or "PCS"),
        "in_catalog": False,
    }


def resolve_stock_product_by_code(db: Session, code: str) -> tuple[Optional[dict[str, Any]], str]:
    """录单货品编号：精确优先；否则去前缀字母模糊（14062498→B14062498）。

    货品档案优先，其次仓账同料号（取有名称的一条）。返回 (hit, 错误文案)。
    """
    from sqlalchemy import func

    from models import ErpStockProduct, WarehouseMaterial

    key = (code or "").strip()
    if not key:
        return None, "请输入货品编号"

    exact_sp = (
        db.query(ErpStockProduct)
        .filter(func.lower(ErpStockProduct.material_code) == key.lower())
        .order_by(ErpStockProduct.is_active.desc(), ErpStockProduct.id.asc())
        .first()
    )
    if exact_sp:
        return _stock_hit_from_product(exact_sp), ""

    wm_rows = (
        db.query(WarehouseMaterial)
        .filter(func.lower(WarehouseMaterial.material_code) == key.lower())
        .order_by(WarehouseMaterial.id.asc())
        .limit(20)
        .all()
    )
    if wm_rows:
        best = next((r for r in wm_rows if (r.material_name or "").strip()), wm_rows[0])
        return (
            _stock_hit_from_warehouse(
                best.material_code or key,
                best.material_name or "",
                best.spec or "",
                best.unit or "PCS",
            ),
            "",
        )

    needle = strip_customer_code_prefix(key).lower() or key.lower()

    def _prefix_fuzzy_rows(model: Any, code_col: Any, *, active_only: bool = False) -> list[Any]:
        # 后缀候选再按「去前缀字母后完全相等」过滤，避免全表扫描漏码
        q = db.query(model).filter(func.lower(code_col).like(f"%{needle}"))
        if active_only and hasattr(model, "is_active"):
            q = q.filter(model.is_active.is_(True))
        rows = q.order_by(code_col.asc()).limit(50).all()
        out: list[Any] = []
        for row in rows:
            raw = (getattr(row, "material_code", None) or "").strip()
            stripped = strip_customer_code_prefix(raw).lower()
            if stripped == needle or raw.lower() == needle:
                out.append(row)
        return out

    candidates = _prefix_fuzzy_rows(ErpStockProduct, ErpStockProduct.material_code, active_only=True)
    if not candidates:
        candidates = _prefix_fuzzy_rows(ErpStockProduct, ErpStockProduct.material_code, active_only=False)
    if len(candidates) == 1:
        return _stock_hit_from_product(candidates[0]), ""
    if len(candidates) > 1:
        codes = "、".join((c.material_code or "").strip() for c in candidates[:8])
        return None, f"货品编号 {key} 匹配到多个（{codes}），请输入完整编号"

    wm_hits = _prefix_fuzzy_rows(WarehouseMaterial, WarehouseMaterial.material_code)
    wm_codes: dict[str, Any] = {}
    for row in wm_hits:
        raw = (row.material_code or "").strip()
        if not raw:
            continue
        prev = wm_codes.get(raw)
        name_val = row.material_name or ""
        if prev is None or (not (prev[1] or "").strip() and (name_val or "").strip()):
            wm_codes[raw] = (raw, name_val, row.spec or "", row.unit or "PCS")
    if len(wm_codes) == 1:
        raw, name_val, spec_val, unit_val = next(iter(wm_codes.values()))
        return _stock_hit_from_warehouse(raw, name_val, spec_val, unit_val), ""
    if len(wm_codes) > 1:
        codes = "、".join(list(wm_codes.keys())[:8])
        return None, f"货品编号 {key} 匹配到多个（{codes}），请输入完整编号"

    return None, f"未找到货品编号：{key}"


def soft_deactivate(row: Any) -> None:
    row.is_active = False
    if hasattr(row, "updated_at"):
        row.updated_at = _now()


def touch(row: Any) -> None:
    if hasattr(row, "updated_at"):
        row.updated_at = _now()


# 客户档案全量查看：仅指定账号（联系人/电话/税号/三证/备注等）
CUSTOMER_FULL_VIEW_USERNAMES = frozenset({"12988"})


def can_view_customer_full(username: str | None) -> bool:
    return (username or "").strip().lower() in CUSTOMER_FULL_VIEW_USERNAMES


def customer_to_dict(row: ErpCustomer, *, full: bool = True) -> dict:
    def _url(rel: str) -> str:
        p = (rel or "").strip()
        if not p:
            return ""
        if p.startswith("http://") or p.startswith("https://") or p.startswith("/"):
            return p
        return f"/static/{p.lstrip('/')}"

    if not full:
        # 普通账号：仅代码 / 名称 / 地址
        return {
            "id": row.id,
            "code": row.code,
            "name": row.name,
            "short_name": "",
            "contact": "",
            "phone": "",
            "address": row.address or "",
            "tax_no": "",
            "remark": "",
            "cert_business": "",
            "cert_org": "",
            "cert_tax": "",
            "cert_business_url": "",
            "cert_org_url": "",
            "cert_tax_url": "",
            "is_active": bool(row.is_active),
            "created_at": None,
            "updated_at": None,
            "detail_restricted": True,
        }

    cert_business = getattr(row, "cert_business", None) or ""
    cert_org = getattr(row, "cert_org", None) or ""
    cert_tax = getattr(row, "cert_tax", None) or ""
    return {
        "id": row.id,
        "code": row.code,
        "name": row.name,
        "short_name": row.short_name or "",
        "contact": row.contact or "",
        "phone": row.phone or "",
        "address": row.address or "",
        "tax_no": row.tax_no or "",
        "remark": row.remark or "",
        "cert_business": cert_business,
        "cert_org": cert_org,
        "cert_tax": cert_tax,
        "cert_business_url": _url(cert_business),
        "cert_org_url": _url(cert_org),
        "cert_tax_url": _url(cert_tax),
        "is_active": bool(row.is_active),
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "detail_restricted": False,
    }


def supplier_to_dict(row: ErpSupplier) -> dict:
    return {
        "id": row.id,
        "code": row.code,
        "name": row.name,
        "short_name": row.short_name or "",
        "contact": row.contact or "",
        "phone": row.phone or "",
        "address": row.address or "",
        "tax_no": row.tax_no or "",
        "remark": row.remark or "",
        "is_active": bool(row.is_active),
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }
