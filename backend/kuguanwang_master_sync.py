"""库管王主数据 → EMS 同步。

同步范围：客户、仓库、员工、货品、BOM（头+明细）。
部门：库管王当前账号下 GetAll 为空，保留 EMS 默认组织。
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from kuguanwang_client import KuguanwangClient
from models import BomLine, BomModel, ErpCustomer, ErpStockProduct, ErpWarehouse, HrEmployee

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.utcnow()


def _s(v: Any, limit: int = 0) -> str:
    t = "" if v is None else str(v).strip()
    if limit and len(t) > limit:
        return t[:limit]
    return t


def sync_customers(db: Session, client: KuguanwangClient) -> dict[str, int]:
    rows = client.list_customers()
    created = updated = 0
    for raw in rows:
        code = _s(raw.get("companySerial") or raw.get("id"), 64)
        if not code:
            continue
        name = _s(raw.get("companyName"), 128) or code
        row = db.query(ErpCustomer).filter(ErpCustomer.code == code).first()
        if not row:
            row = ErpCustomer(code=code, created_at=_now())
            db.add(row)
            created += 1
        else:
            updated += 1
        row.name = name
        row.short_name = _s(raw.get("infoCompanyCatalogName"), 64)
        row.contact = _s(
            raw.get("defContactName") or raw.get("salesMan") or raw.get("busUserName"),
            64,
        )
        row.phone = _s(raw.get("defContactMobile") or raw.get("defContactTel"), 64)
        row.address = _s(raw.get("defContactAddress") or raw.get("address"), 512)
        row.tax_no = _s(raw.get("taxCertNo") or raw.get("businessLicense"), 64)
        # 备注保留银行/开票/联系串等补充信息，便于档案页查阅
        extra_bits = [
            _s(raw.get("contactValue"), 200),
            f"银行={raw.get('bankName')}" if raw.get("bankName") else "",
            f"账号={raw.get('bankAccount')}" if raw.get("bankAccount") else "",
            f"开票={raw.get('invoiceName')}" if raw.get("invoiceName") else "",
            _s(raw.get("notes"), 120),
            f"kgw_id={raw.get('id')}" if raw.get("id") else "",
        ]
        row.remark = _s(" | ".join(x for x in extra_bits if x), 512)
        row.is_active = int(raw.get("statusId") or 0) in (1, 2, 8)
        row.updated_at = _now()
    db.flush()
    return {"fetched": len(rows), "created": created, "updated": updated}


def sync_warehouses(db: Session, client: KuguanwangClient) -> dict[str, int]:
    rows = client.list_warehouses()
    created = updated = 0
    for raw in rows:
        wid = raw.get("id")
        serial = _s(raw.get("whSerial"), 32)
        name = _s(raw.get("whName"), 64)
        code = serial or (f"KGW{wid}" if wid else "")
        if not code or not name:
            continue
        row = db.query(ErpWarehouse).filter(ErpWarehouse.code == code).first()
        if not row:
            # 也按名称匹配一次，避免与默认仓重复建
            row = db.query(ErpWarehouse).filter(ErpWarehouse.name == name).first()
        if not row:
            row = ErpWarehouse(code=code, created_at=_now())
            db.add(row)
            created += 1
        else:
            updated += 1
            if not row.code:
                row.code = code
        row.name = name
        row.wh_type = "good"
        row.remark = _s(
            " / ".join(
                x
                for x in [
                    _s(raw.get("whAddress")),
                    _s(raw.get("whContact")),
                    f"kgw_id={wid}" if wid else "",
                ]
                if x
            ),
            256,
        )
        row.is_active = int(raw.get("statusId") or 0) == 1
        row.sort_no = int(wid or 0) % 100000
    db.flush()
    return {"fetched": len(rows), "created": created, "updated": updated}


def sync_employees(db: Session, client: KuguanwangClient) -> dict[str, int]:
    rows = client.list_employees()
    created = updated = 0
    for raw in rows:
        emp_no = _s(raw.get("userMobile") or raw.get("userName") or raw.get("id"), 32)
        name = _s(raw.get("fullName") or raw.get("name"), 64)
        if not emp_no or not name:
            continue
        row = db.query(HrEmployee).filter(HrEmployee.employee_no == emp_no).first()
        if not row:
            row = HrEmployee(employee_no=emp_no, created_at=_now(), source="kuguanwang")
            db.add(row)
            created += 1
        else:
            updated += 1
        row.name = name
        row.gender = _s(raw.get("sexName"), 8)
        row.phone = _s(raw.get("userMobile") or raw.get("userTel"), 32)
        row.department = _s(raw.get("deptName"), 64)
        row.position = _s(raw.get("roleName"), 64)
        row.remark = _s(raw.get("notes") or f"kgw_user_id={raw.get('id')}", 256)
        row.is_active = int(raw.get("statusId") or 0) == 1
        row.source = "kuguanwang"
        row.synced_at = _now()
        row.updated_at = _now()
    db.flush()
    return {"fetched": len(rows), "created": created, "updated": updated}


def sync_goods(
    db: Session,
    client: KuguanwangClient,
    *,
    page_size: int = 100,
    max_pages: int = 0,
    start_page: int = 1,
    commit_every: int = 500,
) -> dict[str, int]:
    created = updated = fetched = 0
    for raw in client.iter_goods(page_size=page_size, max_pages=max_pages, start_page=start_page):
        fetched += 1
        code = _s(raw.get("goodsSerial") or raw.get("id"), 128)
        if not code:
            continue
        row = db.query(ErpStockProduct).filter(ErpStockProduct.material_code == code).first()
        if not row:
            row = ErpStockProduct(material_code=code, created_at=_now())
            db.add(row)
            created += 1
        else:
            updated += 1
        row.material_name = _s(raw.get("goodsName") or raw.get("name"), 256)
        row.spec = _s(raw.get("specValue") or raw.get("extSpecValue"), 512)
        row.unit = _s(raw.get("unit") or "PCS", 16) or "PCS"
        row.category = _s(raw.get("catalogName") or raw.get("goodsTypeName"), 64)
        row.can_stock = True
        row.remark = _s(
            " / ".join(
                x
                for x in [
                    _s(raw.get("whName")),
                    _s(raw.get("notes")),
                    f"kgw_id={raw.get('id')}" if raw.get("id") else "",
                ]
                if x
            ),
            512,
        )
        sid = raw.get("statusId")
        row.is_active = sid in (None, 0, 1, 8)
        row.updated_at = _now()
        if commit_every and fetched % commit_every == 0:
            db.commit()
            logger.info("货品同步进度: fetched=%s created=%s updated=%s", fetched, created, updated)
    db.flush()
    return {"fetched": fetched, "created": created, "updated": updated, "start_page": start_page}


def _kgw_bom_enabled(head: dict[str, Any]) -> bool:
    """库管王 BOM 是否「启用」。

    列表「状态」列对应 isOn（启用/禁用）；「单据状态」是 statusName（如生效），不能当启用判据。
    禁用不同步；已入库的禁用版在 sync 时删除。
    """
    if head.get("isOn") is False:
        return False
    if head.get("isOn") is True:
        return True
    name = _s(head.get("statusName") or head.get("status") or "")
    if "禁用" in name or "停用" in name or "作废" in name:
        return False
    if "启用" in name:
        return True
    sid = int(head.get("statusId") or 0)
    # 无 isOn 时兜底：1/8 常见为生效类
    return sid in (1, 8)


def _find_kgw_bom_row(
    db: Session,
    *,
    bom_id: Any,
    model_code: str,
    purchase_no: str,
) -> Optional[BomModel]:
    """按库管王 id / BOM编号+成品编码定位（客户可能已被销售回填，不限 customer_id=kgw）。"""
    src = f"kuguanwang:bom:{bom_id}" if bom_id not in (None, "") else ""
    if src:
        row = db.query(BomModel).filter(BomModel.source_file == src).first()
        if row:
            return row
    if model_code and purchase_no:
        row = (
            db.query(BomModel)
            .filter(BomModel.model_code == model_code, BomModel.purchase_no == purchase_no)
            .order_by(BomModel.id.desc())
            .first()
        )
        if row:
            return row
    return None


def _rebind_bom_refs(db: Session, old_id: int, new_id: Optional[int], bom_no: str = "") -> None:
    """删除禁用 BOM 前，尽量把引用改到同成品启用版。"""
    from models import ErpSalesOrderLine, ProductionOrder, ProductionPlanLine, SrmOrder

    if new_id and new_id != old_id:
        vals: dict[Any, Any] = {ErpSalesOrderLine.bom_model_id: new_id}
        if bom_no:
            vals[ErpSalesOrderLine.bom_no] = bom_no
        db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.bom_model_id == old_id).update(
            vals, synchronize_session=False
        )
        for model in (ProductionOrder, ProductionPlanLine, SrmOrder):
            db.query(model).filter(model.bom_model_id == old_id).update(
                {model.bom_model_id: new_id}, synchronize_session=False
            )
    else:
        db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.bom_model_id == old_id).update(
            {ErpSalesOrderLine.bom_model_id: None}, synchronize_session=False
        )


def _delete_kgw_bom_row(db: Session, row: BomModel) -> None:
    from bom_erp_service import delete_bom

    # 同成品若有其它启用 BOM，先改绑再删
    keep = (
        db.query(BomModel)
        .filter(
            BomModel.model_code == (row.model_code or ""),
            BomModel.is_active.is_(True),
            BomModel.id != row.id,
        )
        .order_by(BomModel.id.desc())
        .first()
    )
    _rebind_bom_refs(
        db,
        row.id,
        keep.id if keep else None,
        (keep.purchase_no if keep else "") or "",
    )
    delete_bom(db, row.id)


def sync_boms(
    db: Session,
    client: KuguanwangClient,
    *,
    page_size: int = 100,
    max_pages: int = 0,
    with_details: bool = True,
    commit_every: int = 50,
) -> dict[str, int]:
    """同步库管王「启用」BOM；禁用版跳过且删除已入库记录。"""
    created = updated = fetched = detail_lines = 0
    skipped_disabled = deleted_disabled = 0
    enabled_kgw_ids: set[int] = set()

    for head in client.iter_boms(page_size=page_size, max_pages=max_pages):
        fetched += 1
        bom_id = head.get("id")
        model_code = _s(head.get("goodsSerial") or head.get("serialNo"), 128)
        if not model_code:
            continue
        serial_no = _s(head.get("serialNo"), 128)
        purchase_no = serial_no  # 库管王 BOM 编号占 purchase_no，便于区分版本
        row = _find_kgw_bom_row(db, bom_id=bom_id, model_code=model_code, purchase_no=purchase_no)

        if not _kgw_bom_enabled(head):
            skipped_disabled += 1
            if row:
                try:
                    _delete_kgw_bom_row(db, row)
                    deleted_disabled += 1
                except Exception as e:
                    logger.warning("删除禁用 BOM 失败 id=%s ems=%s: %s", bom_id, getattr(row, "id", None), e)
            if commit_every and fetched % commit_every == 0:
                db.commit()
            continue

        if bom_id not in (None, ""):
            try:
                enabled_kgw_ids.add(int(bom_id))
            except (TypeError, ValueError):
                pass

        if not row:
            row = BomModel(
                internal_code="KGW",
                customer_id="kgw",
                customer_name="",  # 库管王 BOM 接口无客户；客户在销售单上
                model_code=model_code,
                purchase_no=purchase_no,
            )
            db.add(row)
            db.flush()
            created += 1
        else:
            updated += 1
        # 不要把「来源=库管王」写成客户名
        if (row.customer_name or "").strip() in ("库管王", "kgw"):
            row.customer_name = ""
        row.internal_code = "KGW"
        row.model_code = model_code
        row.purchase_no = purchase_no
        row.model_name = _s(head.get("goodsName"), 256)
        row.model_spec = _s(head.get("specValue") or head.get("bomVersion"), 512)
        row.folder_name = serial_no
        row.source_file = f"kuguanwang:bom:{bom_id}"
        row.is_active = True
        row.remark = _s(head.get("notes") or f"version={head.get('bomVersion')}", 256)
        row.eng_review_status = "approved"
        row.synced_at = _now()
        row.updated_at = _now()

        details = []
        model = {}
        if with_details and bom_id:
            try:
                model = client.get_bom_model(int(bom_id))
            except Exception as e:
                logger.warning("拉取 BOM 明细失败 id=%s: %s", bom_id, e)
                model = {}
            details = model.get("infoBomDetail") or []
            if isinstance(details, list):
                db.query(BomLine).filter(BomLine.bom_model_id == row.id).delete()
                for i, ln in enumerate(details):
                    db.add(
                        BomLine(
                            bom_model_id=row.id,
                            seq=str(i + 1),
                            material_code=_s(ln.get("materialGoodsSerial") or ln.get("materialGoodsId"), 128),
                            material_name=_s(ln.get("materialGoodsName"), 256),
                            spec=_s(ln.get("goodsSpecValue"), 512),
                            unit=_s(ln.get("unit") or ln.get("unitCode") or "PCS", 16) or "PCS",
                            qty_per=float(ln.get("number") or ln.get("unitCodeNumber") or 1),
                            position=_s(ln.get("placeNo"), 512),
                            process=_s(ln.get("notes"), 128),
                            remark=_s(ln.get("materialGoodsCatalogName"), 256),
                        )
                    )
                    detail_lines += 1
                row.line_count = len(details)
                if model.get("goodsName"):
                    row.model_name = _s(model.get("goodsName"), 256)
                if model.get("specValue"):
                    row.model_spec = _s(model.get("specValue"), 512)

        # 单板 / 组装分类（导入可手选；同步按名称/版本/类别推断）
        from bom_kind_infer import classify_bom_row_fields

        row.bom_kind = classify_bom_row_fields(head, model if model else None)

        if commit_every and fetched % commit_every == 0:
            db.commit()
            logger.info(
                "BOM 同步进度: fetched=%s created=%s updated=%s lines=%s skipped_disabled=%s deleted_disabled=%s",
                fetched,
                created,
                updated,
                detail_lines,
                skipped_disabled,
                deleted_disabled,
            )

    # 兜底：库管王来源但不在本轮启用集合里的，视为禁用残留删除
    if enabled_kgw_ids and max_pages == 0:
        leftovers = (
            db.query(BomModel)
            .filter(BomModel.source_file.like("kuguanwang:bom:%"))
            .all()
        )
        for row in leftovers:
            src = row.source_file or ""
            try:
                kid = int(src.rsplit(":", 1)[-1])
            except (TypeError, ValueError):
                continue
            if kid in enabled_kgw_ids:
                continue
            try:
                _delete_kgw_bom_row(db, row)
                deleted_disabled += 1
            except Exception as e:
                logger.warning("清理非启用库管王 BOM 失败 ems=%s src=%s: %s", row.id, src, e)

    db.flush()
    return {
        "fetched": fetched,
        "created": created,
        "updated": updated,
        "detail_lines": detail_lines,
        "skipped_disabled": skipped_disabled,
        "deleted_disabled": deleted_disabled,
        "enabled": len(enabled_kgw_ids),
    }


def sync_all_master(
    db: Session,
    client: Optional[KuguanwangClient] = None,
    *,
    include_customers: bool = True,
    include_warehouses: bool = True,
    include_employees: bool = True,
    include_goods: bool = True,
    include_boms: bool = True,
    goods_max_pages: int = 0,
    bom_max_pages: int = 0,
    bom_with_details: bool = True,
    goods_start_page: int = 1,
    goods_page_size: int = 100,
) -> dict[str, Any]:
    client = client or KuguanwangClient()
    if not client.token:
        raise RuntimeError("缺少库管王 Token：请设置 KUGUANWANG_TOKEN 或写入 data/kuguanwang_token.txt")

    out: dict[str, Any] = {"started_at": _now().isoformat()}
    if include_customers:
        out["customers"] = sync_customers(db, client)
        db.commit()
    if include_warehouses:
        out["warehouses"] = sync_warehouses(db, client)
        db.commit()
    if include_employees:
        out["employees"] = sync_employees(db, client)
        db.commit()
    if include_goods:
        out["goods"] = sync_goods(
            db,
            client,
            page_size=goods_page_size,
            max_pages=goods_max_pages,
            start_page=goods_start_page,
        )
        db.commit()
    if include_boms:
        out["boms"] = sync_boms(
            db,
            client,
            max_pages=bom_max_pages,
            with_details=bom_with_details,
        )
        db.commit()
    out["finished_at"] = _now().isoformat()
    return out
