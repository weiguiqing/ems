"""流程图对齐：工程 BOM 主数据（销售订单绑定 / MRP 展开），不依赖 SRM 客户目录。"""
from __future__ import annotations

import re
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session

from models import BomLine, BomModel, ErpSalesOrder, ErpSalesOrderLine, ErpStockProduct


def _now() -> datetime:
    return datetime.utcnow()


def _touch(row: Any) -> None:
    row.updated_at = _now()


def ensure_stock_products_from_bom(db: Session, bom: BomModel, lines: list[dict] | list[BomLine]) -> int:
    """BOM 导入/保存时，补齐货品档案（默认 MC=采购、PC=自制），便于后续判定。"""
    created = 0
    codes: list[tuple[str, str, str]] = []
    # 成品
    if bom.model_code:
        codes.append((bom.model_code, bom.model_name or bom.model_code, bom.model_spec or ""))
    for raw in lines or []:
        if isinstance(raw, BomLine):
            code = (raw.material_code or "").strip()
            name = (raw.material_name or "").strip()
            spec = (raw.spec or "").strip()
        else:
            code = (raw.get("material_code") or "").strip()
            name = (raw.get("material_name") or "").strip()
            spec = (raw.get("spec") or "").strip()
        if code:
            codes.append((code, name or code, spec))
    seen: set[str] = set()
    for code, name, spec in codes:
        if code in seen:
            continue
        seen.add(code)
        existed = db.query(ErpStockProduct).filter(ErpStockProduct.material_code == code).first()
        if existed:
            continue
        db.add(
            ErpStockProduct(
                material_code=code,
                material_name=name,
                spec=spec,
                unit="PCS",
                category="",
                can_stock=True,
                safety_qty=0,
                supply_mode="purchase",
                make_mode="make",
                remark="BOM自动建档",
                is_active=True,
            )
        )
        created += 1
    if created:
        db.flush()
    return created


def list_boms(
    db: Session, *, q: str = "", active_only: bool = True, bom_kind: str = "", limit: int = 200
) -> list[BomModel]:
    from sqlalchemy import and_, case

    query = db.query(BomModel)
    if active_only:
        query = query.filter(BomModel.is_active.is_(True))
    kind = (bom_kind or "").strip().lower()
    if kind in ("board", "assembly"):
        query = query.filter(BomModel.bom_kind == kind)
    kw = (q or "").strip()
    if kw:
        like = f"%{kw}%"
        so_ids = [
            r[0]
            for r in (
                db.query(ErpSalesOrderLine.bom_model_id)
                .join(ErpSalesOrder, ErpSalesOrder.id == ErpSalesOrderLine.so_id)
                .filter(
                    (ErpSalesOrder.so_no.ilike(like))
                    | (ErpSalesOrder.customer_name.ilike(like))
                    | (ErpSalesOrder.customer_code.ilike(like))
                    | (ErpSalesOrder.external_po_no.ilike(like))
                    | (ErpSalesOrderLine.material_code.ilike(like))
                    | (ErpSalesOrderLine.bom_no.ilike(like))
                )
                .filter(ErpSalesOrderLine.bom_model_id.isnot(None))
                .distinct()
                .limit(2000)
                .all()
            )
            if r[0]
        ]
        # PCBA 在制单号 / 成品编码 → BOM
        try:
            from models import SrmOrder

            for bom_id, goods_no in (
                db.query(SrmOrder.bom_model_id, SrmOrder.product_goods_no)
                .filter(SrmOrder.purchase_no.ilike(like))
                .limit(2000)
                .all()
            ):
                if bom_id:
                    so_ids.append(int(bom_id))
                g = (goods_no or "").strip()
                if g:
                    for bid, in (
                        db.query(BomModel.id).filter(BomModel.model_code == g).limit(20).all()
                    ):
                        so_ids.append(int(bid))
        except Exception:
            pass
        cond = (
            (BomModel.model_code.ilike(like))
            | (BomModel.model_name.ilike(like))
            | (BomModel.customer_name.ilike(like))
            | (BomModel.purchase_no.ilike(like))
            | (BomModel.ref_so_nos.ilike(like))
        )
        if so_ids:
            cond = cond | (BomModel.id.in_(list(dict.fromkeys(so_ids))))
        query = query.filter(cond)
    # 有客户/订单关联的排前面，避免最新同步的空 BOM 把有数据的挤出首页
    has_link = case(
        (
            and_(
                BomModel.customer_name.isnot(None),
                BomModel.customer_name != "",
                BomModel.customer_name != "库管王",
            ),
            0,
        ),
        (
            and_(BomModel.ref_so_nos.isnot(None), BomModel.ref_so_nos != ""),
            0,
        ),
        else_=1,
    )
    return query.order_by(has_link, BomModel.id.desc()).limit(limit).all()


def _fake_customer(name: str, cid: str = "") -> bool:
    n = (name or "").strip()
    c = (cid or "").strip().lower()
    return (not n) or n in ("库管王", "kgw") or c == "kgw"


