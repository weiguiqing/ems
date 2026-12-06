"""现场补充能力：绑料、在制品 WIP、维修回流。"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from models import BoardRepairTicket, ProcessScanRecord, ProductionOrder, SmtBindRecord
from mrs_master_service import find_route
from mrs_route_exec import (
    canonical_w,
    normalize_station_code,
    station_label,
)
from timeutil import now_shanghai

_REFDES_TOKEN_RE = re.compile(r"^[A-Z]+\d+[A-Z0-9]*$", re.I)
_POS_SPLIT_RE = re.compile(r"[,;，；/\s]+")
_SEG_SPLIT_RE = re.compile(r"[;；\n]+")
_TOK_SPLIT_RE = re.compile(r"[\s,，:：\-]+")


def normalize_refdes(value: str) -> str:
    return (value or "").strip().upper().replace(" ", "")


def split_position_tokens(position: str) -> set[str]:
    raw = (position or "").strip().upper()
    if not raw:
        return set()
    return {p.strip() for p in _POS_SPLIT_RE.split(raw) if p.strip()}


def extract_refdes_list(*texts: str) -> list[str]:
    """从 AOI/维修位号串抽取位号列表（去重保序）。"""
    out: list[str] = []
    seen: set[str] = set()

    def _add(tok: str) -> None:
        t = (tok or "").strip().upper()
        if _REFDES_TOKEN_RE.match(t) and t not in seen:
            seen.add(t)
            out.append(t)

    for text in texts:
        raw = (text or "").strip()
        if not raw:
            continue
        before = len(out)
        # AOI「U105 反向; U103 连锡」或「R12,C5,U3」：按段再拆 token，只收位号形态
        for seg in _SEG_SPLIT_RE.split(raw):
            seg = seg.strip()
            if not seg:
                continue
            parts = [p for p in _TOK_SPLIT_RE.split(seg) if p.strip()]
            if not parts:
                continue
            # 段首必须是位号（跳过纯现象句）；后续 token 若也是位号一并收
            if not _REFDES_TOKEN_RE.match(parts[0].strip().upper()):
                continue
            for p in parts:
                _add(p)
        if len(out) > before:
            continue
        for tok in _POS_SPLIT_RE.split(raw):
            _add(tok)
    return out


def resolve_repairer_by_badge(db: Session, employee_no: str) -> dict[str, str]:
    """扫工号 → 维修员展示名（工号 姓名）。"""
    from models import HrEmployee

    no = (employee_no or "").strip()
    if not no:
        raise ValueError("请扫描维修员工号")
    emp = db.query(HrEmployee).filter(HrEmployee.employee_no == no).first()
    if not emp:
        emp = (
            db.query(HrEmployee)
            .filter(func.lower(HrEmployee.employee_no) == no.lower())
            .first()
        )
    if not emp:
        raise ValueError(f"工号不存在：{no}")
    if hasattr(emp, "is_active") and emp.is_active is False:
        raise ValueError(f"员工已离职：{emp.employee_no}")
    name = (emp.name or "").strip()
    label = f"{emp.employee_no} {name}".strip()
    return {
        "employee_no": (emp.employee_no or "").strip(),
        "name": name,
        "label": label[:64],
    }


def _resolve_repair_bom(db: Session, *, model_code: str, purchase_no: str):
    from models import BomModel
    from sales_service import resolve_bom_ref

    pn = (purchase_no or "").strip()
    mc = (model_code or "").strip()
    if pn and mc:
        bom = (
            db.query(BomModel)
            .filter(
                BomModel.is_active.is_(True),
                BomModel.purchase_no == pn,
                BomModel.model_code == mc,
            )
            .order_by(BomModel.id.desc())
            .first()
        )
        if bom:
            return bom
    bid, _ = resolve_bom_ref(db, bom_no=pn, material_code=mc)
    if bid:
        return db.query(BomModel).filter(BomModel.id == int(bid)).first()
    return None


def _confirmed_substitute_map(
    db: Session, *, purchase_no: str, model_code: str
) -> dict[str, dict[str, str]]:
    """已确认管制：被替代料 → 替代料。"""
    from engineering_service import normalize_code
    from material_control_service import get_controls_for_purchase

    pn = (purchase_no or "").strip()
    if not pn:
        return {}
    out: dict[str, dict[str, str]] = {}
    for ctrl in get_controls_for_purchase(db, pn, model_code or ""):
        if (ctrl.get("status") or "").strip() != "confirmed":
            continue
        for ch in ctrl.get("changes") or []:
            remove = normalize_code(ch.get("remove_code") or "")
            add = (ch.get("add_code") or "").strip()
            if not remove or not add:
                continue
            out[remove] = {
                "material_code": add,
                "material_name": (ch.get("add_name") or "").strip(),
                "spec": "",
                "unit": "PCS",
            }
    return out


def _enrich_material_meta(
    db: Session, *, material_code: str, bom_id: int | None
) -> dict[str, str]:
    from engineering_service import normalize_code
    from models import BomLine, WarehouseMaterial

    code = (material_code or "").strip()
    if not code:
        return {"material_name": "", "spec": "", "unit": "PCS"}
    name = ""
    spec = ""
    unit = "PCS"
    if bom_id:
        needle = normalize_code(code)
        for ln in (
            db.query(BomLine)
            .filter(BomLine.bom_model_id == int(bom_id), BomLine.is_active.is_(True))
            .all()
        ):
            if normalize_code(ln.material_code) == needle:
                name = (ln.material_name or "").strip()
                spec = (ln.spec or "").strip()
                unit = (ln.unit or "PCS").strip() or "PCS"
                break
    if not name or not spec:
        wh = (
            db.query(WarehouseMaterial)
            .filter(WarehouseMaterial.material_code == code)
            .first()
        )
        if wh:
            name = name or (wh.material_name or "").strip()
            spec = spec or (getattr(wh, "spec", None) or "").strip()
            unit = unit or (getattr(wh, "unit", None) or "PCS").strip() or "PCS"
    from material_display import material_display_name

    name = material_display_name(code=code, name=name, spec=spec)
    return {"material_name": name, "spec": spec, "unit": unit or "PCS"}


def lookup_refdes_materials(
    db: Session,
    *,
    model_code: str = "",
    purchase_no: str = "",
    refdes_list: list[str] | None = None,
    refdes_text: str = "",
) -> list[dict[str, Any]]:
    """位号 → BOM 物料（编码/名称/规格）；命中已确认替代料则映射；qty 默认 1。"""
    from engineering_service import normalize_code
    from models import BomLine

    refs = [normalize_refdes(x) for x in (refdes_list or []) if normalize_refdes(x)]
    if not refs and refdes_text:
        refs = extract_refdes_list(refdes_text)
    # 去重保序
    uniq: list[str] = []
    seen: set[str] = set()
    for r in refs:
        if r and r not in seen:
            seen.add(r)
            uniq.append(r)
    if not uniq:
        return []

    bom = _resolve_repair_bom(db, model_code=model_code, purchase_no=purchase_no)
    ref_index: dict[str, Any] = {}
    if bom:
        lines = (
            db.query(BomLine)
            .filter(BomLine.bom_model_id == int(bom.id), BomLine.is_active.is_(True))
            .order_by(BomLine.sort_order.asc(), BomLine.id.asc())
            .all()
        )
        for ln in lines:
            for tok in split_position_tokens(ln.position or ""):
                if tok not in ref_index:
                    ref_index[tok] = ln

    sub_map = _confirmed_substitute_map(
        db, purchase_no=purchase_no, model_code=model_code
    )
    bom_id = int(bom.id) if bom else None
    items: list[dict[str, Any]] = []
    for ref in uniq:
        ln = ref_index.get(ref)
        code = (ln.material_code or "").strip() if ln else ""
        name = (ln.material_name or "").strip() if ln else ""
        spec = (ln.spec or "").strip() if ln else ""
        unit = ((ln.unit or "PCS").strip() if ln else "PCS") or "PCS"
        source = "bom" if code else ""
        substituted_from = ""
        if code:
            alt = sub_map.get(normalize_code(code))
            if alt:
                substituted_from = code
                code = alt["material_code"]
                meta = _enrich_material_meta(db, material_code=code, bom_id=bom_id)
                name = alt.get("material_name") or meta["material_name"] or name
                spec = meta["spec"] or spec
                unit = meta["unit"] or unit
                source = "substitute"
        items.append(
            {
                "refdes": ref,
                "material_code": code,
                "material_name": name,
                "spec": spec,
                "unit": unit,
                "qty": 1,
                "source": source,
                "substituted_from": substituted_from,
            }
        )
    return items


def station_needs_bind(station: str) -> bool:
    try:
        from plant_station import to_plant_station

        if to_plant_station(station) == "smt_bind":
            return True
    except Exception:
        pass
    code = normalize_station_code(station)
    hit = find_route(code)
    if hit and str(hit.get("smt_bind") or "0") == "1":
        return True
    return code.upper() in ("W04", "SMT_BIND")


def station_is_repair(station: str) -> bool:
    try:
        from plant_station import is_repair_station

        if is_repair_station(station):
            return True
    except Exception:
        pass
    code = normalize_station_code(station)
    hit = find_route(code)
    if hit and str(hit.get("repair") or "0") == "1":
        return True
    # 兜底：W40/W41 即使 JSON 未改也当维修站
    return code.upper() in ("W40", "W41")


def _barcode_stem(barcode: str) -> str:
    code = (barcode or "").strip()
    if not code:
        return ""
    # 板码常见后缀 _1/_2 或空格拼板号
    head = code.split()[0].strip()
    if "_" in head:
        head = head.rsplit("_", 1)[0].strip()
    return head


def _model_code_looks_like_barcode(model_code: str, barcode: str) -> bool:
    """机型被误写成板码/时间串时需回填。

    注意：正常板码常以机型开头（如 B14140184 2611…），机型=板码前段是合法的，不能当误写。
    """
    mc = (model_code or "").strip()
    if not mc:
        return True
    bc = (barcode or "").strip()
    if bc and mc == bc:
        return True
    # 纯数字长串（激光时间码等）几乎不是机型料号
    compact = mc.replace(".", "").replace("-", "")
    if len(compact) >= 12 and compact.isdigit():
        return True
    stem = _barcode_stem(bc)
    if stem and mc == stem:
        stem_compact = stem.replace(".", "").replace("-", "")
        # 仅当板码主干本身像时间/流水码时，机型=主干才算误写
        if len(stem_compact) >= 12 and stem_compact.isdigit():
            return True
    return False


def enrich_repair_ticket_context(db: Session, ticket: BoardRepairTicket) -> BoardRepairTicket:
    """用 AOI / 工序扫码 / 绑料回填订单号与机型，保证位号查 BOM 能命中。"""
    if not ticket:
        return ticket
    code = (ticket.barcode or "").strip()
    pn = (ticket.purchase_no or "").strip()
    mc = (ticket.model_code or "").strip()
    need_pn = not pn
    need_mc = _model_code_looks_like_barcode(mc, code)

    aoi = _latest_aoi_row_any(db, code) if code else None
    if aoi:
        aoi_pn = _aoi_effective_purchase_no(db, aoi)
        aoi_mc = _aoi_effective_model_code(db, aoi)
        if need_pn and aoi_pn:
            ticket.purchase_no = aoi_pn
            pn = aoi_pn
            need_pn = False
        if need_mc and aoi_mc and not _model_code_looks_like_barcode(aoi_mc, code):
            ticket.model_code = aoi_mc
            mc = aoi_mc
            need_mc = False

    if (need_pn or need_mc) and code:
        scan = (
            db.query(ProcessScanRecord)
            .filter(ProcessScanRecord.barcode == code)
            .order_by(ProcessScanRecord.id.desc())
            .first()
        )
        if scan:
            if need_pn and (scan.purchase_no or "").strip():
                ticket.purchase_no = (scan.purchase_no or "").strip()
                need_pn = False
            scan_mc = (getattr(scan, "model_code", None) or "").strip()
            if need_mc and scan_mc and not _model_code_looks_like_barcode(scan_mc, code):
                ticket.model_code = scan_mc
                need_mc = False

    if (need_pn or need_mc) and code:
        bind = (
            db.query(SmtBindRecord)
            .filter(SmtBindRecord.barcode == code)
            .order_by(SmtBindRecord.id.desc())
            .first()
        )
        if bind:
            if need_pn and (bind.purchase_no or "").strip():
                ticket.purchase_no = (bind.purchase_no or "").strip()
            bind_mc = (bind.model_code or "").strip()
            if need_mc and bind_mc and not _model_code_looks_like_barcode(bind_mc, code):
                ticket.model_code = bind_mc

    db.flush()
    return ticket


def open_repair_ticket(
    db: Session,
    *,
    barcode: str,
    fail_station: str,
    purchase_no: str = "",
    model_code: str = "",
    remark: str = "",
    operator: str = "",
    opened_at: datetime | None = None,
) -> BoardRepairTicket:
    code = (barcode or "").strip()
    try:
        from plant_station import to_plant_station

        st = to_plant_station(fail_station) or normalize_station_code(fail_station)
    except Exception:
        st = normalize_station_code(fail_station)
    seg = repair_segment_of_station(st or fail_station) or ""
    incoming_pn = (purchase_no or "").strip()
    incoming_mc = (model_code or "").strip()
    existing = (
        db.query(BoardRepairTicket)
        .filter(
            BoardRepairTicket.barcode == code,
            BoardRepairTicket.status.in_(("open", "repairing")),
        )
        .order_by(BoardRepairTicket.id.desc())
        .first()
    )
    if existing:
        existing.fail_station = st or existing.fail_station
        if seg:
            existing.repair_segment = seg
        elif not (getattr(existing, "repair_segment", None) or "").strip():
            existing.repair_segment = repair_segment_of_station(existing.fail_station or "") or ""
        if remark:
            existing.remark = (remark or "").strip()
        # 已有单也要补订单/机型（禁止板码当机型残留）
        if incoming_pn and not (existing.purchase_no or "").strip():
            existing.purchase_no = incoming_pn
        if incoming_mc and (
            not (existing.model_code or "").strip()
            or _model_code_looks_like_barcode(existing.model_code or "", code)
        ):
            if not _model_code_looks_like_barcode(incoming_mc, code):
                existing.model_code = incoming_mc
        try:
            from order_barcode_lookup import enrich_row_sales_line

            enrich_row_sales_line(db, existing, code)
        except Exception:
            pass
        enrich_repair_ticket_context(db, existing)
        return existing
    # 不良当时时间：机台 tested_at 优先；人工送修才用当前时刻
    stamp = opened_at if isinstance(opened_at, datetime) else now_shanghai()
    row = BoardRepairTicket(
        barcode=code,
        fail_station=st,
        repair_segment=seg,
        purchase_no=incoming_pn or None,
        model_code=incoming_mc,
        status="open",
        remark=(remark or "").strip(),
        opened_by=(operator or "").strip(),
        opened_at=stamp,
    )
    try:
        from order_barcode_lookup import enrich_row_sales_line

        enrich_row_sales_line(db, row, code)
    except Exception:
        pass
    db.add(row)
    db.flush()
    enrich_repair_ticket_context(db, row)
    return row


def active_repair_ticket(db: Session, barcode: str) -> Optional[BoardRepairTicket]:
    code = (barcode or "").strip()
    if not code:
        return None
    return (
        db.query(BoardRepairTicket)
        .filter(
            BoardRepairTicket.barcode == code,
            BoardRepairTicket.status.in_(("open", "repairing")),
        )
        .order_by(BoardRepairTicket.id.desc())
        .first()
    )


def touch_repair_on_station(
    db: Session,
    *,
    barcode: str,
    station: str,
    operator: str = "",
) -> Optional[BoardRepairTicket]:
    """扫维修站：repair 进/留档校验；repair_qa 关单并放出 AOI 复测（不假 PASS）。"""
    ticket = active_repair_ticket(db, barcode)
    if not ticket:
        return None
    try:
        from plant_station import to_plant_station

        plant = to_plant_station(station) or normalize_station_code(station)
    except Exception:
        plant = normalize_station_code(station)
    plant = (plant or "").strip().lower()
    has_log = bool(
        (getattr(ticket, "defect_symptom", None) or "").strip()
        and (getattr(ticket, "repair_refdes", None) or "").strip()
        and (getattr(ticket, "repair_action", None) or "").strip()
    )
    if plant == "repair" or (station_is_repair(station) and plant != "repair_qa"):
        if ticket.status == "open":
            ticket.status = "repairing"
            if not (getattr(ticket, "started_by", None) or "").strip():
                ticket.started_by = (operator or "").strip()
            if not getattr(ticket, "started_at", None):
                ticket.started_at = now_shanghai()
        # 返工维修过站要求已填维修留档
        if plant == "repair" and not has_log:
            raise ValueError("请先填写不良现象、维修位号、怎么修好的，再过维修站")
    if plant == "repair_qa":
        if not has_log:
            raise ValueError("维修留档未填全，请先在返工维修填写不良现象、位号、怎么修好的")
        _close_ticket(db, ticket, operator=operator, clear_fail_scan=True)
    return ticket


def close_repair_ticket(
    db: Session,
    *,
    barcode: str = "",
    ticket_id: int = 0,
    operator: str = "",
    clear_fail_scan: bool = True,
) -> BoardRepairTicket:
    row = None
    if ticket_id:
        row = db.query(BoardRepairTicket).filter(BoardRepairTicket.id == ticket_id).first()
    if not row and barcode:
        row = active_repair_ticket(db, barcode)
    if not row:
        raise ValueError("没有未关闭的维修单")
    _close_ticket(db, row, operator=operator, clear_fail_scan=clear_fail_scan)
    return row


def _remark_released_for_retest(remark: str) -> bool:
    # 标记形态为 [REPAIR_CLEARED:reason]，勿要求 CLEARED 后紧跟 ]
    return "REPAIR_CLEARED" in (remark or "")


def _norm_aoi_judge(raw: Any) -> str:
    t = (raw or "").strip().upper()
    if not t:
        return ""
    if t in ("FALL", "NG"):
        return "FAIL"
    return t


def aoi_final_judgment(row: Any) -> str:
    """AOI 综合最终判定（复测闭环等用；SMT 维修入池请用 aoi_is_manual_fail）。

    规则「人工即最终」：
    1) 有人工判定 → 以人工为准
    2) 否则用 result（机台复判后的最终结果字段）
    3) 绝不用 ori_result 单独定最终
    """
    manual = _norm_aoi_judge(getattr(row, "manual_result", None))
    if manual:
        return manual
    result = _norm_aoi_judge(getattr(row, "result", None))
    if result:
        return result
    return ""


def aoi_manual_judgment(row: Any) -> str:
    """显式人工字段 manual_result；无则空（不含 result / ori）。"""
    return _norm_aoi_judge(getattr(row, "manual_result", None))


def aoi_rejudge_judgment(row: Any) -> str:
    """AOI 站结果字段（result）；仅作展示/复测，SMT 入池不单独认它。"""
    explicit = aoi_manual_judgment(row)
    if explicit:
        return explicit
    return _norm_aoi_judge(getattr(row, "result", None))


def aoi_has_judge_operator(row: Any) -> bool:
    """是否有 AOI 判定人（工号/姓名）。"""
    return bool(
        (getattr(row, "operator_no", None) or "").strip()
        or (getattr(row, "operator_name", None) or "").strip()
    )


def aoi_judge_operator_label(row: Any) -> str:
    name = (getattr(row, "operator_name", None) or "").strip()
    no = (getattr(row, "operator_no", None) or "").strip()
    if name and no and name != no:
        return f"{no} {name}"
    return name or no or ""


def aoi_manual_looks_auto_copied(row: Any) -> bool:
    """仅作诊断：三字段全同。现场确认仍不良时常三栏都是 FAIL，不能据此否认人工判定。"""
    man = aoi_manual_judgment(row)
    if not man:
        return False
    ori = _norm_aoi_judge(getattr(row, "ori_result", None))
    res = _norm_aoi_judge(getattr(row, "result", None))
    return bool(man and ori and res and man == ori == res)


def aoi_is_manual_fail(row: Any) -> bool:
    """SMT 维修认「有判定人的不良」= 人工判定 FAIL（历史+未来同一规则）。

    现场口径：有判定人 = 人已判过。
    - 判定后仍 FAIL → 人工判定不良（三字段全是 FAIL 也算，这是确认不良的常见写法）
    - 判定后 PASS → 不算
    - 无判定人 → 不认（纯机台未审）
    - 绝不用 ori_result 单独入池
    """
    if not aoi_has_judge_operator(row):
        return False
    man = aoi_manual_judgment(row)
    if man:
        return man == "FAIL"
    # 无显式人工栏时：有判定人 + 站结果 FAIL = 人站判定不良
    return _norm_aoi_judge(getattr(row, "result", None)) == "FAIL"


def aoi_is_final_fail(row: Any) -> bool:
    """兼容旧名：= aoi_is_manual_fail。"""
    return aoi_is_manual_fail(row)


def clear_aoi_fail_after_release(
    db: Session,
    barcode: str,
    *,
    reason: str = "repair_closed",
) -> bool:
    """维修关单 / 人工 SMT 复测后的 AOI 处理。

    - repair_closed：只打 [REPAIR_CLEARED]，**保持 FAIL**，待修池不再挂；须回 SMT AOI 复测拿真 PASS。
    - smt_pass：人工复测过站，写 PASS + 标记（真复测放行）。
    ori_result 保留机台原判。返回是否改写了记录。
    """
    from sqlalchemy import func

    from models import AoiBoardResult

    code = (barcode or "").strip()
    if not code:
        return False
    reason_key = (reason or "repair_closed").strip() or "repair_closed"
    result_u = func.upper(AoiBoardResult.result)
    row = (
        db.query(AoiBoardResult)
        .filter(AoiBoardResult.barcode == code, result_u.in_(("FAIL", "FALL", "NG")))
        .order_by(AoiBoardResult.tested_at.desc(), AoiBoardResult.id.desc())
        .first()
    )
    if not row:
        row = (
            db.query(AoiBoardResult)
            .filter(AoiBoardResult.barcode == code)
            .order_by(AoiBoardResult.tested_at.desc(), AoiBoardResult.id.desc())
            .first()
        )
        if not row:
            return False
    if not (getattr(row, "ori_result", None) or "").strip():
        cur = (row.result or "").strip().upper()
        if cur in ("FAIL", "FALL", "NG"):
            row.ori_result = (row.result or "FAIL").strip() or "FAIL"
    if reason_key == "smt_pass":
        # 人工复测通过：result 与 manual 同步（人工即最终）
        row.result = "PASS"
        row.manual_result = "PASS"
    # repair_closed：不改 result/manual，保持 FAIL，等复测
    remark = (getattr(row, "aoi_remark", None) or "").strip()
    tag = f"[REPAIR_CLEARED:{reason_key}]"
    if "REPAIR_CLEARED" not in remark:
        row.aoi_remark = f"{remark} {tag}".strip()[:256]
    elif reason_key == "smt_pass" and "REPAIR_CLEARED:repair_closed" in remark:
        # 复测通过：换成 smt_pass 标记
        row.aoi_remark = (remark.replace("[REPAIR_CLEARED:repair_closed]", tag)).strip()[:256]
    db.flush()
    return True


def _fail_station_is_smt_aoi(fail_station: str) -> bool:
    try:
        from plant_station import to_plant_station

        return to_plant_station(fail_station) == "smt"
    except Exception:
        st = normalize_station_code(fail_station or "")
        return st.lower() in ("smt", "w07", "aoi")


def _close_ticket(
    db: Session,
    ticket: BoardRepairTicket,
    *,
    operator: str,
    clear_fail_scan: bool,
) -> None:
    ticket.status = "closed"
    ticket.closed_by = (operator or "").strip()
    ticket.closed_at = now_shanghai()
    if clear_fail_scan and (ticket.fail_station or "").strip():
        try:
            from plant_station import station_read_aliases

            aliases = set(station_read_aliases(ticket.fail_station))
        except Exception:
            fail = normalize_station_code(ticket.fail_station)
            aliases = {fail, fail.lower(), fail.upper(), canonical_w(fail), canonical_w(fail).lower()}
        if aliases:
            (
                db.query(ProcessScanRecord)
                .filter(
                    ProcessScanRecord.barcode == ticket.barcode,
                    ProcessScanRecord.station.in_(list(aliases)),
                )
                .delete(synchronize_session=False)
            )
    # SMT-AOI：关单放出复测（不写假 PASS）
    if _fail_station_is_smt_aoi(ticket.fail_station or ""):
        clear_aoi_fail_after_release(db, ticket.barcode or "", reason="repair_closed")
    db.flush()


def record_bind(
    db: Session,
    *,
    barcode: str,
    station: str,
    material_lot: str,
    material_code: str = "",
    purchase_no: str = "",
    mo_no: str = "",
    model_code: str = "",
    operator: str = "",
    require_unique_lot: bool = True,
    lot_rule: str = "",
) -> SmtBindRecord:
    lot = (material_lot or "").strip()
    if not lot:
        raise ValueError("绑料站必须扫物料批次")
    rule = (lot_rule or "").strip()
    if rule and rule not in lot:
        raise ValueError(f"物料序列号未包含校验关键字「{rule}」，不能绑定")
    if require_unique_lot:
        hit = (
            db.query(SmtBindRecord)
            .filter(SmtBindRecord.material_lot == lot)
            .order_by(SmtBindRecord.id.desc())
            .first()
        )
        if hit:
            raise ValueError(
                f"物料序列号已绑定过：{lot}"
                + (f"（板码 {hit.barcode}）" if hit.barcode else "")
            )
    row = SmtBindRecord(
        barcode=(barcode or "").strip(),
        station=normalize_station_code(station),
        material_lot=lot,
        material_code=(material_code or "").strip(),
        purchase_no=(purchase_no or "").strip() or None,
        mo_no=(mo_no or "").strip(),
        model_code=(model_code or "").strip(),
        operator=(operator or "").strip() or None,
        scanned_at=now_shanghai(),
    )
    db.add(row)
    db.flush()
    return row


def delete_bind(db: Session, bind_id: int) -> dict[str, Any]:
    """删除一条绑料明细。"""
    bid = int(bind_id or 0)
    if bid <= 0:
        raise ValueError("无效的绑料记录")
    row = db.query(SmtBindRecord).filter(SmtBindRecord.id == bid).first()
    if not row:
        raise ValueError("绑料记录不存在或已删除")
    info = {
        "id": row.id,
        "barcode": row.barcode or "",
        "material_lot": row.material_lot or "",
        "station": row.station or "",
    }
    db.delete(row)
    db.flush()
    return info


def unbind_sub_lot(
    db: Session,
    *,
    material_lot: str,
    station: str = "",
    operator: str = "",
) -> dict[str, Any]:
    """按副码解绑：只删该副码一条绑定，同主码其它副码不动；解后可再绑任意主码。"""
    lot = (material_lot or "").strip()
    if not lot:
        raise ValueError("请扫副码")
    st = normalize_station_code(station) if (station or "").strip() else ""
    q = db.query(SmtBindRecord).filter(SmtBindRecord.material_lot == lot)
    if st:
        hit = q.filter(SmtBindRecord.station == st).order_by(SmtBindRecord.id.desc()).first()
        # 本站没有则兜底全局（副码全局唯一，可能记在别的站码写法）
        if not hit:
            hit = (
                db.query(SmtBindRecord)
                .filter(SmtBindRecord.material_lot == lot)
                .order_by(SmtBindRecord.id.desc())
                .first()
            )
    else:
        hit = q.order_by(SmtBindRecord.id.desc()).first()
    if not hit:
        raise ValueError(f"未找到副码绑定：{lot}")
    info = {
        "id": int(hit.id),
        "barcode": (hit.barcode or "").strip(),
        "material_lot": (hit.material_lot or "").strip(),
        "station": (hit.station or "").strip(),
        "station_label": station_label(hit.station or ""),
        "purchase_no": (hit.purchase_no or "").strip(),
        "model_code": (hit.model_code or "").strip(),
        "operator": (operator or hit.operator or "").strip(),
    }
    db.delete(hit)
    db.flush()
    return info


def has_bind(db: Session, barcode: str, station: str) -> bool:
    code = (barcode or "").strip()
    st = normalize_station_code(station)
    if not code or not st:
        return False
    return (
        db.query(SmtBindRecord.id)
        .filter(SmtBindRecord.barcode == code, SmtBindRecord.station == st)
        .first()
        is not None
    )


def list_binds(
    db: Session,
    *,
    barcode: str = "",
    station: str = "",
    purchase_no: str = "",
    material_lot: str = "",
    material_code: str = "",
    keyword: str = "",
    date_from: str = "",
    date_to: str = "",
    limit: int = 200,
) -> list[dict[str, Any]]:
    from datetime import timedelta

    from sqlalchemy import or_

    q = db.query(SmtBindRecord)
    if (barcode or "").strip():
        q = q.filter(SmtBindRecord.barcode == barcode.strip())
    if (station or "").strip():
        q = q.filter(SmtBindRecord.station == normalize_station_code(station))
    if (purchase_no or "").strip():
        q = q.filter(SmtBindRecord.purchase_no == purchase_no.strip())
    if (material_lot or "").strip():
        q = q.filter(SmtBindRecord.material_lot.contains(material_lot.strip()))
    if (material_code or "").strip():
        q = q.filter(SmtBindRecord.material_code.contains(material_code.strip()))
    kw = (keyword or "").strip()
    if kw:
        like = f"%{kw}%"
        q = q.filter(
            or_(
                SmtBindRecord.barcode.ilike(like),
                SmtBindRecord.material_lot.ilike(like),
                SmtBindRecord.material_code.ilike(like),
                SmtBindRecord.purchase_no.ilike(like),
                SmtBindRecord.mo_no.ilike(like),
                SmtBindRecord.model_code.ilike(like),
                SmtBindRecord.operator.ilike(like),
            )
        )

    def _parse_day(raw: str, *, end: bool = False) -> datetime | None:
        s = (raw or "").strip()[:10]
        if not s:
            return None
        try:
            d = datetime.strptime(s, "%Y-%m-%d")
        except ValueError:
            return None
        if end:
            return d + timedelta(days=1)
        return d

    df = _parse_day(date_from)
    dt = _parse_day(date_to, end=True)
    if df:
        q = q.filter(SmtBindRecord.scanned_at >= df)
    if dt:
        q = q.filter(SmtBindRecord.scanned_at < dt)

    rows = q.order_by(SmtBindRecord.id.desc()).limit(max(1, min(int(limit or 200), 2000))).all()
    return [
        {
            "id": r.id,
            "barcode": r.barcode,
            "station": r.station,
            "station_label": station_label(r.station),
            "material_lot": r.material_lot,
            "material_code": r.material_code,
            "purchase_no": r.purchase_no or "",
            "mo_no": r.mo_no or "",
            "model_code": r.model_code or "",
            "operator": r.operator or "",
            "scanned_at": r.scanned_at.isoformat(sep=" ", timespec="seconds") if r.scanned_at else "",
        }
        for r in rows
    ]


def ticket_segment(r: BoardRepairTicket) -> str:
    """本单所属维修段：不良站能明确归「单板功能」时优先；否则用持久化字段，再按站推算。"""
    from_st = repair_segment_of_station(r.fail_station or "") or ""
    # 历史单可能把 ATE/ICT 落在 assy/dip，按站重归 test，便于新台汇总
    if from_st == "test":
        return "test"
    stored = (getattr(r, "repair_segment", None) or "").strip().lower()
    if stored in _VALID_REPAIR_SEGS:
        return stored
    if stored in ("整机", "zz"):
        return "assy"
    if stored in ("单板测试", "测试", "单板功能", "单板功能维修", "board_func"):
        return "test"
    return from_st


_LIFECYCLE_LABELS = {
    "open": "待修",
    "repairing": "维修中",
    "wait_qa": "已留档待QA",
    "wait_retest": "待AOI复测",
    "closed_ok": "已闭环",
    "closed": "已关闭",
}


def _ticket_has_repair_log(r: Any) -> bool:
    return bool(
        (getattr(r, "defect_symptom", None) or "").strip()
        and (getattr(r, "repair_refdes", None) or "").strip()
        and (getattr(r, "repair_action", None) or "").strip()
    )


def _latest_aoi_row_by_time(db: Session, barcode: str):
    """按板码取时间最新一条 AOI（不做 FAIL 优先，供闭环/待复测判定）。"""
    from models import AoiBoardResult

    code = (barcode or "").strip()
    if not code:
        return None
    return (
        db.query(AoiBoardResult)
        .filter(AoiBoardResult.barcode == code)
        .order_by(AoiBoardResult.tested_at.desc(), AoiBoardResult.id.desc())
        .first()
    )


def repair_lifecycle_of(
    db: Session,
    r: Any,
    *,
    aoi_row: Any | None = None,
    source: str = "ticket",
) -> dict[str, Any]:
    """品质维修管理生命周期：待修→维修中→待QA→待复测→已闭环。"""
    src = (source or getattr(r, "source", None) or "ticket").strip() or "ticket"
    if src == "aoi" or int(getattr(r, "id", 0) or 0) <= 0:
        return {
            "lifecycle": "open",
            "lifecycle_label": "复判FAIL待修",
            "aoi_final": "FAIL",
            "retest_hint": "请开维修单",
        }
    st = (getattr(r, "status", None) or "").strip()
    if st == "open":
        return {
            "lifecycle": "open",
            "lifecycle_label": _LIFECYCLE_LABELS["open"],
            "aoi_final": "",
            "retest_hint": "",
        }
    if st == "repairing":
        if _ticket_has_repair_log(r):
            return {
                "lifecycle": "wait_qa",
                "lifecycle_label": _LIFECYCLE_LABELS["wait_qa"],
                "aoi_final": "",
                "retest_hint": "去维修QA关单放出",
            }
        return {
            "lifecycle": "repairing",
            "lifecycle_label": _LIFECYCLE_LABELS["repairing"],
            "aoi_final": "",
            "retest_hint": "",
        }
    if st == "closed":
        fail_st = getattr(r, "fail_station", None) or ""
        if _fail_station_is_smt_aoi(fail_st):
            aoi = aoi_row if aoi_row is not None else _latest_aoi_row_by_time(db, getattr(r, "barcode", "") or "")
            final = aoi_final_judgment(aoi) if aoi else ""
            released = bool(aoi and _remark_released_for_retest(getattr(aoi, "aoi_remark", None) or ""))
            if released and final == "FAIL":
                return {
                    "lifecycle": "wait_retest",
                    "lifecycle_label": _LIFECYCLE_LABELS["wait_retest"],
                    "aoi_final": final,
                    "retest_hint": "已关单放出，回SMT AOI复测",
                }
            if final == "PASS":
                return {
                    "lifecycle": "closed_ok",
                    "lifecycle_label": "复测PASS·已闭环",
                    "aoi_final": "PASS",
                    "retest_hint": "",
                }
            if released:
                return {
                    "lifecycle": "wait_retest",
                    "lifecycle_label": _LIFECYCLE_LABELS["wait_retest"],
                    "aoi_final": final or "",
                    "retest_hint": "已关单放出，回SMT AOI复测",
                }
        return {
            "lifecycle": "closed_ok",
            "lifecycle_label": _LIFECYCLE_LABELS["closed_ok"],
            "aoi_final": "",
            "retest_hint": "",
        }
    return {
        "lifecycle": st or "closed",
        "lifecycle_label": _LIFECYCLE_LABELS.get(st, st or "—"),
        "aoi_final": "",
        "retest_hint": "",
    }


def _repair_nav_paths(item: dict[str, Any]) -> dict[str, str]:
    seg = (item.get("repair_segment") or "").strip().lower() or "smt"
    if seg not in _VALID_REPAIR_SEGS:
        seg = "smt"
    bc = (item.get("barcode") or "").strip()
    pn = (item.get("purchase_no") or "").strip()
    q_bc = f"barcode={bc}" if bc else ""
    q_po = f"q={pn}" if pn else (f"q={bc}" if bc else "")
    desk = f"/production/repairs/{seg}"
    if q_bc:
        desk = f"{desk}?{q_bc}"
    qa = "/production/stations?station=repair_qa"
    if q_po:
        qa = f"{qa}&{q_po}"
    aoi = "/production/stations?station=smt"
    if q_po:
        aoi = f"{aoi}&{q_po}"
    return {"desk_path": desk, "qa_path": qa, "aoi_path": aoi}


def _attach_lifecycle(db: Session, items: list[dict[str, Any]]) -> None:
    """给列表项挂生命周期与跳转路径。"""
    for it in items:
        src = (it.get("source") or "ticket").strip() or "ticket"
        # 用轻量命名空间模拟 row 字段
        class _R:
            pass

        r = _R()
        r.id = it.get("id")
        r.status = it.get("status")
        r.barcode = it.get("barcode")
        r.fail_station = it.get("fail_station")
        r.defect_symptom = it.get("defect_symptom")
        r.repair_refdes = it.get("repair_refdes")
        r.repair_action = it.get("repair_action")
        aoi = None
        if src != "aoi" and (it.get("status") or "") == "closed":
            aoi = _latest_aoi_row_by_time(db, it.get("barcode") or "")
        life = repair_lifecycle_of(db, r, aoi_row=aoi, source=src)
        it["lifecycle"] = life["lifecycle"]
        it["lifecycle_label"] = life["lifecycle_label"]
        it["aoi_final"] = life.get("aoi_final") or ""
        it["retest_hint"] = life.get("retest_hint") or ""
        # 品质页优先展示生命周期文案
        if life.get("lifecycle_label"):
            it["status_label"] = life["lifecycle_label"]
        it.update(_repair_nav_paths(it))


def _ticket_status_label(r: BoardRepairTicket | Any) -> str:
    """列表/详情状态文案：修好留档后不再显示「维修中」，改为「已留档待QA」。"""
    st = (getattr(r, "status", None) or "").strip()
    if st == "open":
        return _LIFECYCLE_LABELS["open"]
    if st == "repairing":
        if _ticket_has_repair_log(r):
            return _LIFECYCLE_LABELS["wait_qa"]
        return _LIFECYCLE_LABELS["repairing"]
    if st == "closed":
        return _LIFECYCLE_LABELS["closed"]
    return st or ""


def _ticket_dict(r: BoardRepairTicket, *, aoi_defects: dict[str, Any] | None = None) -> dict[str, Any]:
    seg = ticket_segment(r)
    symptom = getattr(r, "defect_symptom", None) or ""
    refdes = getattr(r, "repair_refdes", None) or ""
    defects = aoi_defects or {}
    has_log = _ticket_has_repair_log(r)
    st = (r.status or "").strip()
    # 库内仍用 repairing，展示层区分「维修中」与「已留档待QA」
    lifecycle = "wait_qa" if st == "repairing" and has_log else (st or "open")
    return {
        "id": r.id,
        "barcode": r.barcode,
        "fail_station": r.fail_station,
        "fail_station_label": station_label(r.fail_station) if r.fail_station else "",
        "repair_segment": seg,
        "purchase_no": r.purchase_no or "",
        "line_key": (getattr(r, "line_key", None) or "") or "",
        "model_code": r.model_code or "",
        "status": r.status,
        "status_label": _ticket_status_label(r),
        "lifecycle": lifecycle,
        "lifecycle_label": _ticket_status_label(r),
        "remark": r.remark or "",
        "defect_symptom": symptom,
        "repair_refdes": refdes,
        "repair_action": getattr(r, "repair_action", None) or "",
        "opened_by": r.opened_by or "",
        "started_by": getattr(r, "started_by", None) or "",
        "closed_by": r.closed_by or "",
        "opened_at": r.opened_at.isoformat(sep=" ", timespec="seconds") if r.opened_at else "",
        # 不良当时时间（与 opened_at 同源；机台 FAIL 开单时写入 tested_at）
        "defect_at": r.opened_at.isoformat(sep=" ", timespec="seconds") if r.opened_at else "",
        "started_at": (
            r.started_at.isoformat(sep=" ", timespec="seconds")
            if getattr(r, "started_at", None)
            else ""
        ),
        "closed_at": r.closed_at.isoformat(sep=" ", timespec="seconds") if r.closed_at else "",
        "has_repair_log": has_log,
        "defect_phenomenon": defects.get("defect_phenomenon")
        or (symptom if seg in ("smt", "test") else "")
        or "",
        "defect_refdes": defects.get("defect_refdes")
        or (refdes if seg in ("smt", "test") else "")
        or "",
        "defect_pairs": defects.get("defect_pairs")
        or (symptom if seg == "test" and symptom else "")
        or "",
        "defect_images": defects.get("defect_images") or [],
        "defect_image_hint": defects.get("defect_image_hint") or "",
        "source": "ticket",
    }


# 维修台分段：按不良来源站归入 SMT / DIP / 单板功能 / 整机
# ICT/烧录/ATE/整测 → 单板功能（从原 DIP/整机汇总中拆出）
_SEGMENT_LEGACY: dict[str, str] = {
    "prep": "smt",
    "smt": "smt",
    "smt_t": "smt",
    "smt_b": "smt",
    "smt_bind": "smt",
    "plugin": "dip",
    "pre_oven": "dip",
    "post_oven": "dip",
    "post_solder": "dip",
    "ict": "test",
    "test": "test",  # 旧别名 → ICT
    "burn": "test",
    "ate": "test",
    "assy_fct": "test",
    "coating": "assy",
    "assy": "assy",
    # 智硕 W 号（find_route 会把 W13 标成 DIP，须先截住）
    "W13": "test",
    "W15": "test",
    "W16": "test",
    "W24": "test",
    "W10": "dip",
    "W14": "dip",
    "W05": "dip",
    "W42": "dip",
    "W44": "dip",
    "W07": "smt",
    "W01": "smt",
    "W04": "smt",
    "W17": "assy",
    "W21": "assy",
}
_SEGMENT_ROUTE_TYPE: dict[str, str] = {
    "SMT": "smt",
    "DIP": "dip",
    "ATE": "test",
    "TF": "assy",
    "ZZ": "assy",
    "BZ": "assy",
}
_VALID_REPAIR_SEGS = frozenset({"smt", "dip", "test", "assy"})


def repair_segment_of_station(station: str) -> str:
    """不良站 → smt / dip / test / assy（未知归 dip，现场插件段最常见）。"""
    from plant_station import to_plant_station

    code = normalize_station_code(station)
    if not code:
        return ""
    if code.upper() in ("W40", "W41"):
        return ""
    # 先本厂站 / W 号硬表（避免 W13=ICT 被路线 type=DIP 误归 DIP）
    if code in _SEGMENT_LEGACY:
        return _SEGMENT_LEGACY[code]
    plant = to_plant_station(code) or ""
    if plant in _SEGMENT_LEGACY:
        return _SEGMENT_LEGACY[plant]
    leg = (station or "").strip().lower()
    if leg in _SEGMENT_LEGACY:
        return _SEGMENT_LEGACY[leg]
    w = canonical_w(code)
    if w in _SEGMENT_LEGACY:
        return _SEGMENT_LEGACY[w]
    try:
        hit = find_route(w) or find_route(code) or find_route(plant)
        typ = ((hit or {}).get("type") or "").strip().upper()
        # 本厂站已标明测试类时，优先单板功能，不跟 DIP/ZZ 大类
        if plant in ("ict", "burn", "ate", "assy_fct"):
            return "test"
        if typ in _SEGMENT_ROUTE_TYPE:
            return _SEGMENT_ROUTE_TYPE[typ]
    except Exception:
        pass
    # 按 W 号粗分：W01–W07 SMT；插件/后焊 DIP；ICT/ATE 等测试；其余整机
    if w.startswith("W") and w[1:].isdigit():
        n = int(w[1:])
        if n <= 7 or n in (30, 31, 34, 35):
            return "smt"
        if n in (13, 15, 16, 24):
            return "test"
        if n <= 14 or n in (36, 38, 39, 42, 44):
            return "dip"
        if n not in (40, 41):
            return "assy"
    return "dip"


def _aoi_effective_purchase_no(db: Session, r: Any) -> str:
    """AOI 行有效订单号：purchase_no 优先，空则用机台 prod_no 解析/回退。"""
    pn = (getattr(r, "purchase_no", None) or "").strip()
    if pn:
        return pn
    raw = (getattr(r, "prod_no", None) or "").strip()
    if not raw:
        return ""
    try:
        from aoi_match_service import is_placeholder_prod_no, resolve_purchase_no

        if is_placeholder_prod_no(raw):
            return ""
        mc = (getattr(r, "model_code", None) or "").strip()
        resolved, _, _ = resolve_purchase_no(db, prod_no=raw, model_code=mc)
        out = (resolved or raw).strip()
        if out and not is_placeholder_prod_no(out):
            # 顺带写回，避免列表反复解析
            try:
                r.purchase_no = out
            except Exception:
                pass
            return out
    except Exception:
        return raw
    return raw


def _aoi_effective_model_code(db: Session, r: Any) -> str:
    """AOI 行有效机型：拒绝时间码/板码误写，尽量从工单或程序名纠正。"""
    code = (getattr(r, "barcode", None) or "").strip()
    mc = (getattr(r, "model_code", None) or "").strip()
    if mc and not _model_code_looks_like_barcode(mc, code):
        return mc
    try:
        from aoi_match_service import attach_from_payload, extract_model_code

        payload = {
            "pcbSeq": code,
            "prodNo": (getattr(r, "prod_no", None) or getattr(r, "purchase_no", None) or ""),
            "programName": (getattr(r, "program_name", None) or ""),
        }
        attach = attach_from_payload(db, payload, barcode=code)
        fixed = (attach.get("model_code") or extract_model_code(payload, barcode=code) or "").strip()
        if fixed and not _model_code_looks_like_barcode(fixed, code):
            try:
                r.model_code = fixed
            except Exception:
                pass
            return fixed
    except Exception:
        pass
    return mc


def _aoi_defect_fields_from_row(r: Any) -> dict[str, Any]:
    """从 AOI 行解析现象 / 位号 / 配对；图片暂无入库则返回空列表。"""
    from aoi_yield_export import (
        format_aoi_defect_pairs,
        format_aoi_defect_phenomena,
        format_aoi_defect_refdes,
    )

    remark = (getattr(r, "aoi_remark", None) or "").strip()
    detail = (getattr(r, "defect_detail", None) or "").strip() or remark
    summary = (getattr(r, "defect_summary", None) or "").strip()
    raw = (detail or remark or summary or "").strip()
    try:
        phenomenon = format_aoi_defect_phenomena(raw) or ""
        pairs = format_aoi_defect_pairs(raw) or ""
        refdes = format_aoi_defect_refdes(raw) or ""
    except Exception:
        phenomenon, pairs, refdes = "", "", ""
    if not phenomenon and raw:
        phenomenon = raw[:200]
    if not pairs and raw:
        pairs = raw[:240]
    return {
        "defect_phenomenon": phenomenon,
        "defect_refdes": refdes,
        "defect_pairs": pairs,
        # 机台不良图尚未同步入库；前端有槽位，有图后再填 URL
        "defect_images": [],
        "defect_image_hint": "暂无机台不良图（AOI 当前仅同步文本结果）",
    }


_ATE_REFDES_RE = re.compile(
    r"\b(?:RLY|TP|JBZ|Q|R|C|U|D|L|J|IC|ZD|FB|XTAL)\d+(?:[\.\-_]\d+)?\b",
    re.IGNORECASE,
)


def _ate_short_meas(raw: str) -> str:
    """压缩 ATE 实测值，避免天文数字占满列表。"""
    s = (raw or "").strip()
    if not s:
        return ""
    try:
        f = float(s)
        if abs(f) >= 1e6 or (abs(f) > 0 and abs(f) < 1e-4):
            return f"{f:.3e}"
        txt = f"{f:.4g}"
        return txt
    except Exception:
        pass
    if len(s) > 18:
        return s[:14] + "…"
    return s


def _ate_source_kind(source_file: str) -> str:
    """从报告路径/文件名判断 pass / fail / stop。"""
    s = (source_file or "").replace("\\", "/").strip()
    if not s:
        return ""
    low = s.lower()
    name = s.rsplit("/", 1)[-1].lower()
    segs = {p for p in low.split("/") if p}
    if "stop" in segs or re.search(r"(^|[_\-\s])stop([_\-\s\.]|$)", name):
        return "stop"
    try:
        from ate_sync import _result_from_ate_path

        folder = _result_from_ate_path(s)
    except Exception:
        folder = None
    if folder == "FAIL" or "fail" in segs or "fall" in segs or "ng" in segs:
        return "fail"
    if re.search(r"(^|[_\-\s])fail([_\-\s\.]|$)", name) or "-fail-" in name or "_fail." in name:
        return "fail"
    if folder == "PASS" or "pass" in segs or "ok" in segs:
        return "pass"
    if re.search(r"(^|[_\-\s])pass([_\-\s\.]|$)", name) or "-pass-" in name or "_pass." in name:
        return "pass"
    return ""


def _ate_step_content(step: dict[str, Any]) -> str:
    content = str(step.get("content") or step.get("name") or step.get("item") or "").strip()
    if content:
        return content
    seq = str(step.get("seq") or "").strip()
    return f"步骤{seq}" if seq else "ATE不良项"


def _ate_step_is_bad(step: dict[str, Any]) -> bool:
    """步骤显式 FAIL，或实测超限（即便机台标成 PASS），或 UNKNOWN。"""
    res = str(step.get("result") or step.get("Result") or "").strip().upper()
    if res in ("FAIL", "FALL", "NG", "失败", "不合格", "不通过", "STOP"):
        return True
    if res in ("UNKNOWN",):
        return True
    lo = step.get("lo")
    hi = step.get("hi")
    meas = step.get("meas") if step.get("meas") not in (None, "") else step.get("value")
    if lo in (None, "") or hi in (None, "") or meas in (None, ""):
        return False
    try:
        flo = float(str(lo).strip())
        fhi = float(str(hi).strip())
        fmeas = float(str(meas).strip())
    except Exception:
        return False
    return fmeas < flo or fmeas > fhi


def _ate_format_step_line(step: dict[str, Any]) -> str:
    content = _ate_step_content(step)
    meas = _ate_short_meas(str(step.get("meas") if step.get("meas") not in (None, "") else step.get("value") or ""))
    unit = str(step.get("unit") or "").strip()
    lo = str(step.get("lo") or "").strip()
    hi = str(step.get("hi") or "").strip()
    if not meas:
        return content
    lim = f" 限{lo}~{hi}" if (lo or hi) else ""
    return f"{content}（测{meas}{unit}{lim}）"


def _ate_collect_refs(*texts: str) -> str:
    ref_set: list[str] = []
    seen: set[str] = set()
    for text in texts:
        for m in _ATE_REFDES_RE.findall(text or ""):
            key = m.upper()
            if key in seen:
                continue
            seen.add(key)
            ref_set.append(m)
    return " ".join(ref_set)


def _ate_defect_fields_from_row(r: Any) -> dict[str, Any]:
    """从 ATE detail_json 抽出不良步骤 → 现象 / 位号 / 位号+现象。

    兼容：显式 FAIL、实测超限、STOP 中止、明细缺失。
    返回 skip_pending=True 表示报告实为 PASS、不应进待修。
    """
    import json

    raw = (getattr(r, "detail_json", None) or "").strip()
    source_file = (getattr(r, "source_file", None) or "").strip()
    kind = _ate_source_kind(source_file)
    steps: list[Any] = []
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                steps = parsed
            elif isinstance(parsed, dict):
                inner = parsed.get("items") or parsed.get("steps") or parsed.get("details") or []
                if isinstance(inner, list):
                    steps = inner
        except Exception:
            steps = []
    bad_steps = [s for s in steps if isinstance(s, dict) and _ate_step_is_bad(s)]
    # 报告路径/文件名已是 PASS，且步骤无不良 → 不应当待修
    if kind == "pass" and not bad_steps:
        return {
            "defect_phenomenon": "",
            "defect_refdes": "",
            "defect_pairs": "",
            "defect_images": [],
            "defect_image_hint": "",
            "skip_pending": True,
            "has_bad_steps": False,
        }

    pair_parts: list[str] = []
    phen_parts: list[str] = []
    for step in bad_steps[:12]:
        line = _ate_format_step_line(step)
        pair_parts.append(line)
        phen_parts.append(_ate_step_content(step))

    if not pair_parts:
        # STOP：测试中途停，明细往往只剩已测 PASS 步
        meaningful = [
            s
            for s in steps
            if isinstance(s, dict)
            and _ate_step_content(s)
            and _ate_step_content(s) not in ("单板测试", "测试结束", "结束测试", "程序变量设置")
        ]
        if kind == "stop":
            tails = meaningful[-3:] or [s for s in steps if isinstance(s, dict)][-2:]
            if tails:
                joined = "；".join(_ate_step_content(s) for s in tails)
                phen_parts = [f"测试中止(STOP) · {joined}"]
                pair_parts = [f"测试中止(STOP) · {joined}"]
            else:
                phen_parts = ["测试中止(STOP)"]
                pair_parts = ["测试中止(STOP)"]
        elif meaningful:
            tails = meaningful[-3:]
            joined = "；".join(_ate_step_content(s) for s in tails)
            phen_parts = [f"总判FAIL · {joined}"]
            pair_parts = [f"总判FAIL · {joined}"]
        else:
            phen_parts = ["ATE测试不良（报告无明细）"]
            pair_parts = ["ATE测试不良（报告无明细）"]

    pairs = "；".join(pair_parts)
    phenomenon = "；".join(phen_parts) or pairs
    refdes = _ate_collect_refs(phenomenon, pairs)
    return {
        "defect_phenomenon": phenomenon[:512],
        "defect_refdes": refdes[:256],
        "defect_pairs": pairs[:800],
        "defect_images": [],
        "defect_image_hint": "",
        "skip_pending": False,
        "has_bad_steps": bool(bad_steps) or kind == "stop",
    }


def _latest_ate_fail_row(db: Session, barcode: str):
    """板码最新一条仍为 FAIL 的 ATE 结果。"""
    from sqlalchemy import func

    from models import AteBoardResult

    code = (barcode or "").strip()
    if not code:
        return None
    latest = (
        db.query(AteBoardResult)
        .filter(AteBoardResult.barcode == code)
        .order_by(AteBoardResult.tested_at.desc(), AteBoardResult.id.desc())
        .first()
    )
    if not latest:
        return None
    if (latest.result or "").strip().upper() in ("PASS", "OK", "GOOD"):
        return None
    if (latest.result or "").strip().upper() in ("FAIL", "FALL", "NG"):
        defs = _ate_defect_fields_from_row(latest)
        if defs.get("skip_pending"):
            return None
        return latest
    # 最新非 PASS 时再找最近 FAIL
    row = (
        db.query(AteBoardResult)
        .filter(
            AteBoardResult.barcode == code,
            func.upper(AteBoardResult.result).in_(("FAIL", "FALL", "NG")),
        )
        .order_by(AteBoardResult.tested_at.desc(), AteBoardResult.id.desc())
        .first()
    )
    if row and _ate_defect_fields_from_row(row).get("skip_pending"):
        return None
    return row


def _latest_aoi_row_any(db: Session, barcode: str):
    """按板码取最近一条 AOI（优先最终判定 FAIL）。"""
    from models import AoiBoardResult

    code = (barcode or "").strip()
    if not code:
        return None
    rows = (
        db.query(AoiBoardResult)
        .filter(AoiBoardResult.barcode == code)
        .order_by(AoiBoardResult.tested_at.desc(), AoiBoardResult.id.desc())
        .limit(8)
        .all()
    )
    for r in rows:
        if aoi_is_final_fail(r):
            return r
    return rows[0] if rows else None


def _has_w07_process_pass(db: Session, barcode: str, *, after: datetime | None = None) -> bool:
    """人工/工序已过 W07（SMT-AOI）则不再当 AOI 待修虚单，避免关单后又被机台 FAIL 拉回。"""
    code = (barcode or "").strip()
    if not code:
        return False
    aliases = {"W07", "w07", "smt", "SMT"}
    w = canonical_w("W07")
    if str(w).upper().startswith("W"):
        aliases.add(w)
        aliases.add(w.lower())
    q = db.query(ProcessScanRecord.id).filter(
        ProcessScanRecord.barcode == code,
        ProcessScanRecord.station.in_(list(aliases)),
    )
    if after is not None:
        q = q.filter(ProcessScanRecord.scanned_at >= after)
    return db.query(q.exists()).scalar() is True


def _aoi_list_purchase_no(r: Any) -> str:
    """列表用：只读已有字段，不做订单解析（避免 N 次查库卡顿）。"""
    pn = (getattr(r, "purchase_no", None) or "").strip()
    if pn:
        return pn
    raw = (getattr(r, "prod_no", None) or "").strip()
    if not raw:
        return ""
    try:
        from aoi_match_service import is_placeholder_prod_no

        if is_placeholder_prod_no(raw):
            return ""
    except Exception:
        pass
    return raw


def _aoi_list_model_code(r: Any) -> str:
    """列表用：拒绝板码误写入机型，不做工单回查。"""
    code = (getattr(r, "barcode", None) or "").strip()
    mc = (getattr(r, "model_code", None) or "").strip()
    if mc and not _model_code_looks_like_barcode(mc, code):
        return mc
    return ""


def _barcodes_with_w07_pass(
    db: Session,
    codes: list[str],
    *,
    after_by_code: dict[str, datetime | None] | None = None,
) -> set[str]:
    """批量：哪些板码已人工过 W07 / SMT AOI。"""
    uniq = [c for c in {(x or "").strip() for x in codes} if c]
    if not uniq:
        return set()
    aliases = {"W07", "w07", "smt", "SMT"}
    w = canonical_w("W07")
    if str(w).upper().startswith("W"):
        aliases.add(w)
        aliases.add(w.lower())
    rows = (
        db.query(ProcessScanRecord.barcode, ProcessScanRecord.scanned_at)
        .filter(
            ProcessScanRecord.barcode.in_(uniq),
            ProcessScanRecord.station.in_(list(aliases)),
        )
        .all()
    )
    after_map = after_by_code or {}
    hit: set[str] = set()
    for bc, scanned_at in rows:
        code = (bc or "").strip()
        if not code or code in hit:
            continue
        after = after_map.get(code)
        if after is not None and scanned_at is not None and scanned_at < after:
            continue
        hit.add(code)
    return hit


def _parse_repair_day(raw: str, *, end: bool = False):
    """维修台日期筛选：YYYY-MM-DD → datetime；end=True 为次日 0 点（半开区间上界）。"""
    from datetime import datetime as _dt
    from datetime import timedelta

    s = (raw or "").strip()[:10]
    if not s:
        return None
    try:
        d = _dt.strptime(s, "%Y-%m-%d")
    except ValueError:
        return None
    if end:
        return d + timedelta(days=1)
    return d


def _parse_iso_dt(raw: str) -> datetime | None:
    """解析接口里的不良时间字符串 → naive datetime。"""
    s = (raw or "").strip().replace("T", " ").split(".")[0][:19]
    if len(s) < 19:
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def _naive_dt(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=None) if getattr(value, "tzinfo", None) else value


def _apply_defect_at(item: dict[str, Any], machine_at: datetime | None) -> None:
    """用机台不良当时时间覆盖展示字段（筛选/列表统一看 defect_at）。"""
    mt = _naive_dt(machine_at)
    if mt is None:
        if not (item.get("defect_at") or "").strip():
            item["defect_at"] = (item.get("opened_at") or "").strip()
        return
    s = mt.isoformat(sep=" ", timespec="seconds")
    item["defect_at"] = s
    cur = _parse_iso_dt(str(item.get("opened_at") or ""))
    if cur is None or cur > mt:
        item["opened_at"] = s


def _aoi_fail_pending_items(
    db: Session,
    *,
    purchase_no: str = "",
    barcode: str = "",
    exclude_barcodes: set[str] | None = None,
    limit: int = 200,
    enrich: bool = False,
    date_from: str = "",
    date_to: str = "",
) -> list[dict[str, Any]]:
    """SMT-AOI 复判结论=FAIL、有判定人、且尚无进行中维修单 → 并入 SMT 维修台。

    入池由 aoi_is_manual_fail 最终确认（显式人工 PASS 排除；须有操作员；不用 ori）。
    列表默认 enrich=False；日期按不良采集（tested_at）。
    """
    from sqlalchemy import func, or_

    from models import AoiBoardResult

    manual_u = func.upper(func.coalesce(AoiBoardResult.manual_result, ""))
    result_u = func.upper(func.coalesce(AoiBoardResult.result, ""))
    # 预筛：复判字段或显式人工可能为 FAIL，且有判定人
    q = db.query(AoiBoardResult).filter(
        or_(manual_u.in_(("FAIL", "FALL", "NG")), result_u.in_(("FAIL", "FALL", "NG"))),
        or_(
            func.coalesce(AoiBoardResult.operator_no, "") != "",
            func.coalesce(AoiBoardResult.operator_name, "") != "",
        ),
        # 显式人工 PASS 直接排除
        ~manual_u.in_(("PASS", "OK", "GOOD")),
    )
    df = _parse_repair_day(date_from)
    dt = _parse_repair_day(date_to, end=True)
    if df is not None:
        q = q.filter(AoiBoardResult.tested_at >= df)
    if dt is not None:
        q = q.filter(AoiBoardResult.tested_at < dt)
    pn = (purchase_no or "").strip()
    if pn:
        root = pn.split("-")[0] if "-" in pn else pn
        q = q.filter(
            (AoiBoardResult.purchase_no == pn) | (AoiBoardResult.purchase_no.like(root + "%"))
        )
    bc = (barcode or "").strip()
    if bc:
        q = q.filter(AoiBoardResult.barcode == bc)
        enrich = True
    rows = q.order_by(AoiBoardResult.tested_at.desc(), AoiBoardResult.id.desc()).limit(
        max(limit * 3, 300)
    ).all()
    skip = exclude_barcodes or set()
    # 先收集候选，再批量剔已过 W07，避免 N+1
    candidates: list[Any] = []
    seen: set[str] = set()
    for r in rows:
        code = (r.barcode or "").strip()
        if not code or code in skip or code in seen:
            continue
        if not aoi_is_final_fail(r):
            continue
        if _remark_released_for_retest(getattr(r, "aoi_remark", None) or ""):
            continue
        seen.add(code)
        candidates.append(r)
        if len(candidates) >= max(limit * 2, limit + 50):
            break
    w07_pass = _barcodes_with_w07_pass(
        db,
        [(r.barcode or "").strip() for r in candidates],
        after_by_code={(r.barcode or "").strip(): getattr(r, "tested_at", None) for r in candidates},
    )
    out: list[dict[str, Any]] = []
    for r in candidates:
        code = (r.barcode or "").strip()
        if code in w07_pass:
            continue
        defects = _aoi_defect_fields_from_row(r)
        tested = r.tested_at.isoformat(sep=" ", timespec="seconds") if r.tested_at else ""
        if enrich:
            purchase = _aoi_effective_purchase_no(db, r)
            model = _aoi_effective_model_code(db, r)
        else:
            purchase = _aoi_list_purchase_no(r)
            model = _aoi_list_model_code(r)
        out.append(
            {
                "id": 0,
                "aoi_id": int(r.id),
                "barcode": code,
                "fail_station": "smt",
                "fail_station_label": station_label("smt") or "SMT AOI",
                "repair_segment": "smt",
                "purchase_no": purchase,
                "model_code": model,
                "status": "open",
                "status_label": "复判FAIL待修",
                "remark": "SMT-AOI 复判 FAIL",
                "defect_symptom": (defects.get("defect_phenomenon") or defects.get("defect_pairs") or "")[:512],
                "repair_refdes": (defects.get("defect_refdes") or "")[:256],
                "repair_action": "",
                "opened_by": "",
                "started_by": "",
                "closed_by": "",
                "opened_at": tested,
                "defect_at": tested,
                "judge_by": aoi_judge_operator_label(r),
                "operator_no": (getattr(r, "operator_no", None) or "").strip(),
                "operator_name": (getattr(r, "operator_name", None) or "").strip(),
                "started_at": "",
                "closed_at": "",
                "has_repair_log": False,
                "source": "aoi",
                **defects,
            }
        )
        if len(out) >= limit:
            break
    return out


def _ate_fail_pending_items(
    db: Session,
    *,
    purchase_no: str = "",
    barcode: str = "",
    exclude_barcodes: set[str] | None = None,
    limit: int = 200,
    date_from: str = "",
    date_to: str = "",
) -> list[dict[str, Any]]:
    """ATE/ICT FAIL 且尚无进行中维修单 → 并入单板功能维修台。

    日期按不良采集（tested_at）筛选。
    """
    from sqlalchemy import func, or_

    from models import AteBoardResult, IctBoardResult

    skip = exclude_barcodes or set()
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    pn = (purchase_no or "").strip()
    bc = (barcode or "").strip()
    df = _parse_repair_day(date_from)
    dt = _parse_repair_day(date_to, end=True)

    def _pn_filter(col):
        if not pn:
            return True
        root = pn.split("-")[0] if "-" in pn else pn
        return or_(col == pn, col.like(root + "%"))

    # ATE
    ate_q = db.query(AteBoardResult).filter(func.upper(AteBoardResult.result).in_(("FAIL", "FALL", "NG")))
    if df is not None:
        ate_q = ate_q.filter(AteBoardResult.tested_at >= df)
    if dt is not None:
        ate_q = ate_q.filter(AteBoardResult.tested_at < dt)
    if pn:
        ate_q = ate_q.filter(_pn_filter(AteBoardResult.purchase_no))
    if bc:
        ate_q = ate_q.filter(AteBoardResult.barcode == bc)
    for r in ate_q.order_by(AteBoardResult.tested_at.desc(), AteBoardResult.id.desc()).limit(max(limit * 3, 300)).all():
        code = (r.barcode or "").strip()
        if not code or code in skip or code in seen:
            continue
        # 最新结果若已 PASS，不算待修
        latest = (
            db.query(AteBoardResult)
            .filter(AteBoardResult.barcode == code)
            .order_by(AteBoardResult.tested_at.desc(), AteBoardResult.id.desc())
            .first()
        )
        if latest and (latest.result or "").strip().upper() in ("PASS", "OK", "GOOD"):
            continue
        if latest and int(latest.id) != int(r.id):
            if (latest.result or "").strip().upper() not in ("FAIL", "FALL", "NG"):
                continue
            r = latest
        defs = _ate_defect_fields_from_row(r)
        # PASS 报告被误标 FAIL、且步骤无不良 → 不进待修
        if defs.get("skip_pending"):
            continue
        seen.add(code)
        tested = r.tested_at.isoformat(sep=" ", timespec="seconds") if r.tested_at else ""
        symptom = (defs.get("defect_phenomenon") or defs.get("defect_pairs") or "ATE测试不良")[:512]
        kind = _ate_source_kind((r.source_file or "").strip())
        status_label = "ATE STOP待修" if kind == "stop" else "ATE FAIL待修"
        item = {
            "id": 0,
            "ate_id": int(r.id),
            "barcode": code,
            "fail_station": "ate",
            "fail_station_label": station_label("ate") or "ATE",
            "repair_segment": "test",
            "purchase_no": (r.purchase_no or "").strip(),
            "model_code": (r.part_no or "").strip(),
            "status": "open",
            "status_label": status_label,
            "remark": f"ATE {('STOP' if kind == 'stop' else 'FAIL')}{((' · ' + (r.program_name or '').strip()) if (r.program_name or '').strip() else '')}",
            "defect_symptom": symptom,
            "repair_refdes": (defs.get("defect_refdes") or "")[:256],
            "repair_action": "",
            "opened_by": "",
            "started_by": "",
            "closed_by": "",
            "opened_at": tested,
            "defect_at": tested,
            "started_at": "",
            "closed_at": "",
            "has_repair_log": False,
            "source": "ate",
            "defect_phenomenon": defs.get("defect_phenomenon") or "",
            "defect_refdes": defs.get("defect_refdes") or "",
            "defect_pairs": defs.get("defect_pairs") or "",
            "defect_images": defs.get("defect_images") or [],
            "defect_image_hint": defs.get("defect_image_hint") or "",
        }
        out.append(item)
        if len(out) >= limit:
            return out

    # ICT（未在 ATE 已列的板）
    ict_q = db.query(IctBoardResult).filter(func.upper(IctBoardResult.result).in_(("FAIL", "FALL", "NG")))
    if df is not None:
        ict_q = ict_q.filter(IctBoardResult.tested_at >= df)
    if dt is not None:
        ict_q = ict_q.filter(IctBoardResult.tested_at < dt)
    if pn:
        ict_q = ict_q.filter(_pn_filter(IctBoardResult.purchase_no))
    if bc:
        ict_q = ict_q.filter(IctBoardResult.barcode == bc)
    for r in ict_q.order_by(IctBoardResult.tested_at.desc(), IctBoardResult.id.desc()).limit(max(limit * 2, 200)).all():
        code = (r.barcode or "").strip()
        if not code or code in skip or code in seen:
            continue
        latest = (
            db.query(IctBoardResult)
            .filter(IctBoardResult.barcode == code)
            .order_by(IctBoardResult.tested_at.desc(), IctBoardResult.id.desc())
            .first()
        )
        if latest and (latest.result or "").strip().upper() in ("PASS", "OK", "GOOD"):
            continue
        if latest and int(latest.id) != int(r.id):
            if (latest.result or "").strip().upper() not in ("FAIL", "FALL", "NG"):
                continue
            r = latest
        seen.add(code)
        tested = r.tested_at.isoformat(sep=" ", timespec="seconds") if r.tested_at else ""
        out.append(
            {
                "id": 0,
                "ict_id": int(r.id),
                "barcode": code,
                "fail_station": "ict",
                "fail_station_label": station_label("ict") or "ICT",
                "repair_segment": "test",
                "purchase_no": (r.purchase_no or "").strip(),
                "model_code": (r.model_code or "").strip(),
                "status": "open",
                "status_label": "ICT FAIL待修",
                "remark": "ICT FAIL",
                "defect_symptom": "ICT测试不良",
                "repair_refdes": "",
                "repair_action": "",
                "opened_by": "",
                "started_by": "",
                "closed_by": "",
                "opened_at": tested,
                "defect_at": tested,
                "started_at": "",
                "closed_at": "",
                "has_repair_log": False,
                "source": "ict",
            }
        )
        if len(out) >= limit:
            break
    return out


_LIFECYCLE_FILTERS = {
    "open",
    "repairing",
    "wait_qa",
    "wait_retest",
    "closed_ok",
    "open_loop",
    "closed_loop",
}


def list_repairs(
    db: Session,
    *,
    status: str = "",
    barcode: str = "",
    purchase_no: str = "",
    line_key: str = "",
    so_id: int = 0,
    segment: str = "",
    keyword: str = "",
    date_from: str = "",
    date_to: str = "",
    limit: int = 200,
    with_lifecycle: bool = False,
    with_counts: bool = False,
) -> list[dict[str, Any]] | dict[str, Any]:
    from sqlalchemy import or_

    q = db.query(BoardRepairTicket)
    st = (status or "").strip().lower()
    lifecycle_mode = st in _LIFECYCLE_FILTERS or with_lifecycle or with_counts
    active_only = st in ("active", "pending", "open,repairing")
    if active_only:
        q = q.filter(BoardRepairTicket.status.in_(("open", "repairing")))
    elif st in ("done", "finished", "repaired"):
        # 维修管理：已留档或已关单
        q = q.filter(
            or_(
                BoardRepairTicket.status == "closed",
                BoardRepairTicket.defect_symptom != "",
            )
        )
    elif st == "wait_qa":
        q = q.filter(BoardRepairTicket.status == "repairing")
    elif st == "wait_retest":
        q = q.filter(BoardRepairTicket.status == "closed")
    elif st in ("closed_ok", "closed_loop"):
        q = q.filter(BoardRepairTicket.status == "closed")
    elif st == "open_loop":
        # 未闭环：进行中 + 近期关单（再按生命周期剔已闭环）
        q = q.filter(BoardRepairTicket.status.in_(("open", "repairing", "closed")))
    elif st in ("open", "repairing", "closed"):
        q = q.filter(BoardRepairTicket.status == st)
    elif st:
        q = q.filter(BoardRepairTicket.status == st)
    if (barcode or "").strip():
        q = q.filter(BoardRepairTicket.barcode == barcode.strip())
    pn = (purchase_no or "").strip()
    if not pn and so_id:
        try:
            from models import ErpSalesOrder

            so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == int(so_id)).first()
            if so and (so.so_no or "").strip():
                pn = (so.external_po_no or so.so_no or "").strip()
        except Exception:
            pn = ""
    if pn:
        root = pn.split("-")[0] if "-" in pn else pn
        q = q.filter(
            or_(
                BoardRepairTicket.purchase_no == pn,
                BoardRepairTicket.purchase_no.like(root + "%"),
            )
        )
    lk = (line_key or "").strip()
    if lk:
        q = q.filter(BoardRepairTicket.line_key == lk)
    kw = (keyword or "").strip()
    if kw:
        like = f"%{kw}%"
        q = q.filter(
            or_(
                BoardRepairTicket.barcode.like(like),
                BoardRepairTicket.purchase_no.like(like),
                BoardRepairTicket.line_key.like(like),
                BoardRepairTicket.model_code.like(like),
                BoardRepairTicket.defect_symptom.like(like),
                BoardRepairTicket.repair_refdes.like(like),
                BoardRepairTicket.repair_action.like(like),
                BoardRepairTicket.remark.like(like),
            )
        )

    df = _parse_repair_day(date_from)
    dt = _parse_repair_day(date_to, end=True)
    if df is not None or dt is not None:
        # 按不良采集日期（开单 opened_at；ATE/AOI 虚单对齐 tested_at→opened_at）
        if df is not None:
            q = q.filter(BoardRepairTicket.opened_at >= df)
        if dt is not None:
            q = q.filter(BoardRepairTicket.opened_at < dt)
    # 按维修段过滤：SMT / DIP / 单板功能 / 整机互不串单
    want_seg = (segment or "").strip().lower()
    if want_seg in ("整机", "zz"):
        want_seg = "assy"
    if want_seg in ("单板测试", "测试", "单板功能", "单板功能维修", "board_func"):
        want_seg = "test"
    out: list[dict[str, Any]] = []
    if want_seg in _VALID_REPAIR_SEGS:
        fetch_n = min(max(limit * 8, 400), 3000)
        rows = q.order_by(BoardRepairTicket.id.desc()).limit(fetch_n).all()
        for r in rows:
            seg = ticket_segment(r)
            if not (getattr(r, "repair_segment", None) or "").strip() and seg:
                try:
                    r.repair_segment = seg
                except Exception:
                    pass
            if seg == want_seg:
                # 维修台 active：跳过已留档，给待修/维修中腾名额
                if active_only and _ticket_has_repair_log(r):
                    continue
                if not (r.purchase_no or "").strip() or _model_code_looks_like_barcode(
                    r.model_code or "", r.barcode or ""
                ):
                    enrich_repair_ticket_context(db, r)
                aoi_def = None
                machine_at = None
                # 票上已有位号/现象时不再逐条回查 AOI（列表加速）；时间仍尽量用机台当时
                if seg == "smt":
                    aoi_row = _latest_aoi_fail(db, r.barcode or "") or (
                        None
                        if (
                            (getattr(r, "defect_symptom", None) or "").strip()
                            or (getattr(r, "repair_refdes", None) or "").strip()
                        )
                        else _latest_aoi_row_any(db, r.barcode or "")
                    )
                    if aoi_row:
                        machine_at = getattr(aoi_row, "tested_at", None)
                        if not (
                            (getattr(r, "defect_symptom", None) or "").strip()
                            or (getattr(r, "repair_refdes", None) or "").strip()
                        ):
                            aoi_def = _aoi_defect_fields_from_row(aoi_row)
                # 单板功能：用 ATE FAIL 步骤补「位号+现象」
                elif seg == "test":
                    ate_row = _latest_ate_fail_row(db, r.barcode or "")
                    if ate_row:
                        machine_at = getattr(ate_row, "tested_at", None)
                        sym0 = (getattr(r, "defect_symptom", None) or "").strip()
                        if (not sym0) or sym0 in ("ATE测试不良", "ICT测试不良", "功能不良") or not (
                            getattr(r, "repair_refdes", None) or ""
                        ).strip():
                            aoi_def = _ate_defect_fields_from_row(ate_row)
                item = _ticket_dict(r, aoi_defects=aoi_def)
                _apply_defect_at(item, machine_at)
                out.append(item)
            if len(out) >= limit:
                break
        try:
            db.flush()
        except Exception:
            pass
    else:
        rows = q.order_by(BoardRepairTicket.id.desc()).limit(limit).all()
        out = []
        for r in rows:
            if not (r.purchase_no or "").strip() or _model_code_looks_like_barcode(
                r.model_code or "", r.barcode or ""
            ):
                enrich_repair_ticket_context(db, r)
            aoi_def = None
            machine_at = None
            seg_r = ticket_segment(r)
            if seg_r == "smt":
                aoi_row = _latest_aoi_fail(db, r.barcode or "") or (
                    None
                    if (
                        (getattr(r, "defect_symptom", None) or "").strip()
                        or (getattr(r, "repair_refdes", None) or "").strip()
                    )
                    else _latest_aoi_row_any(db, r.barcode or "")
                )
                if aoi_row:
                    machine_at = getattr(aoi_row, "tested_at", None)
                    if not (
                        (getattr(r, "defect_symptom", None) or "").strip()
                        or (getattr(r, "repair_refdes", None) or "").strip()
                    ):
                        aoi_def = _aoi_defect_fields_from_row(aoi_row)
            elif seg_r == "test":
                ate_row = _latest_ate_fail_row(db, r.barcode or "")
                if ate_row:
                    machine_at = getattr(ate_row, "tested_at", None)
                    sym0 = (getattr(r, "defect_symptom", None) or "").strip()
                    if (not sym0) or sym0 in ("ATE测试不良", "ICT测试不良", "功能不良") or not (
                        getattr(r, "repair_refdes", None) or ""
                    ).strip():
                        aoi_def = _ate_defect_fields_from_row(ate_row)
            item = _ticket_dict(r, aoi_defects=aoi_def)
            _apply_defect_at(item, machine_at)
            out.append(item)

    # 待修：并入尚未开单的 AOI 人工判定 FAIL / ATE FAIL
    include_aoi_pending = active_only or st in ("", "open", "open_loop")
    if include_aoi_pending and want_seg in ("", "smt", "test") and len(out) < limit:
        have = {(x.get("barcode") or "").strip() for x in out if (x.get("barcode") or "").strip()}
        active_codes = {
            (r.barcode or "").strip()
            for r in db.query(BoardRepairTicket.barcode)
            .filter(BoardRepairTicket.status.in_(("open", "repairing")))
            .all()
            if (r.barcode or "").strip()
        }
        excl = have | active_codes
        room = limit - len(out)
        if want_seg in ("", "smt") and room > 0:
            out.extend(
                _aoi_fail_pending_items(
                    db,
                    purchase_no=pn,
                    barcode=(barcode or "").strip(),
                    exclude_barcodes=excl,
                    limit=room,
                    date_from=date_from,
                    date_to=date_to,
                )
            )
            room = limit - len(out)
            excl = {(x.get("barcode") or "").strip() for x in out if (x.get("barcode") or "").strip()} | active_codes
        if want_seg in ("", "test") and room > 0:
            out.extend(
                _ate_fail_pending_items(
                    db,
                    purchase_no=pn,
                    barcode=(barcode or "").strip(),
                    exclude_barcodes=excl,
                    limit=room,
                    date_from=date_from,
                    date_to=date_to,
                )
            )
    # 维修台 active：已留档的单子不再占「待修/维修中」列表（去维修QA关单）
    if active_only:
        out = [
            x
            for x in out
            if not (
                (x.get("status") or "").strip() == "repairing"
                and (
                    bool(x.get("has_repair_log"))
                    or (x.get("lifecycle") or "").strip() == "wait_qa"
                )
            )
        ]
    # SMT：人工已 PASS 的踢出待修/维修中；AOI 待修虚单保留；正式单补判定人
    if (active_only or st in ("open", "repairing")) and want_seg in ("", "smt"):
        kept: list[dict[str, Any]] = []
        for x in out:
            src = (x.get("source") or "").strip()
            seg_x = (x.get("repair_segment") or "").strip().lower()
            if src == "aoi":
                # 待修池：已是 aoi_is_manual_fail 筛过的人工判定 FAIL
                kept.append(x)
                continue
            if seg_x and seg_x != "smt":
                kept.append(x)
                continue
            code = (x.get("barcode") or "").strip()
            if not code:
                kept.append(x)
                continue
            aoi = _latest_aoi_row_by_time(db, code)
            if aoi is None:
                kept.append(x)
                continue
            if aoi_manual_judgment(aoi) == "PASS" or (
                not aoi_manual_judgment(aoi)
                and _norm_aoi_judge(getattr(aoi, "result", None)) == "PASS"
            ):
                continue
            if not (x.get("judge_by") or "").strip():
                x["judge_by"] = aoi_judge_operator_label(aoi)
            kept.append(x)
        out = kept
    _attach_supp_progress_hints(db, out)
    for x in out:
        if not (x.get("defect_at") or "").strip():
            x["defect_at"] = (x.get("opened_at") or "").strip()
    # 按展示用的不良日再滤一遍：避免「开单日在范围内、不良日被 AOI 回写到范围外」或相反导致日期错乱
    if df is not None or dt is not None:
        filtered: list[dict[str, Any]] = []
        for x in out:
            day = _parse_iso_dt(str(x.get("defect_at") or x.get("opened_at") or ""))
            if day is None:
                filtered.append(x)
                continue
            if df is not None and day < df:
                continue
            if dt is not None and day >= dt:
                continue
            filtered.append(x)
        out = filtered
    # 各维修台统一按不良当时时间倒序
    out.sort(key=lambda x: (x.get("defect_at") or x.get("opened_at") or ""), reverse=True)
    if lifecycle_mode:
        _attach_lifecycle(db, out)
        if st in _LIFECYCLE_FILTERS:
            want_life = {
                "open": {"open"},
                "repairing": {"repairing"},
                "wait_qa": {"wait_qa"},
                "wait_retest": {"wait_retest"},
                "closed_ok": {"closed_ok", "closed"},
                "closed_loop": {"closed_ok", "closed"},
                "open_loop": {"open", "repairing", "wait_qa", "wait_retest"},
            }.get(st, set())
            if want_life:
                out = [x for x in out if (x.get("lifecycle") or "") in want_life]
        items = out[:limit]
        if with_counts:
            # 未闭环页：复用本批 items 计未闭环各态，只补拉「已闭环」样本，避免再扫一遍 AOI
            if st == "open_loop":
                counts = _repair_lifecycle_counts(items)
                closed = list_repairs(
                    db,
                    status="closed_ok",
                    barcode=barcode,
                    purchase_no=pn,
                    so_id=so_id,
                    segment=segment,
                    keyword=keyword,
                    date_from=date_from,
                    date_to=date_to,
                    limit=min(300, max(limit, 100)),
                    with_lifecycle=True,
                    with_counts=False,
                )
                closed_items = closed.get("items") if isinstance(closed, dict) else closed
                closed_counts = _repair_lifecycle_counts(list(closed_items or []))
                counts["closed_ok"] = int(closed_counts.get("closed_ok") or 0)
                counts["open_loop"] = sum(
                    counts[k] for k in ("open", "repairing", "wait_qa", "wait_retest")
                )
            else:
                counts = repair_lifecycle_counts(
                    db,
                    barcode=barcode,
                    purchase_no=pn,
                    so_id=so_id,
                    segment=segment,
                    keyword=keyword,
                    date_from=date_from,
                    date_to=date_to,
                )
            return {"items": items, "counts": counts}
        return items
    return out[:limit]


def _repair_lifecycle_counts(items: list[dict[str, Any]] | None) -> dict[str, int]:
    base = {
        "open": 0,
        "repairing": 0,
        "wait_qa": 0,
        "wait_retest": 0,
        "closed_ok": 0,
        "open_loop": 0,
    }
    if not items:
        return base
    for it in items:
        life = (it.get("lifecycle") or "").strip()
        if life in base:
            base[life] += 1
        if life in ("open", "repairing", "wait_qa", "wait_retest"):
            base["open_loop"] += 1
    return base


def repair_lifecycle_counts(
    db: Session,
    *,
    barcode: str = "",
    purchase_no: str = "",
    so_id: int = 0,
    segment: str = "",
    keyword: str = "",
    date_from: str = "",
    date_to: str = "",
) -> dict[str, int]:
    """品质维修管理页签计数（未闭环口径）。"""
    raw = list_repairs(
        db,
        status="open_loop",
        barcode=barcode,
        purchase_no=purchase_no,
        so_id=so_id,
        segment=segment,
        keyword=keyword,
        date_from=date_from,
        date_to=date_to,
        limit=800,
        with_lifecycle=True,
        with_counts=False,
    )
    if isinstance(raw, dict):
        items = raw.get("items") or []
    else:
        items = raw
    # 另取近期已闭环样本，便于「已闭环」页签有数
    closed = list_repairs(
        db,
        status="closed_ok",
        barcode=barcode,
        purchase_no=purchase_no,
        so_id=so_id,
        segment=segment,
        keyword=keyword,
        date_from=date_from,
        date_to=date_to,
        limit=200,
        with_lifecycle=True,
        with_counts=False,
    )
    closed_items = closed.get("items") if isinstance(closed, dict) else closed
    counts = _repair_lifecycle_counts(list(items) + list(closed_items or []))
    # open_loop 只计未闭环
    counts["open_loop"] = sum(
        counts[k] for k in ("open", "repairing", "wait_qa", "wait_retest")
    )
    return counts


def _attach_supp_progress_hints(db: Session, items: list[dict[str, Any]]) -> None:
    """给维修票列表挂上本票申补进度徽标。"""
    try:
        from shop_supplement_service import summarize_supp_progress_for_tickets
    except Exception:
        return
    ids = [int(x.get("id") or 0) for x in items if int(x.get("id") or 0) > 0]
    if not ids:
        return
    hints = summarize_supp_progress_for_tickets(db, ids)
    for it in items:
        tid = int(it.get("id") or 0)
        h = hints.get(tid)
        if not h:
            it["supp_badge"] = ""
            it["supp_tone"] = ""
            continue
        it["supp_badge"] = h.get("supp_badge") or ""
        it["supp_tone"] = h.get("supp_tone") or ""
        it["supp_progress_label"] = h.get("repair_progress_label") or ""
        it["line_side_name"] = h.get("line_side_name") or ""


_SEG_TITLE = {"smt": "SMT", "dip": "DIP", "test": "单板功能", "assy": "整机"}


def _latest_aoi_fail(db: Session, barcode: str):
    """该板最新一条「人工判定」为 FAIL 的 AOI 记录（SMT 维修只认人工 FAIL）。"""
    from models import AoiBoardResult

    code = (barcode or "").strip()
    if not code:
        return None
    rows = (
        db.query(AoiBoardResult)
        .filter(AoiBoardResult.barcode == code)
        .order_by(AoiBoardResult.tested_at.desc(), AoiBoardResult.id.desc())
        .limit(8)
        .all()
    )
    for r in rows:
        if aoi_is_manual_fail(r):
            return r
    return None


def start_repair_ticket(
    db: Session,
    *,
    barcode: str = "",
    ticket_id: int = 0,
    operator: str = "",
    segment: str = "",
) -> BoardRepairTicket:
    """扫码认板开始修：open → repairing。可按维修台分段校验，禁止跨段开工。"""
    row = None
    if ticket_id:
        row = db.query(BoardRepairTicket).filter(BoardRepairTicket.id == int(ticket_id)).first()
    code = (barcode or "").strip()
    if not row and code:
        row = active_repair_ticket(db, code)
    # SMT 台：AOI FAIL 尚未开单时，扫码/点编码直接开 SMT 维修单
    # 若人工已过 W07，不再因机台仍 FAIL 自动开单（避免关单→又挂维修中）
    if not row and code:
        want0 = (segment or "").strip().lower()
        if want0 in ("单板测试", "测试", "单板功能", "单板功能维修", "board_func"):
            want0 = "test"
        if want0 in ("", "smt"):
            aoi = _latest_aoi_fail(db, code)
            if (
                aoi
                and not _remark_released_for_retest(getattr(aoi, "aoi_remark", None) or "")
                and not _has_w07_process_pass(db, code, after=getattr(aoi, "tested_at", None))
            ):
                row = open_repair_ticket(
                    db,
                    barcode=code,
                    fail_station="smt",
                    purchase_no=(aoi.purchase_no or "").strip(),
                    model_code=(aoi.model_code or "").strip(),
                    remark="SMT-AOI 人工判定 FAIL",
                    operator=operator,
                    opened_at=getattr(aoi, "tested_at", None),
                )
                defs = _aoi_defect_fields_from_row(aoi)
                if not (row.defect_symptom or "").strip():
                    row.defect_symptom = (defs.get("defect_phenomenon") or defs.get("defect_pairs") or "")[:512]
                if not (row.repair_refdes or "").strip():
                    row.repair_refdes = (defs.get("defect_refdes") or "")[:256]
                # 已有单也回填不良当时时间（避免开工时刻盖掉机台时间）
                aoi_at = _naive_dt(getattr(aoi, "tested_at", None))
                row_at = _naive_dt(row.opened_at)
                if aoi_at is not None and (row_at is None or row_at > aoi_at):
                    row.opened_at = aoi_at
        # 单板功能台：ATE/ICT FAIL 尚未开单时直接开单
        if not row and want0 in ("", "test"):
            pending = _ate_fail_pending_items(db, barcode=code, limit=1)
            hit = pending[0] if pending else None
            if hit:
                defect_stamp = _parse_iso_dt(str(hit.get("defect_at") or hit.get("opened_at") or ""))
                row = open_repair_ticket(
                    db,
                    barcode=code,
                    fail_station=(hit.get("fail_station") or "ate"),
                    purchase_no=(hit.get("purchase_no") or "").strip(),
                    model_code=(hit.get("model_code") or "").strip(),
                    remark=(hit.get("remark") or "功能 FAIL")[:256],
                    operator=operator,
                    opened_at=defect_stamp,
                )
                if not (row.defect_symptom or "").strip():
                    row.defect_symptom = (
                        hit.get("defect_symptom")
                        or hit.get("defect_phenomenon")
                        or hit.get("defect_pairs")
                        or "功能不良"
                    )[:512]
                if not (row.repair_refdes or "").strip():
                    row.repair_refdes = (hit.get("repair_refdes") or hit.get("defect_refdes") or "")[:256]
                row.repair_segment = "test"
                stamp = _naive_dt(defect_stamp)
                row_at = _naive_dt(row.opened_at)
                if stamp is not None and (row_at is None or row_at > stamp):
                    row.opened_at = stamp
    if not row:
        raise ValueError(
            "没有待修/维修中的维修单；SMT 仅认人工判定 FAIL（非机台 FAIL 回填），请确认 AOI 已人工判 FAIL 或先有正式送修单"
        )
    if (row.status or "") == "closed":
        raise ValueError("该维修单已关闭")
    want = (segment or "").strip().lower()
    if want in ("整机", "zz"):
        want = "assy"
    if want in ("单板测试", "测试", "单板功能", "单板功能维修", "board_func"):
        want = "test"
    if want in _VALID_REPAIR_SEGS:
        got = ticket_segment(row)
        if got and not (getattr(row, "repair_segment", None) or "").strip():
            row.repair_segment = got
        elif got == "test":
            row.repair_segment = "test"
        if got and got != want:
            raise ValueError(
                f"该板属于{_SEG_TITLE.get(got, got)}段不良，请到{_SEG_TITLE.get(got, got)}维修台处理"
                f"（本台为{_SEG_TITLE.get(want, want)}）"
            )
    # 开工时强制回填订单/机型（AOI 优先），避免位号查不到料
    enrich_repair_ticket_context(db, row)
    # SMT 单若留档字段空，用 AOI 文本预填，方便师傅对照改
    if ticket_segment(row) == "smt" and (
        not (row.defect_symptom or "").strip() or not (row.repair_refdes or "").strip()
    ):
        aoi2 = _latest_aoi_row_any(db, row.barcode or "")
        if aoi2:
            defs2 = _aoi_defect_fields_from_row(aoi2)
            if not (row.defect_symptom or "").strip():
                row.defect_symptom = (defs2.get("defect_phenomenon") or defs2.get("defect_pairs") or "")[:512]
            if not (row.repair_refdes or "").strip():
                row.repair_refdes = (defs2.get("defect_refdes") or "")[:256]
    # 单板功能台：用 ATE FAIL 步骤预填位号/现象
    if ticket_segment(row) == "test" and (
        not (row.defect_symptom or "").strip()
        or not (row.repair_refdes or "").strip()
        or (row.defect_symptom or "").strip() in ("ATE测试不良", "ICT测试不良", "功能不良")
    ):
        ate2 = _latest_ate_fail_row(db, row.barcode or "")
        if ate2:
            defs2 = _ate_defect_fields_from_row(ate2)
            if (not (row.defect_symptom or "").strip()) or (row.defect_symptom or "").strip() in (
                "ATE测试不良",
                "ICT测试不良",
                "功能不良",
            ):
                row.defect_symptom = (
                    defs2.get("defect_phenomenon") or defs2.get("defect_pairs") or row.defect_symptom or ""
                )[:512]
            if not (row.repair_refdes or "").strip():
                row.repair_refdes = (defs2.get("defect_refdes") or "")[:256]
    if (row.status or "") == "open":
        row.status = "repairing"
        row.started_by = (operator or "").strip()
        row.started_at = now_shanghai()
    db.flush()
    return row


def complete_repair_work(
    db: Session,
    *,
    barcode: str = "",
    ticket_id: int = 0,
    defect_symptom: str = "",
    repair_refdes: str = "",
    repair_action: str = "",
    operator: str = "",
    repairer: str = "",
) -> BoardRepairTicket:
    """修好留档：必须填不良现象、位号、怎么修好。

    库状态仍为 repairing（兼容旧筛选/闸门），但列表展示为「已留档待QA」；
    须到维修QA关单后才变已关闭，板子才能回线复测。
    """
    symptom = (defect_symptom or "").strip()
    refdes = (repair_refdes or "").strip()
    action = (repair_action or "").strip()
    who = (repairer or "").strip()
    if not symptom:
        raise ValueError("请填写不良现象")
    if not refdes:
        raise ValueError("请填写维修位号")
    if not action:
        raise ValueError("请填写怎么修好的")
    if not who:
        who = (operator or "").strip()
    if not who:
        raise ValueError("未识别维修员（请用本人账号登录后再留档）")
    row = start_repair_ticket(db, barcode=barcode, ticket_id=ticket_id, operator=operator, segment="")
    row.defect_symptom = symptom[:512]
    row.repair_refdes = refdes[:256]
    row.repair_action = action[:512]
    row.started_by = who[:64]
    if not row.started_at:
        row.started_at = now_shanghai()
    row.status = "repairing"
    db.flush()
    return row


def record_repair_from_device(
    db: Session,
    *,
    barcode: str,
    fail_station: str = "smt",
    purchase_no: str = "",
    model_code: str = "",
    remark: str = "",
    defect_symptom: str = "",
    repair_refdes: str = "",
    repair_action: str = "",
    operator: str = "",
) -> BoardRepairTicket:
    """设备不良（如 SMT-AOI FAIL）点编码登记维修：开单（若无）+ 留档。"""
    code = (barcode or "").strip()
    if not code:
        raise ValueError("缺少板码")
    open_repair_ticket(
        db,
        barcode=code,
        fail_station=fail_station or "smt",
        purchase_no=purchase_no,
        model_code=model_code,
        remark=remark or "设备不良送修",
        operator=operator,
    )
    return complete_repair_work(
        db,
        barcode=code,
        defect_symptom=defect_symptom,
        repair_refdes=repair_refdes,
        repair_action=repair_action,
        operator=operator,
    )


def list_repair_parts(db: Session, ticket_id: int) -> list[dict[str, Any]]:
    from models import BoardRepairPart

    rows = (
        db.query(BoardRepairPart)
        .filter(BoardRepairPart.ticket_id == int(ticket_id))
        .order_by(BoardRepairPart.id.asc())
        .all()
    )
    from material_display import material_display_name

    return [
        {
            "id": r.id,
            "ticket_id": r.ticket_id,
            "material_code": r.material_code or "",
            "material_name": material_display_name(
                code=r.material_code or "",
                name=r.material_name or "",
                spec=getattr(r, "spec", None) or "",
            ),
            "spec": getattr(r, "spec", None) or "",
            "refdes": r.refdes or "",
            "qty": float(r.qty or 0),
            "unit": r.unit or "PCS",
            "remark": r.remark or "",
        }
        for r in rows
    ]


def save_repair_parts(
    db: Session,
    *,
    ticket_id: int,
    parts: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """覆盖写入维修换料行（可空=不补料）。"""
    from models import BoardRepairPart

    ticket = db.query(BoardRepairTicket).filter(BoardRepairTicket.id == int(ticket_id)).first()
    if not ticket:
        raise ValueError("维修单不存在")
    if (ticket.status or "") == "closed":
        raise ValueError("维修单已关闭，不能改换料")
    db.query(BoardRepairPart).filter(BoardRepairPart.ticket_id == int(ticket_id)).delete(
        synchronize_session=False
    )
    for raw in parts or []:
        code = (raw.get("material_code") or "").strip()
        qty = float(raw.get("qty") or 0)
        if not code or qty <= 0:
            continue
        from material_display import material_display_name

        spec = (raw.get("spec") or "").strip()[:512]
        remark = (raw.get("remark") or "").strip()
        if spec and "规格" not in remark:
            remark = f"{remark} 规格:{spec}".strip() if remark else f"规格:{spec}"
        nm = material_display_name(
            code=code,
            name=(raw.get("material_name") or "").strip(),
            spec=spec,
        )[:256]
        db.add(
            BoardRepairPart(
                ticket_id=int(ticket_id),
                material_code=code,
                material_name=nm,
                spec=spec,
                refdes=(raw.get("refdes") or "").strip()[:128],
                qty=qty,
                unit=(raw.get("unit") or "PCS").strip() or "PCS",
                remark=remark[:256],
            )
        )
    db.flush()
    return list_repair_parts(db, ticket_id)


def create_repair_supplement_doc(
    db: Session,
    *,
    ticket_id: int,
    user: str,
    username: str = "",
    mount_group: str = "SMT",
    repairer: str = "",
    shop_segment: str = "",
) -> Any:
    """维修坏料补料：走车间申补（一级→二级→推仓）。"""
    from shop_supplement_service import create_shop_supplement

    ticket = db.query(BoardRepairTicket).filter(BoardRepairTicket.id == int(ticket_id)).first()
    if not ticket:
        raise ValueError("维修单不存在")
    who = (repairer or ticket.started_by or "").strip()
    if not who:
        raise ValueError("请先扫维修员工号后再开补料单")
    if not (ticket.started_by or "").strip():
        ticket.started_by = who[:64]
    parts = list_repair_parts(db, ticket_id)
    if not parts:
        raise ValueError("未填写换料，无需开补料单（只焊/改判可直接去维修QA）")
    seg = (shop_segment or "").strip()
    if not seg:
        stored = (getattr(ticket, "repair_segment", None) or "").strip().lower()
        if stored == "smt":
            seg = "smt_repair"
        elif stored == "dip":
            seg = "dip_solder"
        elif stored == "test":
            seg = "board_func"
        elif stored == "assy":
            seg = "assy_repair"
        else:
            mg = (mount_group or "SMT").strip().upper()
            seg = {"SMT": "smt_repair", "DIP": "dip_solder", "ASSY": "assy_repair", "TEST": "board_func"}.get(
                mg, "smt_repair"
            )
    return create_shop_supplement(
        db,
        category="repair_fail",
        shop_segment=seg,
        lines=[
            {
                "material_code": p["material_code"],
                "material_name": p.get("material_name") or "",
                "qty": p["qty"],
                "unit": p.get("unit") or "PCS",
                "refdes": p.get("refdes") or "",
                "spec": p.get("spec") or "",
            }
            for p in parts
        ],
        user=user,
        username=username or user,
        purchase_no=ticket.purchase_no or "",
        model_code=ticket.model_code or "",
        ticket_id=int(ticket.id),
        repairer=who,
    )


def list_wip(
    db: Session,
    *,
    q: str = "",
    station: str = "",
    purchase_no: str = "",
    limit: int = 300,
) -> dict[str, Any]:
    """按板最新过站推断当前在哪一站（在制品）。"""
    key = (q or "").strip()
    want_st = normalize_station_code(station) if station else ""
    pn = (purchase_no or "").strip()

    # 取每个条码最新一条扫码
    sub = (
        db.query(
            ProcessScanRecord.barcode.label("barcode"),
            func.max(ProcessScanRecord.id).label("max_id"),
        )
        .group_by(ProcessScanRecord.barcode)
        .subquery()
    )
    rows = (
        db.query(ProcessScanRecord)
        .join(sub, ProcessScanRecord.id == sub.c.max_id)
        .order_by(ProcessScanRecord.id.desc())
        .limit(min(limit * 3, 2000))
        .all()
    )

    # 有未关维修单的板：当前站标为维修
    open_repairs = {
        t.barcode: t
        for t in db.query(BoardRepairTicket)
        .filter(BoardRepairTicket.status.in_(("open", "repairing")))
        .all()
    }

    items: list[dict[str, Any]] = []
    by_station: dict[str, int] = {}
    for r in rows:
        code = r.barcode or ""
        cur = normalize_station_code(r.station)
        repair = open_repairs.get(code)
        if repair:
            cur_label = "维修中"
            cur_station = "W40"
            state = repair.status
        else:
            cur_label = station_label(cur)
            cur_station = cur
            state = "wip"
        if want_st and cur_station.upper() != want_st.upper() and not (
            repair and want_st.upper() in ("W40", "W41")
        ):
            continue
        if pn and (r.purchase_no or "") != pn:
            continue
        if key:
            blob = f"{code} {r.purchase_no or ''} {r.model_code or ''} {cur_station}".lower()
            if key.lower() not in blob:
                continue
        items.append(
            {
                "barcode": code,
                "purchase_no": r.purchase_no or "",
                "model_code": r.model_code or "",
                "station": cur_station,
                "station_label": cur_label,
                "state": state,
                "operator": r.operator or "",
                "scanned_at": r.scanned_at.isoformat(sep=" ", timespec="seconds") if r.scanned_at else "",
                "repair_id": repair.id if repair else None,
                "fail_station": repair.fail_station if repair else "",
            }
        )
        by_station[cur_station] = int(by_station.get(cur_station, 0) or 0) + 1
        if len(items) >= limit:
            break

    # 已领料未扫过的加工单套数（粗 WIP）
    mo_waiting = (
        db.query(ProductionOrder)
        .filter(~ProductionOrder.status.in_(["void", "draft", "closed", "fg_done"]))
        .filter(ProductionOrder.issued_sets > 0)
        .order_by(ProductionOrder.id.desc())
        .limit(80)
        .all()
    )
    mo_hint = [
        {
            "mo_no": m.mo_no,
            "so_no": m.source_so_no or "",
            "material_code": m.material_code or "",
            "qty": float(m.qty or 0),
            "issued_sets": float(m.issued_sets or 0),
            "fg_qty": float(m.fg_qty or 0),
        }
        for m in mo_waiting
    ]

    summary = [
        {"station": k, "station_label": station_label(k) if k != "W40" or by_station.get(k) else "维修中", "qty": v}
        for k, v in sorted(by_station.items(), key=lambda x: x[0])
    ]
    # fix W40 label
    for s in summary:
        if s["station"] == "W40":
            s["station_label"] = "维修中"

    return {"items": items, "summary": summary, "mo_issued": mo_hint, "total": len(items)}
