"""主数据 API：客户 / 供应商 / 仓库 / 库存产品 / 价格 / 单据编号（阶段 0）"""
from __future__ import annotations

import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from database import get_db
from doc_number import list_doc_number_rules, next_doc_number
from master_data_service import (
    can_view_customer_full,
    customer_to_dict,
    ensure_master_defaults,
    soft_deactivate,
    supplier_to_dict,
    touch,
)
from models import (
    ErpCustomer,
    ErpPriceItem,
    ErpStockProduct,
    ErpSupplier,
    ErpWarehouse,
    ProdMaterialDoc,
    ProdMaterialLine,
    ProductionOrder,
    SoMaterialLock,
    SoMaterialLockLine,
    WarehouseMaterial,
)
from kuguanwang_stock_sync import KGW_OWNER_ID
from system_auth import AuthPrincipal, deny_unless_action, is_global_admin_username, require_system_auth

router = APIRouter(
    prefix="/api/master",
    tags=["master"],
    dependencies=[Depends(require_system_auth)],
)

WRITE_ROLES = frozenset(
    {
        "admin",
        "pmc",
        "planner",
        "sales",
        "purchasing",
        "warehouse",
        "finance",
    }
)

CERT_KINDS = {
    "business": "cert_business",
    "org": "cert_org",
    "tax": "cert_tax",
}
ALLOWED_CERT_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
STATIC_DIR = Path(__file__).resolve().parents[1] / "static"
UPLOADS_CUSTOMERS = STATIC_DIR / "uploads" / "customers"


def _require_write(principal: AuthPrincipal, page: str, *actions: str) -> None:
    """主数据写：页在矩阵内按动作；未勾该页则传统写角色仍可维护。"""
    if principal.is_admin or is_global_admin_username(principal.username or ""):
        return
    acts = actions or ("edit",)
    matrix = principal.actions or {}
    if page in matrix:
        deny_unless_action(principal, page, *acts)
        return
    if principal.role in WRITE_ROLES:
        return
    deny_unless_action(principal, page, *acts)


def _require_customer_full(principal: AuthPrincipal) -> None:
    """客户档案全量/详情/维护：仅 12988。"""
    if can_view_customer_full(principal.username):
        return
    raise HTTPException(status_code=403, detail="无客户档案详情权限（仅指定账号可查看全部信息）")


def _safe_ext(filename: str) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_CERT_EXT:
        raise HTTPException(status_code=400, detail="仅支持 jpg/png/webp/gif 图片")
    return ext


def _unlink_rel(rel: str) -> None:
    rel = (rel or "").strip()
    if not rel or ".." in rel:
        return
    path = STATIC_DIR / rel
    try:
        if path.is_file():
            path.unlink()
    except OSError:
        pass


class PartnerIn(BaseModel):
    code: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=128)
    short_name: str = ""
    contact: str = ""
    phone: str = ""
    address: str = ""
    tax_no: str = ""
    remark: str = ""
    is_active: bool = True


class WarehouseIn(BaseModel):
    code: str = Field(..., min_length=1, max_length=32)
    name: str = Field(..., min_length=1, max_length=64)
    wh_type: str = "good"
    remark: str = ""
    is_active: bool = True
    sort_no: int = 0


class StockProductIn(BaseModel):
    material_code: str = Field(..., min_length=1, max_length=128)
    material_name: str = ""
    spec: str = ""
    unit: str = "PCS"
    category: str = ""
    can_stock: bool = True
    safety_qty: float = 0
    # MC：purchase|customer|none
    supply_mode: str = "purchase"
    # PC：make|outsource
    make_mode: str = "make"
    remark: str = ""
    is_active: bool = True


class PriceIn(BaseModel):
    price_type: str = "standard"
    customer_id: Optional[int] = None
    material_code: str = Field(..., min_length=1, max_length=128)
    material_name: str = ""
    unit_price: float = 0
    currency: str = "CNY"
    effective_from: str = ""
    effective_to: str = ""
    remark: str = ""
    is_active: bool = True


class DocPreviewIn(BaseModel):
    doc_type: str


@router.get("/bootstrap")
def bootstrap(db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_system_auth)):
    stats = ensure_master_defaults(db)
    db.commit()
    return {
        "ok": True,
        "seeded": stats,
        "roles_hint": ["sales", "purchasing", "production", "quality", "pmc", "finance", "warehouse"],
        "srm_orders_policy": "legacy_readonly_optional",
        "message": "主数据默认仓库与单据编号规则已就绪；新业务以销售订单为主轴，历史客户 PO 仅作对照。",
    }


# —— 客户 ——


