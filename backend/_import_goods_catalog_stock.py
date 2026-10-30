# -*- coding: utf-8 -*-
"""从桌面「商品库」Excel 导入仓库库存（期初结存）。

列：所属客户 / 货品编号 / 货品名称 / 规格 / 仓库 / 单位 / 库存量 / …
所属客户为空时，从仓库名推导客户码（如 A131物料仓 → A131）。
"""
from __future__ import annotations

import os
import re
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy.orm import Session

DEFAULT_PATH = Path(r"c:\Users\Administrator\Desktop\商品库(1).xlsx")


def _f(v) -> float:
    if v is None or v == "":
        return 0.0
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _s(v) -> str:
    if v is None:
        return ""
    return str(v).strip()


def derive_customer(cust: str, warehouse: str, material_code: str) -> str:
    c = (cust or "").strip()
    if c:
        return c.upper() if c[:1].isalpha() else c
    for src in (warehouse, material_code):
        m = re.match(r"^([A-Za-z]\d{2,4})", (src or "").strip())
        if m:
            return m.group(1).upper()
    return "UNKNOWN"


def parse_workbook(path: Path) -> list[dict]:
    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    header_idx = None
    for i, row in enumerate(rows):
        cells = [_s(c) for c in (row or ())]
        if "货品编号" in cells and "库存量" in cells:
            header_idx = i
            headers = cells
            break
    if header_idx is None:
        raise SystemExit("未找到表头（货品编号/库存量）")

    def col(*names: str) -> int | None:
        for n in names:
            if n in headers:
                return headers.index(n)
        return None

    i_cust = col("所属客户", "客户代码", "客户")
    i_code = col("货品编号", "物料编码", "物料编号")
    i_name = col("货品名称", "物料名称")
    i_spec = col("规格", "规格型号")
    i_wh = col("仓库")
    i_unit = col("单位")
    i_qty = col("库存量", "结存", "数量")
    i_remark = col("备注")
    if i_code is None or i_qty is None:
        raise SystemExit("表头缺少货品编号或库存量")

    out: list[dict] = []
    for raw in rows[header_idx + 1 :]:
        if not raw:
            continue
        code = _s(raw[i_code] if i_code < len(raw) else "")
        if not code or code in ("货品编号", "物料编码"):
            continue
        cust_raw = _s(raw[i_cust] if i_cust is not None and i_cust < len(raw) else "")
        wh = _s(raw[i_wh] if i_wh is not None and i_wh < len(raw) else "")
        qty = _f(raw[i_qty] if i_qty < len(raw) else 0)
        out.append(
            {
                "customer_id": derive_customer(cust_raw, wh, code),
                "material_code": code,
                "material_name": _s(raw[i_name] if i_name is not None and i_name < len(raw) else ""),
                "spec": _s(raw[i_spec] if i_spec is not None and i_spec < len(raw) else ""),
                "unit": _s(raw[i_unit] if i_unit is not None and i_unit < len(raw) else "") or "PCS",
                "warehouse": wh,
                "opening_qty": qty,
                "remark": _s(raw[i_remark] if i_remark is not None and i_remark < len(raw) else ""),
            }
        )
    return out


def aggregate(items: list[dict]) -> list[dict]:
    buckets: dict[tuple[str, str], dict] = {}
    for it in items:
        key = (it["customer_id"], it["material_code"])
        if key not in buckets:
            buckets[key] = {**it, "opening_qty": 0.0}
        b = buckets[key]
        b["opening_qty"] += float(it["opening_qty"] or 0)
        b["material_name"] = b.get("material_name") or it.get("material_name")
        b["spec"] = b.get("spec") or it.get("spec")
        b["unit"] = b.get("unit") or it.get("unit") or "PCS"
        b["remark"] = b.get("remark") or it.get("remark")
        b["warehouse"] = b.get("warehouse") or it.get("warehouse")
    return list(buckets.values())