def order_refs_for_boms(db: Session, bom_ids: list[int]) -> dict[int, dict[str, str]]:
    """按 BOM 汇总关联销售单：订单号、客户、成品编码。"""
    if not bom_ids:
        return {}
    rows = (
        db.query(
            ErpSalesOrderLine.bom_model_id,
            ErpSalesOrder.so_no,
            ErpSalesOrder.customer_name,
            ErpSalesOrder.customer_code,
            ErpSalesOrder.external_po_no,
            ErpSalesOrderLine.material_code,
            ErpSalesOrderLine.bom_no,
        )
        .join(ErpSalesOrder, ErpSalesOrder.id == ErpSalesOrderLine.so_id)
        .filter(ErpSalesOrderLine.bom_model_id.in_(bom_ids))
        .order_by(ErpSalesOrder.id.desc())
        .all()
    )
    unbound = (
        db.query(BomModel.id, BomModel.model_code, BomModel.purchase_no)
        .filter(BomModel.id.in_(bom_ids))
        .all()
    )
    code_to_ids: dict[str, list[int]] = {}
    pn_to_ids: dict[str, list[int]] = {}
    for bid, code, pn in unbound:
        if code:
            code_to_ids.setdefault(str(code).strip(), []).append(int(bid))
        if pn:
            pn_to_ids.setdefault(str(pn).strip(), []).append(int(bid))

    extra: list = []
    if code_to_ids or pn_to_ids:
        from sqlalchemy import or_

        filters = []
        if code_to_ids:
            filters.append(ErpSalesOrderLine.material_code.in_(list(code_to_ids.keys())))
        if pn_to_ids:
            filters.append(ErpSalesOrderLine.bom_no.in_(list(pn_to_ids.keys())))
        if filters:
            extra = (
                db.query(
                    ErpSalesOrderLine.bom_model_id,
                    ErpSalesOrder.so_no,
                    ErpSalesOrder.customer_name,
                    ErpSalesOrder.customer_code,
                    ErpSalesOrder.external_po_no,
                    ErpSalesOrderLine.material_code,
                    ErpSalesOrderLine.bom_no,
                )
                .join(ErpSalesOrder, ErpSalesOrder.id == ErpSalesOrderLine.so_id)
                .filter(or_(*filters))
                .order_by(ErpSalesOrder.id.desc())
                .limit(5000)
                .all()
            )

    out: dict[int, dict[str, list[str]]] = {
        bid: {"so_nos": [], "customers": [], "product_codes": [], "po_nos": [], "pcba_nos": []}
        for bid in bom_ids
    }

    def _push(bid: int, so_no: str, cust: str, code: str, po: str) -> None:
        bucket = out.get(bid)
        if not bucket:
            return
        if so_no and so_no not in bucket["so_nos"]:
            bucket["so_nos"].append(so_no)
        if cust and cust not in ("库管王", "kgw") and cust not in bucket["customers"]:
            bucket["customers"].append(cust)
        if code and code not in bucket["product_codes"]:
            bucket["product_codes"].append(code)
        if po and po not in bucket["po_nos"]:
            bucket["po_nos"].append(po)

    for bom_id, so_no, cname, ccode, po, mat, _bom_no in rows:
        if not bom_id:
            continue
        cust = (cname or ccode or "").strip()
        _push(int(bom_id), (so_no or "").strip(), cust, (mat or "").strip(), (po or "").strip())

    for bom_id, so_no, cname, ccode, po, mat, bom_no in extra:
        cust = (cname or ccode or "").strip()
        so = (so_no or "").strip()
        mat_s = (mat or "").strip()
        bom_s = (bom_no or "").strip()
        targets: list[int] = []
        if mat_s and mat_s in code_to_ids:
            targets.extend(code_to_ids[mat_s])
        if bom_s and bom_s in pn_to_ids:
            targets.extend(pn_to_ids[bom_s])
        for bid in dict.fromkeys(targets):
            if bom_id and int(bom_id) == bid:
                continue
            _push(bid, so, cust, mat_s, (po or "").strip())

    # PCBA 在制单（SrmOrder）：按 bom_model_id 或成品编码反查采购单号
    try:
        from models import SrmOrder
        from sqlalchemy import or_

        srm_filters = [SrmOrder.bom_model_id.in_(bom_ids)]
        if code_to_ids:
            srm_filters.append(SrmOrder.product_goods_no.in_(list(code_to_ids.keys())))
        srm_rows = (
            db.query(SrmOrder.bom_model_id, SrmOrder.purchase_no, SrmOrder.product_goods_no, SrmOrder.customer_name)
            .filter(or_(*srm_filters))
            .order_by(SrmOrder.id.desc())
            .limit(5000)
            .all()
        )
        for bom_id, purchase_no, goods_no, cname in srm_rows:
            pn = (purchase_no or "").strip()
            if not pn:
                continue
            targets: list[int] = []
            if bom_id and int(bom_id) in out:
                targets.append(int(bom_id))
            g = (goods_no or "").strip()
            if g and g in code_to_ids:
                targets.extend(code_to_ids[g])
            cust = (cname or "").strip()
            for bid in dict.fromkeys(targets):
                bucket = out.get(bid)
                if not bucket:
                    continue
                if pn not in bucket["pcba_nos"]:
                    bucket["pcba_nos"].append(pn)
                # 销售单为空时，PCBA 单号也填到 so_nos 展示位（菜单已称 PCBA 订单）
                if pn not in bucket["so_nos"]:
                    bucket["so_nos"].append(pn)
                if cust and cust not in ("库管王", "kgw") and cust not in bucket["customers"]:
                    bucket["customers"].append(cust)
    except Exception:
        pass

    flat: dict[int, dict[str, str]] = {}
    for bid, bucket in out.items():
        # PCBA订单号：优先销售单 so_no，其次 SRM purchase_no（已并入 so_nos）
        pcba = bucket["pcba_nos"][:]
        for so in bucket["so_nos"]:
            if so not in pcba:
                pcba.append(so)
        flat[bid] = {
            "so_nos": " / ".join(bucket["so_nos"][:6]),
            "pcba_order_nos": " / ".join(pcba[:6]),
            "customer_name": " / ".join(bucket["customers"][:4]),
            "product_codes": " / ".join(bucket["product_codes"][:4]),
            "external_po_nos": " / ".join(bucket["po_nos"][:4]),
        }
    return flat


