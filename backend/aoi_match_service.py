"""AOI 采集结果挂靠：从报文解析机型，并把 prodNo 解析成 EMS 采购单号。"""
from __future__ import annotations

import re
from typing import Any, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from models import ErpSalesOrder, LaserBatch, SrmOrder  # noqa: F401 — ErpSalesOrder used in helpers
from pcba_barcode import parse_pcba_barcode

# programName 例：A103-315401923-V3.3_华帝…_T1.csv-261008-1
_PROG_RE = re.compile(
    r"(?P<head>[A-Za-z0-9]+)-(?P<mat>\d{6,12})-V?(?P<ver>[\d.]+)",
    re.I,
)
# 板号 315401923.S002489.2610050434 → 料号段
_PCB_MAT_RE = re.compile(r"^(?P<mat>\d{6,12})(?:[.\-_]|$)")
# 客户板号：B14140624 2609300673-J / B14140624-2609300673 → 前段料号
_PCB_SPACE_MAT_RE = re.compile(
    r"^(?P<mat>[A-Za-z]?\d{6,14})(?:\s+|[-_])(?P<tail>.+)$"
)
# SwiftMOM / AOI 工单号常见带行号后缀：PO80-260917001-4 → PO80-260917001
_PO_LINE_SUFFIX_RE = re.compile(r"-\d{1,4}$")


def prod_no_candidates(prod_no: str) -> list[str]:
    """工单号候选：原号 + 去掉末尾行号后缀。"""
    prod = (prod_no or "").strip()
    if not prod:
        return []
    out = [prod]
    base = _PO_LINE_SUFFIX_RE.sub("", prod)
    if base and base != prod and len(base) >= 6:
        out.append(base)
    return out


def _pick(d: dict[str, Any], *keys: str) -> str:
    lower = {str(k).lower(): v for k, v in d.items()}
    for k in keys:
        if k in d and d[k] is not None and str(d[k]).strip():
            return str(d[k]).strip()
        v = lower.get(k.lower())
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


def extract_model_code(payload: dict[str, Any], *, barcode: str = "") -> str:
    """尽量从程序名 / 板号 / 标准镭雕条码解析机型或料号，供进度挂靠。"""
    code = (barcode or _pick(payload, "pcbSeq", "barcode", "sn")).strip()
    # 客户板号前段料号优先（勿被程序名里的日期段盖掉）
    m_sp = _PCB_SPACE_MAT_RE.match(code)
    if m_sp:
        return m_sp.group("mat").strip().upper()

    parsed = parse_pcba_barcode(barcode)
    if parsed and parsed.get("model_code_guess"):
        return str(parsed["model_code_guess"]).strip()

    for key in ("itemNo", "modelCode", "model_code", "goodsNo", "productName", "itemName"):
        v = _pick(payload, key)
        if not v or len(v) < 4:
            continue
        # itemName 常是品名（SEVV9…），优先像料号的字段
        if key in ("productName", "itemName") and not re.search(r"\d{5,}", v):
            continue
        m_name = _PCB_SPACE_MAT_RE.match(v) or _PCB_MAT_RE.match(v)
        if m_name:
            return m_name.group("mat").strip().upper()
        if re.fullmatch(r"[A-Za-z]?\d{6,14}", v.strip()):
            return v.strip().upper()

    prog = _pick(payload, "programName", "program", "recipeName")
    if prog:
        # 去掉路径与扩展
        base = prog.replace("\\", "/").rsplit("/", 1)[-1]
        base = re.split(r"\.csv|\.txt|\.xlsx?", base, maxsplit=1, flags=re.I)[0]
        m = _PROG_RE.search(base)
        if m:
            # 优先料号（与板号前缀一致，利于对 product_goods_no）
            return m.group("mat")

    m2 = _PCB_MAT_RE.match(code)
    if m2:
        return m2.group("mat")
    return ""


