# -*- coding: utf-8 -*-
"""从桌面「商品资料」Excel 导入货品/物料主数据（无库存量 → 结存不虚构）。

列：客户编号 / 货品编号 / 货品名称 / 规格
- 更新/新建 erp_stock_products
- 按客户×料号建 warehouse_materials（已存在则只更新名称规格，不改 qty）
"""
from __future__ import annotations

import os
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy.orm import Session

DEFAULT_PATH = Path(r"c:\Users\Administrator\Desktop\商品资料.xlsx")


def _s(v) -> str:
    if v is None:
        return ""
    return str(v).strip()


def parse_workbook(path: Path) -> list[dict]:
    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        raise SystemExit("空表")
    headers = [_s(c) for c in (rows[0] or ())]
    def col(*names: str) -> int | None:
        for n in names:
            if n in headers:
                return headers.index(n)
        return None

    i_cust = col("客户编号", "所属客户", "客户代码", "客户")
    i_code = col("货品编号", "物料编码", "物料编号")
    i_name = col("货品名称", "物料名称")
    i_spec = col("规格", "规格型号")
    if i_cust is None or i_code is None:
        raise SystemExit(f"表头缺少客户编号/货品编号: {headers}")

    out: list[dict] = []
    for raw in rows[1:]:
        if not raw:
            continue
        cust = _s(raw[i_cust] if i_cust < len(raw) else "")
        code = _s(raw[i_code] if i_code < len(raw) else "")
        if not cust or not code or code in ("货品编号", "物料编码"):
            continue
        out.append(
            {
                "customer_id": cust,
                "material_code": code,
                "material_name": _s(raw[i_name] if i_name is not None and i_name < len(raw) else ""),
                "spec": _s(raw[i_spec] if i_spec is not None and i_spec < len(raw) else ""),
            }
        )
    return out


def import_master(db: Session, items: list[dict]) -> dict:
    from models import ErpCustomer, ErpStockProduct, WarehouseMaterial

    cust_name: dict[str, str] = {}
    for r in db.query(ErpCustomer).all():
        code = (r.code or "").strip()
        if code:
            cust_name[code.upper()] = (r.name or "").strip() or code
            cust_name[code] = cust_name[code.upper()]

    wm_new = 0
    wm_upd = 0
    prod_new = 0
    prod_upd = 0
    by_cust: dict[str, int] = defaultdict(int)
    seen_prod: set[str] = set()

    for it in items:
        cid = (it["customer_id"] or "").strip()
        code = (it["material_code"] or "").strip()
        if not cid or not code:
            continue
        cname = cust_name.get(cid) or cust_name.get(cid.upper()) or cid
        by_cust[cid] += 1
        name = (it.get("material_name") or "")[:256]
        spec = (it.get("spec") or "")[:512]

        row = (
            db.query(WarehouseMaterial)
            .filter(
                WarehouseMaterial.customer_id == cid,
                WarehouseMaterial.material_code == code,
            )
            .first()
        )
        if not row:
            row = WarehouseMaterial(
                customer_id=cid,
                customer_name=cname,
                material_code=code,
                material_name=name,
                spec=spec,
                unit="PCS",
                qty=0,
                locked_qty=0,
                remark="商品资料导入",
            )
            db.add(row)
            wm_new += 1
        else:
            row.customer_name = cname
            if name:
                row.material_name = name
            if spec:
                row.spec = spec
            row.updated_at = datetime.utcnow()
            wm_upd += 1

        if code not in seen_prod:
            seen_prod.add(code)
            prod = db.query(ErpStockProduct).filter(ErpStockProduct.material_code == code).first()
            if not prod:
                db.add(
                    ErpStockProduct(
                        material_code=code,
                        material_name=name,
                        spec=spec,
                        unit="PCS",
                        can_stock=True,
                        is_active=True,
                        supply_mode="customer",
                        remark="商品资料导入",
                    )
                )
                prod_new += 1
            else:
                if name:
                    prod.material_name = name
                if spec:
                    prod.spec = spec
                prod.updated_at = datetime.utcnow()
                prod_upd += 1

    db.commit()
    return {
        "rows": len(items),
        "wm_new": wm_new,
        "wm_upd": wm_upd,
        "prod_new": prod_new,
        "prod_upd": prod_upd,
        "customers": len(by_cust),
        "by_customer": dict(sorted(by_cust.items())),
    }


def main() -> None:
    if not (os.environ.get("DATABASE_URL") or "").strip():
        raise SystemExit("DATABASE_URL 未设置")
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_PATH
    if not path.is_file():
        raise SystemExit(f"文件不存在: {path}")

    from database import SessionLocal
    from models import WarehouseMaterial, ErpStockProduct
    from sqlalchemy import func

    items = parse_workbook(path)
    print(f"parsed={len(items)} file={path}")

    db = SessionLocal()
    try:
        stats = import_master(db, items)
        print("DONE", {k: v for k, v in stats.items() if k != "by_customer"})
        print("by_customer", stats["by_customer"])
        wm_n = db.query(WarehouseMaterial).count()
        wm_qty = db.query(func.coalesce(func.sum(WarehouseMaterial.qty), 0)).scalar()
        prod_n = db.query(ErpStockProduct).count()
        zero = db.query(WarehouseMaterial).filter(WarehouseMaterial.qty == 0).count()
        print(f"warehouse_materials={wm_n} total_qty={wm_qty} zero_qty_rows={zero} products={prod_n}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