def enrich_bom_dicts(db: Session, items: list[dict]) -> list[dict]:
    """把销售单 / PCBA 在制单上的订单号、客户回填到 BOM 列表字典。"""
    ids = [int(i["id"]) for i in items if i.get("id") is not None]
    refs = order_refs_for_boms(db, ids)
    for item in items:
        ref = refs.get(int(item["id"]), {})
        so_nos = ref.get("so_nos") or ""
        pcba_nos = ref.get("pcba_order_nos") or so_nos
        ord_cust = ref.get("customer_name") or ""
        if so_nos:
            item["so_nos"] = so_nos
        else:
            item["so_nos"] = item.get("so_nos") or ""
        item["pcba_order_nos"] = pcba_nos or item.get("pcba_order_nos") or item.get("so_nos") or ""
        item["external_po_nos"] = ref.get("external_po_nos") or item.get("external_po_nos") or ""
        item["order_product_codes"] = ref.get("product_codes") or ""
        if _fake_customer(item.get("customer_name") or "", item.get("customer_id") or ""):
            if ord_cust:
                item["customer_name"] = ord_cust
        elif not (item.get("customer_name") or "").strip() and ord_cust:
            item["customer_name"] = ord_cust
    return items


def get_bom(db: Session, bom_id: int) -> tuple[BomModel, list[BomLine]]:
    bom = db.query(BomModel).filter(BomModel.id == bom_id).first()
    if not bom:
        raise ValueError("BOM 不存在")
    lines = (
        db.query(BomLine)
        .filter(BomLine.bom_model_id == bom_id, BomLine.is_active.is_(True))
        .order_by(BomLine.sort_order, BomLine.id)
        .all()
    )
    return bom, lines


def create_bom(db: Session, data: dict, *, user: str = "") -> BomModel:
    model_code = (data.get("model_code") or "").strip()
    if not model_code:
        raise ValueError("成品料号必填")
    bom = BomModel(
        internal_code=(data.get("internal_code") or "ERP").strip().upper() or "ERP",
        customer_id=(data.get("customer_id") or "internal").strip() or "internal",
        customer_name=(data.get("customer_name") or "").strip(),
        model_code=model_code,
        purchase_no=(data.get("purchase_no") or "").strip(),
        bom_kind=(data.get("bom_kind") or "board").strip() or "board",
        model_name=(data.get("model_name") or "").strip() or model_code,
        model_spec=(data.get("model_spec") or "").strip() or None,
        folder_name=(data.get("folder_name") or "").strip() or None,
        source_file=(data.get("source_file") or "").strip() or None,
        remark=(data.get("remark") or "").strip() or None,
        line_count=0,
        content_hash="",
        is_active=True,
        eng_review_status="approved",
        eng_reviewed_by=user or None,
        eng_reviewed_at=_now() if user else None,
        updated_at=_now(),
    )
    db.add(bom)
    db.flush()
    lines = data.get("lines") or []
    if lines:
        _replace_lines(db, bom, lines)
    ensure_stock_products_from_bom(db, bom, lines or [])
    return bom


def update_bom(db: Session, bom_id: int, data: dict, *, user: str = "") -> BomModel:
    bom, _ = get_bom(db, bom_id)
    for field in (
        "customer_id",
        "customer_name",
        "model_code",
        "model_name",
        "model_spec",
        "purchase_no",
        "bom_kind",
        "remark",
        "internal_code",
        "folder_name",
        "source_file",
    ):
        if field in data and data[field] is not None:
            val = data[field]
            if field in (
                "customer_id",
                "customer_name",
                "model_code",
                "model_name",
                "model_spec",
                "purchase_no",
                "bom_kind",
                "remark",
                "internal_code",
                "folder_name",
                "source_file",
            ):
                val = str(val).strip()
            if field == "internal_code":
                val = val.upper() or "ERP"
            if field == "model_code" and not val:
                raise ValueError("成品料号必填")
            setattr(bom, field, val or (None if field in ("model_spec", "remark", "folder_name", "source_file") else val))
    if "is_active" in data:
        bom.is_active = bool(data["is_active"])
    if "lines" in data:
        _replace_lines(db, bom, data.get("lines") or [])
    _touch(bom)
    db.flush()
    if "lines" in data:
        ensure_stock_products_from_bom(db, bom, data.get("lines") or [])
    return bom


def _replace_lines(db: Session, bom: BomModel, lines: list[dict]) -> None:
    db.query(BomLine).filter(BomLine.bom_model_id == bom.id).delete(synchronize_session=False)
    count = 0
    for i, raw in enumerate(lines):
        code = (raw.get("material_code") or "").strip()
        if not code:
            continue
        qty = float(raw.get("qty_per") or 0)
        if qty <= 0:
            continue
        db.add(
            BomLine(
                bom_model_id=bom.id,
                seq=str(raw.get("seq") or i + 1),
                material_code=code,
                material_name=(raw.get("material_name") or "").strip() or None,
                spec=(raw.get("spec") or "").strip() or None,
                unit=(raw.get("unit") or "PCS").strip() or "PCS",
                qty_per=qty,
                position=(raw.get("position") or "").strip() or None,
                process=(raw.get("process") or "").strip() or None,
                remark=(raw.get("remark") or "").strip() or None,
                sort_order=int(raw.get("sort_order") or i),
                is_active=True,
                source="erp",
            )
        )
        count += 1
    bom.line_count = count
    _touch(bom)
    db.flush()