def import_stock(db: Session, items: list[dict]) -> dict:
    from models import ErpCustomer, ErpStockProduct, WarehouseMaterial
    from warehouse_service import record_inbound

    cust_name: dict[str, str] = {}
    for r in db.query(ErpCustomer).all():
        code = (r.code or "").strip().upper()
        if code:
            cust_name[code] = (r.name or "").strip() or code

    created = 0
    updated = 0
    products_new = 0
    total_qty = 0.0
    by_cust: dict[str, int] = defaultdict(int)

    for it in items:
        cid = (it["customer_id"] or "").strip()
        code = (it["material_code"] or "").strip()
        if not cid or not code:
            continue
        cname = cust_name.get(cid.upper(), cid)
        qty = float(it["opening_qty"] or 0)
        total_qty += qty
        by_cust[cid] += 1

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
                qty=0,
                locked_qty=0,
            )
            db.add(row)
            created += 1
        else:
            updated += 1

        row.customer_name = cname
        row.material_name = it.get("material_name") or row.material_name
        row.spec = it.get("spec") or row.spec
        row.unit = it.get("unit") or row.unit or "PCS"
        remark = it.get("remark") or ""
        wh = it.get("warehouse") or ""
        if wh:
            remark = f"{remark} ·{wh}".strip(" ·") if remark else wh
        row.remark = (remark or row.remark or "")[:256]
        row.excel_count_qty = qty
        row.excel_synced_at = datetime.utcnow()
        row.updated_at = datetime.utcnow()
        db.flush()

        # record_inbound / record_outbound 只写流水，须先改结存（与 warehouse_excel.upsert_material 一致）
        old_qty = float(row.qty or 0)
        delta = round(qty - old_qty, 4)
        if abs(delta) > 1e-9:
            row.qty = qty
            row.updated_at = datetime.utcnow()
            db.flush()
            if delta > 0:
                record_inbound(
                    db,
                    row,
                    delta,
                    "excel_sync",
                    operator="商品库导入",
                    remark=f"商品库期初 · {cname}",
                    ref_no=f"GOODS-{cid}-{code[:24]}",
                )
            else:
                from warehouse_service import _append_ledger

                # 出库路径会再扣 qty，此处结存已对齐，只补负向流水
                _append_ledger(
                    db,
                    row,
                    "stock_out",
                    delta,
                    ref_no=f"GOODS-{cid}-{code[:24]}",
                    operator="商品库导入",
                    remark=f"商品库期初调减 · {cname}",
                )

        # 货品档案：有则更新名称规格，无则建
        prod = db.query(ErpStockProduct).filter(ErpStockProduct.material_code == code).first()
        if not prod:
            db.add(
                ErpStockProduct(
                    material_code=code,
                    material_name=(it.get("material_name") or "")[:256],
                    spec=(it.get("spec") or "")[:512],
                    unit=(it.get("unit") or "PCS")[:16],
                    can_stock=True,
                    is_active=True,
                    supply_mode="customer",
                    remark="商品库导入",
                )
            )
            products_new += 1
        else:
            if it.get("material_name"):
                prod.material_name = it["material_name"][:256]
            if it.get("spec"):
                prod.spec = it["spec"][:512]
            if it.get("unit"):
                prod.unit = it["unit"][:16]
            prod.updated_at = datetime.utcnow()

    db.commit()
    return {
        "rows": len(items),
        "created": created,
        "updated": updated,
        "products_new": products_new,
        "total_qty": round(total_qty, 4),
        "by_customer": dict(sorted(by_cust.items())),
    }


def main() -> None:
    if not (os.environ.get("DATABASE_URL") or "").strip():
        raise SystemExit("DATABASE_URL 未设置")
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_PATH
    if not path.is_file():
        raise SystemExit(f"文件不存在: {path}")

    from database import SessionLocal

    raw = parse_workbook(path)
    items = aggregate(raw)
    print(f"parsed={len(raw)} aggregated={len(items)} file={path}")

    db = SessionLocal()
    try:
        stats = import_stock(db, items)
        print("DONE", stats)
        from models import WarehouseMaterial

        n = db.query(WarehouseMaterial).count()
        print(f"warehouse_materials now={n}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
