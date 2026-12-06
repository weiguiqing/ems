"""AOI 采集结果挂靠：从报文解析机型，并把 prodNo 解析成 EMS 采购单号。"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from models import ErpSalesOrder, LaserBatch, SrmOrder  # noqa: F401 — ErpSalesOrder used in helpers
from pcba_barcode import parse_pcba_barcode

# programName 例：A103-315401923-V3.3_华帝…_T1.csv-261008-1
# 也覆盖 A037-03.02.0270--B-261114-1（点分料号）
# A084-2.01.02.0015-B1-261115-1（多段点分）
# 以及 A131-40001-00024_功率板_V1.0_T1-…（客代码-料号）
_PROG_RE = re.compile(
    r"(?P<head>[A-Za-z][A-Za-z0-9]*)-"
    r"(?P<mat>"
    r"[A-Za-z]\d{6,14}"  # A061-B14140405--B-…
    r"|\d(?:\.\d{2}){2,3}\.\d{3,5}"  # 2.01.02.0015
    r"|\d{2}\.\d{2}\.\d{3,5}"  # 03.02.0256
    r"|\d{4,6}-\d{4,8}"  # 40001-00114
    r"|\d{6,12}"  # 315401764
    r")"
    r"(?:-V?(?P<ver>[\d.]+)|--|[-_])",
    re.I,
)
# 程序名尾部日期段：261115 / 20261115，禁止当料号
_PROG_DATE_MAT_RE = re.compile(r"^(?:20)?(?:2[0-6])\d{4}$")
_PROG_SIDE_HEAD_RE = re.compile(r"^(?:T|B|TOP|BOT|BOTTOM|T面|B面)$", re.I)
# 板号 315401923.S002489.2610050434 → 料号段
_PCB_MAT_RE = re.compile(r"^(?P<mat>\d{6,12})(?:[.\-_]|$)")
# 客户板号：B14140624 2609300673-J / B14140624-2609300673 → 前段料号
_PCB_SPACE_MAT_RE = re.compile(
    r"^(?P<mat>[A-Za-z]?\d{6,14})(?:\s+|[-_])(?P<tail>.+)$"
)
# 机台无码时自动生成：20261114112524 / 20261114112524_3（勿当料号）
_AUTO_DEVICE_SN_RE = re.compile(r"^\d{14}(?:_\d+)?$")
# SwiftMOM / AOI 工单号常见带行号后缀：PO80-260917001-4 → PO80-260917001
_PO_LINE_SUFFIX_RE = re.compile(r"-\d{1,4}$")


def is_auto_device_sn(barcode: str) -> bool:
    """AOI 未扫到正式板码时设备自生成的时间戳码。"""
    return bool(_AUTO_DEVICE_SN_RE.match((barcode or "").strip()))


def po_family(purchase_no: str) -> str:
    """去掉行级后缀：PO80-xxx-2 → PO80-xxx。"""
    return _PO_LINE_SUFFIX_RE.sub("", (purchase_no or "").strip())


def same_po_family(a: str, b: str) -> bool:
    """两采购单是否同属一单（含行级子单）。"""
    x, y = (a or "").strip(), (b or "").strip()
    if not x or not y:
        return False
    if x == y:
        return True
    fx, fy = po_family(x), po_family(y)
    if fx and fy and fx == fy:
        return True
    if x.startswith(y + "-") or y.startswith(x + "-"):
        return True
    return False


def prefer_line_purchase(authority: str, candidate: str) -> str:
    """权威单号优先；同族仅允许父→子（或子盖父），禁止兄弟行按字符串长短乱跳。"""
    auth = (authority or "").strip()
    cand = (candidate or "").strip()
    if not auth:
        return cand
    if not cand:
        return auth
    if not same_po_family(auth, cand):
        return auth
    if cand.startswith(auth + "-"):
        return cand
    if auth.startswith(cand + "-"):
        return auth
    # 同族兄弟（如 -2 vs -3）：保留权威
    return auth


def purchase_has_model(db: Session, purchase_no: str, model_code: str) -> bool:
    """采购单下是否存在与机型兼容的料号行。"""
    pn = (purchase_no or "").strip()
    model = (model_code or "").strip()
    if not pn or not model:
        return False
    goods = [
        (r.product_goods_no or "").strip()
        for r in db.query(SrmOrder.product_goods_no).filter(SrmOrder.purchase_no == pn).all()
        if (r.product_goods_no or "").strip()
    ]
    return any(models_compatible(model, g) for g in goods)


def refine_purchase_with_model(db: Session, purchase_no: str, model_code: str = "") -> str:
    """打印/批次单号若不含该机型，仅在同族内纠正到子单（PO80-xxx → PO80-xxx-2）。

    禁止跨到其它采购单，避免历史已关闭单被洗到当前在制单。
    """
    pn = (purchase_no or "").strip()
    model = (model_code or "").strip()
    if not pn:
        return ""
    if not model or not is_plausible_model_code(model):
        return pn
    if purchase_has_model(db, pn, model):
        return pn
    resolved, _cid, _mc = resolve_purchase_no(db, prod_no=pn, model_code=model)
    resolved = (resolved or "").strip()
    if (
        resolved
        and resolved != pn
        and same_po_family(pn, resolved)
        and purchase_has_model(db, resolved, model)
    ):
        return resolved
    return pn


@dataclass
class SmtPurchaseHit:
    """SMT 挂单唯一结果。"""

    purchase_no: str = ""
    customer_id: Optional[str] = None
    model_code: Optional[str] = None
    source: str = ""  # print | batch | score | ""
    laser_batch_id: Optional[int] = None
    line_key: str = ""
    so_line_id: Optional[int] = None
    batch_pur_qty: Optional[float] = None


def resolve_smt_purchase(
    db: Session,
    *,
    barcode: str = "",
    model_code: str = "",
    program_name: str = "",
    device_pn: str = "",
    raw_pn: str = "",
    batch_pn: str = "",
    laser_batch_id: Optional[int] = None,
) -> SmtPurchaseHit:
    """SMT 挂采购单唯一入口（采集/写库/重挂必须只走这里）。

    优先级：
    1) 打印区间（含 PCBA）→ 父单无此料号时仅同族落到子单
    2) 镭雕/打印批次 → 批次料号与程序机型冲突则跳过
    3) 机台工单 + 程序机型打分 → 分差不够则空
    """
    bc = (barcode or "").strip()
    prog = (program_name or "").strip()
    model = (model_code or "").strip()
    if model and not is_plausible_model_code(model):
        model = ""
    if not model:
        model = extract_model_from_program(prog) or ""
    if model and not is_plausible_model_code(model):
        model = ""

    auto_sn = bool(bc) and is_auto_device_sn(bc)
    print_model = ""
    print_cid: Optional[str] = None

    def _with_line(hit: SmtPurchaseHit) -> SmtPurchaseHit:
        """挂单后再对齐销售行（同料多行按数量）。"""
        if not bc or auto_sn:
            return hit
        try:
            from order_barcode_lookup import resolve_barcode_to_sales_line

            line = resolve_barcode_to_sales_line(db, bc)
            if not line.get("ok"):
                return hit
            lk = (line.get("line_key") or "").strip()
            if lk:
                hit.line_key = lk
            if line.get("so_line_id"):
                hit.so_line_id = int(line["so_line_id"])
            if line.get("batch_pur_qty") is not None:
                hit.batch_pur_qty = float(line["batch_pur_qty"])
            if line.get("laser_batch_id") and not hit.laser_batch_id:
                hit.laser_batch_id = int(line["laser_batch_id"])
            lp = (line.get("purchase_no") or "").strip()
            if lp and not (hit.purchase_no or "").strip():
                hit.purchase_no = lp
            lm = (line.get("model_code") or "").strip()
            if lm and not (hit.model_code or "").strip():
                hit.model_code = lm
        except Exception:
            pass
        return hit

    # 1) 打印权威
    if bc and not auto_sn:
        try:
            from barcode_print_service import lookup_barcode

            hit = lookup_barcode(db, bc)
            if isinstance(hit, dict) and hit.get("ok"):
                print_pn = (hit.get("purchase_no") or hit.get("order_no") or "").strip()
                print_model = (hit.get("model_code") or hit.get("pcba_code") or "").strip()
                if print_pn:
                    use_model = model or print_model
                    if use_model and not is_plausible_model_code(use_model):
                        use_model = print_model if is_plausible_model_code(print_model) else ""
                    refined = refine_purchase_with_model(db, print_pn, use_model)
                    # 打印命中：不再与机台单 prefer 混算，避免盖掉打印
                    return _with_line(
                        SmtPurchaseHit(
                            purchase_no=refined or print_pn,
                            customer_id=print_cid,
                            model_code=(use_model or model or print_model or None) or None,
                            source="print",
                            laser_batch_id=laser_batch_id,
                        )
                    )
        except Exception:
            pass

    # 2) 批次
    batch = None
    bp = (batch_pn or "").strip()
    bid = laser_batch_id
    if bc and not auto_sn:
        try:
            from laser_service import find_laser_batch_for_barcode

            batch = find_laser_batch_for_barcode(db, bc)
        except Exception:
            batch = None
    if batch is not None:
        bp = (batch.purchase_no or "").strip() or bp
        bid = getattr(batch, "id", None) or bid
        b_model = (getattr(batch, "model_code", None) or "").strip()
        b_cid = (getattr(batch, "customer_id", None) or "").strip() or None
        use_model = model or b_model or print_model
        if use_model and b_model and not models_compatible(use_model, b_model):
            # 程序/板料号与批次料号冲突：不信该批次，改走打分
            bp = ""
        elif bp:
            if use_model and not purchase_has_model(db, bp, use_model):
                # 批次单无此料号：同族可 refine；仍无则放弃批次
                refined = refine_purchase_with_model(db, bp, use_model)
                if refined and purchase_has_model(db, refined, use_model):
                    bp = refined
                else:
                    bp = ""
            else:
                bp = refine_purchase_with_model(db, bp, use_model) or bp
            if bp:
                return _with_line(
                    SmtPurchaseHit(
                        purchase_no=bp,
                        customer_id=b_cid if (b_cid or "") != "barcode_print" else None,
                        model_code=(use_model or b_model or None) or None,
                        source="batch",
                        laser_batch_id=int(bid) if bid else None,
                    )
                )
    elif bp:
        use_model = model or print_model
        if use_model and not purchase_has_model(db, bp, use_model):
            refined = refine_purchase_with_model(db, bp, use_model)
            if refined and purchase_has_model(db, refined, use_model):
                bp = refined
            else:
                bp = ""
        else:
            bp = refine_purchase_with_model(db, bp, use_model) or bp
        if bp:
            return _with_line(
                SmtPurchaseHit(
                    purchase_no=bp,
                    customer_id=None,
                    model_code=(use_model or None) or None,
                    source="batch",
                    laser_batch_id=int(bid) if bid else None,
                )
            )

    # 3) 机台工单 + 机型打分
    seed = (device_pn or raw_pn or "").strip()
    if seed and is_placeholder_prod_no(seed):
        seed = ""
    use_model = model or print_model
    if seed or use_model:
        pn, cid, mc = resolve_purchase_no(db, prod_no=seed, model_code=use_model or "")
        exp = (pn or "").strip()
        if exp:
            if use_model:
                exp = refine_purchase_with_model(db, exp, use_model) or exp
            return _with_line(
                SmtPurchaseHit(
                    purchase_no=exp,
                    customer_id=cid,
                    model_code=(mc or use_model or None) or None,
                    source="score",
                    laser_batch_id=int(bid) if bid else None,
                )
            )
    return _with_line(SmtPurchaseHit(model_code=(use_model or None) or None))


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


def is_plausible_model_code(mat: str) -> bool:
    """拒绝面别头/日期段冒充料号。"""
    s = (mat or "").strip()
    if not s or len(s) < 5:
        return False
    if _PROG_DATE_MAT_RE.match(s):
        return False
    if is_auto_device_sn(s):
        return False
    return True


def models_compatible(a: str, b: str) -> bool:
    """两料号是否视为同一机型（去分隔宽松比；含互相包含）。"""
    x, y = (a or "").strip(), (b or "").strip()
    if not x or not y:
        return False
    if x == y:
        return True
    nx, ny = normalize_loose(x), normalize_loose(y)
    if not nx or not ny:
        return False
    if nx == ny:
        return True
    if len(nx) >= 5 and len(ny) >= 5 and (nx in ny or ny in nx):
        return True
    return False


def extract_model_from_program(program: str) -> str:
    """只从程序/模板名取料号。"""
    prog = (program or "").strip()
    if not prog:
        return ""
    base = prog.replace("\\", "/").rsplit("/", 1)[-1]
    base = re.split(r"\.csv|\.txt|\.xlsx?", base, maxsplit=1, flags=re.I)[0]
    for m in _PROG_RE.finditer(base):
        head = (m.group("head") or "").strip()
        mat = (m.group("mat") or "").strip()
        if _PROG_SIDE_HEAD_RE.match(head):
            continue
        if not is_plausible_model_code(mat):
            continue
        return mat
    return ""


def extract_model_code(payload: dict[str, Any], *, barcode: str = "") -> str:
    """尽量从程序名 / 板号 / 标准镭雕条码解析机型或料号，供进度挂靠。"""
    code = (barcode or _pick(payload, "pcbSeq", "barcode", "sn")).strip()
    auto_sn = is_auto_device_sn(code)

    # 程序名点分/数字料号优先（自动码没有真实料号前缀）
    prog = _pick(payload, "programName", "program", "recipeName")
    prog_mat = extract_model_from_program(prog)

    if auto_sn:
        return prog_mat

    # 客户板号前段料号优先（勿被程序名里的日期段盖掉）
    m_sp = _PCB_SPACE_MAT_RE.match(code)
    if m_sp and not is_auto_device_sn(m_sp.group("mat")) and is_plausible_model_code(m_sp.group("mat")):
        return m_sp.group("mat").strip().upper()

    parsed = parse_pcba_barcode(barcode)
    if parsed and parsed.get("model_code_guess"):
        guess = str(parsed["model_code_guess"]).strip()
        if is_plausible_model_code(guess):
            return guess

    for key in ("itemNo", "modelCode", "model_code", "goodsNo", "productName", "itemName"):
        v = _pick(payload, key)
        if not v or len(v) < 4:
            continue
        # itemName 常是品名（SEVV9…），优先像料号的字段
        if key in ("productName", "itemName") and not re.search(r"\d{5,}", v):
            continue
        m_name = _PCB_SPACE_MAT_RE.match(v) or _PCB_MAT_RE.match(v)
        if m_name and is_plausible_model_code(m_name.group("mat")):
            return m_name.group("mat").strip().upper()
        if re.fullmatch(r"[A-Za-z]?\d{6,14}", v.strip()) and is_plausible_model_code(v.strip()):
            return v.strip().upper()

    if prog_mat:
        return prog_mat

    m2 = _PCB_MAT_RE.match(code)
    if m2 and not is_auto_device_sn(m2.group("mat")) and is_plausible_model_code(m2.group("mat")):
        return m2.group("mat")
    return ""


# 机型库内找单打分：领先分差不足则不挂，防止同料号多单硬挂错单
_SCORE_PROD_FAMILY = 100
_SCORE_ACTIVE = 50
_SCORE_INCOMPLETE = 25
_SCORE_AOI_HIT = 20
_SCORE_RECENT = 10
_SCORE_MARGIN = 50  # 第一名须领先第二名至少此分才自动挂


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


def _prod_family_hit(r: SrmOrder, prod_hints: list[str]) -> bool:
    pn = (r.purchase_no or "").strip()
    wo = (getattr(r, "workorder_no", None) or "").strip()
    for hint in prod_hints:
        h = (hint or "").strip()
        if not h:
            continue
        if pn == h or wo == h:
            return True
        if same_po_family(pn, h) or (wo and same_po_family(wo, h)):
            return True
    return False


def _srm_score(
    r: SrmOrder,
    *,
    prod_hints: list[str],
    aoi_hits: set[str],
) -> int:
    """数值分：工单同族 +100 / 在制 +50 / 未完成 +25 / 已有同机型 AOI +20 / 近单 +10。"""
    score = 0
    pn = (r.purchase_no or "").strip()
    if _prod_family_hit(r, prod_hints):
        score += _SCORE_PROD_FAMILY
    if _srm_active(r):
        score += _SCORE_ACTIVE
    elif not bool(getattr(r, "is_completed", False)):
        score += _SCORE_INCOMPLETE
    if pn and pn in aoi_hits:
        score += _SCORE_AOI_HIT
    date_s = (r.purchase_date or r.doc_date or "") or ""
    # 近 90 天粗判（YYYY-MM-DD / YYYYMMDD）
    digits = re.sub(r"\D", "", str(date_s))[:8]
    if len(digits) == 8:
        try:
            from datetime import datetime, timedelta

            d = datetime.strptime(digits, "%Y%m%d")
            if d >= datetime.utcnow() - timedelta(days=90):
                score += _SCORE_RECENT
        except ValueError:
            pass
    return score


def _pick_best_srm(
    db: Session,
    rows: list[SrmOrder],
    *,
    model: str = "",
    prod_hints: Optional[list[str]] = None,
    require_unique: bool = True,
) -> Optional[SrmOrder]:
    """多采购单同机型消歧：打分 + 唯一性门槛；分差不够返回 None（不硬挂）。"""
    if not rows:
        return None
    hints = [h for h in (prod_hints or []) if (h or "").strip()]
    # 按采购单去重，保留每单代表性一行
    by_pn: dict[str, SrmOrder] = {}
    for r in rows:
        pn = (r.purchase_no or "").strip()
        if not pn:
            continue
        # 料号行必须与目标机型兼容（防 like 误召回）
        goods = (r.product_goods_no or "").strip()
        mat = (model or "").strip()
        if mat and goods and not models_compatible(mat, goods):
            continue
        prev = by_pn.get(pn)
        if prev is None or (r.id or 0) > (prev.id or 0):
            by_pn[pn] = r
    uniq = list(by_pn.values())
    if not uniq:
        return None
    if len(uniq) == 1:
        return uniq[0]

    aoi_hits: set[str] = set()
    mat = (model or "").strip()
    if mat:
        try:
            from models import AoiBoardResult

            pns = [(r.purchase_no or "").strip() for r in uniq]
            for (pn,) in (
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

    ranked: list[tuple[int, str, int, SrmOrder]] = []
    for r in uniq:
        sc = _srm_score(r, prod_hints=hints, aoi_hits=aoi_hits)
        date_s = (r.purchase_date or r.doc_date or "") or ""
        ranked.append((sc, date_s, int(r.id or 0), r))
    ranked.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    top = ranked[0]
    if not require_unique:
        return top[3]
    if len(ranked) == 1:
        return top[3]
    second = ranked[1]
    # 有工单同族命中且第一名含同族分，允许挂（即使第二名接近）
    if top[0] >= _SCORE_PROD_FAMILY and _prod_family_hit(top[3], hints):
        if top[0] - second[0] >= 0 and (
            top[0] > second[0] or not _prod_family_hit(second[3], hints)
        ):
            return top[3]
    if top[0] - second[0] >= _SCORE_MARGIN:
        return top[3]
    # 分差不够：宁可不挂
    return None


def _srm_by_model(
    db: Session,
    model: str,
    *,
    purchase_nos: Optional[list[str]] = None,
    incomplete_only: bool = True,
    prod_hints: Optional[list[str]] = None,
) -> Optional[SrmOrder]:
    """按机型/料号找进度行；多单时打分+唯一性门槛，分不清返回 None。"""
    mat = (model or "").strip()
    if not mat or len(mat) < 5:
        return None
    hints = list(prod_hints or [])
    if purchase_nos:
        for p in purchase_nos:
            if p and p not in hints:
                hints.append(p)
    # 范围已锁到明确采购单列表时，允许在范围内取最优（不必全局唯一）
    scoped = bool(purchase_nos)
    require_unique = not scoped

    q = db.query(SrmOrder).filter(SrmOrder.product_goods_no == mat)
    if purchase_nos:
        q = q.filter(SrmOrder.purchase_no.in_(purchase_nos))
    if incomplete_only:
        q = q.filter(SrmOrder.is_completed.is_(False))
    hit = _pick_best_srm(
        db,
        q.order_by(SrmOrder.id.desc()).limit(80).all(),
        model=mat,
        prod_hints=hints,
        require_unique=require_unique,
    )
    if hit:
        return hit
    if incomplete_only:
        q2 = db.query(SrmOrder).filter(SrmOrder.product_goods_no == mat)
        if purchase_nos:
            q2 = q2.filter(SrmOrder.purchase_no.in_(purchase_nos))
        hit = _pick_best_srm(
            db,
            q2.order_by(SrmOrder.id.desc()).limit(80).all(),
            model=mat,
            prod_hints=hints,
            require_unique=require_unique,
        )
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
    return _pick_best_srm(
        db,
        q3.order_by(SrmOrder.id.desc()).limit(80).all(),
        model=mat,
        prod_hints=hints,
        require_unique=require_unique,
    )


def _so_line_by_model(
    db: Session,
    model: str,
    *,
    so: Optional[ErpSalesOrder] = None,
    prod_hints: Optional[list[str]] = None,
):
    """销售明细按料号对齐；必要时补写生产进度行。多开单时与 SRM 打分消歧一致。"""
    from models import ErpSalesOrderLine
    from progress_bridge_service import OPEN_SO_STATUSES, upsert_progress_from_so_line

    mat = (model or "").strip()
    if not mat or len(mat) < 5:
        return None
    hints = list(prod_hints or [])
    # 优先走进度表消歧（含在制/AOI 活跃/唯一性）
    if so is None:
        srm = _srm_by_model(db, mat, incomplete_only=True, prod_hints=hints)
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
        # 多销售单且无 SRM 唯一解：不盲挂
        return None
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

    1) 有机型：先在机台工单号对应采购单范围内锁机型行
    2) 多候选分差不够：返回空串，宁可不挂
    3) 机台给了明确工单号但对不上进度单时：查条码打印登记同号；仍无则禁止按机型偷挂
       （同料号多批发时，会把 ZHNY022425 的板挂到当前在制 ZHNY023612）
    4) 无机台工单号时，才允许按机型打分找唯一在制单
    5) 无机型：再用工单号/采购单对齐
    """
    prod = (prod_no or "").strip()
    model = (model_code or "").strip()
    customer_id: Optional[str] = None
    candidates = prod_no_candidates(prod)
    # 拆单号（如 100CGDD…17721-3）进度表已有精确采购单时，禁止剥后缀挂到父单
    # 原逻辑 PO80-xxx-4 → PO80-xxx 仅适用于「行号后缀」且子单不在 srm_orders 的情况
    if prod and db.query(SrmOrder.id).filter(SrmOrder.purchase_no == prod).limit(1).first():
        candidates = [prod]
    hints = list(candidates)

    def _bind_range_purchase(wo: str) -> tuple[str, Optional[str]]:
        """机台工单号若在条码打印登记里当过采购/订单号，直接认登记单号。"""
        w = (wo or "").strip()
        if not w or is_placeholder_prod_no(w):
            return "", None
        try:
            from models import BarcodeBindRange

            br = (
                db.query(BarcodeBindRange)
                .filter(
                    or_(
                        BarcodeBindRange.purchase_no == w,
                        BarcodeBindRange.order_no == w,
                    )
                )
                .order_by(BarcodeBindRange.id.desc())
                .first()
            )
        except Exception:
            return "", None
        if not br:
            return "", None
        pn = (br.purchase_no or br.order_no or w).strip()
        mat = (br.pcba_code or br.model_code or "").strip() or None
        return pn, mat

    if model:
        # 工单号能落到具体 PO 时，先在该 PO 下锁机型行（范围已锁，可挂）
        prod_resolved = False
        if candidates:
            by_model = _srm_by_model(
                db,
                model,
                purchase_nos=candidates,
                incomplete_only=True,
                prod_hints=hints,
            )
            if by_model:
                return (
                    (by_model.purchase_no or prod).strip(),
                    (by_model.customer_id or None),
                    model,
                )
            # 候选是 PO 本体：校验该 PO 是否含此机型行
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
                    prod_hints=hints,
                )
                if scoped:
                    return (
                        (scoped.purchase_no or po_hit.purchase_no or prod).strip(),
                        (scoped.customer_id or po_hit.customer_id or None),
                        model,
                    )
                # 同 PO 无此机型 → 不盲信工单，改走全局机型打分
                prod_resolved = False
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
                # 机台工单号明确，但对不上进度/销售单：禁止再按机型偷挂到别的在制单
                prod_resolved = True

        if prod and not is_placeholder_prod_no(prod) and (prod_resolved or not candidates):
            bind_pn, bind_mat = _bind_range_purchase(prod)
            if bind_pn:
                return bind_pn, None, model or bind_mat
            # 有明确工单号却挂不上：宁可不挂，避免同料号多批串到当前在制单
            # （后续条码打印区间 / integrity 纠偏再挂准）
        else:
            # 全局按机型打分：仅当无机台工单号（或工单已对上但无此机型）时才允许
            srm = _srm_by_model(
                db, model, incomplete_only=True, prod_hints=hints
            )
            if srm and (srm.purchase_no or "").strip():
                return (
                    (srm.purchase_no or "").strip(),
                    (srm.customer_id or None),
                    model or (srm.product_goods_no or None),
                )
            lined = _so_line_by_model(db, model, prod_hints=hints)
            if lined:
                return lined[0], lined[1], lined[2]
            srm2 = _srm_by_model(
                db, model, incomplete_only=False, prod_hints=hints
            )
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
            pn_hit = (hit.purchase_no or prod).strip()
            goods_rows = (
                db.query(SrmOrder.product_goods_no)
                .filter(SrmOrder.purchase_no == pn_hit)
                .all()
            )
            goods_list = [
                ((g[0] if g else "") or "").strip()
                for g in goods_rows
                if ((g[0] if g else "") or "").strip()
            ]
            # 有程序机型且与订单任一料号都不兼容：禁止盲挂
            if model and goods_list and not any(
                models_compatible(model, g) for g in goods_list
            ):
                return "", customer_id, model
            # 订单无料号：禁止只凭工单盲挂；改走（或已走过）全局机型
            if model and not goods_list:
                return "", customer_id, model
            if not model and goods_list:
                model = goods_list[0]
            # 无机型且订单无料号：仍可挂工单（无法双因子校验）
            return pn_hit, (hit.customer_id or None), model or None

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
            # 销售单无料号行时，有程序机型也不盲挂（避免错单）
            if model:
                lined = _so_line_by_model(db, model, so=so)
                if lined:
                    return lined[0], lined[1], lined[2]
                return "", customer_id, model
            pn = (so.external_po_no or so.so_no or prod).strip()
            return pn, customer_id, model or None

        batch = (
            db.query(LaserBatch)
            .filter(LaserBatch.purchase_no.in_(candidates))
            .order_by(LaserBatch.id.desc())
            .first()
        )
        if batch:
            b_model = (batch.model_code or "").strip()
            if model and b_model and not models_compatible(model, b_model):
                return "", customer_id, model
            if not model and b_model:
                model = b_model
            return (batch.purchase_no or prod).strip(), (batch.customer_id or None), model or None

    # 有程序机型却找不到单：宁可不挂，也不用裸工单号冒充
    if model:
        return "", customer_id, model
    return prod, customer_id, model or None