def deactivate_bom(db: Session, bom_id: int) -> BomModel:
    bom, _ = get_bom(db, bom_id)
    bom.is_active = False
    _touch(bom)
    db.flush()
    return bom


def delete_bom(db: Session, bom_id: int) -> dict:
    """物理删除 BOM 头及明细，并解除销售订单行绑定。"""
    bom = db.query(BomModel).filter(BomModel.id == bom_id).first()
    if not bom:
        raise ValueError("BOM 不存在")
    code = bom.model_code or ""
    pn = bom.purchase_no or ""

    try:
        from models import EngReviewInbox, ErpSalesOrderLine

        db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.bom_model_id == bom_id).update(
            {ErpSalesOrderLine.bom_model_id: None},
            synchronize_session=False,
        )
        db.query(EngReviewInbox).filter(EngReviewInbox.bom_model_id == bom_id).delete(synchronize_session=False)
    except Exception:
        pass

    db.query(BomLine).filter(BomLine.bom_model_id == bom_id).delete(synchronize_session=False)
    db.delete(bom)
    db.flush()
    return {"status": "success", "id": bom_id, "model_code": code, "purchase_no": pn}


def _normalize_bom_kind(raw: str) -> str:
    v = (raw or "").strip().lower()
    if v in ("assembly", "组装", "组装bom", "成品", "finished"):
        return "assembly"
    if v in ("board", "单板", "单板bom", "pcba"):
        return "board"
    raise ValueError("请选择 BOM 类型：单板 BOM 或 组装 BOM")


def _kind_order_category(kind: str) -> str:
    return "finished" if kind == "assembly" else "board"


def _kind_label(kind: str) -> str:
    return "组装 BOM" if kind == "assembly" else "单板 BOM"


def _customer_map_key(name: str) -> str:
    return (name or "").strip() or "*"


def load_bom_column_map(db: Session, customer_name: str, header_sig: str) -> dict[str, str]:
    from models import BomImportMap

    sig = (header_sig or "").strip()
    if not sig:
        return {}
    keys = [_customer_map_key(customer_name)]
    if keys[0] != "*":
        keys.append("*")
    for key in keys:
        row = (
            db.query(BomImportMap)
            .filter(BomImportMap.customer_key == key, BomImportMap.header_sig == sig)
            .order_by(BomImportMap.id.desc())
            .first()
        )
        if not row:
            continue
        try:
            data = json.loads(row.mapping_json or "{}")
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("code") and data.get("qty"):
            return {k: str(v) for k, v in data.items() if v}
    return {}


def save_bom_column_map(db: Session, customer_name: str, header_sig: str, mapping_names: dict[str, str]) -> None:
    from models import BomImportMap

    sig = (header_sig or "").strip()
    names = {k: v for k, v in (mapping_names or {}).items() if v}
    if not sig or not names.get("code") or not names.get("qty"):
        return
    key = _customer_map_key(customer_name)
    row = (
        db.query(BomImportMap)
        .filter(BomImportMap.customer_key == key, BomImportMap.header_sig == sig)
        .first()
    )
    payload = json.dumps(names, ensure_ascii=False)
    if row:
        row.mapping_json = payload
        row.updated_at = _now()
    else:
        db.add(
            BomImportMap(
                customer_key=key,
                header_sig=sig,
                mapping_json=payload,
                updated_at=_now(),
            )
        )
    db.flush()


def _lines_from_smart(result: dict):
    class _Ln:
        def __init__(self, raw: dict, i: int):
            self.seq = raw.get("seq") or str(i + 1)
            self.material_code = raw.get("material_code") or ""
            self.material_name = raw.get("material_name") or ""
            self.spec = raw.get("spec") or ""
            self.unit = raw.get("unit") or "PCS"
            self.qty_per = float(raw.get("qty_per") or 0)
            self.position = raw.get("position") or ""
            self.process = ""
            self.remark = raw.get("remark") or ""
            self.sort_order = i

    class _Parsed:
        def __init__(self):
            self.model_code = result.get("model_code") or ""
            self.model_name = result.get("model_name") or ""
            self.model_spec = ""
            self.folder_name = ""
            self.lines = [_Ln(raw, i) for i, raw in enumerate(result.get("lines") or [])]

    return _Parsed()


