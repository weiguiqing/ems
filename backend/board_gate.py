"""板码全链路卡控公共判定：按机型工序对照动态卡 SMT-AOI / ICT；默认链路 插件→后焊→三防→包装。"""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.orm import Session

from models import ProcessScanRecord, SrmOrder
from pcba_barcode import is_enjiu_barcode, parse_pcba_barcode
from plant_station import PLANT_STATION_LABELS

STATION_PREP = "prep"
STATION_SMT = "smt"
STATION_PLUGIN = "plugin"
STATION_PRE_OVEN = "pre_oven"
STATION_POST_OVEN = "post_oven"
STATION_POST_SOLDER = "post_solder"
STATION_ICT = "ict"
STATION_BURN = "burn"
STATION_ATE = "ate"
STATION_COATING = "coating"
STATION_ASSY = "assy"
STATION_ASSY_FCT = "assy_fct"

# 站名唯一来源：plant_station.PLANT_STATION_LABELS（勿在此再抄一份中文）
STATION_LABELS = dict(PLANT_STATION_LABELS)

VALID_STATIONS = set(STATION_LABELS)

# 恩玖客户 ID（含别名）
ENJIU_CUSTOMER_IDS = frozenset({"enjiu", "a116"})


def norm_barcode(barcode: str) -> str:
    text = (barcode or "").strip()
    parsed = parse_pcba_barcode(text)
    if parsed:
        return parsed["barcode"]
    # 恩玖条码保持数字；其它转大写
    if is_enjiu_barcode(text):
        return text.strip()
    return text.strip().upper()


def resolve_customer_id(db: Session, *, barcode: str = "", purchase_no: str = "") -> Optional[str]:
    pn = (purchase_no or "").strip()
    if pn:
        order = db.query(SrmOrder).filter(SrmOrder.purchase_no == pn).first()
        if order and order.customer_id:
            return (order.customer_id or "").strip()
    code = norm_barcode(barcode)
    if code:
        row = (
            db.query(ProcessScanRecord.customer_id)
            .filter(
                ProcessScanRecord.barcode == code,
                ProcessScanRecord.customer_id.isnot(None),
                ProcessScanRecord.customer_id != "",
            )
            .order_by(ProcessScanRecord.id.desc())
            .first()
        )
        if row and row[0]:
            return str(row[0]).strip()
        # 人工贴码形态本身视为恩玖
        if is_enjiu_barcode(code):
            return "enjiu"
    return None


def is_enjiu_context(db: Session, *, barcode: str = "", purchase_no: str = "", customer_id: str = "") -> bool:
    cid = (customer_id or "").strip().lower()
    if not cid:
        cid = (resolve_customer_id(db, barcode=barcode, purchase_no=purchase_no) or "").lower()
    if cid in ENJIU_CUSTOMER_IDS:
        return True
    if is_enjiu_barcode(barcode or ""):
        return True
    return False


def is_fail(result: Optional[str]) -> bool:
    t = (result or "").strip().upper()
    if not t:
        return False
    if t in ("FAIL", "FALL", "NG"):
        return True
    if "FAIL" in t or "NG" in t:
        return True
    return False


def is_pass(result: Optional[str]) -> bool:
    t = (result or "").strip().upper()
    if not t:
        return False
    # 恩玖 ATS 原始值为 Success；入库已规范为 PASS，此处兼容未规范数据
    if t in ("PASS", "SUCCESS", "OK"):
        return True
    return t.startswith("P") and "FAIL" not in t


def aoi_for(db: Session, barcode: str) -> Optional[Any]:
    from device_board_archive import find_board_by_barcode

    return find_board_by_barcode(db, barcode, kind="aoi")


def ict_for(db: Session, barcode: str) -> Optional[Any]:
    from device_board_archive import find_board_by_barcode

    return find_board_by_barcode(db, barcode, kind="ict")


def pre_oven_aoi_for(db: Session, barcode: str) -> Optional[Any]:
    from models import PreOvenAoiBoardResult

    code = norm_barcode(barcode) or (barcode or "").strip()
    if not code:
        return None
    return db.query(PreOvenAoiBoardResult).filter(PreOvenAoiBoardResult.barcode == code).first()


