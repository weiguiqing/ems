"""物料扫码入库：解析条码 → 料号/数量/条码号，并校验客户货主。"""
from __future__ import annotations

import re
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from engineering_service import normalize_code
from models import ErpStockProduct, StockInRecord, WarehouseMaterial
from warehouse_batch import _customer_display_name

# 料号:数量:批次 或 料号:数量（现场常见冒号分隔）
_COLON_QTY_LOT = re.compile(
    r"^(?P<code>[A-Za-z0-9._\-/]+)\s*:\s*(?P<qty>\d+(?:\.\d+)?)"
    r"(?:\s*:\s*(?P<lot>[A-Za-z0-9._\-/]+))?\s*$"
)
# 料号与数量分隔：料号|10  料号,10  料号;10  料号*10  料号x10  料号×10  料号=10
_SPLIT_QTY = re.compile(
    r"^(?P<code>.+?)(?:\s*[|,;*=xX×]\s*|\s+)(?P<qty>\d+(?:\.\d+)?)\s*$"
)
# 简易标签：P料号Q数量
_P_Q = re.compile(
    r"(?:^|[^A-Za-z0-9])P(?P<code>[A-Za-z0-9._\-/]+?)(?:Q(?P<qty>\d+(?:\.\d+)?))?(?:$|[^A-Za-z0-9.\-])",
    re.I,
)
_P_Q_END = re.compile(r"^P(?P<code>[A-Za-z0-9._\-/]+?)(?:Q(?P<qty>\d+(?:\.\d+)?))?$", re.I)


def parse_inbound_barcode_text(raw: str) -> dict[str, Any]:
    """纯文本解析，不查库。返回 material_code / qty / min_pack_no / lot_no / parse_mode。"""
    text = (raw or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="条码不能为空")
    if len(text) > 256:
        raise HTTPException(status_code=400, detail="条码过长")

    min_pack = text
    code = ""
    qty = 1.0
    lot = ""
    mode = "code_only"

    colon = _COLON_QTY_LOT.match(text)
    if colon:
        code = (colon.group("code") or "").strip()
        qty = float(colon.group("qty"))
        lot = (colon.group("lot") or "").strip()
        mode = "code_qty_lot" if lot else "code_qty"
    else:
        m = _SPLIT_QTY.match(text)
        if m:
            code = (m.group("code") or "").strip()
            qty = float(m.group("qty"))
            mode = "code_qty"
        else:
            pq = _P_Q_END.match(text) or _P_Q.search(text)
            if pq and (pq.group("code") or "").strip():
                code = (pq.group("code") or "").strip()
                if pq.group("qty"):
                    qty = float(pq.group("qty"))
                    mode = "label_pq"
                else:
                    mode = "label_p"
            else:
                code = text
                mode = "code_only"

    if not code:
        raise HTTPException(status_code=400, detail="无法从条码解析物料编码")
    if qty <= 0:
        raise HTTPException(status_code=400, detail="条码数量须大于 0")

    return {
        "material_code": code,
        "qty": round(qty, 4),
        "min_pack_no": min_pack,
        "lot_no": lot,
        "parse_mode": mode,
    }


def _one_edit_away(a: str, b: str) -> bool:
    """是否仅差 1 个字符（插/删/改）——扫枪漏读一位时常见。"""
    a = (a or "").strip().upper()
    b = (b or "").strip().upper()
    if not a or not b or a == b:
        return False
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la > lb:
        a, b = b, a
        la, lb = lb, la
    # a 较短或等长
    if la == lb:
        return sum(1 for x, y in zip(a, b) if x != y) == 1
    # 插入 1 位：b 比 a 长 1
    i = j = 0
    skipped = 0
    while i < la and j < lb:
        if a[i] == b[j]:
            i += 1
            j += 1
        else:
            skipped += 1
            if skipped > 1:
                return False
            j += 1
    return True


def _bom_profile_for_code(db: Session, material_code: str) -> dict[str, str]:
    """档案没有时，从 BOM 行带出品名/规格（同料号取最新一条有名称的）。"""
    from models import BomLine

    code = (material_code or "").strip()
    if not code:
        return {"material_code": "", "material_name": "", "spec": "", "match_hint": ""}
    hit = (
        db.query(BomLine)
        .filter(
            BomLine.is_active.is_(True),
            func.lower(BomLine.material_code) == code.lower(),
        )
        .order_by(BomLine.id.desc())
        .first()
    )
    if hit:
        return {
            "material_code": (hit.material_code or code).strip() or code,
            "material_name": (hit.material_name or "").strip(),
            "spec": (hit.spec or "").strip(),
            "match_hint": "",
        }

    # 精确没有：扫枪常漏 1 位（如 A2040249 → A22040249），仅当唯一相近料号时纠正
    prefix = code[:2]
    if len(code) >= 4 and prefix:
        lo = max(1, len(code) - 1)
        hi = len(code) + 1
        cands = (
            db.query(BomLine.material_code, BomLine.material_name, BomLine.spec)
            .filter(
                BomLine.is_active.is_(True),
                BomLine.material_code.isnot(None),
                BomLine.material_code != "",
                func.length(BomLine.material_code).between(lo, hi),
                BomLine.material_code.ilike(f"{prefix}%"),
            )
            .order_by(BomLine.id.desc())
            .limit(800)
            .all()
        )
        near: dict[str, tuple[str, str]] = {}
        for mc, mn, sp in cands:
            mcode = (mc or "").strip()
            if not mcode or mcode.upper() == code.upper():
                continue
            if not _one_edit_away(code, mcode):
                continue
            if mcode not in near and ((mn or "").strip() or (sp or "").strip()):
                near[mcode] = ((mn or "").strip(), (sp or "").strip())
        if len(near) == 1:
            mcode, (mn, sp) = next(iter(near.items()))
            return {
                "material_code": mcode,
                "material_name": mn,
                "spec": sp,
                "match_hint": f"扫入 {code} 在 BOM 无精确匹配，已按相近料号 {mcode} 带出",
            }
    return {"material_code": code, "material_name": "", "spec": "", "match_hint": ""}


