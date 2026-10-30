"""库管王生产计划 / 生产领料 → EMS ProductionPlan / ProdMaterialDoc。"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from kuguanwang_client import KuguanwangClient
from models import (
    BomModel,
    ErpSalesOrder,
    ErpSalesOrderLine,
    FgReceipt,
    ProdMaterialDoc,
    ProdMaterialLine,
    ProductionOrder,
    ProductionPlan,
    ProductionPlanLine,
)

logger = logging.getLogger(__name__)

KGW_BY = "kgw_import"


def _now() -> datetime:
    return datetime.utcnow()


def _s(v: Any, limit: int = 0) -> str:
    t = "" if v is None else str(v).strip()
    if limit and len(t) > limit:
        return t[:limit]
    return t


def _f(v: Any, default: float = 0.0) -> float:
    try:
        if v is None or v == "":
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def _date(v: Any) -> str:
    t = _s(v)
    if not t:
        return ""
    if "T" in t:
        return t.split("T", 1)[0][:16]
    return t[:16]


def _map_status(status_id: Any, is_closed: Any = False) -> str:
    if is_closed:
        return "closed"
    sid = int(status_id or 0)
    if sid == 1:
        return "draft"
    if sid in (2, 3, 4):
        return "confirmed"
    if sid == 8:
        return "released"
    return "confirmed"


def _resolve_bom_id(db: Session, bom_no: str, goods_serial: str) -> Optional[int]:
    if bom_no:
        row = db.query(BomModel).filter(BomModel.purchase_no == bom_no).first()
        if row:
            return row.id
        row = db.query(BomModel).filter(BomModel.folder_name == bom_no).first()
        if row:
            return row.id
    if goods_serial:
        row = (
            db.query(BomModel)
            .filter(BomModel.model_code == goods_serial, BomModel.is_active.is_(True))
            .order_by(BomModel.id.desc())
            .first()
        )
        if row:
            return row.id
    return None


def _replace_plan_lines(db: Session, plan_id: int, details: list[dict]) -> int:
    db.query(ProductionPlanLine).filter(ProductionPlanLine.plan_id == plan_id).delete()
    n = 0
    for i, raw in enumerate(details or []):
        code = _s(raw.get("goodsSerial") or raw.get("goodsName"), 128)
        if not code:
            continue
        bom_no = _s(raw.get("bomNo"))
        db.add(
            ProductionPlanLine(
                plan_id=plan_id,
                sort_order=i + 1,
                material_code=code,
                material_name=_s(raw.get("goodsName"), 256),
                qty=_f(raw.get("number") or raw.get("unitCodeNumber")),
                unit=_s(raw.get("unit") or raw.get("unitCode") or "PCS", 16) or "PCS",
                due_date=_date(raw.get("deliveryDate")),
                bom_model_id=_resolve_bom_id(db, bom_no, code),
                source_type="kgw",
                source_no=_s(raw.get("id"), 64),
                remark=_s(
                    " / ".join(
                        x
                        for x in [
                            f"bom={bom_no}" if bom_no else "",
                            _s(raw.get("whName")),
                            _s(raw.get("notes")),
                            f"已产{_f(raw.get('productNumber'))}" if raw.get("productNumber") else "",
                        ]
                        if x
                    ),
                    256,
                ),
            )
        )
        n += 1
    return n


def sync_produce_plans(
    db: Session,
    client: Optional[KuguanwangClient] = None,
    *,
    page_size: int = 50,
    max_pages: int = 0,
    start_page: int = 1,
    with_details: bool = True,
    commit_every: int = 20,
) -> dict[str, int]:
    client = client or KuguanwangClient()
    if not client.token:
        raise RuntimeError("缺少库管王 Token")

    created = updated = fetched = line_count = skipped = 0
    for raw in client.iter_produce_plans(page_size=page_size, max_pages=max_pages, start_page=start_page):
        fetched += 1
        plan_no = _s(raw.get("serialNo"), 32)
        if not plan_no:
            skipped += 1
            continue

        detail = raw
        details = raw.get("producePlanDetail") if isinstance(raw.get("producePlanDetail"), list) else None
        if with_details and raw.get("id") and not details:
            try:
                detail = client.get_produce_plan_model(int(raw["id"])) or raw
                details = detail.get("producePlanDetail") if isinstance(detail.get("producePlanDetail"), list) else []
            except Exception as e:
                logger.warning("GetModel 失败 producePlan id=%s: %s", raw.get("id"), e)
                details = []

        row = db.query(ProductionPlan).filter(ProductionPlan.plan_no == plan_no).first()
        if not row:
            row = ProductionPlan(plan_no=plan_no, created_at=_now(), created_by=KGW_BY)
            db.add(row)
            created += 1
        else:
            updated += 1

        row.status = _map_status(detail.get("statusId"), detail.get("isClosed"))
        row.remark = _s(
            " / ".join(
                x
                for x in [
                    "kgw_import",
                    _s(detail.get("notes")),
                    _s(detail.get("statusName")),
                    f"交期{_date(detail.get('deliveryDate'))}" if detail.get("deliveryDate") else "",
                    f"kgw_id={detail.get('id') or raw.get('id')}",
                    _s(detail.get("operatorName")),
                ]
                if x
            ),
            512,
        )
        row.updated_at = _now()
        db.flush()

        if with_details:
            line_count += _replace_plan_lines(db, row.id, details or [])

        if commit_every and fetched % commit_every == 0:
            db.commit()
            logger.info(
                "生产计划同步进度: fetched=%s created=%s updated=%s lines=%s",
                fetched,
                created,
                updated,
                line_count,
            )

    db.flush()
    return {
        "fetched": fetched,
        "created": created,
        "updated": updated,
        "lines": line_count,
        "skipped": skipped,
        "start_page": start_page,
    }


def _replace_pick_lines(db: Session, doc_id: int, details: list[dict]) -> int:
    db.query(ProdMaterialLine).filter(ProdMaterialLine.doc_id == doc_id).delete()
    n = 0
    for raw in details or []:
        code = _s(raw.get("matGoodsSerial") or raw.get("matGoodsName"), 128)
        if not code:
            continue
        qty = _f(raw.get("matNumber") or raw.get("matUnitCodeNumber"))
        db.add(
            ProdMaterialLine(
                doc_id=doc_id,
                material_code=code,
                material_name=_s(raw.get("matGoodsName"), 256),
                qty=qty,
                unit=_s(raw.get("matUnit") or raw.get("matUnitCode") or "PCS", 16) or "PCS",
                remark=_s(
                    " / ".join(
                        x
                        for x in [
                            f"成品={_s(raw.get('proGoodsSerial'))}" if raw.get("proGoodsSerial") else "",
                            f"源单={_s(raw.get('sourceSerial'))}" if raw.get("sourceSerial") else "",
                            f"仓={_s(raw.get('matWhName'))}" if raw.get("matWhName") else "",
                            _s(raw.get("notes")),
                        ]
                        if x
                    ),
                    256,
                ),
            )
        )
        n += 1
    return n


def sync_produce_picks(
    db: Session,
    client: Optional[KuguanwangClient] = None,
    *,
    page_size: int = 50,
    max_pages: int = 0,
    start_page: int = 1,
    with_details: bool = True,
    commit_every: int = 20,
) -> dict[str, int]:
    """生产领料 → ProdMaterialDoc(kind=issue)。mo_id=0 表示尚未挂 EMS 生产单。"""
    client = client or KuguanwangClient()
    if not client.token:
        raise RuntimeError("缺少库管王 Token")

    created = updated = fetched = line_count = skipped = 0
    for raw in client.iter_produce_picks(page_size=page_size, max_pages=max_pages, start_page=start_page):
        fetched += 1
        doc_no = _s(raw.get("serialNo"), 32)
        if not doc_no:
            skipped += 1
            continue

        detail = raw
        details = raw.get("producePickDetail") if isinstance(raw.get("producePickDetail"), list) else None
        if with_details and raw.get("id") and not details:
            try:
                detail = client.get_produce_pick_model(int(raw["id"])) or raw
                details = detail.get("producePickDetail") if isinstance(detail.get("producePickDetail"), list) else []
            except Exception as e:
                logger.warning("GetModel 失败 producePick id=%s: %s", raw.get("id"), e)
                details = []

        # 从明细取首条加工单号作关联展示
        mo_no = ""
        if details:
            mo_no = _s(details[0].get("sourceSerial") or details[0].get("listSerial"), 32)

        row = db.query(ProdMaterialDoc).filter(ProdMaterialDoc.doc_no == doc_no).first()
        if not row:
            row = ProdMaterialDoc(
                doc_no=doc_no,
                kind="issue",
                mo_id=0,
                created_at=_now(),
                created_by=KGW_BY,
            )
            db.add(row)
            created += 1
        else:
            updated += 1

        row.kind = "issue"
        row.mo_id = 0
        row.mo_no = mo_no
        row.status = _map_status(detail.get("statusId"))
        if row.status == "released":
            row.status = "confirmed"
        row.remark = _s(
            " / ".join(
                x
                for x in [
                    "kgw_import",
                    _s(detail.get("notes")),
                    _s(detail.get("statusName")),
                    _s(detail.get("operatorName") or detail.get("busUserName")),
                    f"kgw_id={detail.get('id') or raw.get('id')}",
                ]
                if x
            ),
            512,
        )
        row.updated_at = _now()
        if row.status == "confirmed" and not row.confirmed_at:
            row.confirmed_by = KGW_BY
            row.confirmed_at = _now()
        db.flush()

        if with_details:
            line_count += _replace_pick_lines(db, row.id, details or [])

        if commit_every and fetched % commit_every == 0:
            db.commit()
            logger.info(
                "生产领料同步进度: fetched=%s created=%s updated=%s lines=%s",
                fetched,
                created,
                updated,
                line_count,
            )

    db.flush()
    return {
        "fetched": fetched,
        "created": created,
        "updated": updated,
        "lines": line_count,
        "skipped": skipped,
        "start_page": start_page,
    }


def _map_mo_status(status_id: Any, is_closed: Any = False) -> str:
    if is_closed:
        return "closed"
    sid = int(status_id or 0)
    if sid == 1:
        return "draft"
    if sid in (2, 3, 4):
        return "released"
    if sid == 8:
        return "in_process"
    return "released"


def _link_mo_to_sales(
    db: Session,
    *,
    material_code: str,
    company_name: str = "",
    company_serial: str = "",
) -> tuple[Optional[int], str]:
    """加工单明细尽量挂到已有销售订单（同料号 + 客户）。对不上则不挂。"""
    code = _s(material_code)
    if not code:
        return None, ""
    open_st = ("confirmed", "planning", "executing", "partial_shipped")
    q = (
        db.query(ErpSalesOrderLine, ErpSalesOrder)
        .join(ErpSalesOrder, ErpSalesOrderLine.so_id == ErpSalesOrder.id)
        .filter(
            ErpSalesOrderLine.material_code == code,
            ErpSalesOrder.status.in_(open_st),
        )
    )
    cname = _s(company_name)
    cserial = _s(company_serial)
    if cserial:
        hit = q.filter(ErpSalesOrder.customer_code == cserial).order_by(ErpSalesOrder.id.desc()).first()
        if hit:
            return hit[1].id, hit[1].so_no or ""
        # A096-1 类客户码：前缀匹配
        base = cserial.split("-", 1)[0]
        if base and base != cserial:
            hit = (
                q.filter(ErpSalesOrder.customer_code.ilike(f"{base}%"))
                .order_by(ErpSalesOrder.id.desc())
                .first()
            )
            if hit:
                return hit[1].id, hit[1].so_no or ""
    if cname:
        hit = (
            q.filter(ErpSalesOrder.customer_name == cname)
            .order_by(ErpSalesOrder.id.desc())
            .first()
        )
        if hit:
            return hit[1].id, hit[1].so_no or ""
        hit = (
            q.filter(ErpSalesOrder.customer_name.ilike(f"%{cname[:20]}%"))
            .order_by(ErpSalesOrder.id.desc())
            .first()
        )
        if hit:
            return hit[1].id, hit[1].so_no or ""
    # 仅料号唯一命中时才挂，避免一料多单误挂
    rows = q.order_by(ErpSalesOrder.id.desc()).limit(3).all()
    if len(rows) == 1:
        return rows[0][1].id, rows[0][1].so_no or ""
    return None, ""


def sync_produce_processes(
    db: Session,
    client: Optional[KuguanwangClient] = None,
    *,
    page_size: int = 50,
    max_pages: int = 0,
    start_page: int = 1,
    with_details: bool = True,
    commit_every: int = 20,
) -> dict[str, int]:
    """生产加工单 → ProductionOrder（一行明细一张生产单）。"""
    client = client or KuguanwangClient()
    if not client.token:
        raise RuntimeError("缺少库管王 Token")

    created = updated = fetched = mo_count = skipped = 0
    for raw in client.iter_produce_processes(
        page_size=page_size, max_pages=max_pages, start_page=start_page
    ):
        fetched += 1
        serial = _s(raw.get("serialNo"), 32)
        if not serial:
            skipped += 1
            continue

        detail = raw
        details = raw.get("produceProcessDetail") if isinstance(raw.get("produceProcessDetail"), list) else None
        if with_details and raw.get("id") and not details:
            try:
                detail = client.get_produce_process_model(int(raw["id"])) or raw
                details = (
                    detail.get("produceProcessDetail")
                    if isinstance(detail.get("produceProcessDetail"), list)
                    else []
                )
            except Exception as e:
                logger.warning("GetModel 失败 produceProcess id=%s: %s", raw.get("id"), e)
                details = []

        if not details:
            details = [{}]

        for i, ln in enumerate(details):
            if len(details) == 1:
                mo_no = serial
            else:
                lid = ln.get("id") or (i + 1)
                mo_no = _s(f"{serial}#{lid}", 32)

            code = _s(ln.get("goodsSerial") or ln.get("goodsName"), 128)
            row = db.query(ProductionOrder).filter(ProductionOrder.mo_no == mo_no).first()
            if not row:
                row = ProductionOrder(mo_no=mo_no, created_at=_now(), created_by=KGW_BY)
                db.add(row)
                created += 1
            else:
                updated += 1

            bom_no = _s(ln.get("bomNo"))
            row.source_plan_no = _s(detail.get("sourceSerial") or raw.get("sourceSerial"), 32)
            company_name = _s(ln.get("companyName") or detail.get("companyName") or raw.get("companyName"))
            company_serial = _s(
                ln.get("companySerial") or detail.get("companySerial") or raw.get("companySerial")
            )
            so_id, so_no = _link_mo_to_sales(
                db,
                material_code=code,
                company_name=company_name,
                company_serial=company_serial,
            )
            row.source_so_id = so_id
            row.source_so_no = so_no
            row.bom_model_id = _resolve_bom_id(db, bom_no, code) if code else None
            row.material_code = code
            row.material_name = _s(ln.get("goodsName"), 256)
            row.qty = _f(ln.get("number") or ln.get("unitCodeNumber"))
            row.unit = _s(ln.get("unit") or ln.get("unitCode") or "PCS", 16) or "PCS"
            row.due_date = _date(ln.get("deliveryDate") or detail.get("deliveryDate"))
            row.stock_owner = "kgw"
            row.fg_qty = _f(ln.get("receivedNumber") or ln.get("inputNumber"))
            row.status = _map_mo_status(
                detail.get("statusId"), detail.get("isClosed") or ln.get("isClosed")
            )
            row.remark = _s(
                " / ".join(
                    x
                    for x in [
                        "kgw_import",
                        f"加工单={serial}",
                        f"分析={_s(detail.get('sourceSerial') or raw.get('sourceSerial'))}",
                        f"SO={so_no}" if so_no else "",
                        _s(ln.get("whName")),
                        f"bom={bom_no}" if bom_no else "",
                        _s(detail.get("statusName")),
                        f"kgw_id={detail.get('id') or raw.get('id')}",
                    ]
                    if x
                ),
                512,
            )
            row.updated_at = _now()
            mo_count += 1
            try:
                from progress_bridge_service import upsert_progress_from_mo

                upsert_progress_from_mo(db, row)
            except Exception as e:
                logger.warning("进度板桥接失败 mo=%s: %s", mo_no, e)

        if commit_every and fetched % commit_every == 0:
            db.commit()
            logger.info(
                "生产加工单同步进度: fetched=%s created=%s updated=%s mos=%s",
                fetched,
                created,
                updated,
                mo_count,
            )

    db.flush()
    return {
        "fetched": fetched,
        "created": created,
        "updated": updated,
        "mos": mo_count,
        "skipped": skipped,
        "start_page": start_page,
    }


def _resolve_mo(db: Session, source_serial: str) -> tuple[int, str]:
    """尽量用加工单号挂上 EMS ProductionOrder；找不到则 mo_id=0。"""
    serial = _s(source_serial, 32)
    if not serial:
        return 0, ""
    row = db.query(ProductionOrder).filter(ProductionOrder.mo_no == serial).first()
    if row:
        return row.id, row.mo_no
    # 多行拆分号 serial#id
    row = (
        db.query(ProductionOrder)
        .filter(ProductionOrder.mo_no.like(f"{serial}#%"))
        .order_by(ProductionOrder.id.asc())
        .first()
    )
    if row:
        return row.id, row.mo_no
    return 0, serial


def _map_fg_status(status_id: Any) -> str:
    sid = int(status_id or 0)
    if sid == 1:
        return "draft"
    if sid in (2, 3, 4):
        return "draft"  # 待审
    if sid == 8:
        return "posted"
    return "draft"


def sync_produce_inputs(
    db: Session,
    client: Optional[KuguanwangClient] = None,
    *,
    page_size: int = 50,
    max_pages: int = 0,
    start_page: int = 1,
    with_details: bool = True,
    commit_every: int = 20,
) -> dict[str, int]:
    """生产入库 → FgReceipt（一行明细一张入库单）。"""
    client = client or KuguanwangClient()
    if not client.token:
        raise RuntimeError("缺少库管王 Token")

    created = updated = fetched = receipt_count = skipped = 0
    for raw in client.iter_produce_inputs(
        page_size=page_size, max_pages=max_pages, start_page=start_page
    ):
        fetched += 1
        serial = _s(raw.get("serialNo"), 32)
        if not serial:
            skipped += 1
            continue

        detail = raw
        details = raw.get("produceInputDetail") if isinstance(raw.get("produceInputDetail"), list) else None
        if with_details and raw.get("id") and not details:
            try:
                detail = client.get_produce_input_model(int(raw["id"])) or raw
                details = (
                    detail.get("produceInputDetail")
                    if isinstance(detail.get("produceInputDetail"), list)
                    else []
                )
            except Exception as e:
                logger.warning("GetModel 失败 ProduceInput id=%s: %s", raw.get("id"), e)
                details = []

        if not details:
            details = [{}]

        for i, ln in enumerate(details):
            if len(details) == 1:
                receipt_no = serial
            else:
                lid = ln.get("id") or (i + 1)
                receipt_no = _s(f"{serial}#{lid}", 32)

            code = _s(ln.get("goodsSerial") or ln.get("goodsName"), 128)
            mo_id, mo_no = _resolve_mo(db, _s(ln.get("sourceSerial")))
            row = db.query(FgReceipt).filter(FgReceipt.receipt_no == receipt_no).first()
            if not row:
                row = FgReceipt(
                    receipt_no=receipt_no,
                    mo_id=mo_id,
                    created_at=_now(),
                    created_by=KGW_BY,
                )
                db.add(row)
                created += 1
            else:
                updated += 1

            row.mo_id = mo_id
            row.mo_no = mo_no
            row.material_code = code
            row.material_name = _s(ln.get("goodsName"), 256)
            # 本次入库数量优先 number；否则 inputNumber
            row.qty = _f(ln.get("number") or ln.get("unitCodeNumber") or ln.get("inputNumber"))
            row.warehouse_code = _s(ln.get("whName") or ln.get("whId") or "GOOD", 32) or "GOOD"
            row.status = _map_fg_status(detail.get("statusId"))
            if row.status == "posted" and not row.posted_at:
                row.posted_by = KGW_BY
                row.posted_at = _now()
            row.remark = _s(
                " / ".join(
                    x
                    for x in [
                        "kgw_import",
                        f"入库单={serial}",
                        f"源单={_s(ln.get('sourceSerial'))}" if ln.get("sourceSerial") else "",
                        f"分析={_s(ln.get('listSerial'))}" if ln.get("listSerial") else "",
                        _s(ln.get("whName")),
                        _s(detail.get("statusName")),
                        _s(ln.get("notes")),
                        f"kgw_id={detail.get('id') or raw.get('id')}",
                    ]
                    if x
                ),
                512,
            )
            row.updated_at = _now()
            receipt_count += 1

        if commit_every and fetched % commit_every == 0:
            db.commit()
            logger.info(
                "生产入库同步进度: fetched=%s created=%s updated=%s receipts=%s",
                fetched,
                created,
                updated,
                receipt_count,
            )

    db.flush()
    return {
        "fetched": fetched,
        "created": created,
        "updated": updated,
        "receipts": receipt_count,
        "skipped": skipped,
        "start_page": start_page,
    }