def preview_bom_import(
    db: Session,
    content: bytes,
    filename: str,
    *,
    customer_name: str = "",
    column_map: str = "",
) -> dict:
    import tempfile

    from bom_smart_import import apply_index_mapping, detect_material_table, public_preview

    if not content:
        raise ValueError("文件为空")
    safe_name = Path(filename or "bom.xlsx").name
    suffix = Path(safe_name).suffix or ".xlsx"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)
    try:
        manual = {}
        if (column_map or "").strip():
            try:
                manual = json.loads(column_map)
            except json.JSONDecodeError as exc:
                raise ValueError("列对应格式不正确") from exc
        if isinstance(manual, dict) and manual.get("mapping"):
            detected = apply_index_mapping(
                tmp_path,
                str(manual.get("sheet") or ""),
                int(manual.get("header_index") or 0),
                int(manual.get("header_span") or 1),
                {k: int(v) for k, v in (manual.get("mapping") or {}).items() if v is not None and str(v) != ""},
            )
            detected["mapping_source"] = "manual"
        else:
            detected = detect_material_table(tmp_path)
            if detected.get("found"):
                saved = load_bom_column_map(db, customer_name, detected.get("header_sig") or "")
                if saved:
                    detected = detect_material_table(tmp_path, saved)
                    detected["mapping_source"] = "saved"
            # 智能识别失败时回退旧景立/客户解析器，预览与正式导入一致
            if not detected.get("found"):
                try:
                    from bom_excel import parse_bom_workbook

                    parsed = parse_bom_workbook(tmp_path, "ERP")
                    lines = [
                        {
                            "seq": getattr(ln, "seq", "") or str(i + 1),
                            "material_code": getattr(ln, "material_code", "") or "",
                            "material_name": getattr(ln, "material_name", "") or "",
                            "spec": getattr(ln, "spec", "") or "",
                            "unit": getattr(ln, "unit", "") or "PCS",
                            "qty_per": float(getattr(ln, "qty_per", 0) or 0),
                            "position": getattr(ln, "position", "") or "",
                            "remark": getattr(ln, "remark", "") or "",
                        }
                        for i, ln in enumerate(getattr(parsed, "lines", []) or [])
                        if (getattr(ln, "material_code", "") or "") and float(getattr(ln, "qty_per", 0) or 0) > 0
                    ]
                    if lines:
                        detected = {
                            "found": True,
                            "sheet": "",
                            "header_index": 0,
                            "header_span": 1,
                            "columns": [
                                {"index": 0, "name": "物料编码"},
                                {"index": 1, "name": "物料名称"},
                                {"index": 2, "name": "规格"},
                                {"index": 3, "name": "用量"},
                                {"index": 4, "name": "位号"},
                            ],
                            "mapping": {"code": 0, "name": 1, "spec": 2, "qty": 3, "position": 4},
                            "mapping_source": "legacy",
                            "header_sig": "",
                            "line_count": len(lines),
                            "preview": lines[:12],
                            "lines": lines,
                            "model_code": getattr(parsed, "model_code", "") or "",
                            "model_name": getattr(parsed, "model_name", "") or "",
                            "customer_name": "",
                            "need_template": False,
                            "allow_manual": False,
                        }
                except Exception:
                    pass
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
    out = public_preview(detected)
    out["filename"] = safe_name
    return out


def _code_from_filename(filename: str) -> str:
    """从文件名提取成品料号：03.02.0606 / 40001-00114 / B12345…"""
    stem = Path(filename or "").stem
    # 去掉常见版本尾巴再取首段料号
    head = re.split(r"[-_\s]+V\d", stem, maxsplit=1, flags=re.I)[0].strip()
    patterns = (
        r"(\d{2}\.\d{2}\.\d{4,})",  # 03.02.0606
        r"(\d{4,}-\d{3,})",  # 40001-00114
        r"(B\d{5,})",
        r"(\d{8,})",
    )
    for pat in patterns:
        m = re.search(pat, head, re.I) or re.search(pat, stem, re.I)
        if m:
            return m.group(1).strip()
    return ""


def _norm_mat(code: str) -> str:
    try:
        from engineering_service import normalize_code

        return normalize_code(code)
    except Exception:
        return (code or "").strip().upper()


def bom_evidence_codes(bom: BomModel | None, *, extra_filename: str = "") -> set[str]:
    """BOM 可引用的成品料号证据：机型号 + 编号头 + 文件名/目录。"""
    out: set[str] = set()
    if not bom and not extra_filename:
        return out
    blobs = [
        getattr(bom, "model_code", None) or "",
        getattr(bom, "purchase_no", None) or "",
        getattr(bom, "folder_name", None) or "",
        getattr(bom, "source_file", None) or "",
        extra_filename or "",
    ]
    for blob in blobs:
        text = str(blob or "")
        if not text:
            continue
        n = _norm_mat(text)
        if n:
            out.add(n)
        # purchase_no 去版本：03.02.0447-V2.0 → 03.02.0447
        head = re.split(r"[-_\s]+V\d", text, maxsplit=1, flags=re.I)[0].strip()
        hn = _norm_mat(head)
        if hn:
            out.add(hn)
        fc = _code_from_filename(text if "/" in text or "\\" in text or "." in Path(text).suffix else f"{text}.xls")
        # 上面对无后缀文本也试：直接跑提取
        for raw in (text, head, fc, _code_from_filename(text)):
            nn = _norm_mat(raw)
            if nn:
                out.add(nn)
        for pat in (r"\d{2}\.\d{2}\.\d{4,}", r"\d{4,}-\d{3,}", r"B\d{5,}"):
            for m in re.finditer(pat, text, re.I):
                nn = _norm_mat(m.group(0))
                if nn:
                    out.add(nn)
    return {c for c in out if c}


def _material_known(db: Session, code: str) -> bool:
    c = (code or "").strip()
    if not c:
        return False
    if db.query(ErpStockProduct.id).filter(ErpStockProduct.material_code == c).limit(1).first():
        return True
    return bool(
        db.query(ErpSalesOrderLine.id)
        .filter(ErpSalesOrderLine.material_code == c)
        .limit(1)
        .first()
    )