def normalize_loose(s: str) -> str:
    return re.sub(r"[\s_\-]", "", (s or "").strip()).upper()


def is_placeholder_prod_no(prod_no: str) -> bool:
    """机台 MES 占位工单（work001 等）不能当采购单号。"""
    s = (prod_no or "").strip().lower()
    if not s:
        return True
    if s in {"work001", "work002", "work1", "work2", "test", "demo", "null", "none"}:
        return True
    if s.startswith("work") and s[4:].isdigit():
        return True
    return False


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
    if is_placeholder_prod_no(prod_no):
        prod_no = ""
    model = extract_model_code(d, barcode=code)
    purchase_no, customer_id, model2 = resolve_purchase_no(db, prod_no=prod_no, model_code=model)
    model_final = (model2 or model or "").strip() or None
    # 工单号能落到唯一料号时，纠正错误机型（如把日期段当成机型）
    pn_final = (purchase_no or prod_no or "").strip()
    if pn_final and not is_placeholder_prod_no(pn_final):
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
    # 占位工单不再回填为 purchase_no，留给镭雕/条码挂靠
    pn_out = (purchase_no or prod_no or None) or None
    if pn_out and is_placeholder_prod_no(str(pn_out)):
        pn_out = None
    return {
        "purchase_no": pn_out,
        "model_code": model_final,
        "customer_id": customer_id,
        "product_name": product_name,
        "prod_no_raw": _pick(d, "prodNo", "orderNo", "workOrder", "moNo", "planSeq", "custOrder")
        or None,
    }