@router.get("/customers")
def list_customers(
    q: str = "",
    active_only: bool = True,
    limit: int = Query(200, ge=1, le=2000),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    ensure_master_defaults(db)
    query = db.query(ErpCustomer)
    if active_only:
        query = query.filter(ErpCustomer.is_active.is_(True))
    if q.strip():
        like = f"%{q.strip().lower()}%"
        query = query.filter(
            or_(
                func.lower(ErpCustomer.code).like(like),
                func.lower(ErpCustomer.name).like(like),
                func.lower(ErpCustomer.short_name).like(like),
            )
        )
    rows = query.order_by(ErpCustomer.code).limit(limit).all()
    full = can_view_customer_full(principal.username)
    return {"total": len(rows), "items": [customer_to_dict(r, full=full) for r in rows]}


@router.get("/customers/by-code")
def get_customer_by_code(
    code: str = Query(..., min_length=1, max_length=64),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """录单：客户代码带出名称；支持去前缀字母模糊（061→A061）；附带同客户最近税率。"""
    from master_data_service import last_tax_rate_for_customer, resolve_customer_by_code

    row, err = resolve_customer_by_code(db, code)
    if err and not row:
        # 多匹配用 400；未找到用 404
        status = 400 if "多个" in err else 404
        raise HTTPException(status_code=status, detail=err)
    if not row:
        raise HTTPException(status_code=404, detail=f"未找到客户代码：{(code or '').strip()}")
    full = can_view_customer_full(principal.username)
    data = customer_to_dict(row, full=full)
    # 录单仍需要名称 + 税率；敏感字段已按 full 脱敏
    data["default_tax_rate"] = last_tax_rate_for_customer(db, row.code or "")
    return data


@router.get("/customers/{cid}")
def get_customer(
    cid: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_customer_full(principal)
    row = db.query(ErpCustomer).filter(ErpCustomer.id == cid).first()
    if not row:
        raise HTTPException(status_code=404, detail="客户不存在")
    return customer_to_dict(row, full=True)


@router.post("/customers")
def create_customer(
    body: PartnerIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, 'info-customer', 'add')
    _require_customer_full(principal)
    code = body.code.strip()
    if db.query(ErpCustomer).filter(ErpCustomer.code == code).first():
        raise HTTPException(status_code=400, detail="客户编码已存在")
    row = ErpCustomer(
        code=code,
        name=body.name.strip(),
        short_name=(body.short_name or "").strip(),
        contact=(body.contact or "").strip(),
        phone=(body.phone or "").strip(),
        address=(body.address or "").strip(),
        tax_no=(body.tax_no or "").strip(),
        remark=(body.remark or "").strip(),
        is_active=body.is_active,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return customer_to_dict(row, full=True)


@router.put("/customers/{cid}")
def update_customer(
    cid: int,
    body: PartnerIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, 'info-customer', 'edit')
    _require_customer_full(principal)
    row = db.query(ErpCustomer).filter(ErpCustomer.id == cid).first()
    if not row:
        raise HTTPException(status_code=404, detail="客户不存在")
    new_code = body.code.strip()
    clash = db.query(ErpCustomer).filter(ErpCustomer.code == new_code, ErpCustomer.id != cid).first()
    if clash:
        raise HTTPException(status_code=400, detail="客户编码已存在")
    row.code = new_code
    row.name = body.name.strip()
    row.short_name = (body.short_name or "").strip()
    row.contact = (body.contact or "").strip()
    row.phone = (body.phone or "").strip()
    row.address = (body.address or "").strip()
    row.tax_no = (body.tax_no or "").strip()
    row.remark = (body.remark or "").strip()
    row.is_active = body.is_active
    touch(row)
    db.commit()
    db.refresh(row)
    return customer_to_dict(row, full=True)


@router.post("/customers/{cid}/certs/{kind}")
async def upload_customer_cert(
    cid: int,
    kind: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, 'info-customer', 'edit')
    _require_customer_full(principal)
    field = CERT_KINDS.get(kind)
    if not field:
        raise HTTPException(status_code=400, detail="证照类型无效，应为 business/org/tax")
    row = db.query(ErpCustomer).filter(ErpCustomer.id == cid).first()
    if not row:
        raise HTTPException(status_code=404, detail="客户不存在")
    ext = _safe_ext(file.filename or "")
    dest_dir = UPLOADS_CUSTOMERS / str(cid)
    dest_dir.mkdir(parents=True, exist_ok=True)
    fname = f"{kind}_{uuid.uuid4().hex[:12]}{ext}"
    dest = dest_dir / fname
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="空文件")
    if len(raw) > 8 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="图片不能超过 8MB")
    dest.write_bytes(raw)
    rel = f"uploads/customers/{cid}/{fname}"
    old = getattr(row, field, "") or ""
    setattr(row, field, rel)
    touch(row)
    db.commit()
    db.refresh(row)
    if old and old != rel:
        _unlink_rel(old)
    return customer_to_dict(row, full=True)


@router.delete("/customers/{cid}/certs/{kind}")
def delete_customer_cert(
    cid: int,
    kind: str,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, 'info-customer', 'edit')
    _require_customer_full(principal)
    field = CERT_KINDS.get(kind)
    if not field:
        raise HTTPException(status_code=400, detail="证照类型无效，应为 business/org/tax")
    row = db.query(ErpCustomer).filter(ErpCustomer.id == cid).first()
    if not row:
        raise HTTPException(status_code=404, detail="客户不存在")
    old = getattr(row, field, "") or ""
    setattr(row, field, "")
    touch(row)
    db.commit()
    db.refresh(row)
    if old:
        _unlink_rel(old)
    return customer_to_dict(row, full=True)


@router.delete("/customers/{cid}")
def delete_customer(
    cid: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, 'info-customer', 'delete')
    _require_customer_full(principal)
    row = db.query(ErpCustomer).filter(ErpCustomer.id == cid).first()
    if not row:
        raise HTTPException(status_code=404, detail="客户不存在")
    # 物理删除客户资料，并清理三证图片
    for field in ("cert_business", "cert_org", "cert_tax"):
        _unlink_rel(getattr(row, field, "") or "")
    db.delete(row)
    db.commit()
    cert_dir = UPLOADS_CUSTOMERS / str(cid)
    try:
        if cert_dir.is_dir() and not any(cert_dir.iterdir()):
            cert_dir.rmdir()
    except OSError:
        pass
    return {"ok": True}


# —— 供应商 ——


@router.get("/suppliers")
def list_suppliers(
    q: str = "",
    active_only: bool = True,
    limit: int = Query(200, ge=1, le=2000),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    ensure_master_defaults(db)
    query = db.query(ErpSupplier)
    if active_only:
        query = query.filter(ErpSupplier.is_active.is_(True))
    if q.strip():
        like = f"%{q.strip().lower()}%"
        query = query.filter(
            or_(
                func.lower(ErpSupplier.code).like(like),
                func.lower(ErpSupplier.name).like(like),
                func.lower(ErpSupplier.short_name).like(like),
            )
        )
    rows = query.order_by(ErpSupplier.code).limit(limit).all()
    return {"total": len(rows), "items": [supplier_to_dict(r) for r in rows]}


@router.get("/suppliers/{sid}")
def get_supplier(
    sid: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    row = db.query(ErpSupplier).filter(ErpSupplier.id == sid).first()
    if not row:
        raise HTTPException(status_code=404, detail="供应商不存在")
    return supplier_to_dict(row)


@router.post("/suppliers")
def create_supplier(
    body: PartnerIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, 'info-customer', 'add')
    code = body.code.strip()
    if db.query(ErpSupplier).filter(ErpSupplier.code == code).first():
        raise HTTPException(status_code=400, detail="供应商编码已存在")
    row = ErpSupplier(
        code=code,
        name=body.name.strip(),
        short_name=(body.short_name or "").strip(),
        contact=(body.contact or "").strip(),
        phone=(body.phone or "").strip(),
        address=(body.address or "").strip(),
        tax_no=(body.tax_no or "").strip(),
        remark=(body.remark or "").strip(),
        is_active=body.is_active,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return supplier_to_dict(row)


@router.put("/suppliers/{sid}")
def update_supplier(
    sid: int,
    body: PartnerIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, 'info-customer', 'edit')
    row = db.query(ErpSupplier).filter(ErpSupplier.id == sid).first()
    if not row:
        raise HTTPException(status_code=404, detail="供应商不存在")
    new_code = body.code.strip()
    clash = db.query(ErpSupplier).filter(ErpSupplier.code == new_code, ErpSupplier.id != sid).first()
    if clash:
        raise HTTPException(status_code=400, detail="供应商编码已存在")
    row.code = new_code
    row.name = body.name.strip()
    row.short_name = (body.short_name or "").strip()
    row.contact = (body.contact or "").strip()
    row.phone = (body.phone or "").strip()
    row.address = (body.address or "").strip()
    row.tax_no = (body.tax_no or "").strip()
    row.remark = (body.remark or "").strip()
    row.is_active = body.is_active
    touch(row)
    db.commit()
    db.refresh(row)
    return supplier_to_dict(row)


@router.delete("/suppliers/{sid}")
def delete_supplier(
    sid: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, 'info-customer', 'delete')
    row = db.query(ErpSupplier).filter(ErpSupplier.id == sid).first()
    if not row:
        raise HTTPException(status_code=404, detail="供应商不存在")
    db.delete(row)
    db.commit()
    return {"ok": True}


# —— 仓库 ——


def _wh_dict(row: ErpWarehouse) -> dict:
    return {
        "id": row.id,
        "code": row.code,
        "name": row.name,
        "wh_type": row.wh_type,
        "remark": row.remark or "",
        "is_active": bool(row.is_active),
        "sort_no": row.sort_no,
        "created_at": row.created_at,
    }


@router.get("/warehouses")
def list_warehouses(
    active_only: bool = True,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    ensure_master_defaults(db)
    db.commit()
    query = db.query(ErpWarehouse)
    if active_only:
        query = query.filter(ErpWarehouse.is_active.is_(True))
    rows = query.order_by(ErpWarehouse.sort_no, ErpWarehouse.code).all()
    return {"total": len(rows), "items": [_wh_dict(r) for r in rows]}


@router.post("/warehouses")
def create_warehouse(
    body: WarehouseIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, 'stock-wh', 'add')
    code = body.code.strip().upper()
    if db.query(ErpWarehouse).filter(ErpWarehouse.code == code).first():
        raise HTTPException(status_code=400, detail="仓库编码已存在")
    row = ErpWarehouse(
        code=code,
        name=body.name.strip(),
        wh_type=(body.wh_type or "good").strip(),
        remark=(body.remark or "").strip(),
        is_active=body.is_active,
        sort_no=body.sort_no,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _wh_dict(row)


@router.put("/warehouses/{wid}")
def update_warehouse(
    wid: int,
    body: WarehouseIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, 'stock-wh', 'edit')
    row = db.query(ErpWarehouse).filter(ErpWarehouse.id == wid).first()
    if not row:
        raise HTTPException(status_code=404, detail="仓库不存在")
    code = body.code.strip().upper()
    clash = db.query(ErpWarehouse).filter(ErpWarehouse.code == code, ErpWarehouse.id != wid).first()
    if clash:
        raise HTTPException(status_code=400, detail="仓库编码已存在")
    row.code = code
    row.name = body.name.strip()
    row.wh_type = (body.wh_type or "good").strip()
    row.remark = (body.remark or "").strip()
    row.is_active = body.is_active
    row.sort_no = body.sort_no
    db.commit()
    db.refresh(row)
    return _wh_dict(row)


# —— 库存产品 ——


def _sp_dict(
    row: ErpStockProduct | None,
    *,
    material_code: str = "",
    material_name: str = "",
    spec: str = "",
    unit: str = "PCS",
    stock_qty: float | None = None,
    locked_qty: float | None = None,
    owners: list[dict] | None = None,
    category: str = "",
    can_stock: bool = True,
    safety_qty: float = 0,
    supply_mode: str = "purchase",
    make_mode: str = "make",
    remark: str = "",
    is_active: bool = True,
    created_at=None,
    updated_at=None,
) -> dict:
    # 显式传入的品名/规格优先（列表侧已用仓账/BOM 补全）
    code = (material_code or "").strip() or (
        (getattr(row, "material_code", None) if row else None) or ""
    )
    name = (material_name or "").strip() or (
        (getattr(row, "material_name", None) if row else None) or ""
    )
    sp = (spec or "").strip() or ((getattr(row, "spec", None) if row else None) or "")
    un = (unit or "").strip() or ((getattr(row, "unit", None) if row else None) or "") or "PCS"
    sq = float(stock_qty or 0)
    lq = float(locked_qty or 0)
    return {
        "id": int(getattr(row, "id", 0) or 0) if row else 0,
        "material_code": code or "",
        "material_name": (name or "").strip(),
        "spec": (sp or "").strip(),
        "unit": (un or "PCS").strip() or "PCS",
        "category": (getattr(row, "category", None) if row else None) or category or "",
        "can_stock": bool(getattr(row, "can_stock", True) if row is not None else can_stock),
        "safety_qty": float(getattr(row, "safety_qty", 0) if row is not None else safety_qty or 0),
        "stock_qty": sq,
        "locked_qty": lq,
        "available_qty": round(sq - lq, 4),
        "owners": owners or [],
        "supply_mode": (
            (getattr(row, "supply_mode", None) if row else None) or supply_mode or "purchase"
        ).strip()
        or "purchase",
        "make_mode": ((getattr(row, "make_mode", None) if row else None) or make_mode or "make").strip()
        or "make",
        "remark": (getattr(row, "remark", None) if row else None) or remark or "",
        "is_active": bool(getattr(row, "is_active", True) if row is not None else is_active),
        "created_at": getattr(row, "created_at", None) if row is not None else created_at,
        "updated_at": getattr(row, "updated_at", None) if row is not None else updated_at,
        "in_catalog": bool(row is not None and getattr(row, "id", None)),
    }


def _norm_supply_mode(v: str | None) -> str:
    t = (v or "").strip().lower()
    if t in ("purchase", "customer", "none", "客供", "采购", "不采购"):
        mapping = {"客供": "customer", "采购": "purchase", "不采购": "none"}
        return mapping.get(t, t if t in ("purchase", "customer", "none") else "purchase")
    return "purchase"


def _norm_make_mode(v: str | None) -> str:
    t = (v or "").strip().lower()
    if t in ("make", "outsource", "自制", "委外"):
        mapping = {"自制": "make", "委外": "outsource"}
        return mapping.get(t, t if t in ("make", "outsource") else "make")
    return "make"


def _display_owner(customer_id: str) -> str:
    """账上货主展示：历史 kgw 并入自购 internal；客户码统一大写。"""
    cid = (customer_id or "").strip() or "internal"
    if cid.lower() in ("kgw", "internal", ""):
        return "internal"
    if cid.upper().startswith("A") and cid[1:].isdigit():
        return cid.upper()
    return cid


def _owner_label(owner: str, customer_name: str = "") -> str:
    """货品库存展示：客户只出客户码；自购仍显示「自购」。customer_name 保留参数兼容旧调用。"""
    from master_data_service import LINE_SIDE_LABELS

    _ = customer_name  # 不再拼接「A级(A008)」类名称
    if owner in LINE_SIDE_LABELS:
        return LINE_SIDE_LABELS[owner]
    if owner == "internal":
        return "自购"
    return (owner or "").strip() or "—"


def _in_chunks(items: list[str], size: int = 800):
    for i in range(0, len(items), size):
        yield items[i : i + size]


def _stock_owner_map(db: Session, codes: list[str], *, include_zero: bool = False) -> dict[str, dict]:
    """料号 → {stock_qty, locked_qty, owners:[{owner, owner_label, qty, locked_qty}]}。不含线边仓。"""
    if not codes:
        return {}
    from master_data_service import exclude_line_side_stock_sql, is_line_side_owner

    rows = []
    for chunk in _in_chunks([c for c in codes if (c or "").strip()]):
        rows.extend(
            db.query(
                WarehouseMaterial.material_code,
                WarehouseMaterial.customer_id,
                WarehouseMaterial.customer_name,
                WarehouseMaterial.qty,
                WarehouseMaterial.locked_qty,
                WarehouseMaterial.material_name,
                WarehouseMaterial.spec,
                WarehouseMaterial.unit,
            )
            .filter(
                WarehouseMaterial.material_code.in_(chunk),
                exclude_line_side_stock_sql(WarehouseMaterial.customer_id),
            )
            .all()
        )
    out: dict[str, dict] = {}
    for code, cid, cname, qty, locked, mname, mspec, munit in rows:
        if is_line_side_owner(str(cid or "")):
            continue
        q = float(qty or 0)
        lq = float(locked or 0)
        if not include_zero and abs(q) < 1e-12 and abs(lq) < 1e-12:
            continue
        owner = _display_owner(str(cid or ""))
        bucket = out.setdefault(
            str(code),
            {
                "stock_qty": 0.0,
                "locked_qty": 0.0,
                "owners": {},
                "material_name": (mname or "").strip(),
                "spec": (mspec or "").strip(),
                "unit": (munit or "").strip() or "PCS",
            },
        )
        bucket["stock_qty"] = round(float(bucket["stock_qty"]) + q, 4)
        bucket["locked_qty"] = round(float(bucket["locked_qty"]) + lq, 4)
        if (mname or "").strip() and not bucket.get("material_name"):
            bucket["material_name"] = (mname or "").strip()
        if (mspec or "").strip() and not bucket.get("spec"):
            bucket["spec"] = (mspec or "").strip()
        omap: dict = bucket["owners"]
        prev = omap.get(owner) or {
            "owner": owner,
            "owner_label": _owner_label(owner, str(cname or "")),
            "qty": 0.0,
            "locked_qty": 0.0,
        }
        prev["qty"] = round(float(prev["qty"]) + q, 4)
        prev["locked_qty"] = round(float(prev.get("locked_qty") or 0) + lq, 4)
        if owner != "internal" and (cname or "").strip():
            prev["owner_label"] = _owner_label(owner, str(cname or ""))
        omap[owner] = prev
    for code, bucket in out.items():
        owners = sorted(bucket["owners"].values(), key=lambda x: (0 if x["owner"] == "internal" else 1, x["owner"]))
        out[code] = {
            "stock_qty": float(bucket["stock_qty"]),
            "locked_qty": float(bucket.get("locked_qty") or 0),
            "owners": owners,
            "material_name": bucket.get("material_name") or "",
            "spec": bucket.get("spec") or "",
            "unit": bucket.get("unit") or "PCS",
        }
    return out


def _bom_name_spec_map(db: Session, codes: list[str]) -> dict[str, dict[str, str]]:
    """批量从 BOM 带出品名/规格（每料号取最新一行）。"""
    from models import BomLine

    need = [c for c in codes if (c or "").strip()]
    if not need:
        return {}
    # 用 lower 对齐，避免大小写漏匹配
    lowers = {c.lower(): c for c in need}
    rows = []
    for chunk in _in_chunks(list(lowers.keys())):
        rows.extend(
            db.query(BomLine.material_code, BomLine.material_name, BomLine.spec, BomLine.id)
            .filter(
                BomLine.is_active.is_(True),
                func.lower(BomLine.material_code).in_(chunk),
            )
            .order_by(BomLine.id.desc())
            .all()
        )
    out: dict[str, dict[str, str]] = {}
    for mc, mn, sp, _id in rows:
        key = (mc or "").strip().lower()
        if not key or key in out:
            continue
        orig = lowers.get(key) or (mc or "").strip()
        out[orig] = {
            "material_code": (mc or "").strip() or orig,
            "material_name": (mn or "").strip(),
            "spec": (sp or "").strip(),
        }
        # 也按扫入大小写索引
        out[key] = out[orig]
    return out


def _kgw_stock_map(db: Session, codes: list[str]) -> dict[str, float]:
    """兼容旧调用：返回各料号合计结存。"""
    return {k: float(v.get("stock_qty") or 0) for k, v in _stock_owner_map(db, codes).items()}


@router.get("/stock-owners")
def list_stock_owners(
    include_zero: bool = Query(True, description="含结存为 0 的货主（如已领完的客供）；默认开"),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """有结存的货主列表（自购 + 客户码），供仓储资料筛选。不含线边仓。"""
    from master_data_service import exclude_line_side_stock_sql, is_line_side_owner

    q = db.query(
        WarehouseMaterial.customer_id,
        WarehouseMaterial.customer_name,
        func.sum(WarehouseMaterial.qty).label("qty"),
        func.count(WarehouseMaterial.id).label("line_count"),
    ).filter(exclude_line_side_stock_sql(WarehouseMaterial.customer_id)).group_by(
        WarehouseMaterial.customer_id, WarehouseMaterial.customer_name
    )
    if not include_zero:
        q = q.filter(WarehouseMaterial.qty != 0)
    rows = q.all()
    merged: dict[str, dict] = {}
    for cid, cname, qty, line_count in rows:
        if is_line_side_owner(str(cid or "")):
            continue
        owner = _display_owner(str(cid or ""))
        qn = float(qty or 0)
        if not include_zero and abs(qn) < 1e-12:
            continue
        prev = merged.get(owner)
        if not prev:
            merged[owner] = {
                "owner": owner,
                "owner_label": _owner_label(owner, str(cname or "")),
                "qty": round(qn, 4),
                "line_count": int(line_count or 0),
            }
        else:
            prev["qty"] = round(float(prev["qty"]) + qn, 4)
            prev["line_count"] = int(prev.get("line_count") or 0) + int(line_count or 0)
            if owner != "internal" and (cname or "").strip():
                prev["owner_label"] = _owner_label(owner, str(cname or ""))
    items = sorted(merged.values(), key=lambda x: (0 if x["owner"] == "internal" else 1, x["owner"]))
    return {"items": items, "total": len(items)}


@router.get("/stock-products")
def list_stock_products(
    q: str = "",
    active_only: bool = True,
    has_stock: bool = Query(False, description="仅显示有库存数量的货品"),
    owner: str = Query("", description="货主筛选：internal=自购；客户码=客供"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    limit: int = Query(0, ge=0, le=2000),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """货品库存：以仓账为主，产品主档补全；缺品名/规格时从 BOM 回填。按页聚合，避免全表进内存。"""
    ensure_master_defaults(db)
    kw = (q or "").strip()
    like = f"%{kw.lower()}%" if kw else ""
    own = _display_owner(owner) if (owner or "").strip() else ""
    own_aliases: set[str] = set()
    if own:
        from planning_service import stock_owner_aliases

        own_aliases = {a.upper() for a in (stock_owner_aliases(own) or [own])}
        own_aliases.add(own.upper())

    from master_data_service import exclude_line_side_stock_sql

    wh_q = db.query(WarehouseMaterial).filter(exclude_line_side_stock_sql(WarehouseMaterial.customer_id))
    if own == "internal":
        wh_q = wh_q.filter(func.lower(WarehouseMaterial.customer_id).in_(("internal", "kgw", "")))
    elif own:
        wh_q = wh_q.filter(func.upper(WarehouseMaterial.customer_id).in_(list(own_aliases)))
    if has_stock:
        wh_q = wh_q.filter(
            or_(WarehouseMaterial.qty != 0, WarehouseMaterial.locked_qty != 0)
        )
    if like:
        wh_q = wh_q.filter(
            or_(
                func.lower(WarehouseMaterial.material_code).like(like),
                func.lower(WarehouseMaterial.material_name).like(like),
                func.lower(WarehouseMaterial.spec).like(like),
            )
        )
    agg = (
        wh_q.with_entities(
            WarehouseMaterial.material_code.label("material_code"),
            func.sum(WarehouseMaterial.qty).label("stock_qty"),
            func.sum(WarehouseMaterial.locked_qty).label("locked_qty"),
            func.max(WarehouseMaterial.material_name).label("material_name"),
            func.max(WarehouseMaterial.spec).label("spec"),
            func.max(WarehouseMaterial.unit).label("unit"),
        ).group_by(WarehouseMaterial.material_code)
    )
    if has_stock:
        agg = agg.having(
            or_(
                func.sum(WarehouseMaterial.qty) != 0,
                func.sum(WarehouseMaterial.locked_qty) != 0,
            )
        )
    agg_sq = agg.subquery()
    total = int(db.query(func.count()).select_from(agg_sq).scalar() or 0)
    if total <= 0:
        return {"total": 0, "page": page, "page_size": page_size, "items": []}

    ordered = db.query(agg_sq).order_by(agg_sq.c.stock_qty.desc(), agg_sq.c.material_code.asc())
    if limit and limit > 0:
        page_rows = ordered.limit(limit).all()
        page = 1
        page_size = limit
    else:
        start = (page - 1) * page_size
        page_rows = ordered.offset(start).limit(page_size).all()

    codes = [(r.material_code or "").strip() for r in page_rows if (r.material_code or "").strip()]
    stock_map = _stock_owner_map(db, codes, include_zero=True)
    sp_by_code: dict[str, ErpStockProduct] = {}
    if codes:
        sp_q = db.query(ErpStockProduct).filter(ErpStockProduct.material_code.in_(codes))
        if active_only:
            sp_q = sp_q.filter(ErpStockProduct.is_active.is_(True))
        for r in sp_q.all():
            sp_by_code[(r.material_code or "").strip()] = r

    need_bom: list[str] = []
    for c in codes:
        sp = sp_by_code.get(c)
        info = stock_map.get(c) or {}
        name = ((sp.material_name if sp else "") or info.get("material_name") or "").strip()
        specv = ((sp.spec if sp else "") or info.get("spec") or "").strip()
        if not name or not specv:
            need_bom.append(c)
    bom_map = _bom_name_spec_map(db, need_bom) if need_bom else {}

    items: list[dict] = []
    for r in page_rows:
        c = (r.material_code or "").strip()
        if not c:
            continue
        sp = sp_by_code.get(c)
        info = stock_map.get(c) or {
            "stock_qty": float(r.stock_qty or 0),
            "locked_qty": float(r.locked_qty or 0),
            "owners": [],
            "material_name": r.material_name or "",
            "spec": r.spec or "",
            "unit": r.unit or "PCS",
        }
        owners = list(info.get("owners") or [])
        if own:
            owners = [o for o in owners if str(o.get("owner") or "").upper() in own_aliases]
            qty = sum(float(o.get("qty") or 0) for o in owners)
            lq = sum(float(o.get("locked_qty") or 0) for o in owners)
            if not owners:
                qty = float(r.stock_qty or 0)
                lq = float(r.locked_qty or 0)
                owners = [
                    {
                        "owner": own,
                        "owner_label": _owner_label(own, ""),
                        "qty": qty,
                        "locked_qty": lq,
                    }
                ]
        else:
            qty = float(info.get("stock_qty") or r.stock_qty or 0)
            lq = float(info.get("locked_qty") or r.locked_qty or 0)
        if has_stock and abs(qty) < 1e-12 and abs(lq) < 1e-12:
            continue
        bom = bom_map.get(c) or bom_map.get(c.lower()) or {}
        name = (
            ((sp.material_name if sp else "") or "").strip()
            or (info.get("material_name") or "").strip()
            or (r.material_name or "").strip()
            or (bom.get("material_name") or "").strip()
        )
        specv = (
            ((sp.spec if sp else "") or "").strip()
            or (info.get("spec") or "").strip()
            or (r.spec or "").strip()
            or (bom.get("spec") or "").strip()
        )
        unit = (
            ((sp.unit if sp else "") or "").strip()
            or (info.get("unit") or "").strip()
            or (r.unit or "").strip()
            or "PCS"
        )
        items.append(
            _sp_dict(
                sp,
                material_code=c,
                material_name=name,
                spec=specv,
                unit=unit,
                stock_qty=qty,
                locked_qty=lq,
                owners=owners,
            )
        )
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": items,
    }


@router.get("/stock-products/by-code")
def get_stock_product_by_code(
    code: str = Query(..., min_length=1, max_length=128),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    """录单：货品编号带出名称/规格；支持去前缀字母模糊（14062498→B14062498）。"""
    from master_data_service import resolve_stock_product_by_code

    hit, err = resolve_stock_product_by_code(db, code)
    if err and not hit:
        status = 400 if "多个" in err else 404
        raise HTTPException(status_code=status, detail=err)
    if not hit:
        raise HTTPException(status_code=404, detail=f"未找到货品编号：{(code or '').strip()}")
    return hit


@router.get("/stock-products/by-code/{code}/locks")
def list_stock_product_locks(
    code: str,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """料号当前锁料占用：锁料单 / 销售单 / 加工单 / 占用数。用于货品库存点「锁定」自查。"""
    from master_data_service import exclude_line_side_stock_sql, is_line_side_owner

    material_code = (code or "").strip()
    if not material_code:
        raise HTTPException(status_code=400, detail="缺少物料编码")

    stock_rows = (
        db.query(WarehouseMaterial)
        .filter(
            WarehouseMaterial.material_code == material_code,
            exclude_line_side_stock_sql(WarehouseMaterial.customer_id),
        )
        .all()
    )
    stock_qty = round(sum(float(r.qty or 0) for r in stock_rows), 4)
    locked_qty = round(
        sum(
            float(r.locked_qty or 0)
            for r in stock_rows
            if not is_line_side_owner(str(r.customer_id or ""))
        ),
        4,
    )

    lines = (
        db.query(SoMaterialLockLine, SoMaterialLock)
        .join(SoMaterialLock, SoMaterialLock.id == SoMaterialLockLine.lock_id)
        .filter(
            SoMaterialLockLine.material_code == material_code,
            SoMaterialLock.status == "posted",
        )
        .order_by(SoMaterialLockLine.qty.desc(), SoMaterialLock.id.desc())
        .all()
    )
    so_ids = sorted({int(lock.so_id or 0) for _, lock in lines if int(lock.so_id or 0) > 0})
    mos_by_so: dict[int, list[ProductionOrder]] = {}
    if so_ids:
        for mo in (
            db.query(ProductionOrder)
            .filter(
                ProductionOrder.source_so_id.in_(so_ids),
                ProductionOrder.status != "void",
            )
            .order_by(ProductionOrder.id.desc())
            .all()
        ):
            mos_by_so.setdefault(int(mo.source_so_id or 0), []).append(mo)

    items: list[dict] = []
    hold_sum = 0.0
    for ln, lock in lines:
        hold = round(float(ln.qty or 0), 4)
        if hold <= 1e-9:
            # 已释放占用的行不进「当前锁定」；备注里可能有 cleared_stale 痕迹
            continue
        hold_sum = round(hold_sum + hold, 4)
        sid = int(lock.so_id or 0)
        mos = mos_by_so.get(sid) or []
        mo_nos = [str(m.mo_no or "").strip() for m in mos if str(m.mo_no or "").strip()]
        items.append(
            {
                "lock_id": int(lock.id),
                "lock_no": lock.lock_no or "",
                "so_id": sid or None,
                "so_no": (lock.so_no or "").strip(),
                "mo_nos": mo_nos,
                "mo_no": mo_nos[0] if mo_nos else "",
                "owner": _display_owner(str(ln.owner or "")),
                "qty": hold,
                "process": (ln.process or "").strip(),
                "kit_status": (lock.kit_status or "").strip(),
                "kit_status_label": (lock.kit_status_label or "").strip(),
                "locked_by": (lock.locked_by or "").strip(),
                "locked_at": lock.locked_at.isoformat(sep=" ", timespec="seconds")
                if lock.locked_at
                else "",
                "remark": (ln.remark or "").strip(),
            }
        )

    orphan = round(max(0.0, locked_qty - hold_sum), 4)
    hint = ""
    if locked_qty <= 1e-9 and not items:
        hint = "当前无锁料占用（可用=结存）"
    elif orphan > 1e-9:
        hint = (
            f"库存锁定 {locked_qty:g} 与锁料单占用合计 {hold_sum:g} 不一致"
            f"（差额 {orphan:g}，疑似陈旧占用未释放）"
        )
    elif items:
        hint = f"锁定 {locked_qty:g} 已按锁料单拆到下列销售单/加工单"

    return {
        "material_code": material_code,
        "stock_qty": stock_qty,
        "locked_qty": locked_qty,
        "hold_qty": hold_sum,
        "orphan_locked_qty": orphan,
        "hint": hint,
        "total": len(items),
        "items": items,
    }


@router.get("/stock-products/by-code/{code}/issues")
def list_stock_product_issues(
    code: str,
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """物料领用记录（生产领料明细，含类型/货主/销售单/成品/操作人）。结存不含线边仓。"""
    from master_data_service import exclude_line_side_stock_sql, is_line_side_owner

    material_code = (code or "").strip()
    if not material_code:
        raise HTTPException(status_code=400, detail="缺少物料编码")
    stock = (
        db.query(WarehouseMaterial)
        .filter(
            WarehouseMaterial.material_code == material_code,
            exclude_line_side_stock_sql(WarehouseMaterial.customer_id),
        )
        .all()
    )
    stock_qty = round(sum(float(r.qty or 0) for r in stock), 4)
    omap: dict[str, dict] = {}
    for r in stock:
        if is_line_side_owner(str(r.customer_id or "")):
            continue
        qn = float(r.qty or 0)
        if abs(qn) < 1e-12:
            continue
        owner = _display_owner(str(r.customer_id or ""))
        prev = omap.get(owner) or {
            "owner": owner,
            "owner_label": _owner_label(owner, str(r.customer_name or "")),
            "qty": 0.0,
        }
        prev["qty"] = round(float(prev["qty"]) + qn, 4)
        omap[owner] = prev
    owners = sorted(omap.values(), key=lambda x: (0 if x["owner"] == "internal" else 1, x["owner"]))

    kind_label = {"issue": "领料", "supplement": "补料", "return": "退料"}
    status_label = {"draft": "草稿", "confirmed": "已确认", "void": "作废"}

    q = (
        db.query(ProdMaterialLine, ProdMaterialDoc)
        .join(ProdMaterialDoc, ProdMaterialDoc.id == ProdMaterialLine.doc_id)
        .filter(ProdMaterialLine.material_code == material_code)
        .order_by(ProdMaterialDoc.id.desc(), ProdMaterialLine.id.desc())
        .limit(limit)
    )
    rows = q.all()
    mo_ids = sorted({int(doc.mo_id) for _, doc in rows if doc.mo_id})
    mo_by: dict[int, ProductionOrder] = {}
    if mo_ids:
        for mo in db.query(ProductionOrder).filter(ProductionOrder.id.in_(mo_ids)).all():
            mo_by[int(mo.id)] = mo

    items = []
    for ln, doc in rows:
        mo = mo_by.get(int(doc.mo_id or 0))
        owner_raw = (mo.stock_owner if mo else "") or ""
        owner = _display_owner(str(owner_raw))
        owner_lab = _owner_label(owner, "") if owner else "—"
        kind = (doc.kind or "issue").strip()
        st = (doc.status or "").strip()
        items.append(
            {
                "doc_id": doc.id,
                "doc_no": doc.doc_no,
                "kind": kind,
                "kind_label": kind_label.get(kind, kind or "—"),
                "status": st,
                "status_label": status_label.get(st, st or "—"),
                "mo_id": doc.mo_id,
                "mo_no": doc.mo_no or (mo.mo_no if mo else "") or "",
                "so_no": (mo.source_so_no if mo else "") or "",
                "pcba_code": (mo.material_code if mo else "") or "",
                "pcba_name": (mo.material_name if mo else "") or "",
                "work_line": (getattr(mo, "work_line", None) or "") if mo else "",
                "work_line_smt": (getattr(mo, "work_line_smt", None) or "") if mo else "",
                "work_line_dip": (getattr(mo, "work_line_dip", None) or "") if mo else "",
                "stock_owner": owner,
                "stock_owner_label": owner_lab,
                "material_code": ln.material_code,
                "material_name": ln.material_name or "",
                "qty": float(ln.qty or 0),
                "unit": ln.unit or "PCS",
                "remark": ln.remark or "",
                "doc_remark": doc.remark or "",
                "created_by": doc.created_by or "",
                "confirmed_by": doc.confirmed_by or "",
                "created_at": doc.created_at.isoformat() if doc.created_at else "",
                "confirmed_at": doc.confirmed_at.isoformat() if doc.confirmed_at else "",
            }
        )
    return {
        "material_code": material_code,
        "stock_qty": stock_qty,
        "owners": owners,
        "total": len(items),
        "items": items,
    }


@router.post("/stock-products")
def create_stock_product(
    body: StockProductIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, 'info-goods', 'add')
    code = body.material_code.strip()
    if db.query(ErpStockProduct).filter(ErpStockProduct.material_code == code).first():
        raise HTTPException(status_code=400, detail="物料编码已存在")
    row = ErpStockProduct(
        material_code=code,
        material_name=(body.material_name or "").strip(),
        spec=(body.spec or "").strip(),
        unit=(body.unit or "PCS").strip(),
        category=(body.category or "").strip(),
        can_stock=body.can_stock,
        safety_qty=float(body.safety_qty or 0),
        supply_mode=_norm_supply_mode(body.supply_mode),
        make_mode=_norm_make_mode(body.make_mode),
        remark=(body.remark or "").strip(),
        is_active=body.is_active,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    info = _stock_owner_map(db, [row.material_code], include_zero=True).get(row.material_code) or {}
    return _sp_dict(
        row,
        stock_qty=float(info.get("stock_qty") or 0),
        locked_qty=float(info.get("locked_qty") or 0),
        owners=list(info.get("owners") or []),
    )


@router.put("/stock-products/{pid}")
def update_stock_product(
    pid: int,
    body: StockProductIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, 'info-goods', 'edit')
    row = db.query(ErpStockProduct).filter(ErpStockProduct.id == pid).first()
    if not row:
        raise HTTPException(status_code=404, detail="库存产品不存在")
    code = body.material_code.strip()
    clash = (
        db.query(ErpStockProduct)
        .filter(ErpStockProduct.material_code == code, ErpStockProduct.id != pid)
        .first()
    )
    if clash:
        raise HTTPException(status_code=400, detail="物料编码已存在")
    row.material_code = code
    row.material_name = (body.material_name or "").strip()
    row.spec = (body.spec or "").strip()
    row.unit = (body.unit or "PCS").strip()
    row.category = (body.category or "").strip()
    row.can_stock = body.can_stock
    row.safety_qty = float(body.safety_qty or 0)
    row.supply_mode = _norm_supply_mode(body.supply_mode)
    row.make_mode = _norm_make_mode(body.make_mode)
    row.remark = (body.remark or "").strip()
    row.is_active = body.is_active
    touch(row)
    db.commit()
    db.refresh(row)
    info = _stock_owner_map(db, [row.material_code], include_zero=True).get(row.material_code) or {}
    return _sp_dict(
        row,
        stock_qty=float(info.get("stock_qty") or 0),
        locked_qty=float(info.get("locked_qty") or 0),
        owners=list(info.get("owners") or []),
    )


@router.delete("/stock-products/{pid}")
def delete_stock_product(
    pid: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, 'info-goods', 'delete')
    row = db.query(ErpStockProduct).filter(ErpStockProduct.id == pid).first()
    if not row:
        raise HTTPException(status_code=404, detail="库存产品不存在")
    soft_deactivate(row)
    db.commit()
    return {"ok": True}


# —— 价格 ——


def _price_dict(row: ErpPriceItem) -> dict:
    return {
        "id": row.id,
        "price_type": row.price_type,
        "customer_id": row.customer_id,
        "material_code": row.material_code,
        "material_name": row.material_name or "",
        "unit_price": float(row.unit_price or 0),
        "currency": row.currency or "CNY",
        "effective_from": row.effective_from or "",
        "effective_to": row.effective_to or "",
        "remark": row.remark or "",
        "is_active": bool(row.is_active),
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


@router.get("/prices")
def list_prices(
    q: str = "",
    price_type: str = "",
    active_only: bool = True,
    limit: int = Query(200, ge=1, le=2000),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    query = db.query(ErpPriceItem)
    if active_only:
        query = query.filter(ErpPriceItem.is_active.is_(True))
    if price_type.strip():
        query = query.filter(ErpPriceItem.price_type == price_type.strip())
    if q.strip():
        like = f"%{q.strip().lower()}%"
        query = query.filter(
            or_(
                func.lower(ErpPriceItem.material_code).like(like),
                func.lower(ErpPriceItem.material_name).like(like),
            )
        )
    rows = query.order_by(ErpPriceItem.material_code).limit(limit).all()
    return {"total": len(rows), "items": [_price_dict(r) for r in rows]}


@router.post("/prices")
def create_price(
    body: PriceIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, 'info-goods', 'add')
    row = ErpPriceItem(
        price_type=(body.price_type or "standard").strip(),
        customer_id=body.customer_id,
        material_code=body.material_code.strip(),
        material_name=(body.material_name or "").strip(),
        unit_price=float(body.unit_price or 0),
        currency=(body.currency or "CNY").strip(),
        effective_from=(body.effective_from or "").strip(),
        effective_to=(body.effective_to or "").strip(),
        remark=(body.remark or "").strip(),
        is_active=body.is_active,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _price_dict(row)


@router.put("/prices/{pid}")
def update_price(
    pid: int,
    body: PriceIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, 'info-goods', 'edit')
    row = db.query(ErpPriceItem).filter(ErpPriceItem.id == pid).first()
    if not row:
        raise HTTPException(status_code=404, detail="价格记录不存在")
    row.price_type = (body.price_type or "standard").strip()
    row.customer_id = body.customer_id
    row.material_code = body.material_code.strip()
    row.material_name = (body.material_name or "").strip()
    row.unit_price = float(body.unit_price or 0)
    row.currency = (body.currency or "CNY").strip()
    row.effective_from = (body.effective_from or "").strip()
    row.effective_to = (body.effective_to or "").strip()
    row.remark = (body.remark or "").strip()
    row.is_active = body.is_active
    touch(row)
    db.commit()
    db.refresh(row)
    return _price_dict(row)


@router.delete("/prices/{pid}")
def delete_price(
    pid: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, 'info-goods', 'delete')
    row = db.query(ErpPriceItem).filter(ErpPriceItem.id == pid).first()
    if not row:
        raise HTTPException(status_code=404, detail="价格记录不存在")
    soft_deactivate(row)
    db.commit()
    return {"ok": True}


# —— 单据编号 ——


@router.get("/doc-numbers")
def get_doc_numbers(db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_system_auth)):
    rows = list_doc_number_rules(db)
    db.commit()
    return {
        "items": [
            {
                "doc_type": r.doc_type,
                "prefix": r.prefix,
                "name": r.name,
                "date_fmt": r.date_fmt,
                "seq_width": r.seq_width,
                "last_date": r.last_date,
                "last_seq": r.last_seq,
            }
            for r in rows
        ]
    }


@router.post("/doc-numbers/preview")
def preview_doc_number(
    body: DocPreviewIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, 'info-goods', 'edit')
    try:
        no = next_doc_number(db, body.doc_type.strip())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    return {"doc_type": body.doc_type, "doc_no": no, "generated_at": datetime.utcnow().isoformat()}


# —— MRS 线体 / 工序（与 SwiftMOM 清单对齐）——


@router.get("/prod-lines")
def api_prod_lines(
    type: str = Query("", alias="type"),
    q: str = Query(""),
    _: AuthPrincipal = Depends(require_system_auth),
):
    from mrs_master_service import (
        default_dip_line,
        default_smt_line,
        default_work_line,
        list_prod_lines,
    )

    items = list_prod_lines(type_code=type, q=q)
    return {
        "total": len(items),
        "default_work_line": default_work_line(),
        "default_work_line_smt": default_smt_line(),
        "default_work_line_dip": default_dip_line(),
        "items": items,
    }


@router.get("/process-routes")
def api_process_routes(
    type: str = Query("", alias="type"),
    q: str = Query(""),
    _: AuthPrincipal = Depends(require_system_auth),
):
    from mrs_master_service import list_process_routes

    items = list_process_routes(type_code=type, q=q)
    return {"total": len(items), "items": items}