def check_pre_oven_aoi_pass(db: Session, barcode: str) -> dict[str, Any]:
    """后焊前置：手工扫过炉前AOI，或机台 PASS。仅 1 条不良才拦；≥2 条不良视为误报放行。"""
    from pre_oven_aoi_sync import pre_oven_fail_kind

    code = norm_barcode(barcode) or (barcode or "").strip()
    if has_station(db, code, STATION_PRE_OVEN):
        return {"ok": True, "reason": "manual_scan", "message": "", "pre_oven_aoi_result": "PASS"}
    row = pre_oven_aoi_for(db, barcode)
    if not row:
        return {
            "ok": False,
            "reason": "no_pre_oven_aoi",
            "message": "未测插件AOI",
            "pre_oven_aoi_result": None,
        }
    if is_fail(row.result):
        kind = pre_oven_fail_kind(result=row.result, fail_summary=row.fail_summary)
        if kind == "false_positive":
            return {
                "ok": True,
                "reason": "pre_oven_aoi_false_positive",
                "message": "",
                "pre_oven_aoi_result": row.result,
                "pre_oven_aoi_false_positive": True,
            }
        from pre_oven_aoi_sync import (
            format_pre_oven_fail_summary,
            pre_oven_fail_items_for_confirm,
        )

        return {
            "ok": False,
            "reason": "pre_oven_aoi_fail",
            "message": "插件AOI不良",
            "pre_oven_aoi_result": row.result,
            "pre_oven_confirm_required": True,
            "pre_oven_fail_reason": format_pre_oven_fail_summary(row.fail_summary),
            "pre_oven_fail_items": pre_oven_fail_items_for_confirm(row.fail_summary),
        }
    if not is_pass(row.result):
        return {
            "ok": False,
            "reason": "no_pre_oven_aoi",
            "message": "未测插件AOI",
            "pre_oven_aoi_result": row.result,
        }
    return {
        "ok": True,
        "reason": "ok",
        "message": "",
        "pre_oven_aoi_result": row.result,
    }


def has_station(db: Session, barcode: str, station: str) -> bool:
    """是否已过该工序：本厂码 + 历史 W/旧别名（过渡双读）。"""
    from plant_station import station_read_aliases

    code = (barcode or "").strip()
    aliases = station_read_aliases(station)
    if not code or not aliases:
        return False
    return (
        db.query(ProcessScanRecord.id)
        .filter(ProcessScanRecord.barcode == code, ProcessScanRecord.station.in_(aliases))
        .first()
        is not None
    )


def check_post_oven_pass(db: Session, barcode: str) -> dict[str, Any]:
    """炉后AOI 是否已过：本厂站 / 机台明细 / 历史「后焊←炉后机台」双读。"""
    from models import PostOvenAoiBoardResult
    from sqlalchemy import or_

    code = norm_barcode(barcode) or (barcode or "").strip()
    if not code:
        return {"ok": False, "reason": "empty", "message": "未测炉后AOI"}
    if has_station(db, code, STATION_POST_OVEN):
        return {"ok": True, "reason": "manual_or_plant_scan", "message": ""}
    # 历史：机台炉后曾记入后焊
    legacy = (
        db.query(ProcessScanRecord.id)
        .filter(
            ProcessScanRecord.barcode == code,
            ProcessScanRecord.station.in_((STATION_POST_SOLDER, "W14", "W44")),
            or_(
                ProcessScanRecord.operator.like("post-oven-aoi:%"),
                ProcessScanRecord.operator.like("post-oven:%"),
            ),
        )
        .first()
    )
    if legacy:
        return {"ok": True, "reason": "legacy_post_solder_machine", "message": ""}
    row = (
        db.query(PostOvenAoiBoardResult)
        .filter(PostOvenAoiBoardResult.barcode == code)
        .order_by(PostOvenAoiBoardResult.id.desc())
        .first()
    )
    if row and is_pass(getattr(row, "result", None)):
        return {"ok": True, "reason": "device_pass", "message": "", "post_oven_aoi_result": row.result}
    if row and is_fail(getattr(row, "result", None)):
        return {
            "ok": False,
            "reason": "device_fail",
            "message": "炉后AOI不良",
            "post_oven_aoi_result": row.result,
        }
    return {"ok": False, "reason": "no_post_oven", "message": "未测炉后AOI"}


def existing_scan(db: Session, barcode: str, station: str) -> Optional[ProcessScanRecord]:
    from plant_station import station_read_aliases

    code = (barcode or "").strip()
    aliases = station_read_aliases(station)
    if not code or not aliases:
        return None
    return (
        db.query(ProcessScanRecord)
        .filter(ProcessScanRecord.barcode == code, ProcessScanRecord.station.in_(aliases))
        .order_by(ProcessScanRecord.id.desc())
        .first()
    )


