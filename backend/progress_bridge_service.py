"""把 EMS 销售订单 / 加工单挂到「生产进度」板（srm_orders）。

规则：
- 进度行必须以系统里已有的销售订单（或已挂销售的加工单）为准，不对不上的单瞎造。
- 优先一行对应一张销售订单行；若有加工单，回写工单号与入库/领料进度。
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from models import ErpSalesOrder, ErpSalesOrderLine, ProductionOrder, SrmOrder

# 生产进度板用的客户分区：与旧飞力仕等客户过滤并列，不互相覆盖
EMS_CUSTOMER_ID = "ems_main"
EMS_DATA_SOURCE = "EMS主链"
EMS_SO_DATA_SOURCE = "EMS销售"

OPEN_SO_STATUSES = ("confirmed", "planning", "executing", "partial_shipped")

_SO_STATUS_NAME = {
    "draft": "草稿",
    "confirmed": "已确认",
    "planning": "计划中",
    "executing": "执行中",
    "partial_shipped": "部分出货",
    "done": "已完成",
    "closed": "已结案",
    "void": "作废",
}


def _mo_line_key(mo: ProductionOrder) -> str:
    return f"ems|{mo.mo_no}"


def _so_line_key(so_id: int, line_id: int) -> str:
    return f"ems_so|{int(so_id)}|{int(line_id)}"


def _status_name(mo: ProductionOrder) -> str:
    mapping = {
        "draft": "草稿",
        "released": "已下达",
        "issuing": "领料中",
        "in_process": "生产中",
        "qa": "质检",
        "fg_done": "已入库",
        "closed": "已结案",
        "void": "作废",
    }
    return mapping.get(mo.status, mo.status or "进行中")


def _progress_customer_id(customer_code: str) -> str:
    code = (customer_code or "").strip()
    if not code:
        return EMS_CUSTOMER_ID
    # A096-1 → 进度板按主码 A096 归类，便于筛选
    base = code.split("-", 1)[0].strip().upper() or code
    return f"ems:{base}"


def _best_mo_for_qty(cands: list[ProductionOrder], line_qty: float) -> Optional[ProductionOrder]:
    """同料多行时必须数量一致才挂加工单；禁止 500/200 行共用 510 那张单。"""
    if not cands:
        return None
    exact = [m for m in cands if abs(float(m.qty or 0) - float(line_qty or 0)) <= 1e-6]
    if not exact:
        return None
    return max(exact, key=lambda m: int(m.id or 0))


def _so_has_production_anchor(db: Session, so_id: int) -> bool:
    """草稿单若已挂加工单或已齐套锁料，进度必须留 ems_so 投影。"""
    sid = int(so_id or 0)
    if sid <= 0:
        return False
    mo_hit = (
        db.query(ProductionOrder.id)
        .filter(
            ProductionOrder.status != "void",
            ProductionOrder.source_so_id == sid,
        )
        .limit(1)
        .first()
    )
    if mo_hit:
        return True
    try:
        from models import SoMaterialLock

        lock_hit = (
            db.query(SoMaterialLock.id)
            .filter(SoMaterialLock.so_id == sid, SoMaterialLock.status == "posted")
            .limit(1)
            .first()
        )
        if lock_hit:
            return True
    except Exception:
        pass
    return False


def _so_should_project_progress(db: Session, so: ErpSalesOrder) -> bool:
    """是否应保留/写入 ems_so 进度投影。"""
    st = (so.status or "").strip()
    if st == "void":
        return False
    if st in (*OPEN_SO_STATUSES, "done", "closed"):
        return True
    # 草稿也可齐套锁料并下推加工：有锚点则必须投影，禁止清成 ems|MO 孤儿
    if st in ("draft", "pending_finance", "pending_eng"):
        return _so_has_production_anchor(db, int(so.id))
    return False


def _find_so_line_for_mo(db: Session, mo: ProductionOrder) -> tuple[Optional[ErpSalesOrder], Optional[ErpSalesOrderLine]]:
    from engineering_service import normalize_code

    so: Optional[ErpSalesOrder] = None
    if mo.source_so_id:
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == mo.source_so_id).first()
    if not so and (mo.source_so_no or "").strip():
        so_no = (mo.source_so_no or "").strip()
        so = (
            db.query(ErpSalesOrder)
            .filter(
                (ErpSalesOrder.so_no == so_no) | (ErpSalesOrder.external_po_no == so_no)
            )
            .first()
        )
    if not so:
        return None, None
    # 优先按加工单上的销售行 id
    lid = int(getattr(mo, "source_so_line_id", None) or 0)
    if lid > 0:
        hit = (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.id == lid, ErpSalesOrderLine.so_id == so.id)
            .first()
        )
        if hit:
            return so, hit
    code = normalize_code(mo.material_code)
    line = None
    if code:
        lines = (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.so_id == so.id)
            .order_by(ErpSalesOrderLine.id.asc())
            .all()
        )
        cands = [ln for ln in lines if normalize_code(ln.material_code) == code]
        if cands:
            mo_qty = float(mo.qty or 0)
            exact = [ln for ln in cands if abs(float(ln.qty or 0) - mo_qty) <= 1e-6]
            # 同料多行无精确数量时不猜第一行，避免串挂
            line = exact[0] if exact else (cands[0] if len(cands) == 1 else None)
    # 禁止：无同料号时落到订单第一行（会把 A 机型进度写到 B 行）
    return so, line


def _find_mo_for_so_line(
    db: Session, so: ErpSalesOrder, line: ErpSalesOrderLine
) -> Optional[ProductionOrder]:
    """同销售单 + 销售行优先；同料多行禁止串挂到其它行的加工单。"""
    code = (line.material_code or "").strip()
    if not code:
        return None
    line_qty = float(line.qty or 0)
    lid = int(line.id or 0)
    if lid > 0:
        by_line = (
            db.query(ProductionOrder)
            .filter(
                ProductionOrder.status != "void",
                ProductionOrder.source_so_id == so.id,
                ProductionOrder.source_so_line_id == lid,
            )
            .order_by(ProductionOrder.id.desc())
            .first()
        )
        if by_line:
            return by_line
    cands = (
        db.query(ProductionOrder)
        .filter(
            ProductionOrder.status != "void",
            ProductionOrder.source_so_id == so.id,
            ProductionOrder.material_code == code,
        )
        .order_by(ProductionOrder.id.desc())
        .all()
    )
    # 已挂其它销售行的加工单不可再给本行用
    unbound = [
        m
        for m in cands
        if not int(getattr(m, "source_so_line_id", None) or 0)
        or int(getattr(m, "source_so_line_id", None) or 0) == lid
    ]
    mo = _best_mo_for_qty(unbound, line_qty)
    if mo:
        return mo
    # 仅挂了销售单号、未挂 id 的加工单
    so_no = (so.so_no or "").strip()
    if so_no:
        cands2 = (
            db.query(ProductionOrder)
            .filter(
                ProductionOrder.status != "void",
                ProductionOrder.source_so_no == so_no,
                ProductionOrder.material_code == code,
            )
            .order_by(ProductionOrder.id.desc())
            .all()
        )
        unbound2 = [
            m
            for m in cands2
            if not int(getattr(m, "source_so_line_id", None) or 0)
            or int(getattr(m, "source_so_line_id", None) or 0) == lid
        ]
        return _best_mo_for_qty(unbound2, line_qty)
    return None


def upsert_progress_from_so_line(
    db: Session,
    so: ErpSalesOrder,
    line: ErpSalesOrderLine,
    *,
    mo: Optional[ProductionOrder] = None,
) -> Optional[SrmOrder]:
    """由销售订单行写入进度；若有对应加工单则带上工单进度。"""
    if not so or not line:
        return None
    if (so.status or "") == "void":
        return None
    so_no = (so.so_no or "").strip()
    if not so_no:
        return None

    if mo is None:
        mo = _find_mo_for_so_line(db, so, line)

    line_key = _so_line_key(so.id, line.id)
    row = db.query(SrmOrder).filter(SrmOrder.line_key == line_key).first()
    if not row:
        row = SrmOrder(line_key=line_key)
        db.add(row)

    qty = float(line.qty or 0)
    shipped = float(line.shipped_qty or line.shipped_total or 0)
    fg = float(mo.fg_qty or 0) if mo else 0.0
    issued = float(mo.issued_sets or 0) if mo else 0.0
    # 入库优先用加工单完工数，否则用已发货近似
    output = fg if mo else shipped
    doc_date = (so.doc_date or so.delivery_date or "")[:32] or datetime.utcnow().strftime("%Y-%m-%d")
    due = (line.due_date or so.delivery_date or "").strip()[:32]

    # 一单到底/包装按「外部 PO 优先，否则销售单号」对齐，与 flowSeedQ 一致
    ext = (getattr(so, "external_po_no", None) or "").strip()
    row.purchase_no = ext or so_no
    row.purchase_seq = str(line.sort_order or line.id or 1)
    row.purchase_phase_seq = "1"
    row.workorder_no = (mo.mo_no if mo else "") or ""
    row.product_goods_no = (line.material_code or "")[:128]
    row.product_goods_name = (line.material_name or "")[:256]
    row.product_spec = (line.spec or "")[:512]
    row.batch_pur_qty = qty
    row.delivery_qty = shipped
    row.receive_qty = issued
    row.un_delivery_qty = max(0.0, qty - shipped)
    row.un_receive_qty = max(0.0, qty - issued) if mo else max(0.0, qty - shipped)
    row.output_qty = output
    row.collected_sets_qty = issued
    row.doc_date = doc_date
    row.purchase_date = doc_date
    row.expect_arrival_date = due
    row.order_type_name = "EMS销售" if not mo else "EMS加工"
    if mo:
        row.srm_status = mo.status
        row.srm_status_name = _status_name(mo)
        row.is_completed = mo.status in ("closed", "fg_done") and (
            so.status in ("done", "closed") or shipped + 1e-6 >= qty > 0
        )
    else:
        row.srm_status = so.status or ""
        row.srm_status_name = _SO_STATUS_NAME.get(so.status or "", so.status_name or so.status or "")
        # 进行中的销售单一律算未完成，避免已发数量把执行中订单挡在「未完成」列表外
        if so.status in ("confirmed", "planning", "executing", "partial_shipped"):
            row.is_completed = False
        else:
            row.is_completed = so.status in ("done", "closed") or (shipped + 1e-6 >= qty > 0 and qty > 0)
    row.data_source = EMS_SO_DATA_SOURCE
    row.customer_name = (so.customer_name or "").strip() or "EMS"
    row.customer_id = _progress_customer_id(so.customer_code or "")
    remark_bits = [
        f"SO:{so_no}" if so_no else "",
        f"PO:{ext}" if ext and ext != so_no else "",
        mo.mo_no if mo else "",
        line.goods_category or "",
    ]
    row.remark = (" / ".join(x for x in remark_bits if x).strip(" /") or None)
    if len(row.remark or "") > 128:
        row.remark = (row.remark or "")[:128]
    row.bom_model_id = line.bom_model_id or (mo.bom_model_id if mo else None)
    row.biz_kind = "processing"
    row.synced_at = datetime.utcnow()
    db.flush()
    # 曾落成 ems|加工单号 的孤儿行：已有正式 ems_so 键后删掉，避免齐套列对不上
    if mo and (mo.mo_no or "").strip():
        orphan = (
            db.query(SrmOrder)
            .filter(SrmOrder.line_key == _mo_line_key(mo))
            .first()
        )
        if orphan and orphan.line_key != row.line_key:
            db.delete(orphan)
            db.flush()
    return row


def _parse_ems_so_line_key(line_key: str) -> tuple[int, int] | None:
    key = (line_key or "").strip()
    if not key.startswith("ems_so|"):
        return None
    parts = key.split("|")
    if len(parts) < 3:
        return None
    try:
        return int(parts[1]), int(parts[2])
    except ValueError:
        return None


def clear_progress_for_so(db: Session, so_or_id: ErpSalesOrder | int) -> int:
    """反审回草稿/作废前：清掉本单全部 EMS 进度投影（只认最新确认版）。"""
    so_id = int(so_or_id.id if isinstance(so_or_id, ErpSalesOrder) else so_or_id)
    if so_id <= 0:
        return 0
    n = (
        db.query(SrmOrder)
        .filter(SrmOrder.line_key.like(f"ems_so|{so_id}|%"))
        .delete(synchronize_session=False)
    )
    db.flush()
    return int(n or 0)


def prune_stale_progress_for_so(db: Session, so: ErpSalesOrder, *, keep_line_ids: set[int] | None = None) -> int:
    """删掉本单已不存在的销售行投影（反审改行/重建后的过期 line_key）。"""
    if not so or not so.id:
        return 0
    so_id = int(so.id)
    if keep_line_ids is None:
        keep_line_ids = {
            int(ln.id)
            for ln in db.query(ErpSalesOrderLine.id).filter(ErpSalesOrderLine.so_id == so_id).all()
            if ln.id
        }
    stale: list[SrmOrder] = []
    for row in db.query(SrmOrder).filter(SrmOrder.line_key.like(f"ems_so|{so_id}|%")).all():
        parsed = _parse_ems_so_line_key(row.line_key)
        if not parsed:
            stale.append(row)
            continue
        _, line_id = parsed
        if line_id not in keep_line_ids:
            stale.append(row)
    for row in stale:
        db.delete(row)
    if stale:
        db.flush()
    return len(stale)


def prune_orphan_ems_so_progress(db: Session, *, limit: int = 5000) -> int:
    """全局清扫：line_key 指向已删销售行的过期投影。"""
    rows = (
        db.query(SrmOrder)
        .filter(SrmOrder.line_key.like("ems_so|%"))
        .order_by(SrmOrder.id.desc())
        .limit(max(1, int(limit)))
        .all()
    )
    if not rows:
        return 0
    so_ids = set()
    line_ids = set()
    parsed_rows: list[tuple[SrmOrder, int, int]] = []
    for row in rows:
        parsed = _parse_ems_so_line_key(row.line_key)
        if not parsed:
            continue
        so_id, line_id = parsed
        so_ids.add(so_id)
        line_ids.add(line_id)
        parsed_rows.append((row, so_id, line_id))
    if not parsed_rows:
        return 0
    live_line_ids = {
        int(r.id)
        for r in db.query(ErpSalesOrderLine.id).filter(ErpSalesOrderLine.id.in_(list(line_ids))).all()
        if r.id
    }
    # 销售单已不存在 / 作废：删投影；草稿但已挂加工/锁料：保留
    so_rows = (
        db.query(ErpSalesOrder)
        .filter(ErpSalesOrder.id.in_(list(so_ids)))
        .all()
    )
    live_so_open = {int(s.id) for s in so_rows if _so_should_project_progress(db, s)}
    n = 0
    for row, so_id, line_id in parsed_rows:
        if so_id not in live_so_open or line_id not in live_line_ids:
            db.delete(row)
            n += 1
    if n:
        db.flush()
    return n


def ensure_progress_for_so(db: Session, so_or_id: ErpSalesOrder | int) -> list[SrmOrder]:
    """写入一单到底进度行（唯一身份 ems_so|{so_id}|{line_id}）。

    已确认/在产单必投影；草稿仅当已挂加工单或已齐套锁料时投影（避免清投影后掉成 ems|MO）。
    """
    if isinstance(so_or_id, int):
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == int(so_or_id)).first()
    else:
        so = so_or_id
    if not so:
        return []
    if not _so_should_project_progress(db, so):
        # 无生产锚点的草稿/待审：清投影；已有加工/锁料的草稿不进这里
        st = (so.status or "").strip()
        if st in ("void", "draft", "pending_finance", "pending_eng"):
            clear_progress_for_so(db, so)
        return []
    lines = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id == so.id)
        .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
        .all()
    )
    keep_ids: set[int] = set()
    out: list[SrmOrder] = []
    for ln in lines:
        if float(ln.qty or 0) <= 0:
            continue
        if not (ln.material_code or ln.material_name or "").strip():
            continue
        keep_ids.add(int(ln.id))
        row = upsert_progress_from_so_line(db, so, ln)
        if row:
            out.append(row)
    prune_stale_progress_for_so(db, so, keep_line_ids=keep_ids)
    # 正式键写好后，清掉同单同料的 ems|MO 孤儿
    heal_mo_keyed_progress_orphans(db, so_id=int(so.id), limit=200)
    return out


def heal_mo_keyed_progress_orphans(
    db: Session,
    *,
    so_id: int | None = None,
    limit: int = 2000,
) -> dict[str, int]:
    """把 ems|加工单号 孤儿迁回 ems_so|…；能挂销售行的一律迁，迁不了的保留。"""
    q = db.query(SrmOrder).filter(SrmOrder.line_key.like("ems|MO%"))
    if so_id and int(so_id) > 0:
        so = db.get(ErpSalesOrder, int(so_id))
        so_no = (so.so_no or "").strip() if so else ""
        ext = (getattr(so, "external_po_no", None) or "").strip() if so else ""
        keys = [k for k in (so_no, ext) if k]
        if keys:
            from sqlalchemy import or_

            q = q.filter(or_(*[SrmOrder.purchase_no == k for k in keys]))
        else:
            return {"scanned": 0, "healed": 0, "left": 0}
    rows = q.order_by(SrmOrder.id.desc()).limit(max(1, int(limit or 2000))).all()
    healed = 0
    for row in rows:
        mo_no = (row.workorder_no or "").strip()
        if not mo_no:
            lk = (row.line_key or "").strip()
            if lk.startswith("ems|"):
                mo_no = lk.split("|", 1)[-1].strip()
        if not mo_no:
            continue
        mo = (
            db.query(ProductionOrder)
            .filter(ProductionOrder.mo_no == mo_no, ProductionOrder.status != "void")
            .first()
        )
        if not mo:
            continue
        new_row = upsert_progress_from_mo(db, mo)
        if new_row and (new_row.line_key or "").startswith("ems_so|"):
            healed += 1
    left = (
        db.query(SrmOrder)
        .filter(SrmOrder.line_key.like("ems|MO%"))
        .count()
    )
    return {"scanned": len(rows), "healed": healed, "left": int(left or 0)}


def ensure_progress_for_so_line_key(db: Session, line_key: str) -> Optional[SrmOrder]:
    """包装/PDA 用：ems_so|{so_id}|{line_id} 不存在时现场生成投影。"""
    key = (line_key or "").strip()
    if not key.startswith("ems_so|"):
        return None
    parts = key.split("|")
    if len(parts) < 3:
        return None
    try:
        so_id = int(parts[1])
        line_id = int(parts[2])
    except ValueError:
        return None
    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
    line = db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.id == line_id, ErpSalesOrderLine.so_id == so_id).first()
    if not so or not line:
        return None
    return upsert_progress_from_so_line(db, so, line)


def upsert_progress_from_mo(db: Session, mo: ProductionOrder) -> Optional[SrmOrder]:
    """由加工单写入/更新生产进度行。

    有对应销售订单行时，写入 ems_so|… 行（与销售回填同一套键）；
    否则退回 ems|加工单号，仍可跟踪无销售挂靠的加工单。
    """
    if not mo or mo.status == "void":
        row = db.query(SrmOrder).filter(SrmOrder.line_key == _mo_line_key(mo)).first() if mo else None
        if row:
            row.is_completed = True
            row.srm_status = mo.status
            row.srm_status_name = _status_name(mo)
            row.synced_at = datetime.utcnow()
            db.flush()
        return row

    so, line = _find_so_line_for_mo(db, mo)
    if so and line:
        return upsert_progress_from_so_line(db, so, line, mo=mo)

    # 无销售对应：仅加工单跟踪
    purchase_no = (mo.source_so_no or mo.mo_no or "").strip()
    if not purchase_no:
        return None

    line_key = _mo_line_key(mo)
    row = db.query(SrmOrder).filter(SrmOrder.line_key == line_key).first()
    qty = float(mo.qty or 0)
    fg = float(mo.fg_qty or 0)
    issued = float(mo.issued_sets or 0)
    due = (mo.due_date or "").strip()[:32]
    doc_date = due or datetime.utcnow().strftime("%Y-%m-%d")

    if not row:
        row = SrmOrder(line_key=line_key)
        db.add(row)

    row.purchase_no = purchase_no
    row.purchase_seq = "1"
    row.purchase_phase_seq = "1"
    row.workorder_no = mo.mo_no
    row.product_goods_no = mo.material_code or ""
    row.product_goods_name = mo.material_name or ""
    row.product_spec = ""
    row.batch_pur_qty = qty
    row.delivery_qty = fg
    row.receive_qty = issued
    row.un_delivery_qty = max(0.0, qty - fg)
    row.un_receive_qty = max(0.0, qty - issued)
    row.output_qty = fg
    row.collected_sets_qty = issued
    row.doc_date = doc_date
    row.purchase_date = doc_date
    row.expect_arrival_date = due
    row.order_type_name = "EMS加工"
    row.srm_status = mo.status
    row.srm_status_name = _status_name(mo)
    row.is_completed = mo.status in ("closed", "fg_done")
    row.data_source = EMS_DATA_SOURCE
    row.customer_name = "EMS"
    row.customer_id = EMS_CUSTOMER_ID
    row.remark = (f"{mo.source_plan_no or ''} / {mo.mo_no}".strip(" /") or None)
    row.bom_model_id = mo.bom_model_id
    row.biz_kind = "processing"
    row.synced_at = datetime.utcnow()
    db.flush()
    return row


def sync_progress_shipped_from_so(db: Session, so_id: int) -> int:
    """出库/发货后，把销售订单已发数量回写到生产进度行。"""
    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
    if not so:
        return 0
    lines = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id == so_id)
        .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
        .all()
    )
    n = 0
    for ln in lines:
        if upsert_progress_from_so_line(db, so, ln):
            n += 1
    db.flush()
    return n


def backfill_progress_from_mos(
    db: Session,
    *,
    only_linked: bool = True,
    commit_every: int = 500,
    limit: int = 0,
) -> dict:
    """把已有加工单回填到生产进度。默认只回填已挂销售订单的。"""
    q = db.query(ProductionOrder).filter(ProductionOrder.status != "void")
    if only_linked:
        q = q.filter(
            (ProductionOrder.source_so_id.isnot(None))
            | ((ProductionOrder.source_so_no.isnot(None)) & (ProductionOrder.source_so_no != ""))
        )
    rows = q.order_by(ProductionOrder.id.asc()).all()
    n = 0
    with_wo = 0
    for mo in rows:
        row = upsert_progress_from_mo(db, mo)
        if row:
            n += 1
            if (row.workorder_no or "").strip():
                with_wo += 1
        if commit_every and n and n % commit_every == 0:
            db.commit()
        if limit and n >= limit:
            db.flush()
            return {"mos": len(rows), "upserted": n, "with_workorder": with_wo, "limited": True}
    db.flush()
    return {"mos": len(rows), "upserted": n, "with_workorder": with_wo, "limited": False}


def fill_missing_workorder_nos(
    db: Session,
    *,
    only_incomplete: bool = True,
    commit_every: int = 1000,
    limit: int = 0,
) -> dict:
    """给已有进度行补工单号：purchase_no / 销售单号 ↔ MO.source_so_no。

    一 SO 多 MO 时取 id 最大的非作废加工单（主工单）。
    不新建进度行，只补空 workorder_no。
    """
    from sqlalchemy import or_

    mo_rows = (
        db.query(ProductionOrder.source_so_no, ProductionOrder.mo_no, ProductionOrder.id)
        .filter(
            ProductionOrder.status != "void",
            ProductionOrder.source_so_no.isnot(None),
            ProductionOrder.source_so_no != "",
        )
        .order_by(ProductionOrder.id.asc())
        .all()
    )
    so_to_mo: dict[str, str] = {}
    for so_no, mo_no, _mid in mo_rows:
        key = (so_no or "").strip()
        if key and mo_no:
            so_to_mo[key] = (mo_no or "").strip()

    q = db.query(SrmOrder).filter(or_(SrmOrder.workorder_no.is_(None), SrmOrder.workorder_no == ""))
    if only_incomplete:
        q = q.filter(SrmOrder.is_completed.is_(False))
    scanned = updated = skipped = 0
    # 分批按 id，避免一次拉全表
    last_id = 0
    batch = 800
    while True:
        chunk = (
            q.filter(SrmOrder.id > last_id)
            .order_by(SrmOrder.id.asc())
            .limit(batch)
            .all()
        )
        if not chunk:
            break
        for row in chunk:
            last_id = int(row.id)
            scanned += 1
            pn = (row.purchase_no or "").strip()
            mo_no = so_to_mo.get(pn) if pn else ""
            if not mo_no:
                skipped += 1
                continue
            row.workorder_no = mo_no
            # 有工单则标为 EMS 加工态备注保留
            if not (row.order_type_name or "").strip():
                row.order_type_name = "EMS加工"
            row.synced_at = datetime.utcnow()
            updated += 1
            if commit_every and updated % commit_every == 0:
                db.commit()
            if limit and updated >= limit:
                db.flush()
                return {
                    "mo_so_keys": len(so_to_mo),
                    "scanned": scanned,
                    "updated": updated,
                    "skipped": skipped,
                    "limited": True,
                }
        db.flush()
    db.flush()
    return {
        "mo_so_keys": len(so_to_mo),
        "scanned": scanned,
        "updated": updated,
        "skipped": skipped,
        "limited": False,
    }


def workorder_coverage_report(db: Session) -> dict:
    """未结案进度行工单号覆盖率（验收用）。"""
    from sqlalchemy import func

    incomplete = (
        db.query(func.count(SrmOrder.id)).filter(SrmOrder.is_completed.is_(False)).scalar() or 0
    )
    with_wo = (
        db.query(func.count(SrmOrder.id))
        .filter(
            SrmOrder.is_completed.is_(False),
            SrmOrder.workorder_no.isnot(None),
            SrmOrder.workorder_no != "",
        )
        .scalar()
        or 0
    )
    # 能挂靠：未结案且 purchase_no 落在已挂销售的加工单 source_so_no 集合
    so_keys = {
        (r[0] or "").strip()
        for r in db.query(ProductionOrder.source_so_no)
        .filter(
            ProductionOrder.status != "void",
            ProductionOrder.source_so_no.isnot(None),
            ProductionOrder.source_so_no != "",
        )
        .distinct()
        .all()
        if (r[0] or "").strip()
    }
    linkable = updated_like = 0
    if so_keys:
        # 分片 IN，避免 SQLite 参数过多
        keys = list(so_keys)
        chunk = 500
        for i in range(0, len(keys), chunk):
            part = keys[i : i + chunk]
            linkable += (
                db.query(func.count(SrmOrder.id))
                .filter(SrmOrder.is_completed.is_(False), SrmOrder.purchase_no.in_(part))
                .scalar()
                or 0
            )
            updated_like += (
                db.query(func.count(SrmOrder.id))
                .filter(
                    SrmOrder.is_completed.is_(False),
                    SrmOrder.purchase_no.in_(part),
                    SrmOrder.workorder_no.isnot(None),
                    SrmOrder.workorder_no != "",
                )
                .scalar()
                or 0
            )
    pct_all = round(100.0 * with_wo / incomplete, 1) if incomplete else 0.0
    pct_linkable = round(100.0 * updated_like / linkable, 1) if linkable else 0.0
    return {
        "incomplete": int(incomplete),
        "with_workorder": int(with_wo),
        "coverage_pct": pct_all,
        "linkable_incomplete": int(linkable),
        "linkable_with_workorder": int(updated_like),
        "linkable_coverage_pct": pct_linkable,
        "mo_so_keys": len(so_keys),
    }


def backfill_progress_from_sales(
    db: Session,
    *,
    statuses: tuple[str, ...] | list[str] | None = None,
    so_ids: list[int] | None = None,
    only_with_mo: bool = False,
    commit_every: int = 500,
    limit: int = 0,
) -> dict:
    """把已有销售订单行回填到生产进度（必须能对应到 ErpSalesOrder）。

    only_with_mo=True：只写入已有对应加工单的销售行。
    """
    allow = tuple(statuses or OPEN_SO_STATUSES)
    so_q = db.query(ErpSalesOrder).filter(ErpSalesOrder.status.in_(allow))
    if so_ids:
        so_q = so_q.filter(ErpSalesOrder.id.in_(so_ids))
    orders = so_q.order_by(ErpSalesOrder.id.asc()).all()
    scanned = upserted = with_mo = skipped = 0
    for so in orders:
        lines = (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.so_id == so.id)
            .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
            .all()
        )
        for ln in lines:
            if float(ln.qty or 0) <= 0:
                skipped += 1
                continue
            if not (ln.material_code or ln.material_name or "").strip():
                skipped += 1
                continue
            mo = _find_mo_for_so_line(db, so, ln)
            if only_with_mo and not mo:
                skipped += 1
                continue
            scanned += 1
            if mo:
                with_mo += 1
            if upsert_progress_from_so_line(db, so, ln, mo=mo):
                upserted += 1
            if commit_every and upserted % commit_every == 0:
                db.commit()
            if limit and upserted >= limit:
                db.flush()
                return {
                    "orders": len(orders),
                    "scanned": scanned,
                    "upserted": upserted,
                    "with_mo": with_mo,
                    "skipped": skipped,
                    "limited": True,
                }
    db.flush()
    return {
        "orders": len(orders),
        "scanned": scanned,
        "upserted": upserted,
        "with_mo": with_mo,
        "skipped": skipped,
        "limited": False,
    }
