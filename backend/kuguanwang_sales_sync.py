"""库管王销售订单 → EMS ErpSalesOrder 同步。"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from kuguanwang_client import KuguanwangClient
from models import BomModel, ErpCustomer, ErpSalesOrder, ErpSalesOrderLine
from sales_service import apply_so_category_from_lines, infer_so_category

logger = logging.getLogger(__name__)


def resolve_sales_sync_min_doc_date(
    db: Session,
    bootstrap_min: str = "2026-11-23",
    *,
    incremental: bool = True,
) -> dict[str, str]:
    """销售同步起点：首次用 bootstrap；其后按本地已有库管王单的最大开单日做增量。

    列表按 serialDate 倒序，遇到 < min_doc_date 早停。
    增量取本地 max(doc_date)：当天及更新的单会再扫一遍（同日晚到的新单也能进），更早的旧单不再全量重拉。
    """
    boot = _s(bootstrap_min)[:10] or "2026-11-23"
    if not incremental:
        return {
            "min_doc_date": boot,
            "mode": "bootstrap",
            "local_max_doc_date": "",
            "bootstrap_min": boot,
        }
    local_max = (
        db.query(func.max(ErpSalesOrder.doc_date))
        .filter(
            ErpSalesOrder.order_kind == "kgw_import",
            ErpSalesOrder.doc_date.isnot(None),
            ErpSalesOrder.doc_date != "",
        )
        .scalar()
    )
    local_max_s = _s(local_max)[:10]
    if local_max_s and local_max_s >= boot:
        return {
            "min_doc_date": local_max_s,
            "mode": "incremental",
            "local_max_doc_date": local_max_s,
            "bootstrap_min": boot,
        }
    return {
        "min_doc_date": boot,
        "mode": "bootstrap",
        "local_max_doc_date": local_max_s,
        "bootstrap_min": boot,
    }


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


def _tax_pct(raw: Any) -> float:
    """库管王 taxRate 多为 0.13；本系统列表按百分数（13）存。"""
    v = _f(raw, 0.0)
    if v <= 0:
        return 0.0
    if v <= 1.0000001:
        return round(v * 100.0, 4)
    return round(v, 4)


def _date(v: Any) -> str:
    t = _s(v)
    if not t:
        return ""
    # 2026-09-21T00:00:00 → 2026-09-21
    if "T" in t:
        return t.split("T", 1)[0][:16]
    return t[:16]


def _map_status(status_id: Any, is_closed: Any, status_name: Any = "") -> str:
    """库管王状态 → 本系统。

    生效/待审等不得直接 confirmed：须工程核对后才进待排池。
    """
    name = _s(status_name, 64)
    if is_closed or name in {"已出库", "已完成", "结案", "已关闭", "完成", "关闭", "已结案"}:
        return "closed"
    sid = int(status_id or 0)
    # 库管王常见：1草稿 2待审 8生效 —— 非草稿一律先待工程核对
    if sid == 1:
        return "draft"
    return "pending_eng"


# 库管王销售单扩展列「客户订单号」
KGW_EXT_CUSTOMER_PO_ID = 2083695


def _customer_po_from_kgw(detail: dict) -> str:
    """客户订单号在扩展列 extColumn（id=2083695），不是 notes。"""
    cols = detail.get("extColumn")
    if isinstance(cols, list):
        for c in cols:
            if not isinstance(c, dict):
                continue
            try:
                cid = int(c.get("extColumnId") or 0)
            except (TypeError, ValueError):
                cid = 0
            if cid == KGW_EXT_CUSTOMER_PO_ID:
                return _s(c.get("extColumnValue"), 64)
            if _s(c.get("extColumnName")) == "客户订单号":
                return _s(c.get("extColumnValue"), 64)
    blob = _s(detail.get("extColumnValue"))
    if blob and ";" in blob:
        parts = [p.strip() for p in blob.split(";") if p.strip()]
        if len(parts) >= 3:
            return parts[-1][:64]
    return _s(detail.get("notes") or detail.get("contractNo") or detail.get("userOrderNo"), 64)


def _parse_dt(v: Any) -> Optional[datetime]:
    t = _s(v)
    if not t or t.startswith("0001"):
        return None
    try:
        if "T" in t:
            return datetime.fromisoformat(t.replace("Z", ""))
        return datetime.strptime(t[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        try:
            return datetime.strptime(t[:10], "%Y-%m-%d")
        except ValueError:
            return None


def _apply_header(
    row: ErpSalesOrder,
    detail: dict,
    *,
    created: bool = False,
    customer_code: str = "",
    customer_name: str = "",
) -> None:
    _ = created
    # 库管王销售单 companySerial 经常为空，优先用主数据解析出的代码，禁止用空串冲掉已有代码
    resolved_code = _s(customer_code, 64)
    company_serial = _s(detail.get("companySerial"), 64)
    company_name = _s(customer_name or detail.get("companyName"), 128)
    code = resolved_code or company_serial or _s(getattr(row, "customer_code", ""), 64)
    kgw_id = detail.get("id")
    try:
        kgw_id_int = int(kgw_id) if kgw_id is not None else None
    except (TypeError, ValueError):
        kgw_id_int = None

    row.order_kind = "kgw_import"
    # 类别在明细同步后按货品类别重算；此处仅保证非空
    if not (getattr(row, "order_category", "") or "").strip():
        row.order_category = "board"
    row.customer_name = company_name or company_serial or _s(getattr(row, "customer_name", ""), 128)
    if code:
        row.customer_code = code
    po = _s(detail.get("serialNo"), 64) or _customer_po_from_kgw(detail)
    if po:
        row.external_po_no = po
    row.source_srm_line_key = f"kgw:{kgw_id or ''}"
    row.require_bom = True
    mapped = _map_status(detail.get("statusId"), detail.get("isClosed"), detail.get("statusName"))
    # 本系统已走完工程门/已关账：同步不得降回待工程；仅允许库管王关单打到 closed
    from sales_service import SO_STATUS_RANK, apply_so_status_name

    cur = (getattr(row, "status", None) or "").strip()
    cur_rank = SO_STATUS_RANK.get(cur, 0)
    map_rank = SO_STATUS_RANK.get(mapped, 0)
    if cur_rank >= SO_STATUS_RANK.get("confirmed", 3) and map_rank < cur_rank and mapped != "closed":
        mapped = cur
    elif cur_rank >= SO_STATUS_RANK.get("done", 5) and map_rank < cur_rank:
        mapped = cur
    row.status = mapped
    row.doc_date = _date(detail.get("serialDate") or detail.get("dataCreated"))
    row.delivery_date = _date(detail.get("deliveryDate"))
    row.salesperson = _s(detail.get("busUserName"), 64)
    row.tax_method = _s(detail.get("taxRateTypeName"), 32)
    header_tax = _tax_pct(detail.get("taxRate") or detail.get("tax_rate"))
    if header_tax > 0:
        row.tax_rate = header_tax
    # status_name 与 status 对齐，不再保留库管王原文（避免「已出库」与 executing 并存）
    apply_so_status_name(row)
    row.total_amount = _f(detail.get("totalAmount"))
    row.kgw_id = kgw_id_int
    op = _s(detail.get("operatorName"), 64)
    if op:
        row.created_by = op
    created_at = _parse_dt(detail.get("dataCreated") or detail.get("serialDate"))
    if created_at:
        row.created_at = created_at
    row.remark = _s(detail.get("notes"), 512)
    row.updated_at = _now()


def _resolve_customer(
    db: Session, company_serial: str, company_name: str
) -> tuple[Optional[int], str, str]:
    """返回 (customer_id, customer_code, customer_name)。库管王销售单常缺 companySerial，用名称回填代码。"""
    serial = _s(company_serial, 64)
    name = _s(company_name, 128)
    row = None
    if serial:
        row = db.query(ErpCustomer).filter(ErpCustomer.code == serial).first()
    if row is None and name:
        row = db.query(ErpCustomer).filter(ErpCustomer.name == name).first()
    if row is None and serial:
        # 偶发：名称里写的是代码
        row = db.query(ErpCustomer).filter(ErpCustomer.code == serial).first()
    if row:
        return row.id, _s(row.code, 64), _s(row.name, 128) or name or serial
    return None, serial, name or serial


def _resolve_customer_id(db: Session, company_serial: str, company_name: str) -> Optional[int]:
    cid, _, _ = _resolve_customer(db, company_serial, company_name)
    return cid


def backfill_so_customer_codes(db: Session) -> dict[str, int]:
    """销售单缺客户代码时，按 customer_id / 客户名称从主数据补上（含 SQL 兜底）。"""
    from sqlalchemy import text

    # 1) 有 customer_id：直接取主数据代码（最快、最准）
    # COALESCE：兼容 Postgres / SQLite（勿用 IFNULL）
    r1 = db.execute(
        text(
            """
            UPDATE erp_sales_orders
            SET customer_code = (
              SELECT c.code FROM erp_customers c
              WHERE c.id = erp_sales_orders.customer_id
                AND COALESCE(c.code, '') != ''
            )
            WHERE COALESCE(customer_code, '') = ''
              AND customer_id IS NOT NULL
              AND EXISTS (
                SELECT 1 FROM erp_customers c
                WHERE c.id = erp_sales_orders.customer_id
                  AND COALESCE(c.code, '') != ''
              )
            """
        )
    )
    by_id = int(r1.rowcount or 0)

    # 2) 无 id 但名称完全一致
    r2 = db.execute(
        text(
            """
            UPDATE erp_sales_orders
            SET customer_id = (
                  SELECT c.id FROM erp_customers c
                  WHERE c.name = erp_sales_orders.customer_name
                    AND COALESCE(c.code, '') != ''
                  LIMIT 1
                ),
                customer_code = (
                  SELECT c.code FROM erp_customers c
                  WHERE c.name = erp_sales_orders.customer_name
                    AND COALESCE(c.code, '') != ''
                  LIMIT 1
                )
            WHERE COALESCE(customer_code, '') = ''
              AND COALESCE(customer_name, '') != ''
              AND EXISTS (
                SELECT 1 FROM erp_customers c
                WHERE c.name = erp_sales_orders.customer_name
                  AND COALESCE(c.code, '') != ''
              )
            """
        )
    )
    by_name = int(r2.rowcount or 0)
    db.flush()
    empty = (
        db.query(ErpSalesOrder)
        .filter((ErpSalesOrder.customer_code == None) | (ErpSalesOrder.customer_code == ""))  # noqa: E711
        .count()
    )
    return {"by_id": by_id, "by_name": by_name, "empty_left": int(empty)}


def _resolve_bom_id(db: Session, bom_no: str, goods_serial: str) -> Optional[int]:
    if bom_no:
        row = db.query(BomModel).filter(BomModel.purchase_no == bom_no).first()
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


def stamp_bom_customer_from_sell(
    db: Session,
    *,
    bom_no: str,
    goods_serial: str,
    company_serial: str,
    company_name: str,
    so_no: str = "",
) -> None:
    """销售单有客户/订单号时，写回对应 BOM（不覆盖已有真实客户；订单号可追加）。"""
    cid = _s(company_serial, 64)
    cname = _s(company_name, 128) or cid
    so = _s(so_no, 32)
    if not cid and not cname and not so:
        return

    rows: list[BomModel] = []
    seen: set[int] = set()
    if bom_no:
        for r in db.query(BomModel).filter(BomModel.purchase_no == bom_no).all():
            if r.id not in seen:
                rows.append(r)
                seen.add(r.id)
    if goods_serial:
        for r in (
            db.query(BomModel)
            .filter(BomModel.model_code == goods_serial, BomModel.is_active.is_(True))
            .all()
        ):
            if r.id not in seen:
                rows.append(r)
                seen.add(r.id)
    if not rows:
        return

    for row in rows:
        if so:
            parts = [p.strip() for p in (getattr(row, "ref_so_nos", None) or "").split("/") if p.strip()]
            if so not in parts:
                parts.insert(0, so)
                row.ref_so_nos = " / ".join(parts[:6])

        existing = (row.customer_name or "").strip()
        if existing and existing not in ("库管王", "kgw"):
            row.updated_at = _now()
            continue
        if not cid and not cname:
            row.updated_at = _now()
            continue
        eid = (row.customer_id or "").strip().lower()
        if eid and eid not in ("kgw", "internal", "") and existing:
            row.updated_at = _now()
            continue
        row.customer_id = cid or ("" if eid == "kgw" else row.customer_id) or cid
        if not row.customer_id or str(row.customer_id).lower() == "kgw":
            row.customer_id = cid or cname
        row.customer_name = cname
        row.updated_at = _now()


def backfill_bom_customers_from_sales(db: Session) -> dict[str, int]:
    """用已同步销售单，把成品编码/BOM编号对应的空客户 BOM 写上客户，并尽量绑 bom_model_id。"""
    stamped = 0
    linked = 0
    lines = (
        db.query(ErpSalesOrderLine, ErpSalesOrder)
        .join(ErpSalesOrder, ErpSalesOrder.id == ErpSalesOrderLine.so_id)
        .all()
    )
    for ln, so in lines:
        cust_code = _s(so.customer_code, 64)
        cust_name = _s(so.customer_name, 128) or cust_code
        so_no = _s(so.so_no, 32)
        if not cust_code and not cust_name and not so_no:
            continue
        stamp_bom_customer_from_sell(
            db,
            bom_no=_s(ln.bom_no, 64),
            goods_serial=_s(ln.material_code, 128),
            company_serial=cust_code,
            company_name=cust_name,
            so_no=so_no,
        )
        bom_id = _resolve_bom_id(db, _s(ln.bom_no, 64), _s(ln.material_code, 128))
        if bom_id and not ln.bom_model_id:
            ln.bom_model_id = bom_id
            linked += 1
        if bom_id:
            stamped += 1
    db.flush()
    return {"lines": len(lines), "stamped": stamped, "linked": linked}


def _replace_lines(
    db: Session,
    so_id: int,
    details: list[dict],
    *,
    company_serial: str = "",
    company_name: str = "",
    so_no: str = "",
) -> int:
    db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.so_id == so_id).delete()
    n = 0
    for i, raw in enumerate(details or []):
        code = _s(raw.get("goodsSerial") or raw.get("goodsName"), 128)
        if not code:
            continue
        qty = _f(raw.get("number") or raw.get("qty"))
        price = _f(raw.get("price") or raw.get("costPrice"))
        bom_no = _s(raw.get("bomNo"), 64)
        bom_id = _resolve_bom_id(db, bom_no, code)
        ln = ErpSalesOrderLine(
            so_id=so_id,
            sort_order=i + 1,
            goods_category=_s(raw.get("catalogName") or raw.get("goodsCatalogName"), 64),
            material_code=code,
            material_name=_s(raw.get("goodsName"), 256),
            spec=_s(raw.get("specValue") or raw.get("goodsSpecValue"), 512),
            qty=qty,
            unit=_s(raw.get("unit") or "PCS", 16) or "PCS",
            unit_price=price,
            amount=_f(raw.get("amount"), qty * price),
            due_date=_date(raw.get("deliveryDate")),
            shipped_qty=_f(raw.get("outputNumber") or raw.get("outputNumberTotal")),
            return_qty=_f(raw.get("returnContinueNumber")) + _f(raw.get("returnNoContinueNumber")),
            bom_model_id=bom_id,
            bom_no=bom_no,
            tax_rate=_tax_pct(raw.get("taxRate") or raw.get("tax_rate")),
            remark=_s(raw.get("notes") or (f"bom={raw.get('bomNo')}" if raw.get("bomNo") else ""), 256),
        )
        db.add(ln)
        if company_serial or company_name or so_no:
            stamp_bom_customer_from_sell(
                db,
                bom_no=bom_no,
                goods_serial=code,
                company_serial=company_serial,
                company_name=company_name,
                so_no=so_no,
            )
        n += 1
    return n


def _apply_tax_from_lines(db: Session, so: ErpSalesOrder) -> None:
    rates = [
        float(ln.tax_rate or 0)
        for ln in db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.so_id == so.id).all()
        if float(ln.tax_rate or 0) > 0
    ]
    if rates:
        so.tax_rate = rates[0]


def backfill_tax_rates_from_kgw(
    db: Session,
    client: Optional[KuguanwangClient] = None,
    *,
    only_zero: bool = True,
    limit: int = 0,
) -> dict[str, int]:
    """已同步订单：从库管王明细 taxRate 回填百分数税率。"""
    client = client or KuguanwangClient(timeout=60)
    q = db.query(ErpSalesOrder).filter(ErpSalesOrder.kgw_id.isnot(None))
    if only_zero:
        q = q.filter((ErpSalesOrder.tax_rate == 0) | (ErpSalesOrder.tax_rate.is_(None)))
    rows = q.order_by(ErpSalesOrder.id.asc()).all()
    if limit:
        rows = rows[: max(1, int(limit))]
    fetched = updated = skipped = failed = 0
    for so in rows:
        fetched += 1
        kgw_id = so.kgw_id
        if not kgw_id:
            skipped += 1
            continue
        try:
            detail = client.get_sell_model(int(kgw_id)) or {}
        except Exception as e:
            logger.warning("税率回填失败 so=%s: %s", so.so_no, e)
            failed += 1
            continue
        details = detail.get("sellDetail") if isinstance(detail.get("sellDetail"), list) else []
        by_code: dict[str, float] = {}
        by_seq: list[float] = []
        for raw in details or []:
            if not isinstance(raw, dict):
                continue
            pct = _tax_pct(raw.get("taxRate") or raw.get("tax_rate"))
            by_seq.append(pct)
            code = _s(raw.get("goodsSerial") or raw.get("goodsName"), 128)
            if code and pct > 0:
                by_code[code] = pct
        lines = (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.so_id == so.id)
            .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
            .all()
        )
        changed = False
        for i, ln in enumerate(lines):
            pct = by_code.get((ln.material_code or "").strip())
            if pct is None and i < len(by_seq):
                pct = by_seq[i]
            if pct is None or pct <= 0:
                continue
            if float(ln.tax_rate or 0) != pct:
                ln.tax_rate = pct
                changed = True
        method = _s(detail.get("taxRateTypeName"), 32)
        if method:
            so.tax_method = method
        _apply_tax_from_lines(db, so)
        header_tax = _tax_pct(detail.get("taxRate") or detail.get("tax_rate"))
        if header_tax > 0 and not (so.tax_rate or 0):
            so.tax_rate = header_tax
            changed = True
        if (so.tax_rate or 0) > 0 or changed:
            updated += 1
        so.updated_at = _now()
        if fetched % 20 == 0:
            db.commit()
            logger.info("税率回填进度 fetched=%s updated=%s failed=%s", fetched, updated, failed)
    db.flush()
    return {"fetched": fetched, "updated": updated, "skipped": skipped, "failed": failed}


def rebind_unbound_sales_lines(
    db: Session,
    *,
    min_doc_date: str = "",
    limit: int = 3000,
) -> dict[str, int]:
    """本地已有工程 BOM 时：未绑行补 bom_model_id；已绑缺编号行补 bom_no。"""
    min_d = _s(min_doc_date)[:10]
    q = (
        db.query(ErpSalesOrderLine, ErpSalesOrder)
        .join(ErpSalesOrder, ErpSalesOrder.id == ErpSalesOrderLine.so_id)
        .filter(
            ErpSalesOrder.status.notin_(("void", "closed", "done")),
            or_(
                ErpSalesOrderLine.bom_model_id.is_(None),
                ErpSalesOrderLine.bom_no == None,  # noqa: E711
                ErpSalesOrderLine.bom_no == "",
            ),
        )
        .order_by(ErpSalesOrder.id.desc(), ErpSalesOrderLine.id.asc())
    )
    if min_d:
        # doc_date 存 YYYY-MM-DD；空日期不挡（偶发）
        q = q.filter(
            (ErpSalesOrder.doc_date == None)  # noqa: E711
            | (ErpSalesOrder.doc_date == "")
            | (ErpSalesOrder.doc_date >= min_d)
        )
    rows = q.limit(max(1, int(limit or 3000))).all()
    scanned = bound = filled_no = skipped = 0
    for ln, _so in rows:
        scanned += 1
        # 已绑缺编号：只补显示编号
        if ln.bom_model_id and not (ln.bom_no or "").strip():
            bom = db.query(BomModel).filter(BomModel.id == int(ln.bom_model_id)).first()
            if bom:
                ln.bom_no = _s(bom.purchase_no or bom.model_code, 64)
                if ln.bom_no:
                    filled_no += 1
                    continue
            skipped += 1
            continue
        if ln.bom_model_id:
            skipped += 1
            continue
        bom_id = _resolve_bom_id(db, _s(ln.bom_no, 64), _s(ln.material_code, 128))
        if not bom_id:
            skipped += 1
            continue
        ln.bom_model_id = bom_id
        if not (ln.bom_no or "").strip():
            bom = db.query(BomModel).filter(BomModel.id == bom_id).first()
            if bom:
                ln.bom_no = _s(bom.purchase_no or bom.model_code, 64)
        bound += 1
    db.flush()
    return {"scanned": scanned, "bound": bound, "filled_no": filled_no, "skipped": skipped}


def sync_sales_orders(
    db: Session,
    client: Optional[KuguanwangClient] = None,
    *,
    page_size: int = 50,
    max_pages: int = 0,
    start_page: int = 1,
    with_details: bool = True,
    commit_every: int = 20,
    min_doc_date: str = "",
) -> dict[str, int]:
    """同步库管王销售单到 ErpSalesOrder。

    min_doc_date: YYYY-MM-DD；列表按 serialDate 倒序时，遇到更早单据即早停（API 日期筛选无效）。
    """
    client = client or KuguanwangClient()
    if not client.token:
        raise RuntimeError("缺少库管王 Token")

    min_d = _s(min_doc_date)[:10]
    created = updated = fetched = line_count = skipped = stopped_early = 0
    for raw in client.iter_sells(
        page_size=page_size,
        max_pages=max_pages,
        start_page=start_page,
        order_by="serialDate desc",
    ):
        doc_d = (_date(raw.get("serialDate") or raw.get("dataCreated")) or "")[:10]
        if min_d and doc_d and doc_d < min_d:
            # 倒序列表：本单及之后均早于窗口
            stopped_early = 1
            logger.info(
                "销售订单同步早停: so=%s doc_date=%s < min_doc_date=%s fetched=%s",
                raw.get("serialNo"),
                doc_d,
                min_d,
                fetched,
            )
            break

        fetched += 1
        so_no = _s(raw.get("serialNo"), 32)
        if not so_no:
            skipped += 1
            continue

        detail = raw
        details = raw.get("sellDetail") if isinstance(raw.get("sellDetail"), list) else None
        if with_details and raw.get("id") and not details:
            try:
                detail = client.get_sell_model(int(raw["id"])) or raw
                details = detail.get("sellDetail") if isinstance(detail.get("sellDetail"), list) else []
            except Exception as e:
                logger.warning("GetModel 失败 sell_id=%s: %s", raw.get("id"), e)
                details = []

        company_serial = _s(detail.get("companySerial"), 64)
        company_name = _s(detail.get("companyName"), 128)
        cust_id, cust_code, cust_name = _resolve_customer(db, company_serial, company_name)

        row = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == so_no).first()
        is_new = False
        if not row:
            row = ErpSalesOrder(so_no=so_no, created_at=_now(), created_by="kgw_sync")
            db.add(row)
            created += 1
            is_new = True
        else:
            updated += 1

        _apply_header(
            row,
            detail,
            created=is_new,
            customer_code=cust_code or company_serial,
            customer_name=cust_name or company_name,
        )
        row.customer_id = cust_id or row.customer_id
        if cust_code:
            row.customer_code = cust_code
        elif not (row.customer_code or "").strip() and row.customer_id:
            cust_row = db.query(ErpCustomer).filter(ErpCustomer.id == row.customer_id).first()
            if cust_row and (cust_row.code or "").strip():
                row.customer_code = _s(cust_row.code, 64)
        db.flush()

        stamp_serial = cust_code or company_serial or _s(row.customer_code, 64)
        stamp_name = cust_name or company_name or _s(row.customer_name, 128)

        if with_details:
            line_count += _replace_lines(
                db,
                row.id,
                details or [],
                company_serial=stamp_serial,
                company_name=stamp_name,
                so_no=so_no,
            )
            db.flush()
            apply_so_category_from_lines(db, row, default="board")
            _apply_tax_from_lines(db, row)
        else:
            cats = []
            names = []
            for d in details or []:
                if isinstance(d, dict):
                    cats.append(_s(d.get("catalogName") or d.get("goodsCatalogName"), 64))
                    names.append(_s(d.get("goodsName"), 256))
            row.order_category = infer_so_category(
                remark=row.remark or "",
                so_no=so_no,
                goods_categories=cats,
                material_names=names,
                default="board",
            )

        if commit_every and fetched % commit_every == 0:
            db.commit()
            logger.info(
                "销售订单同步进度: fetched=%s created=%s updated=%s lines=%s",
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
        "stopped_early": stopped_early,
        "min_doc_date": min_d or "",
        "start_page": start_page,
    }


def backfill_customer_po(
    db: Session,
    client: Optional[KuguanwangClient] = None,
    *,
    page_size: int = 50,
    max_pages: int = 0,
) -> dict[str, int]:
    """客户订单号 = 单号。空的直接用 so_no 回填，不调库管王。"""
    _ = client, page_size, max_pages
    updated = 0
    rows = db.query(ErpSalesOrder).all()
    for row in rows:
        so_no = (row.so_no or "").strip()
        if not so_no:
            continue
        if (row.external_po_no or "").strip() != so_no:
            row.external_po_no = so_no
            updated += 1
    db.flush()
    return {"fetched": len(rows), "updated": updated, "skipped": len(rows) - updated}


def repair_kgw_skip_eng_gate(db: Session) -> dict[str, int]:
    """把误同步成已确认、但从未工程核对、也无下游生产的库管王单收回待工程核对。

    已有加工单/排程任务的不收回，避免打断在制。
    """
    from models import ProductionOrder, PmcScheduleTask
    from sales_service import apply_so_status_name

    rows = (
        db.query(ErpSalesOrder)
        .filter(
            ErpSalesOrder.order_kind == "kgw_import",
            ErpSalesOrder.status.in_(("confirmed", "planning", "executing")),
        )
        .all()
    )
    scanned = repaired = skipped_downstream = skipped_real_eng = 0
    for so in rows:
        scanned += 1
        real_eng = bool(
            (getattr(so, "so_confirmed_by", None) or "").strip()
            or getattr(so, "eng_process_confirmed", False)
            or getattr(so, "so_confirmed_at", None)
            or getattr(so, "eng_process_confirmed_at", None)
        )
        if real_eng:
            skipped_real_eng += 1
            continue
        has_mo = (
            db.query(ProductionOrder.id)
            .filter(ProductionOrder.source_so_id == so.id, ProductionOrder.status != "void")
            .first()
        )
        has_task = (
            db.query(PmcScheduleTask.id)
            .filter(
                PmcScheduleTask.so_id == so.id,
                PmcScheduleTask.status.in_(("scheduled", "released", "running", "done", "hold")),
            )
            .first()
        )
        if has_mo or has_task:
            skipped_downstream += 1
            continue
        so.status = "pending_eng"
        apply_so_status_name(so)
        if hasattr(so, "eng_confirm_snapshot_json"):
            so.eng_confirm_snapshot_json = ""
        so.eng_process_confirmed = False
        so.eng_process_confirmed_by = ""
        so.eng_process_confirmed_at = None
        so.so_confirmed_by = ""
        so.so_confirmed_at = None
        repaired += 1
    db.flush()
    return {
        "scanned": scanned,
        "repaired": repaired,
        "skipped_downstream": skipped_downstream,
        "skipped_real_eng": skipped_real_eng,
    }


def backfill_goods_category(
    db: Session,
    client: Optional[KuguanwangClient] = None,
    *,
    commit_every: int = 20,
    max_orders: int = 0,
) -> dict[str, int]:
    """从库管王 catalogName 回填订单行货品类别（仅补空值）。"""
    client = client or KuguanwangClient()
    if not client.token:
        raise RuntimeError("缺少库管王 Token")

    q = (
        db.query(ErpSalesOrder)
        .filter(ErpSalesOrder.order_kind == "kgw_import")
        .order_by(ErpSalesOrder.id.desc())
    )
    if max_orders > 0:
        orders = q.limit(max_orders).all()
    else:
        orders = q.all()

    fetched = updated = skipped = failed = 0
    for so in orders:
        fetched += 1
        lines = (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.so_id == so.id)
            .all()
        )
        need = [ln for ln in lines if not (ln.goods_category or "").strip()]
        if not need:
            skipped += 1
            continue
        kgw_id = so.kgw_id
        if not kgw_id:
            key = _s(so.source_srm_line_key)
            if key.startswith("kgw:"):
                try:
                    kgw_id = int(key.split(":", 1)[1])
                except ValueError:
                    kgw_id = None
        if not kgw_id:
            skipped += 1
            continue
        try:
            data = client.post("/api/services/app/Sell/GetModel", {"id": int(kgw_id)}, retries=2)
            detail = data.get("result") if isinstance(data, dict) else {}
            if not isinstance(detail, dict):
                detail = {}
            details = detail.get("sellDetail") if isinstance(detail.get("sellDetail"), list) else []
            by_code: dict[str, str] = {}
            for raw in details:
                if not isinstance(raw, dict):
                    continue
                code = _s(raw.get("goodsSerial") or raw.get("goodsName"), 128)
                cat = _s(raw.get("catalogName") or raw.get("goodsCatalogName"), 64)
                if code and cat:
                    by_code[code] = cat
            n = 0
            for ln in need:
                cat = by_code.get((ln.material_code or "").strip())
                if cat:
                    ln.goods_category = cat
                    n += 1
            if n:
                updated += n
            else:
                skipped += 1
        except Exception as e:
            failed += 1
            logger.warning("回填货品类别失败 so=%s: %s", so.so_no, e)
        if commit_every and fetched % commit_every == 0:
            db.commit()
            logger.info("货品类别回填进度 fetched=%s updated_lines=%s", fetched, updated)
    db.flush()
    return {"fetched": fetched, "updated_lines": updated, "skipped": skipped, "failed": failed}


def fill_so_details_from_kgw(db: Session, so: ErpSalesOrder) -> int:
    """缺明细时从库管王 GetModel 补订单行。返回写入行数。"""
    existing = db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.so_id == so.id).count()
    if existing:
        return existing
    kgw_id = so.kgw_id
    if not kgw_id:
        key = _s(so.source_srm_line_key)
        if key.startswith("kgw:"):
            try:
                kgw_id = int(key.split(":", 1)[1])
            except ValueError:
                kgw_id = None
    if not kgw_id:
        return 0
    client = KuguanwangClient(timeout=45)
    try:
        data = client.post("/api/services/app/Sell/GetModel", {"id": int(kgw_id)}, retries=2)
        detail = data.get("result") if isinstance(data, dict) else {}
        if not isinstance(detail, dict):
            detail = {}
    except Exception as e:
        logger.warning("补销售明细失败 so=%s kgw_id=%s: %s", so.so_no, kgw_id, e)
        return 0
    finally:
        client.close()
    details = detail.get("sellDetail") if isinstance(detail.get("sellDetail"), list) else []
    so.external_po_no = so.so_no or _customer_po_from_kgw(detail)
    if not details:
        db.flush()
        return 0
    n = _replace_lines(db, so.id, details)
    db.flush()
    apply_so_category_from_lines(db, so, default="board")
    _apply_tax_from_lines(db, so)
    return n
