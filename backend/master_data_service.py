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
    ("FG_SELF", "自购成品仓", "fg", 15),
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


def soft_deactivate(row: Any) -> None:
    row.is_active = False
    if hasattr(row, "updated_at"):
        row.updated_at = _now()


def touch(row: Any) -> None:
    if hasattr(row, "updated_at"):
        row.updated_at = _now()


def customer_to_dict(row: ErpCustomer) -> dict:
    def _url(rel: str) -> str:
        p = (rel or "").strip()
        if not p:
            return ""
        if p.startswith("http://") or p.startswith("https://") or p.startswith("/"):
            return p
        return f"/static/{p.lstrip('/')}"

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
