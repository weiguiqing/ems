"""SOP 扫码 API：读写 material_lot / pcba_sn / scan_event 等库表。"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
import scan_service as svc
from system_auth import AuthPrincipal, require_system_auth

router = APIRouter(
    prefix="/api/scan",
    tags=["scan-mvp"],
    dependencies=[Depends(require_system_auth)],
)


def _err(exc: Exception) -> HTTPException:
    msg = str(exc) or "操作失败"
    code = 400
    low = msg.lower()
    if "不存在" in msg or "未找到" in msg:
        code = 404
    if "错料" in msg or "跳站" in msg or "超" in msg or "未拣满" in msg:
        code = 400
    if "not found" in low:
        code = 404
    return HTTPException(status_code=code, detail=msg)


@router.get("/resolve")
def api_resolve(
    code: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    return svc.resolve_barcode(db, code)


@router.get("/trace")
def api_trace(
    code: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    return svc.trace_barcode(db, code)


@router.get("/events")
def api_events(
    wo_id: Optional[int] = None,
    barcode: str = "",
    biz_type: str = "",
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    return {
        "items": svc.list_events(
            db, barcode=barcode, biz_type=biz_type, wo_id=wo_id, limit=limit
        )
    }


class LotCreateIn(BaseModel):
    material_code: str
    qty: float = Field(..., gt=0)
    arrival_id: Optional[int] = None
    supplier_id: Optional[int] = None
    po_id: Optional[int] = None


@router.post("/warehouse/lots/create")
def api_lot_create(
    body: LotCreateIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return svc.create_lot(
            db,
            material_code=body.material_code,
            qty=body.qty,
            operator=principal.username,
            arrival_id=body.arrival_id,
            supplier_id=body.supplier_id,
            po_id=body.po_id,
        )
    except Exception as e:
        db.rollback()
        raise _err(e) from e


class InboundLineIn(BaseModel):
    lot_barcode: str
    qty: float = Field(..., gt=0)


class InboundIn(BaseModel):
    wh_code: str = "RAW"
    lines: list[InboundLineIn]
    remark: str = ""


@router.post("/warehouse/inbound")
def api_inbound(
    body: InboundIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return svc.inbound_lots(
            db,
            wh_code=body.wh_code,
            lines=[ln.model_dump() for ln in body.lines],
            operator=principal.username,
            remark=body.remark,
        )
    except Exception as e:
        db.rollback()
        raise _err(e) from e


@router.get("/warehouse/picks/by-wo")
def api_pick_by_wo(
    wo_barcode: str = "",
    wo_id: Optional[int] = None,
    mount_group: str = "",
    doc_id: Optional[int] = None,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return svc.get_or_create_pick_by_wo(
            db,
            wo_barcode=wo_barcode,
            wo_id=wo_id,
            operator=principal.username,
            mount_group=mount_group,
            doc_id=doc_id,
        )
    except Exception as e:
        db.rollback()
        raise _err(e) from e


class PickScanIn(BaseModel):
    pick_id: int
    line_id: int = 0
    lot_barcode: str
    # SMT 填 0 = 整盘；DIP/组装须 >0
    qty: float = Field(0, ge=0)


class PickUnpickIn(BaseModel):
    line_id: int = 0  # 0=全部退回已扫


@router.post("/warehouse/picks/scan-line")
def api_pick_scan(
    body: PickScanIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return svc.pick_scan_line(
            db,
            pick_id=body.pick_id,
            line_id=body.line_id,
            lot_barcode=body.lot_barcode,
            qty=body.qty,
            operator=principal.username,
        )
    except Exception as e:
        db.rollback()
        raise _err(e) from e


@router.post("/warehouse/picks/{pick_id}/unpick")
def api_pick_unpick(
    pick_id: int,
    body: PickUnpickIn = PickUnpickIn(),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return svc.unpick_scan_lines(
            db,
            pick_id=pick_id,
            line_id=int(body.line_id or 0),
            operator=principal.username,
        )
    except Exception as e:
        db.rollback()
        raise _err(e) from e


@router.post("/warehouse/picks/{pick_id}/complete")
def api_pick_complete(
    pick_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return svc.complete_pick(db, pick_id, operator=principal.username)
    except Exception as e:
        db.rollback()
        raise _err(e) from e


class IssueIn(BaseModel):
    wo_barcode: str
    lot_barcode: str
    qty: float = Field(..., gt=0)


@router.post("/warehouse/issue")
def api_issue(
    body: IssueIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return svc.issue_lot(
            db,
            wo_barcode=body.wo_barcode,
            lot_barcode=body.lot_barcode,
            qty=body.qty,
            operator=principal.username,
        )
    except Exception as e:
        db.rollback()
        raise _err(e) from e


class ReturnIn(BaseModel):
    wo_barcode: str
    lot_barcode: str
    qty: float = Field(..., gt=0)
    reason: str = ""


@router.post("/warehouse/return")
def api_return(
    body: ReturnIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return svc.return_lot(
            db,
            wo_barcode=body.wo_barcode,
            lot_barcode=body.lot_barcode,
            qty=body.qty,
            reason=body.reason,
            operator=principal.username,
        )
    except Exception as e:
        db.rollback()
        raise _err(e) from e


@router.post("/production/work-orders/{wo_id}/barcode")
def api_wo_barcode(
    wo_id: int,
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return svc.bind_wo_barcode(db, wo_id)
    except Exception as e:
        db.rollback()
        raise _err(e) from e


class StationIn(BaseModel):
    wo_barcode: str
    station_code: str
    device_id: str = ""
    qty_good: float = 0
    qty_defect: float = 0


@router.post("/production/station/start")
def api_station_start(
    body: StationIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return svc.station_action(
            db,
            action="start",
            wo_barcode=body.wo_barcode,
            station_code=body.station_code,
            operator=principal.username,
            device_id=body.device_id,
            qty_good=body.qty_good,
            qty_defect=body.qty_defect,
        )
    except Exception as e:
        db.rollback()
        raise _err(e) from e


@router.post("/production/station/finish")
def api_station_finish(
    body: StationIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return svc.station_action(
            db,
            action="finish",
            wo_barcode=body.wo_barcode,
            station_code=body.station_code,
            operator=principal.username,
            device_id=body.device_id,
            qty_good=body.qty_good,
            qty_defect=body.qty_defect,
        )
    except Exception as e:
        db.rollback()
        raise _err(e) from e


class SnGenIn(BaseModel):
    wo_id: int
    count: int = Field(1, ge=1, le=500)
    prefix: str = ""


@router.post("/production/sns/generate")
def api_sn_gen(
    body: SnGenIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return svc.generate_sns(
            db,
            wo_id=body.wo_id,
            count=body.count,
            prefix=body.prefix,
            operator=principal.username,
        )
    except Exception as e:
        db.rollback()
        raise _err(e) from e


class SnPassIn(BaseModel):
    sn_barcode: str
    station_code: str
    result: str = "pass"
    qty_defect: float = 0


@router.post("/production/sns/pass")
def api_sn_pass(
    body: SnPassIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return svc.sn_pass(
            db,
            sn_barcode=body.sn_barcode,
            station_code=body.station_code,
            result=body.result,
            qty_defect=body.qty_defect,
            operator=principal.username,
        )
    except Exception as e:
        db.rollback()
        raise _err(e) from e


@router.get("/production/sns/bom")
def api_sn_bom(
    sn_barcode: str = Query(...),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    return svc.sn_bom_info(db, sn_barcode)