def check_aoi_pass(db: Session, barcode: str) -> dict[str, Any]:
    """插件前置：手工扫过 SMT-AOI，或机台 PASS。"""
    code = norm_barcode(barcode) or (barcode or "").strip()
    if has_station(db, code, STATION_SMT):
        return {"ok": True, "reason": "manual_scan", "message": "", "aoi_result": "PASS"}
    aoi = aoi_for(db, code)
    if not aoi:
        return {"ok": False, "reason": "no_aoi", "message": "未测AOI", "aoi_result": None}
    if is_fail(aoi.result):
        remark = (getattr(aoi, "aoi_remark", None) or "")
        if "REPAIR_CLEARED" in remark:
            return {
                "ok": False,
                "reason": "aoi_retest_required",
                "message": "已出维修，请复测SMT AOI",
                "aoi_result": aoi.result,
            }
        return {
            "ok": False,
            "reason": "aoi_fail",
            "message": "AOI不良",
            "aoi_result": aoi.result,
        }
    if not is_pass(aoi.result):
        return {
            "ok": False,
            "reason": "no_aoi",
            "message": "未测AOI",
            "aoi_result": aoi.result,
        }
    return {"ok": True, "reason": "ok", "message": "", "aoi_result": aoi.result}


def check_ict_effective_pass(db: Session, barcode: str) -> dict[str, Any]:
    """
    ICT 有效 PASS：有 ICT 记录 + PASS + 已有后焊过站。
    无后焊时即使机台有 PASS 也不认（系统侧「不可测/无效」）。
    """
    if not has_station(db, barcode, STATION_POST_SOLDER):
        return {
            "ok": False,
            "reason": "no_post_solder",
            "message": "未过后焊工序",
            "ict_result": None,
            "valid_for_pass": False,
        }
    if has_station(db, barcode, STATION_ICT):
        return {
            "ok": True,
            "reason": "manual_scan",
            "message": "",
            "ict_result": "PASS",
            "valid_for_pass": True,
        }
    ict = ict_for(db, barcode)
    if not ict:
        return {
            "ok": False,
            "reason": "no_ict",
            "message": "未测ICT",
            "ict_result": None,
            "valid_for_pass": False,
        }
    if is_fail(ict.result):
        return {
            "ok": False,
            "reason": "ict_fail",
            "message": "ICT不良",
            "ict_result": ict.result,
            "valid_for_pass": False,
        }
    if not is_pass(ict.result):
        return {
            "ok": False,
            "reason": "no_ict",
            "message": "未测ICT",
            "ict_result": ict.result,
            "valid_for_pass": False,
        }
    return {
        "ok": True,
        "reason": "ok",
        "message": "",
        "ict_result": ict.result,
        "valid_for_pass": True,
    }


def ict_valid_for_pass(db: Session, barcode: str) -> bool:
    """看板用：该条码 ICT PASS 是否可被下游认可（须先后焊）。"""
    code = norm_barcode(barcode)
    if not code:
        return False
    ict = ict_for(db, code)
    if not ict or not is_pass(ict.result) or is_fail(ict.result):
        return False
    return has_station(db, code, STATION_POST_SOLDER)


def _resolve_packing_model_context(
    db: Session,
    barcode: str,
    *,
    model_code: str = "",
    customer_id: str = "",
    purchase_no: str = "",
) -> tuple[str, str]:
    """解析入库卡控用的机型/客户：优先条码镭雕/工序扫码，其次订单字段。"""
    mc = (model_code or "").strip()
    cid = (customer_id or "").strip()
    if not cid:
        cid = (resolve_customer_id(db, barcode=barcode, purchase_no=purchase_no) or "").strip()
    if mc and cid:
        return mc, cid
    try:
        from laser_service import find_laser_batch_for_barcode

        batch = find_laser_batch_for_barcode(db, barcode)
        if batch:
            if not mc:
                mc = (batch.model_code or "").strip()
            if not cid:
                cid = (batch.customer_id or "").strip()
    except Exception:
        pass
    if not mc:
        row = (
            db.query(ProcessScanRecord.model_code, ProcessScanRecord.customer_id)
            .filter(
                ProcessScanRecord.barcode == barcode,
                ProcessScanRecord.model_code.isnot(None),
                ProcessScanRecord.model_code != "",
            )
            .order_by(ProcessScanRecord.id.desc())
            .first()
        )
        if row:
            if not mc:
                mc = (row[0] or "").strip()
            if not cid and row[1]:
                cid = str(row[1]).strip()
    if not mc and purchase_no:
        order = db.query(SrmOrder).filter(SrmOrder.purchase_no == purchase_no.strip()).first()
        if order:
            if not mc:
                mc = (order.product_goods_no or "").strip()
            if not cid:
                cid = (order.customer_id or "").strip()
    return mc, cid


def _conformal_enabled(steps: dict[str, Any] | None) -> bool:
    conf = (steps or {}).get("conformal")
    if isinstance(conf, dict):
        return bool(conf.get("enabled"))
    return bool(conf)