def _resolve_import_model_code(
    db: Session,
    *,
    explicit: str,
    excel_code: str,
    filename: str,
) -> tuple[str, str]:
    """导入定机型号：人工 > 文件名（与 Excel 不一致时优先）> Excel。

    返回 (model_code, note)。
    """
    exp = (explicit or "").strip()
    if exp:
        return exp, ""
    file_code = _code_from_filename(filename)
    excel = (excel_code or "").strip()
    if file_code and excel and _norm_mat(file_code) != _norm_mat(excel):
        # 文件名与表头不一致：文件名优先（尤其能对上货品/订单时）
        if _material_known(db, file_code) or not _material_known(db, excel):
            return file_code, f"Excel机型为{excel}，已按文件名记{file_code}"
        return file_code, f"Excel机型为{excel}，已按文件名记{file_code}"
    code = excel or file_code
    return code, ""


def _customer_from_so_or_material(db: Session, *, so_id: int | None, material_code: str, customer_name: str) -> tuple[str, str]:
    """推断 BOM 客户：指定销售单 > 同料号在制单 > 名称原样。"""
    if so_id:
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == int(so_id)).first()
        if so:
            cid = (so.customer_code or "").strip() or (so.customer_id or "").strip()
            # ems:A037 → A037
            if ":" in cid:
                cid = cid.split(":", 1)[-1].strip()
            return (cid or "internal"), (so.customer_name or customer_name or "").strip()
    code = (material_code or "").strip()
    if code:
        row = (
            db.query(ErpSalesOrder.customer_code, ErpSalesOrder.customer_name, ErpSalesOrder.customer_id)
            .join(ErpSalesOrderLine, ErpSalesOrderLine.so_id == ErpSalesOrder.id)
            .filter(
                ErpSalesOrder.status.notin_(("void", "closed", "done")),
                ErpSalesOrderLine.material_code == code,
            )
            .order_by(ErpSalesOrder.id.desc())
            .first()
        )
        if row:
            cid = (row[0] or "").strip() or (row[2] or "").strip()
            if ":" in cid:
                cid = cid.split(":", 1)[-1].strip()
            return (cid or "internal"), (row[1] or customer_name or "").strip()
    return "internal", (customer_name or "").strip()


def rebind_unbound_so_lines_for_bom(db: Session, bom: BomModel, *, so_id: int | None = None) -> list:
    """后补/导入后：按机型号或文件名证据，自动绑未绑定的销售行。"""
    from sales_service import bind_sales_line_bom

    if not bom or not bom.id:
        return []
    evidence = bom_evidence_codes(bom)
    if not evidence:
        return []
    q = (
        db.query(ErpSalesOrder, ErpSalesOrderLine)
        .join(ErpSalesOrderLine, ErpSalesOrderLine.so_id == ErpSalesOrder.id)
        .filter(
            ErpSalesOrder.status.notin_(("void", "closed", "done")),
            ErpSalesOrderLine.bom_model_id.is_(None),
        )
    )
    if so_id:
        q = q.filter(ErpSalesOrder.id == int(so_id))
    bound_orders: dict[int, ErpSalesOrder] = {}
    for so, ln in q.order_by(ErpSalesOrder.id.desc(), ErpSalesOrderLine.id.asc()).limit(2000).all():
        mat = _norm_mat(ln.material_code or "")
        if not mat or mat not in evidence:
            continue
        # 有料号/文件名证据即绑（后补场景优先把订单挂上；客户不一致也不挡）
        try:
            bind_sales_line_bom(db, int(so.id), int(ln.id), int(bom.id))
            ln.bom_no = (bom.purchase_no or bom.model_code or "").strip()
            bound_orders[int(so.id)] = so
        except Exception:
            continue
    return list(bound_orders.values())


def _bind_bom_to_category_orders(db: Session, bom: BomModel, kind: str, so_id: int | None) -> list:
    """按人选的类型，只挂到对应订单模块。指定了销售单就只挂这一张。"""
    from sales_service import bind_sales_line_bom

    category = _kind_order_category(kind)
    module = "成品订单" if kind == "assembly" else "单板订单"
    code = (bom.model_code or "").strip()
    evidence = bom_evidence_codes(bom)
    if so_id:
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == int(so_id)).first()
        if not so:
            raise ValueError("销售订单不存在")
        got = (so.order_category or "board").strip() or "board"
        if got != category:
            raise ValueError(f"{_kind_label(kind)} 只能分配到{module}，当前选择的是其他类型订单")
        orders = [so]
    else:
        # 先精确料号，再证据码
        codes = sorted({code} | {c for c in evidence if c})
        orders = (
            db.query(ErpSalesOrder)
            .join(ErpSalesOrderLine, ErpSalesOrderLine.so_id == ErpSalesOrder.id)
            .filter(
                ErpSalesOrder.order_category == category,
                ErpSalesOrder.status.notin_(("void", "closed", "done")),
                ErpSalesOrderLine.material_code.in_(codes) if codes else False,
            )
            .distinct()
            .all()
        )
    bound_orders = []
    for so in orders:
        lines = (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.so_id == so.id)
            .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
            .all()
        )
        targets = [
            ln
            for ln in lines
            if _norm_mat(ln.material_code or "") in evidence
            or (ln.material_code or "").strip().lower() == code.lower()
        ]
        if so_id and not targets:
            targets = [ln for ln in lines if not (ln.bom_model_id or 0)] or (lines[:1] if lines else [])
        n = 0
        for ln in targets:
            try:
                bind_sales_line_bom(db, so.id, ln.id, bom.id)
                ln.bom_no = (bom.purchase_no or bom.model_code or "").strip()
                n += 1
            except Exception:
                continue
        if n:
            bound_orders.append(so)
    # 再扫一遍未绑行（含草稿待工程）
    extra = rebind_unbound_so_lines_for_bom(db, bom, so_id=so_id)
    for so in extra:
        if so not in bound_orders:
            bound_orders.append(so)
    return bound_orders


