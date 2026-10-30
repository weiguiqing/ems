"""条码打印登记 API"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from barcode_print_service import (
    delete_print_record,
    list_print_records,
    lookup_barcode,
    sync_barcode_print_from_share,
    upsert_manual_record,
)
from database import get_db
from system_auth import AuthPrincipal, require_admin_or_planner, require_system_auth

router = APIRouter(
    prefix="/api/barcode-print",
    tags=["barcode-print"],
    dependencies=[Depends(require_system_auth)],
)


class ManualRecordIn(BaseModel):
    id: Optional[int] = None
    machine_code: str = "MANUAL"
    order_no: str = ""
    pcba_code: str = ""
    model_name: str = ""
    bom_version: str = ""
    qty: float = 0
    seq_start: str = ""
    seq_end: str = ""
    printed_at: Optional[str] = None
    picker: str = ""
    reprint_note: str = ""
    remark: str = ""


def _list_records(
    q: str,
    source_type: str,
    machine_code: str,
    order_no: str,
    barcode: str,
    page: int,
    page_size: int,
    db: Session,
):
    return list_print_records(
        db,
        q=q,
        source_type=source_type,
        machine_code=machine_code,
        order_no=order_no,
        barcode=barcode,
        page=page,
        page_size=page_size,
    )


@router.get("/records")
@router.get("/records/")
def api_list_records(
    q: str = "",
    source_type: str = "",
    machine_code: str = "",
    order_no: str = "",
    barcode: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    return _list_records(q, source_type, machine_code, order_no, barcode, page, page_size, db)


@router.get("/lookup")
@router.get("/lookup/")
def api_lookup(barcode: str = Query(..., min_length=1), db: Session = Depends(get_db)):
    return lookup_barcode(db, barcode)


@router.post("/sync")
@router.post("/sync/")
def api_sync(
    machines: str = Query("", description="逗号分隔机种，如 A061,A139；空=全部"),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_admin_or_planner),
):
    only = [x.strip().upper() for x in machines.split(",") if x.strip()] or None
    return sync_barcode_print_from_share(db, only_machines=only)


@router.post("/records")
@router.post("/records/")
def api_upsert_record(
    body: ManualRecordIn,
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_admin_or_planner),
) -> dict[str, Any]:
    rec = upsert_manual_record(db, body.model_dump())
    return {
        "ok": True,
        "id": rec.id,
        "order_no": rec.order_no,
        "purchase_no": rec.purchase_no,
        "parse_status": rec.parse_status,
        "parse_message": rec.parse_message,
    }


@router.delete("/records/{record_id}")
@router.delete("/records/{record_id}/")
def api_delete_record(
    record_id: int,
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_admin_or_planner),
) -> dict[str, Any]:
    try:
        return delete_print_record(db, record_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