def _so_id_from_line_key(line_key: str = "") -> int | None:
    """ems_so|{so_id}|{line} → so_id。"""
    raw = (line_key or "").strip()
    if not raw.startswith("ems_so|"):
        return None
    parts = raw.split("|")
    if len(parts) < 2:
        return None
    try:
        n = int(parts[1])
        return n if n > 0 else None
    except ValueError:
        return None


def check_packing_gate(
    db: Session,
    barcode: str,
    *,
    model_code: str = "",
    customer_id: str = "",
    purchase_no: str = "",
    line_key: str = "",
    so_id: int | None = None,
) -> dict[str, Any]:
    """
    包装入库卡控：
    1) 选中订单行 vs 条码机型/镭雕订单（明确冲突才拦，防串单）
    2) 工程工序已含「包装」勾选清单时：未勾选包装则不许扫
    3) 按本单/机型工序对照决定是否验三防（有三防才验；未开则不拦）
    插件/后焊/AOI/ICT 由上游工序自行卡控，入库不再重复查。
    """
    code = norm_barcode(barcode)
    if not code:
        return {"ok": False, "reason": "empty", "message": "条码不能为空", "barcode": ""}

    # 防串单：与 SMT 同一套硬卡（仅信息明确时拦截）
    try:
        from laser_service import find_laser_batch_for_barcode
        from scan_line_guard import selection_mismatch_message

        batch = find_laser_batch_for_barcode(db, code)
        mismatch = selection_mismatch_message(
            selected_purchase_no=purchase_no,
            selected_model_code=model_code,
            barcode=code,
            laser_batch=batch,
        )
        if mismatch:
            return {
                "ok": False,
                "reason": "line_mismatch",
                "message": mismatch,
                "barcode": code,
            }
    except Exception:
        pass

    mc, cid = _resolve_packing_model_context(
        db,
        code,
        model_code=model_code,
        customer_id=customer_id,
        purchase_no=purchase_no,
    )
    # 默认不验三防；以销售单工程工序 / 机型工序对照为准
    need_coating = False
    sid = so_id if so_id and int(so_id) > 0 else _so_id_from_line_key(line_key)
    so_no = (purchase_no or "").strip()

    # 工程已按新清单确认过：未勾「包装(W28)」则现场不能包装扫码（旧单无 catalog_pack 不拦）
    try:
        from models import ErpSalesOrder
        from mrs_route_exec import enabled_steps, normalize_station_code
        from so_eng_process_service import parse_so_mrs_route_for_material

        so_row = None
        if sid:
            so_row = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == int(sid)).first()
        elif so_no:
            so_row = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == so_no).first()
        if so_row and bool(getattr(so_row, "eng_process_confirmed", False)):
            # 按料号行工序判断是否勾包装，不用整单并集
            mrs = parse_so_mrs_route_for_material(db, so_row, (mc or model_code or "").strip())
            flags = (mrs or {}).get("special_flags") if isinstance(mrs, dict) else {}
            if isinstance(flags, dict) and flags.get("catalog_pack"):
                # 新单 route_no 已落本厂码 packing；旧单可能仍是 W28。不能只认 W28。
                from plant_station import to_plant_station

                on_plant = set()
                for s in enabled_steps(mrs):
                    raw = str(s.get("route_no") or "").strip()
                    if not raw:
                        continue
                    plant = to_plant_station(raw) or normalize_station_code(raw).lower()
                    if plant:
                        on_plant.add(plant)
                    nu = normalize_station_code(raw).upper()
                    if nu:
                        on_plant.add(nu)
                if "packing" not in on_plant and "W28" not in on_plant:
                    return {
                        "ok": False,
                        "reason": "pack_not_in_route",
                        "message": "本料号未勾选「包装」工序，不能包装扫码",
                        "barcode": code,
                    }
    except Exception:
        pass

    if mc or sid or so_no:
        from process_route_service import resolve_scan_gate_steps

        gate = resolve_scan_gate_steps(
            db,
            model_code=mc,
            customer_id=cid,
            so_id=sid,
            so_no=so_no if not sid else "",
        )
        # 仅当销售单工程工序 / 机型工序对照「明确勾了三防」才卡。
        # strict_default 里 conformal 默认 True 是给 SMT 等上游扫码用的最严兜底，
        # 包装入库不能把「没配工序」当成「要做三防」，否则品名带三防、工程未勾也会误拦。
        if gate.get("source") in ("sales_order", "process_route"):
            need_coating = _conformal_enabled(gate.get("steps") or {})

    if need_coating and not has_station(db, code, STATION_COATING):
        return {"ok": False, "reason": "no_coating", "message": "未过三防工序", "barcode": code}

    return {"ok": True, "reason": "ok", "message": "", "barcode": code}