def import_bom_from_excel(
    db: Session,
    content: bytes,
    filename: str,
    *,
    purchase_no: str = "",
    model_code: str = "",
    model_name: str = "",
    customer_name: str = "",
    so_id: int | None = None,
    bom_kind: str = "",
    column_map: str = "",
    user: str = "",
) -> dict:
    """上传 Excel 导入工程 BOM。类型由人选择，再分配到单板订单或成品订单。"""
    import tempfile
    from pathlib import Path

    from bom_excel import parse_bom_workbook
    from bom_smart_import import apply_index_mapping, detect_material_table, mapping_names

    kind = _normalize_bom_kind(bom_kind)
    if not content:
        raise ValueError("文件为空")
    safe_name = Path(filename or "bom.xlsx").name
    if not safe_name.lower().endswith((".xlsx", ".xlsm", ".xls")):
        raise ValueError("请上传 Excel 文件（.xlsx / .xls）")

    suffix = Path(safe_name).suffix or ".xlsx"
    smart_meta: dict | None = None
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)
    try:
        manual = {}
        if (column_map or "").strip():
            try:
                manual = json.loads(column_map)
            except json.JSONDecodeError as exc:
                raise ValueError("列对应格式不正确") from exc
        if isinstance(manual, dict) and manual.get("mapping"):
            smart_meta = apply_index_mapping(
                tmp_path,
                str(manual.get("sheet") or ""),
                int(manual.get("header_index") or 0),
                int(manual.get("header_span") or 1),
                {k: int(v) for k, v in (manual.get("mapping") or {}).items() if v is not None and str(v) != ""},
            )
            if not smart_meta.get("lines"):
                raise ValueError("按当前列对应没有读到物料明细，请改物料编码或用量列")
            parsed = _lines_from_smart(smart_meta)
        else:
            saved = {}
            detected = detect_material_table(tmp_path)
            if detected.get("found"):
                saved = load_bom_column_map(db, customer_name, detected.get("header_sig") or "")
                if saved:
                    detected = detect_material_table(tmp_path, saved)
            if detected.get("found") and detected.get("lines"):
                smart_meta = detected
                parsed = _lines_from_smart(detected)
            else:
                try:
                    parsed = parse_bom_workbook(tmp_path, "ERP")
                except ValueError as exc:
                    raise ValueError(
                        "这份文件里没有可识别的物料表。请下载模板，按模板列填写后再导入"
                    ) from exc
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass

    code, code_note = _resolve_import_model_code(
        db,
        explicit=(model_code or "").strip(),
        excel_code=(parsed.model_code or "").strip(),
        filename=safe_name,
    )
    if not code:
        raise ValueError("未解析到成品料号，请在表单填写成品编码")
    name = (model_name or "").strip() or (parsed.model_name or "").strip() or code

    folder_meta: dict[str, str] = {}
    for part in (parsed.folder_name or "").split("|"):
        if ":" in part:
            k, v = part.split(":", 1)
            folder_meta[k.strip()] = v.strip()
    version = folder_meta.get("版本", "")
    product_model = folder_meta.get("产品型号", "") or (parsed.model_spec or "")

    pn = (purchase_no or "").strip()
    if not pn:
        pn = folder_meta.get("文件编号", "").strip()
    # 文件名带版本时默认写成 BOM 编号：03.02.0606-V4.0
    if not pn:
        stem = Path(safe_name).stem.strip()
        mver = re.match(r"^(.+?[-_\s]V[\w.]+)", stem, re.I)
        if mver and _code_from_filename(safe_name):
            pn = re.sub(r"\s+", "", mver.group(1)).strip(" -_")
    cust_name = (customer_name or "").strip()
    if not cust_name:
        cust_name = folder_meta.get("客户", "").strip()

    if so_id and not pn:
        so_row = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == int(so_id)).first()
        if so_row:
            pn = (so_row.so_no or "").strip()
            if not cust_name:
                cust_name = (so_row.customer_name or "").strip()

    cust_id, cust_name2 = _customer_from_so_or_material(
        db, so_id=so_id, material_code=code, customer_name=cust_name
    )
    if cust_name2:
        cust_name = cust_name2

    lines = [
        {
            "seq": ln.seq or str(i + 1),
            "material_code": ln.material_code,
            "material_name": ln.material_name or "",
            "spec": ln.spec or "",
            "unit": ln.unit or "PCS",
            "qty_per": float(ln.qty_per or 0),
            "position": ln.position or "",
            "process": ln.process or "",
            "remark": ln.remark or "",
            "sort_order": int(ln.sort_order or i),
        }
        for i, ln in enumerate(parsed.lines)
    ]
    if not lines:
        raise ValueError("未解析到物料明细。请在预览里核对编码和用量列，或下载模板填写后再导入")

    remark_parts = [f"类型:{_kind_label(kind)}", f"Excel导入:{safe_name}"]
    if version:
        remark_parts.append(f"版本:{version}")
    if product_model and product_model != (parsed.model_spec or ""):
        remark_parts.append(f"产品型号:{product_model}")
    if code_note:
        remark_parts.append(code_note)

    existed = None
    if pn:
        existed = (
            db.query(BomModel)
            .filter(
                BomModel.model_code == code,
                BomModel.purchase_no == pn,
                BomModel.is_active.is_(True),
            )
            .order_by(BomModel.id.desc())
            .first()
        )
    data = {
        "internal_code": "ERP",
        "customer_id": cust_id or "internal",
        "customer_name": cust_name,
        "model_code": code,
        "model_name": name,
        "model_spec": (parsed.model_spec or product_model or "").strip(),
        "purchase_no": pn,
        "bom_kind": kind,
        "folder_name": (parsed.folder_name or "").strip() or None,
        "source_file": safe_name,
        "remark": "|".join(remark_parts)[:256],
        "lines": lines,
    }
    if existed:
        bom = update_bom(db, existed.id, data, user=user)
        action = "更新"
    else:
        bom = create_bom(db, data, user=user)
        action = "新增"

    bound_orders = _bind_bom_to_category_orders(db, bom, kind, so_id)
    if smart_meta and smart_meta.get("header_sig"):
        from bom_smart_import import mapping_names as _map_names

        names = _map_names(smart_meta.get("columns") or [], smart_meta.get("mapping") or {})
        save_bom_column_map(db, cust_name, smart_meta.get("header_sig") or "", names)
    module = "成品订单" if kind == "assembly" else "单板订单"
    so_text = "、".join(s.so_no for s in bound_orders if s.so_no)
    if so_text:
        assign = f"，已分配到{module} {so_text}"
    else:
        assign = f"，已归入{module}。该模块里还没有成品编码 {code} 的订单，打开订单后可按编码选用"
    note_bit = f"；{code_note}" if code_note else ""
    return {
        "status": "success",
        "action": action,
        "message": f"{action} {_kind_label(kind)} {bom.model_code}"
        + (f"（编号 {bom.purchase_no}）" if bom.purchase_no else "")
        + f"，共 {bom.line_count} 行"
        + assign
        + note_bit,
        "bom_model_id": bom.id,
        "model_code": bom.model_code,
        "model_name": bom.model_name or "",
        "purchase_no": bom.purchase_no or "",
        "bom_kind": kind,
        "lines": int(bom.line_count or 0),
        "bound_so_lines": len(bound_orders),
        "so_id": bound_orders[0].id if len(bound_orders) == 1 else (int(so_id) if so_id else None),
        "so_no": so_text,
        "code_note": code_note,
    }