def _srm_active(r: SrmOrder) -> bool:
    """未结案且未交齐，视为在制。"""
    if bool(getattr(r, "is_completed", False)):
        return False
    try:
        un_d = float(getattr(r, "un_delivery_qty", 0) or 0)
    except (TypeError, ValueError):
        un_d = 0.0
    if un_d > 0:
        return True
    try:
        batch = float(getattr(r, "batch_pur_qty", 0) or 0)
        delivered = float(getattr(r, "delivery_qty", 0) or 0)
    except (TypeError, ValueError):
        return not bool(getattr(r, "is_completed", False))
    return batch > 0 and delivered < batch


def _pick_best_srm(db: Session, rows: list[SrmOrder], *, model: str = "") -> Optional[SrmOrder]:
    """多采购单同机型时消歧：在制优先 → 已有 AOI 活跃 → 单据日期新 → id 大。"""
    if not rows:
        return None
    # 按采购单去重，保留每单代表性一行
    by_pn: dict[str, SrmOrder] = {}
    for r in rows:
        pn = (r.purchase_no or "").strip()
        if not pn:
            continue
        prev = by_pn.get(pn)
        if prev is None or (r.id or 0) > (prev.id or 0):
            by_pn[pn] = r
    uniq = list(by_pn.values())
    if len(uniq) == 1:
        return uniq[0]

    active = [r for r in uniq if _srm_active(r)]
    pool = active or [r for r in uniq if not bool(r.is_completed)] or uniq

    aoi_hits: set[str] = set()
    mat = (model or "").strip()
    if mat and pool:
        try:
            from models import AoiBoardResult

            pns = [(r.purchase_no or "").strip() for r in pool]
            for pn, in (
                db.query(AoiBoardResult.purchase_no)
                .filter(AoiBoardResult.purchase_no.in_(pns))
                .filter(AoiBoardResult.model_code == mat)
                .distinct()
                .all()
            ):
                if pn:
                    aoi_hits.add(str(pn).strip())
        except Exception:
            pass

    def _score(r: SrmOrder) -> tuple:
        pn = (r.purchase_no or "").strip()
        date_s = (r.purchase_date or r.doc_date or "") or ""
        return (
            1 if _srm_active(r) else 0,
            1 if pn in aoi_hits else 0,
            date_s,
            int(r.id or 0),
        )

    pool.sort(key=_score, reverse=True)
    return pool[0]


def _srm_by_model(
    db: Session,
    model: str,
    *,
    purchase_nos: Optional[list[str]] = None,
    incomplete_only: bool = True,
) -> Optional[SrmOrder]:
    """按机型/料号找进度行；多单时按在制/活跃度消歧。"""
    mat = (model or "").strip()
    if not mat or len(mat) < 5:
        return None
    q = db.query(SrmOrder).filter(SrmOrder.product_goods_no == mat)
    if purchase_nos:
        q = q.filter(SrmOrder.purchase_no.in_(purchase_nos))
    if incomplete_only:
        q = q.filter(SrmOrder.is_completed.is_(False))
    hit = _pick_best_srm(db, q.order_by(SrmOrder.id.desc()).limit(40).all(), model=mat)
    if hit:
        return hit
    if incomplete_only:
        q2 = db.query(SrmOrder).filter(SrmOrder.product_goods_no == mat)
        if purchase_nos:
            q2 = q2.filter(SrmOrder.purchase_no.in_(purchase_nos))
        hit = _pick_best_srm(db, q2.order_by(SrmOrder.id.desc()).limit(40).all(), model=mat)
        if hit:
            return hit
    q3 = db.query(SrmOrder).filter(
        or_(
            SrmOrder.product_goods_no.like(f"%{mat}%"),
            SrmOrder.product_goods_name.like(f"%{mat}%"),
        )
    )
    if purchase_nos:
        q3 = q3.filter(SrmOrder.purchase_no.in_(purchase_nos))
    if incomplete_only:
        q3 = q3.filter(SrmOrder.is_completed.is_(False))
    return _pick_best_srm(db, q3.order_by(SrmOrder.id.desc()).limit(40).all(), model=mat)


