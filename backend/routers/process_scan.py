"""产线工序扫码：插件 / 后焊 / 三防；SMT 人工扫码（与 AOI 等效）"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

from database import get_db
from process_scan_service import (
    STATION_LABELS,
    backfill_process_scan_model_codes,
    check_bind_main_barcode,
    check_bind_sub_barcode,
    list_pending_station_barcodes,
    list_recent_scans,
    list_scans_for_purchase,
    list_waiting_boards,
    resolve_required_scan_mode,
    scan_process,
)
from scan_station_policy import assert_scan_kind_allowed
from smt_scan_service import scan_smt_manual
from system_auth import AuthPrincipal, require_admin, require_system_auth

router = APIRouter(
    prefix="/api/process-scan",
    tags=["process-scan"],
    dependencies=[Depends(require_system_auth)],
)


class ProcessScanIn(BaseModel):
    station: str = Field(..., description="Wxx / plugin / post_solder / ...")
    barcode: str
    purchase_no: str = ""
    model_code: str = ""
    line_key: str = ""
    batch_pur_qty: float | None = None
    operator: str = ""
    material_lot: str = ""
    material_code: str = ""
    material_lots: list[str] = Field(default_factory=list, description="多物料序列号绑料（插件绑定模式）")
    material_lot_rules: list[str] = Field(
        default_factory=list,
        description="与 material_lots 一一对应的手输校验关键字（序列号须包含对应关键字）",
    )
    result: str = Field("pass", description="pass / fail（fail 开维修单）")


class RepairCloseIn(BaseModel):
    barcode: str = ""
    ticket_id: int = 0
    clear_fail_scan: bool = True


class RepairStartIn(BaseModel):
    barcode: str = ""
    ticket_id: int = 0
    segment: str = Field("", description="smt / dip / assy，本维修台分段，禁止跨段开工")


class RepairCompleteIn(BaseModel):
    barcode: str = ""
    ticket_id: int = 0
    defect_symptom: str = Field("", max_length=512)
    repair_refdes: str = Field("", max_length=256)
    repair_action: str = Field("", max_length=512)
    repairer: str = Field("", max_length=64, description="扫工号锁定的维修员（工号 姓名）")


class RepairRecordIn(BaseModel):
    """设备不良清单点编码登记维修。"""
    barcode: str = Field(..., min_length=4, max_length=64)
    fail_station: str = "smt"
    purchase_no: str = ""
    model_code: str = ""
    remark: str = ""
    defect_symptom: str = Field("", max_length=512)
    repair_refdes: str = Field("", max_length=256)
    repair_action: str = Field("", max_length=512)


class RepairPartIn(BaseModel):
    material_code: str = ""
    material_name: str = ""
    spec: str = ""
    refdes: str = ""
    qty: float = 1
    unit: str = "PCS"
    remark: str = ""


class RepairPartsSaveIn(BaseModel):
    ticket_id: int
    parts: list[RepairPartIn] = Field(default_factory=list)


class RepairSupplementIn(BaseModel):
    ticket_id: int
    mount_group: str = "SMT"
    repairer: str = Field("", max_length=64)


class RepairRefdesMaterialsIn(BaseModel):
    model_code: str = ""
    purchase_no: str = ""
    refdes_list: list[str] = Field(default_factory=list)
    refdes_text: str = Field("", description="AOI/维修位号原文，可与 list 二选一")


class RepairerBadgeIn(BaseModel):
    employee_no: str = Field(..., min_length=1, max_length=32)


class SmtScanIn(BaseModel):
    barcode: str
    result: str = Field(..., description="PASS / FAIL")
    purchase_no: str = ""
    model_code: str = ""
    operator: str = ""


class PreOvenLineConfirmIn(BaseModel):
    barcode: str = Field(..., min_length=4, max_length=64)
    action: str = Field(..., description="pass / fail")
    purchase_no: str = ""
    model_code: str = ""
    remark: str = Field("", max_length=512)


@router.get("/stations")
def api_stations():
    """现场站列表：本厂工序码。"""
    from mrs_route_exec import menu_station_entries
    from plant_station import PLANT_STATION_LABELS

    items: list[dict] = []
    seen: set[str] = set()
    for e in menu_station_entries():
        rid = e["route_no"]
        seen.add(rid)
        items.append({"id": rid, "label": e["title"], "legacy": False})
    for code, label in PLANT_STATION_LABELS.items():
        if code in seen or code in ("smt_bind", "repair", "repair_qa", "ate"):
            continue
        items.append({"id": code, "label": label, "legacy": False})
    # 维修站单独列出
    for code in ("repair", "repair_qa", "smt_bind"):
        if code not in seen:
            items.append({"id": code, "label": PLANT_STATION_LABELS.get(code, code), "legacy": False})
    return items


@router.get("/chain")
def api_chain(
    q: str = Query(""),
    model_code: str = Query("", description="料号：一单多机型时按料号取对应加工单进度"),
    db: Session = Depends(get_db),
):
    from board_progress import chain_for_query

    return chain_for_query(db, q, model_code=model_code)


@router.get("/required-scan-mode")
def api_required_scan_mode(
    purchase_no: str = Query(""),
    station: str = Query(""),
    model_code: str = Query(""),
    db: Session = Depends(get_db),
):
    """工程工序设定的单码/绑料强制；mode 空=旧单未设，产线可自由切换。"""
    mode = resolve_required_scan_mode(
        db,
        purchase_no=purchase_no,
        model_code=model_code,
        station=station,
    )
    return {
        "purchase_no": (purchase_no or "").strip(),
        "station": (station or "").strip(),
        "model_code": (model_code or "").strip(),
        "mode": mode or "",
        "forced": bool(mode),
    }


@router.get("/wip")
def api_wip(
    q: str = "",
    station: str = "",
    purchase_no: str = "",
    limit: int = Query(300, ge=1, le=1000),
    db: Session = Depends(get_db),
):
    from mrs_shopfloor_service import list_wip

    return list_wip(db, q=q, station=station, purchase_no=purchase_no, limit=limit)


@router.get("/binds")
def api_binds(
    barcode: str = "",
    station: str = "",
    purchase_no: str = "",
    material_lot: str = "",
    material_code: str = "",
    keyword: str = Query("", description="板码/物料序列号/料号/订单/操作人"),
    date_from: str = Query("", description="YYYY-MM-DD"),
    date_to: str = Query("", description="YYYY-MM-DD"),
    limit: int = Query(500, ge=1, le=2000),
    db: Session = Depends(get_db),
):
    from mrs_shopfloor_service import list_binds

    return {
        "items": list_binds(
            db,
            barcode=barcode,
            station=station,
            purchase_no=purchase_no,
            material_lot=material_lot,
            material_code=material_code,
            keyword=keyword,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
        )
    }


@router.delete("/binds/{bind_id}")
def api_delete_bind(
    bind_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    if principal.role == "packing":
        raise HTTPException(status_code=403, detail="包装账号不可删除绑料")
    from mrs_shopfloor_service import delete_bind

    try:
        info = delete_bind(db, bind_id)
        db.commit()
        return {"status": "ok", "message": "已删除", "item": info}
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:
        db.rollback()
        logger.exception("process-scan/binds delete failed")
        raise HTTPException(status_code=500, detail=str(e)) from e


class UnbindSubIn(BaseModel):
    barcode: str
    station: str = ""


@router.post("/unbind-sub")
def api_unbind_sub(
    body: UnbindSubIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """扫副码解绑：只解这一条，同主码其它副码保留；解后可再绑任意主码。"""
    if principal.role == "packing":
        raise HTTPException(status_code=403, detail="包装账号不可解绑")
    if (body.station or "").strip():
        assert_scan_kind_allowed(principal, body.station)
    from mrs_shopfloor_service import unbind_sub_lot

    operator = (principal.display_name or principal.username or "").strip()
    try:
        info = unbind_sub_lot(
            db,
            material_lot=body.barcode,
            station=body.station,
            operator=operator,
        )
        db.commit()
        main = (info.get("barcode") or "").strip()
        lot = (info.get("material_lot") or "").strip()
        msg = f"已解绑副码 {lot}" + (f"（原主码 {main}）" if main else "")
        return {"status": "ok", "message": msg, "item": info}
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:
        db.rollback()
        logger.exception("process-scan/unbind-sub failed")
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.get("/repairs")
def api_repairs(
    status: str = "",
    barcode: str = "",
    purchase_no: str = "",
    line_key: str = Query("", description="销售行键（同单同料按数量归类）"),
    so_id: int = Query(0, ge=0),
    segment: str = Query("", description="smt / dip / assy（整机）"),
    keyword: str = Query("", description="板码/订单/料号/现象/位号/措施"),
    date_from: str = Query("", description="YYYY-MM-DD"),
    date_to: str = Query("", description="YYYY-MM-DD"),
    limit: int = Query(200, ge=1, le=2000),
    with_lifecycle: bool = Query(False, description="挂生命周期字段"),
    with_counts: bool = Query(False, description="附带生命周期计数"),
    db: Session = Depends(get_db),
):
    from mrs_shopfloor_service import list_repairs

    result = list_repairs(
        db,
        status=status,
        barcode=barcode,
        purchase_no=purchase_no,
        line_key=line_key,
        so_id=so_id,
        segment=segment,
        keyword=keyword,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        with_lifecycle=with_lifecycle,
        with_counts=with_counts,
    )
    if isinstance(result, dict):
        return result
    return {"items": result}


@router.post("/repairs/start")
def api_start_repair(
    body: RepairStartIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    from mrs_shopfloor_service import _ticket_dict, start_repair_ticket

    operator = (principal.display_name or principal.username or "").strip()
    try:
        row = start_repair_ticket(
            db,
            barcode=body.barcode,
            ticket_id=body.ticket_id,
            operator=operator,
            segment=body.segment or "",
        )
        db.commit()
        return {"status": "ok", "message": "已开始维修", "ticket": _ticket_dict(row)}
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/repairs/complete")
def api_complete_repair_work(
    body: RepairCompleteIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """修好留档：不良现象 + 位号 + 怎么修好；下一步去维修 QA(W41) 关单。"""
    from mrs_shopfloor_service import _ticket_dict, complete_repair_work
    from urllib.parse import quote

    operator = (principal.display_name or principal.username or "").strip()
    uname = (principal.username or "").strip()
    dname = (principal.display_name or "").strip()
    login_repairer = f"{uname} {dname}".strip() if uname and dname and uname != dname else (dname or uname or operator)
    try:
        row = complete_repair_work(
            db,
            barcode=body.barcode,
            ticket_id=body.ticket_id,
            defect_symptom=body.defect_symptom,
            repair_refdes=body.repair_refdes,
            repair_action=body.repair_action,
            operator=operator,
            # 谁登录记谁；前端可传代扫覆盖，否则用登录人
            repairer=(body.repairer or "").strip() or login_repairer,
        )
        db.commit()
        q = quote((row.purchase_no or row.barcode or "").strip())
        next_path = "/production/stations?station=repair_qa" + (f"&q={q}" if q else "")
        return {
            "status": "ok",
            "message": "维修留档已保存",
            "ticket": _ticket_dict(row),
            "next_path": next_path,
        }
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/repairs/record")
def api_record_repair(
    body: RepairRecordIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """设备不良清单：点板码登记维修（开单+留档）。"""
    from mrs_shopfloor_service import _ticket_dict, record_repair_from_device
    from plant_station import to_plant_station
    from urllib.parse import quote

    operator = (principal.display_name or principal.username or "").strip()
    try:
        row = record_repair_from_device(
            db,
            barcode=body.barcode,
            fail_station=to_plant_station(body.fail_station or "smt") or "smt",
            purchase_no=body.purchase_no,
            model_code=body.model_code,
            remark=body.remark,
            defect_symptom=body.defect_symptom,
            repair_refdes=body.repair_refdes,
            repair_action=body.repair_action,
            operator=operator,
        )
        db.commit()
        q = quote((row.purchase_no or row.barcode or "").strip())
        next_path = "/production/stations?station=repair_qa" + (f"&q={q}" if q else "")
        return {
            "status": "ok",
            "message": "维修留档已保存",
            "ticket": _ticket_dict(row),
            "next_path": next_path,
        }
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/repairs/{ticket_id}/parts")
def api_list_repair_parts(ticket_id: int, db: Session = Depends(get_db)):
    from mrs_shopfloor_service import list_repair_parts

    return {"items": list_repair_parts(db, ticket_id)}


@router.put("/repairs/{ticket_id}/parts")
def api_save_repair_parts(
    ticket_id: int,
    body: RepairPartsSaveIn,
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    from mrs_shopfloor_service import save_repair_parts

    try:
        items = save_repair_parts(db, ticket_id=ticket_id, parts=[p.model_dump() for p in body.parts])
        db.commit()
        return {"status": "ok", "items": items}
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/repairs/refdes-materials")
def api_repair_refdes_materials(
    body: RepairRefdesMaterialsIn,
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    """位号批量带出维修物料（BOM + 已确认替代料）。"""
    from mrs_shopfloor_service import lookup_refdes_materials

    items = lookup_refdes_materials(
        db,
        model_code=body.model_code,
        purchase_no=body.purchase_no,
        refdes_list=body.refdes_list,
        refdes_text=body.refdes_text,
    )
    return {"items": items}


@router.post("/repairs/resolve-repairer")
def api_resolve_repairer(
    body: RepairerBadgeIn,
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    """扫工号解析维修员。"""
    from mrs_shopfloor_service import resolve_repairer_by_badge

    try:
        return {"status": "ok", **resolve_repairer_by_badge(db, body.employee_no)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/repairs/supplement")
def api_repair_supplement(
    body: RepairSupplementIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """可选：按维修换料行开补料调拨（source=repair + ticket_id，优先线边）。"""
    from mrs_shopfloor_service import create_repair_supplement_doc

    user = (principal.display_name or principal.username or "").strip()
    try:
        doc = create_repair_supplement_doc(
            db,
            ticket_id=body.ticket_id,
            user=user,
            username=principal.username or "",
            mount_group=body.mount_group or "SMT",
            repairer=body.repairer or "",
        )
        db.commit()
        return {
            "status": "ok",
            "message": "已提交维修坏料申补，已推送主管/PMC 待办审核",
            "doc": doc,
        }
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/repairs/close")
def api_close_repair(
    body: RepairCloseIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    from mrs_shopfloor_service import close_repair_ticket

    operator = (principal.display_name or principal.username or "").strip()
    try:
        row = close_repair_ticket(
            db,
            barcode=body.barcode,
            ticket_id=body.ticket_id,
            operator=operator,
            clear_fail_scan=body.clear_fail_scan,
        )
        db.commit()
        from urllib.parse import quote

        from mrs_route_exec import station_label
        from plant_station import to_plant_station

        fail = to_plant_station(row.fail_station or "") or (row.fail_station or "").strip()
        q = quote((row.purchase_no or row.barcode or "").strip())
        retest_path = ""
        if fail:
            # SMT 复测优先进面别扫入口（无面则总站）
            st_q = "smt" if fail == "smt" else fail
            retest_path = f"/production/stations?station={st_q}" + (f"&q={q}" if q else "")
            # 尽量挂上 so_id，便于原站回订单流程
            try:
                from models import ErpSalesOrder, ProductionOrder

                pn = (row.purchase_no or "").strip()
                so_id = None
                if pn:
                    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == pn).first()
                    if so:
                        so_id = so.id
                    else:
                        mo = (
                            db.query(ProductionOrder)
                            .filter(ProductionOrder.source_so_no == pn)
                            .order_by(ProductionOrder.id.desc())
                            .first()
                        )
                        if mo and mo.source_so_id:
                            so_id = mo.source_so_id
                if so_id:
                    retest_path += f"&so_id={int(so_id)}"
            except Exception:
                pass
        return {
            "status": "ok",
            "id": row.id,
            "barcode": row.barcode,
            "message": "维修单已关闭，请回SMT AOI复测（关单≠PASS）",
            "fail_station": fail,
            "fail_station_label": station_label(fail) if fail else "",
            "retest_path": retest_path,
        }
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.get("/recent")
def api_recent_scans(
    station: str = "",
    limit: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
):
    """最近已扫：异常时返回空列表，避免工位页 500 转圈（不影响扫码 POST）。"""
    try:
        return {"items": list_recent_scans(db, station, limit=limit)}
    except Exception:
        logger.exception("list_recent_scans failed station=%s", (station or "").strip())
        return {"items": []}


@router.get("/waiting")
def api_waiting_boards(
    station: str = "",
    limit: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
):
    """待做列表：异常时返回空列表，避免工位页 500 转圈（不影响扫码 POST）。"""
    try:
        return {"items": list_waiting_boards(db, station, limit=limit)}
    except Exception:
        logger.exception("list_waiting_boards failed station=%s", (station or "").strip())
        return {"items": []}


@router.get("/pending-barcodes")
def api_pending_barcodes(
    station: str = "",
    purchase_no: str = "",
    model_code: str = "",
    line_key: str = "",
    batch_pur_qty: float | None = None,
    limit: int = Query(5000, ge=1, le=20000),
    db: Session = Depends(get_db),
):
    """本站未过站板码（选单/导出用；不进连扫热路径）。"""
    try:
        return list_pending_station_barcodes(
            db,
            station,
            purchase_no=purchase_no,
            model_code=model_code,
            line_key=line_key,
            batch_pur_qty=batch_pur_qty,
            limit=limit,
        )
    except Exception:
        logger.exception(
            "list_pending_station_barcodes failed station=%s po=%s",
            (station or "").strip(),
            (purchase_no or "").strip(),
        )
        return {
            "purchase_no": (purchase_no or "").strip(),
            "station": (station or "").strip(),
            "model_code": (model_code or "").strip(),
            "total": 0,
            "done_count": 0,
            "items": [],
        }


@router.get("/pending-barcodes/export")
def api_pending_barcodes_export(
    station: str = "",
    purchase_no: str = "",
    model_code: str = "",
    limit: int = Query(20000, ge=1, le=20000),
    db: Session = Depends(get_db),
):
    """导出本站未过站板码明细（xls）；不进连扫热路径。"""
    from datetime import datetime
    from io import BytesIO
    from urllib.parse import quote

    from fastapi.responses import StreamingResponse
    from mrs_route_exec import normalize_station_code

    data = list_pending_station_barcodes(
        db,
        station,
        purchase_no=purchase_no,
        model_code=model_code,
        limit=limit,
    )
    items = list(data.get("items") or [])
    if not items:
        raise HTTPException(status_code=404, detail="没有可导出的待过板码")

    def _esc(v: object) -> str:
        return (
            str(v if v is not None else "")
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
        )

    def _cell(v: object) -> str:
        return f'<Cell><Data ss:Type="String">{_esc(v)}</Data></Cell>'

    rows_xml = [
        "<Row>"
        + "".join(_cell(h) for h in ("加工单", "订单", "料号", "板码", "工序"))
        + "</Row>"
    ]
    st = normalize_station_code(station) or (station or "").strip()
    st_lab = STATION_LABELS.get(st, st)
    for it in items:
        rows_xml.append(
            "<Row>"
            + _cell(it.get("mo_no") or "")
            + _cell(it.get("purchase_no") or purchase_no or "")
            + _cell(it.get("model_code") or model_code or "")
            + _cell(it.get("barcode") or "")
            + _cell(st_lab)
            + "</Row>"
        )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<?mso-application progid="Excel.Sheet"?>'
        '<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" '
        'xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">'
        f'<Worksheet ss:Name="待过板码"><Table>{"".join(rows_xml)}</Table></Worksheet>'
        "</Workbook>"
    )
    po = (purchase_no or data.get("purchase_no") or "本站").strip() or "本站"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{st_lab or st}_待过板码_{po}_{stamp}.xls"
    headers = {
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
    }
    return StreamingResponse(
        BytesIO(("\ufeff" + xml).encode("utf-8")),
        media_type="application/vnd.ms-excel; charset=utf-8",
        headers=headers,
    )


class BindMainCheckIn(BaseModel):
    station: str
    barcode: str
    purchase_no: str = ""


class BindSubCheckIn(BaseModel):
    station: str
    barcode: str
    rule: str = ""
    purchase_no: str = ""
    main_barcode: str = ""


@router.post("/check-bind-main")
def api_check_bind_main(
    body: BindMainCheckIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """绑料模式锁主码前卡控：已过站主码直接拒绝。"""
    if principal.role == "packing":
        raise HTTPException(status_code=403, detail="包装账号仅可使用包装入库扫码")
    assert_scan_kind_allowed(principal, body.station)
    return check_bind_main_barcode(
        db,
        station=body.station,
        barcode=body.barcode,
        purchase_no=body.purchase_no,
    )


@router.post("/check-bind-sub")
def api_check_bind_sub(
    body: BindSubCheckIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """绑料扫副码：关键字符 + 该副码上一道是否已过。"""
    if principal.role == "packing":
        raise HTTPException(status_code=403, detail="包装账号仅可使用包装入库扫码")
    assert_scan_kind_allowed(principal, body.station)
    return check_bind_sub_barcode(
        db,
        station=body.station,
        barcode=body.barcode,
        rule=body.rule,
        purchase_no=body.purchase_no,
        main_barcode=body.main_barcode,
    )


@router.post("/scan")
def api_scan(
    body: ProcessScanIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    if principal.role == "packing":
        raise HTTPException(status_code=403, detail="包装账号仅可使用包装入库扫码")
    if principal.role == "smt_scan":
        raise HTTPException(status_code=403, detail="SMT扫码账号仅可使用 SMT 人工扫码")
    assert_scan_kind_allowed(principal, body.station)
    operator = (principal.display_name or principal.username or body.operator or "").strip()
    try:
        result = scan_process(
            db,
            station=body.station,
            barcode=body.barcode,
            operator=operator,
            purchase_no=body.purchase_no,
            model_code=body.model_code,
            material_lot=body.material_lot,
            material_code=body.material_code,
            material_lots=list(body.material_lots or []),
            material_lot_rules=list(body.material_lot_rules or []),
            result=body.result,
            line_key=body.line_key or "",
            batch_pur_qty=body.batch_pur_qty,
        )
        if result.get("status") in ("ok", "already_scanned"):
            if result.get("status") == "ok":
                db.commit()
            else:
                db.rollback()
        else:
            db.rollback()
        return result
    except Exception as e:
        db.rollback()
        logger.exception("process-scan/scan failed")
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.post("/pre-oven-aoi/line-confirm")
def api_pre_oven_line_confirm(
    body: PreOvenLineConfirmIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """后焊产线：炉前 AOI 真不良复判（独立于 /scan 热路径）。"""
    if principal.role == "packing":
        raise HTTPException(status_code=403, detail="包装账号不可操作")
    if principal.role == "smt_scan":
        raise HTTPException(status_code=403, detail="SMT扫码账号不可操作")
    assert_scan_kind_allowed(principal, "post_solder")
    operator = (principal.display_name or principal.username or "").strip()
    try:
        from pre_oven_aoi_qc_service import line_confirm

        result = line_confirm(
            db,
            barcode=body.barcode,
            action=body.action,
            operator=operator,
            purchase_no=body.purchase_no,
            model_code=body.model_code,
            remark=body.remark or "",
        )
        db.commit()
        return result
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.post("/smt")
def api_smt_scan(
    body: SmtScanIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    if principal.role == "packing":
        raise HTTPException(status_code=403, detail="包装账号仅可使用包装入库扫码")
    assert_scan_kind_allowed(principal, "smt")
    operator = (body.operator or principal.display_name or principal.username or "").strip()
    try:
        result = scan_smt_manual(
            db,
            barcode=body.barcode,
            result=body.result,
            purchase_no=body.purchase_no,
            model_code=body.model_code,
            operator=operator,
        )
        if result.get("status") == "ok" and result.get("is_new"):
            db.commit()
        else:
            db.rollback()
        return result
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.post("/backfill-model")
def api_backfill_model(
    limit: int = Query(50000, ge=1, le=200000),
    rematch_laser: bool = Query(False, description="是否先按贴码/镭雕重挂（较慢）"),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_admin),
):
    """补全历史缺机型扫码，使订单列表插件/后焊/三防数量刷新后仍可见。仅管理员，不改过站热路径。"""
    try:
        result = backfill_process_scan_model_codes(db, limit=limit, rematch_laser=rematch_laser)
        db.commit()
        return {"status": "ok", **result}
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.get("/orders/{purchase_no}")
def api_list_order_scans(
    purchase_no: str,
    station: str = "",
    keyword: str = "",
    model_code: str = "",
    line_key: str = "",
    batch_pur_qty: float | None = None,
    limit: int = Query(3000, ge=1, le=20000),
    db: Session = Depends(get_db),
):
    return list_scans_for_purchase(
        db,
        purchase_no,
        station=station,
        keyword=keyword,
        model_code=model_code,
        line_key=line_key,
        batch_pur_qty=batch_pur_qty,
        limit=limit,
    )