def bom_to_dict(bom: BomModel, lines: Optional[list[BomLine]] = None) -> dict:
    folder_meta: dict[str, str] = {}
    for part in (bom.folder_name or "").split("|"):
        if ":" in part:
            k, v = part.split(":", 1)
            folder_meta[k.strip()] = v.strip()
    remark_meta: dict[str, str] = {}
    for part in (bom.remark or "").split("|"):
        if ":" in part:
            k, v = part.split(":", 1)
            remark_meta[k.strip()] = v.strip()
    version = folder_meta.get("版本") or remark_meta.get("版本") or ""
    # 版本号展示：B14061299-V00
    version_label = ""
    if version:
        ver = version if version.upper().startswith("V") else f"V{version}"
        version_label = f"{bom.model_code}-{ver}"
    elif bom.purchase_no:
        version_label = bom.purchase_no

    customer_name = (bom.customer_name or "").strip()
    # 同步源标记不是客户
    if customer_name in ("库管王", "kgw") or (
        (bom.customer_id or "").strip().lower() == "kgw" and customer_name in ("", "库管王", "kgw")
    ):
        if customer_name in ("库管王", "kgw"):
            customer_name = ""

    out = {
        "id": bom.id,
        "internal_code": bom.internal_code,
        "customer_id": bom.customer_id,
        "customer_name": customer_name,
        "model_code": bom.model_code,
        "model_name": bom.model_name or "",
        "model_spec": bom.model_spec or "",
        "purchase_no": bom.purchase_no or "",
        "so_nos": (getattr(bom, "ref_so_nos", None) or "").strip(),
        "pcba_order_nos": (getattr(bom, "ref_so_nos", None) or "").strip(),
        "bom_kind": (getattr(bom, "bom_kind", None) or "board"),
        "folder_name": bom.folder_name or "",
        "source_file": bom.source_file or "",
        "version": version,
        "version_label": version_label,
        "owner": remark_meta.get("负责人", "") or "",
        "daily_output": remark_meta.get("日产量", "") or "",
        "attachment_name": remark_meta.get("附件", "") or bom.source_file or "",
        "product_model": folder_meta.get("产品型号", "") or bom.model_spec or "",
        "line_count": bom.line_count,
        "is_active": bool(bom.is_active),
        "is_default": True,
        "eng_review_status": bom.eng_review_status,
        "remark": bom.remark or "",
        "updated_at": bom.updated_at.isoformat() if bom.updated_at else "",
    }
    if lines is not None:
        out["lines"] = [
            {
                "id": ln.id,
                "seq": ln.seq or "",
                "material_code": ln.material_code,
                "material_name": ln.material_name or "",
                "category": ln.process or "",  # 兼容旧前端：与 process 同值（工序 SMT/DIP/ASSY/N/A）
                "spec": ln.spec or "",
                "unit": ln.unit or "PCS",
                "qty_per": float(ln.qty_per or 0),
                "position": ln.position or "",
                "process": ln.process or "",
                "remark": ln.remark or "",
                "sort_order": ln.sort_order,
            }
            for ln in lines
        ]
    return out