def _so_line_by_model(db: Session, model: str, *, so: Optional[ErpSalesOrder] = None):
    """销售明细按料号对齐；必要时补写生产进度行。多开单时与 SRM 消歧一致。"""
    from models import ErpSalesOrderLine
    from progress_bridge_service import OPEN_SO_STATUSES, upsert_progress_from_so_line

    mat = (model or "").strip()
    if not mat or len(mat) < 5:
        return None
    # 优先走进度表消歧（含在制/AOI 活跃）
    if so is None:
        srm = _srm_by_model(db, mat, incomplete_only=True)
        if srm and (srm.purchase_no or "").strip():
            return (
                (srm.purchase_no or "").strip(),
                (srm.customer_id or None),
                mat,
            )

    q = (
        db.query(ErpSalesOrder, ErpSalesOrderLine)
        .join(ErpSalesOrderLine, ErpSalesOrderLine.so_id == ErpSalesOrder.id)
        .filter(ErpSalesOrderLine.material_code == mat)
        .filter(ErpSalesOrder.status.in_(tuple(OPEN_SO_STATUSES)))
    )
    if so is not None:
        q = q.filter(ErpSalesOrder.id == so.id)
    pairs = q.order_by(ErpSalesOrder.id.desc(), ErpSalesOrderLine.id.asc()).limit(40).all()
    if not pairs:
        return None
    if so is None and len({(s.so_no or "").strip() for s, _ in pairs}) > 1:
        # 多销售单：取单据日期最新
        def _so_key(item):
            s, _ = item
            d = getattr(s, "order_date", None) or getattr(s, "created_at", None) or ""
            return (str(d), int(s.id or 0))

        pairs = sorted(pairs, key=_so_key, reverse=True)
    so_row, line = pairs[0]
    try:
        upsert_progress_from_so_line(db, so_row, line)
        db.flush()
    except Exception:
        pass
    pn = (so_row.external_po_no or so_row.so_no or "").strip()
    return pn, (so_row.customer_code or None), mat


def resolve_purchase_no(
    db: Session,
    *,
    prod_no: str,
    model_code: str = "",
) -> tuple[str, Optional[str], Optional[str]]:
    """返回 (purchase_no, customer_id, model_code补全)。

    1) 有机型：优先按机型挂到在制订单（工单号仅作同 PO 范围提示）
    2) 无机型：再用工单号/采购单对齐
    """
    prod = (prod_no or "").strip()
    model = (model_code or "").strip()
    customer_id: Optional[str] = None
    candidates = prod_no_candidates(prod)
    # 拆单号（如 100CGDD…17721-3）进度表已有精确采购单时，禁止剥后缀挂到父单
    # 原逻辑 PO80-xxx-4 → PO80-xxx 仅适用于「行号后缀」且子单不在 srm_orders 的情况
    if prod and db.query(SrmOrder.id).filter(SrmOrder.purchase_no == prod).limit(1).first():
        candidates = [prod]

    if model:
        # 工单号能落到具体 PO 时，先在该 PO 下锁机型行
        if candidates:
            by_model = _srm_by_model(db, model, purchase_nos=candidates, incomplete_only=True)
            if by_model:
                return (
                    (by_model.purchase_no or prod).strip(),
                    (by_model.customer_id or None),
                    model,
                )
            # 候选是 PO 本体但行未建：仍认该 PO
            po_hit = (
                db.query(SrmOrder)
                .filter(SrmOrder.purchase_no.in_(candidates))
                .order_by(SrmOrder.id.desc())
                .first()
            )
            if po_hit:
                scoped = _srm_by_model(
                    db,
                    model,
                    purchase_nos=[(po_hit.purchase_no or "").strip()],
                    incomplete_only=False,
                )
                if scoped:
                    return (
                        (scoped.purchase_no or po_hit.purchase_no or prod).strip(),
                        (scoped.customer_id or po_hit.customer_id or None),
                        model,
                    )
                # 同 PO 无此机型 → 不盲信工单，改走全局机型
            else:
                so = (
                    db.query(ErpSalesOrder)
                    .filter(
                        or_(
                            ErpSalesOrder.external_po_no.in_(candidates),
                            ErpSalesOrder.so_no.in_(candidates),
                        )
                    )
                    .order_by(ErpSalesOrder.id.desc())
                    .first()
                )
                if so:
                    lined = _so_line_by_model(db, model, so=so)
                    if lined:
                        return lined[0], lined[1], lined[2]

        srm = _srm_by_model(db, model, incomplete_only=True)
        if srm and (srm.purchase_no or "").strip():
            return (
                (srm.purchase_no or "").strip(),
                (srm.customer_id or None),
                model or (srm.product_goods_no or None),
            )
        lined = _so_line_by_model(db, model)
        if lined:
            return lined[0], lined[1], lined[2]
        srm2 = _srm_by_model(db, model, incomplete_only=False)
        if srm2 and (srm2.purchase_no or "").strip():
            return (
                (srm2.purchase_no or "").strip(),
                (srm2.customer_id or None),
                model or (srm2.product_goods_no or None),
            )

    if candidates:
        hit = (
            db.query(SrmOrder)
            .filter(
                or_(
                    SrmOrder.purchase_no.in_(candidates),
                    SrmOrder.workorder_no.in_(candidates),
                )
            )
            .order_by(SrmOrder.id.desc())
            .first()
        )
        if hit:
            if not model and (hit.product_goods_no or "").strip():
                model = (hit.product_goods_no or "").strip()
            return (hit.purchase_no or prod).strip(), (hit.customer_id or None), model or None

        so = (
            db.query(ErpSalesOrder)
            .filter(
                or_(
                    ErpSalesOrder.external_po_no.in_(candidates),
                    ErpSalesOrder.so_no.in_(candidates),
                )
            )
            .order_by(ErpSalesOrder.id.desc())
            .first()
        )
        if so:
            pn = (so.external_po_no or so.so_no or prod).strip()
            return pn, customer_id, model or None

        batch = (
            db.query(LaserBatch)
            .filter(LaserBatch.purchase_no.in_(candidates))
            .order_by(LaserBatch.id.desc())
            .first()
        )
        if batch:
            if not model and (batch.model_code or "").strip():
                model = (batch.model_code or "").strip()
            return (batch.purchase_no or prod).strip(), (batch.customer_id or None), model or None

    return prod, customer_id, model or None