def _profile_for_code(db: Session, customer_id: str, material_code: str) -> dict[str, str]:
    """品名/规格：客户仓物料 → 库存产品档案 → BOM 行（含差 1 位纠正）。"""
    from planning_service import resolve_stock_owner_code, stock_owner_aliases

    scanned = (material_code or "").strip()
    code = scanned
    name = ""
    spec = ""
    match_hint = ""
    cid = resolve_stock_owner_code(customer_id) or (customer_id or "").strip()
    owners = stock_owner_aliases(cid) if cid else []
    if owners:
        mat = (
            db.query(WarehouseMaterial)
            .filter(
                WarehouseMaterial.customer_id.in_(owners),
                WarehouseMaterial.material_code == code,
            )
            .first()
        )
        if not mat:
            norm = normalize_code(code)
            for row in (
                db.query(WarehouseMaterial)
                .filter(WarehouseMaterial.customer_id.in_(owners))
                .limit(3000)
                .all()
            ):
                if normalize_code(row.material_code) == norm:
                    mat = row
                    break
        if mat:
            name = (mat.material_name or "").strip()
            spec = (mat.spec or "").strip()
            code = mat.material_code or code
    if not name or not spec:
        hit = (
            db.query(ErpStockProduct)
            .filter(func.lower(ErpStockProduct.material_code) == code.lower())
            .first()
        )
        if hit:
            code = hit.material_code or code
            name = name or (hit.material_name or "").strip()
            spec = spec or (hit.spec or "").strip()
    if not name or not spec:
        bom = _bom_profile_for_code(db, scanned)
        if bom.get("material_name") or bom.get("spec"):
            code = bom.get("material_code") or code
            name = name or bom.get("material_name") or ""
            spec = spec or bom.get("spec") or ""
            match_hint = bom.get("match_hint") or ""
    return {
        "material_code": code,
        "material_name": name,
        "spec": spec,
        "match_hint": match_hint,
        "scanned_code": scanned,
    }


def _pack_already_used(db: Session, min_pack_no: str, *, exclude_receipt: str = "") -> Optional[StockInRecord]:
    pack = (min_pack_no or "").strip()
    if not pack:
        return None
    q = (
        db.query(StockInRecord)
        .filter(
            StockInRecord.min_pack_no == pack,
            StockInRecord.status.in_(("pending", "approved")),
        )
        .order_by(StockInRecord.id.desc())
    )
    row = q.first()
    if not row:
        return None
    if exclude_receipt and (row.receipt_no or "") == exclude_receipt:
        return None
    return row


def resolve_inbound_scan(
    db: Session,
    *,
    customer_id: str,
    barcode: str,
    default_qty: Optional[float] = None,
    receipt_no: str = "",
) -> dict:
    """
    选客户后扫码解析。
    - 必须有客户（货主）
    - 条码整串记入 min_pack_no（条码号）
    - 支持「料号」「料号:数量」「料号:数量:批次」「料号|数量」「P料号…Q数量」
    """
    from planning_service import resolve_stock_owner_code

    owner = resolve_stock_owner_code(customer_id)
    if not owner:
        raise HTTPException(status_code=400, detail="请先选择客户")

    parsed = parse_inbound_barcode_text(barcode)
    if default_qty is not None and parsed["parse_mode"] == "code_only":
        dq = float(default_qty)
        if dq > 0:
            parsed["qty"] = round(dq, 4)

    dup = _pack_already_used(db, parsed["min_pack_no"], exclude_receipt=(receipt_no or "").strip())
    if dup and parsed["parse_mode"] != "code_only":
        # 带数量的包装条码一般唯一；纯料号条码允许重复扫叠数量
        raise HTTPException(
            status_code=400,
            detail=f"条码已在单据 {dup.receipt_no} 使用过（{dup.material_code}）",
        )

    # 若整串曾作为条码号入库，优先沿用历史料号（包装码重扫提示已在上方拦截）
    hist = (
        db.query(StockInRecord)
        .filter(StockInRecord.min_pack_no == parsed["min_pack_no"])
        .order_by(StockInRecord.id.desc())
        .first()
    )
    if hist and (hist.material_code or "").strip() and parsed["parse_mode"] == "code_only":
        # 历史把包装码当条码号：用历史料号，数量仍用本次 default/1
        parsed["material_code"] = hist.material_code.strip()

    profile = _profile_for_code(db, owner, parsed["material_code"])
    lot = (parsed.get("lot_no") or "").strip()
    remark = f"批次:{lot}" if lot else ""
    return {
        "customer_id": owner,
        "customer_name": _customer_display_name(db, owner) or owner,
        "material_code": profile["material_code"],
        "material_name": profile["material_name"],
        "spec": profile["spec"],
        "qty": parsed["qty"],
        "min_pack_no": parsed["min_pack_no"],
        "lot_no": lot,
        "remark": remark,
        "parse_mode": parsed["parse_mode"],
        "known_material": bool(profile["material_name"] or profile["spec"]),
        "match_hint": profile.get("match_hint") or "",
        "scanned_code": profile.get("scanned_code") or parsed["material_code"],
    }
