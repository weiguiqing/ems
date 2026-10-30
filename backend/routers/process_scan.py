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
    list_recent_scans,
    list_scans_for_purchase,
    list_waiting_boards,
    scan_process,
)
from scan_station_policy import assert_scan_kind_allowed
from smt_scan_service import scan_smt_manual
from system_auth import AuthPrincipal, require_system_auth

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


class RepairRecordIn(BaseModel):
    """设备不良清单点编码登记维修。"""
    barcode: str = Field(..., min_length=4, max_length=64)
    fail_station: str = "W07"
    purchase_no: str = ""
    model_code: str = ""
    remark: str = ""
    defect_symptom: str = Field("", max_length=512)
    repair_refdes: str = Field("", max_length=256)
    repair_action: str = Field("", max_length=512)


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
    """现场站列表：MRS W 为主；旧站码仅作兼容别名。"""
    from mrs_route_exec import LEGACY_TO_W, menu_station_entries

    items: list[dict] = []
    for e in menu_station_entries():
        items.append(
            {
                "id": e["route_no"],
                "label": e["title"],
                "legacy": False,
            }
        )
    for leg, w in LEGACY_TO_W.items():
        items.append(
            {
                "id": leg,
                "label": f"{STATION_LABELS.get(leg, leg)} → {w}",
                "maps_to": w,
                "legacy": True,
            }
        )
    return items


@router.get("/chain")
def api_chain(
    q: str = Query(""),
    model_code: str = Query("", description="料号：一单多机型时按料号取对应加工单进度"),
    db: Session = Depends(get_db),
):
    from board_progress import chain_for_query

    return chain_for_query(db, q, model_code=model_code)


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


@router.get("/repairs")
def api_repairs(
    status: str = "",
    barcode: str = "",
    purchase_no: str = "",
    so_id: int = Query(0, ge=0),
    segment: str = Query("", description="smt / dip / assy（整机）"),
    keyword: str = Query("", description="板码/订单/料号/现象/位号/措施"),
    date_from: str = Query("", description="YYYY-MM-DD"),
    date_to: str = Query("", description="YYYY-MM-DD"),
    limit: int = Query(200, ge=1, le=2000),
    db: Session = Depends(get_db),
):
    from mrs_shopfloor_service import list_repairs

    return {
        "items": list_repairs(
            db,
            status=status,
            barcode=barcode,
            purchase_no=purchase_no,
            so_id=so_id,
            segment=segment,
            keyword=keyword,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
        )
    }


@router.post("/repairs/start")
def api_start_repair(
    body: RepairStartIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    from mrs_shopfloor_service import _ticket_dict, start_repair_ticket

    operator = (principal.username or principal.display_name or "").strip()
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

    operator = (principal.username or principal.display_name or "").strip()
    try:
        row = complete_repair_work(
            db,
            barcode=body.barcode,
            ticket_id=body.ticket_id,
            defect_symptom=body.defect_symptom,
            repair_refdes=body.repair_refdes,
            repair_action=body.repair_action,
            operator=operator,
        )
        db.commit()
        q = quote((row.purchase_no or row.barcode or "").strip())
        next_path = "/production/stations?station=W41" + (f"&q={q}" if q else "")
        return {
            "status": "ok",
            "message": "维修留档已保存，请去维修QA关单",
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
    from urllib.parse import quote

    operator = (principal.username or principal.display_name or "").strip()
    try:
        row = record_repair_from_device(
            db,
            barcode=body.barcode,
            fail_station=body.fail_station or "W07",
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
        next_path = "/production/stations?station=W41" + (f"&q={q}" if q else "")
        return {
            "status": "ok",
            "message": "维修留档已保存，请去维修QA关单",
            "ticket": _ticket_dict(row),
            "next_path": next_path,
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

    operator = (principal.username or principal.display_name or "").strip()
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

        fail = (row.fail_station or "").strip()
        q = quote((row.purchase_no or row.barcode or "").strip())
        retest_path = ""
        if fail:
            retest_path = f"/production/stations?station={fail}" + (f"&q={q}" if q else "")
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
            "message": "维修单已关闭，可回原工序重测",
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
    return {"items": list_recent_scans(db, station, limit=limit)}


@router.get("/waiting")
def api_waiting_boards(
    station: str = "",
    limit: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
):
    return {"items": list_waiting_boards(db, station, limit=limit)}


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
    operator = (principal.username or principal.display_name or body.operator or "").strip()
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
    operator = (principal.username or principal.display_name or "").strip()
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
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """补全历史缺机型扫码，使订单列表插件/后焊/三防数量刷新后仍可见。"""
    if principal.role in ("packing", "smt_scan"):
        raise HTTPException(status_code=403, detail="无此权限")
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
    limit: int = Query(3000, ge=1, le=20000),
    db: Session = Depends(get_db),
):
    return list_scans_for_purchase(
        db,
        purchase_no,
        station=station,
        keyword=keyword,
        limit=limit,
    )