def normalize_loose(s: str) -> str:
    return re.sub(r"[\s_\-]", "", (s or "").strip()).upper()


def attach_from_payload(
    db: Session,
    payload: dict[str, Any],
    *,
    barcode: str = "",
) -> dict[str, Optional[str]]:
    """采集入库用：统一算出 purchase_no / model_code / customer_id / product_name。"""
    d = payload if isinstance(payload, dict) else {}
    code = (barcode or _pick(d, "pcbSeq", "barcode", "sn")).strip()
    prod_no = _pick(d, "prodNo", "orderNo", "workOrder", "moNo", "planSeq", "custOrder")
    model = extract_model_code(d, barcode=code)
    purchase_no, customer_id, model2 = resolve_purchase_no(db, prod_no=prod_no, model_code=model)
    model_final = (model2 or model or "").strip() or None
    # 工单号能落到唯一料号时，纠正错误机型（如把日期段当成机型）
    pn_final = (purchase_no or prod_no or "").strip()
    if pn_final:
        try:
            mats = [
                (r.product_goods_no or "").strip()
                for r in db.query(SrmOrder)
                .filter(SrmOrder.purchase_no.in_(prod_no_candidates(pn_final) or [pn_final]))
                .all()
                if (r.product_goods_no or "").strip()
            ]
            uniq = sorted({normalize_loose(m) for m in mats})
            if len(uniq) == 1 and (
                not model_final or normalize_loose(model_final) not in uniq
            ):
                model_final = mats[0]
        except Exception:
            pass
    product_name = _pick(d, "itemName", "productName", "programName") or None
    if product_name and len(product_name) > 120:
        product_name = product_name[:120]
    return {
        "purchase_no": (purchase_no or prod_no or None) or None,
        "model_code": model_final,
        "customer_id": customer_id,
        "product_name": product_name,
        "prod_no_raw": prod_no or None,
    }
