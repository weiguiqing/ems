"""品质管理 API（独立于产线扫码）。"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from barcode_trace_service import (
    batch_trace_barcodes,
    batch_trace_summary,
    build_production_day_xlsx,
    lookup_barcode_trace,
    search_batch_trace_options,
    trace_production_day,
)
from complaint_service import (
    dashboard_stats as complaint_dashboard_stats,
    filter_meta as complaint_filter_meta,
    get_image_file as complaint_get_image_file,
    import_complaint_excel,
    list_batches as complaint_list_batches,
    list_details as complaint_list_details,
)
from database import get_db
from process_defect_service import (
    dashboard_stats,
    filter_meta,
    import_defect_excel,
    list_defect_details,
    list_import_batches,
)
from quality_service import list_aoi_fails, list_overrides, lookup_aoi, override_aoi_to_pass
from pre_oven_aoi_qc_service import (
    list_pending_repairs,
    list_qc_records,
    override_to_pass as pre_oven_override_to_pass,
)
from system_auth import AuthPrincipal, require_quality

router = APIRouter(
    prefix="/api/quality",
    tags=["quality"],
    dependencies=[Depends(require_quality)],
)


class OverridePassIn(BaseModel):
    barcode: str = Field(..., min_length=4, max_length=64)
    reason: str = Field(..., min_length=2, max_length=256)
    remark: str = Field("", max_length=512)
    confirm_password: str = Field(..., min_length=1, max_length=64)


@router.get("/aoi/fails")
def api_aoi_fails(
    keyword: Optional[str] = Query(None, max_length=64),
    purchase_no: Optional[str] = Query(None, max_length=64),
    model_code: Optional[str] = Query(None, max_length=64),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    return list_aoi_fails(
        db,
        keyword=keyword or "",
        purchase_no=purchase_no or "",
        model_code=model_code or "",
        limit=limit,
        offset=offset,
    )


@router.get("/aoi/lookup")
def api_aoi_lookup(
    barcode: str = Query(..., min_length=4, max_length=64),
    db: Session = Depends(get_db),
):
    try:
        return lookup_aoi(db, barcode)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/aoi/override-pass")
def api_aoi_override_pass(
    body: OverridePassIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_quality),
):
    try:
        out = override_aoi_to_pass(
            db,
            barcode=body.barcode,
            confirm_password=body.confirm_password,
            submitted_by=principal.username or str(principal.user_id),
            reason=body.reason,
            remark=body.remark or "",
        )
        db.commit()
        return out
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception:
        db.rollback()
        raise


@router.get("/aoi/overrides")
def api_aoi_overrides(
    barcode: Optional[str] = Query(None, max_length=64),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    return list_overrides(db, barcode=barcode or "", limit=limit, offset=offset)


@router.get("/pre-oven-aoi/fails")
def api_pre_oven_aoi_fails(
    keyword: Optional[str] = Query(None, max_length=64),
    purchase_no: Optional[str] = Query(None, max_length=64),
    model_code: Optional[str] = Query(None, max_length=64),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    return list_pending_repairs(
        db,
        keyword=keyword or "",
        purchase_no=purchase_no or "",
        model_code=model_code or "",
        limit=limit,
        offset=offset,
    )


@router.post("/pre-oven-aoi/override-pass")
def api_pre_oven_aoi_override_pass(
    body: OverridePassIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_quality),
):
    try:
        out = pre_oven_override_to_pass(
            db,
            barcode=body.barcode,
            confirm_password=body.confirm_password,
            submitted_by=principal.username or str(principal.user_id),
            reason=body.reason,
            remark=body.remark or "",
        )
        db.commit()
        return out
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception:
        db.rollback()
        raise


@router.get("/pre-oven-aoi/records")
def api_pre_oven_aoi_records(
    barcode: Optional[str] = Query(None, max_length=64),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    return list_qc_records(db, barcode=barcode or "", limit=limit, offset=offset)


@router.post("/process-defects/import")
async def api_process_defect_import(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_quality),
):
    name = (file.filename or "").strip()
    if not name.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(status_code=400, detail="请上传 .xlsx 不良记录表")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="文件为空")
    try:
        out = import_defect_excel(
            db,
            data=data,
            filename=name,
            operator=principal.username or str(principal.user_id),
        )
        db.commit()
        return out
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception:
        db.rollback()
        raise


@router.get("/process-defects/batches")
def api_process_defect_batches(
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return {"items": list_import_batches(db, limit=limit)}


@router.get("/process-defects/meta")
def api_process_defect_meta(db: Session = Depends(get_db)):
    return filter_meta(db)


@router.get("/process-defects/dashboard")
def api_process_defect_dashboard(
    year_month: Optional[str] = Query(None, max_length=7),
    customer: Optional[str] = Query(None, max_length=64),
    station: Optional[str] = Query(None, max_length=32),
    model_code: Optional[str] = Query(None, max_length=128),
    db: Session = Depends(get_db),
):
    return dashboard_stats(
        db,
        year_month=year_month or "",
        customer=customer or "",
        station=station or "",
        model_code=model_code or "",
    )


@router.get("/process-defects/details")
def api_process_defect_details(
    year_month: Optional[str] = Query(None, max_length=7),
    customer: Optional[str] = Query(None, max_length=64),
    station: Optional[str] = Query(None, max_length=32),
    model_code: Optional[str] = Query(None, max_length=128),
    phenomenon: Optional[str] = Query(None, max_length=128),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    return list_defect_details(
        db,
        year_month=year_month or "",
        customer=customer or "",
        station=station or "",
        model_code=model_code or "",
        phenomenon=phenomenon or "",
        limit=limit,
        offset=offset,
    )


@router.post("/complaints/import")
async def api_complaint_import(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_quality),
):
    name = (file.filename or "").strip()
    if not name.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(status_code=400, detail="请上传 .xlsx 客诉记录表")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="文件为空")
    try:
        out = import_complaint_excel(
            db,
            data=data,
            filename=name,
            operator=principal.username or str(principal.user_id),
        )
        db.commit()
        return out
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception:
        db.rollback()
        raise


@router.get("/complaints/batches")
def api_complaint_batches(
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return {"items": complaint_list_batches(db, limit=limit)}


@router.get("/complaints/meta")
def api_complaint_meta(db: Session = Depends(get_db)):
    return complaint_filter_meta(db)


@router.get("/complaints/dashboard")
def api_complaint_dashboard(
    year_month: Optional[str] = Query(None, max_length=7),
    customer: Optional[str] = Query(None, max_length=64),
    station: Optional[str] = Query(None, max_length=64),
    dept: Optional[str] = Query(None, max_length=64),
    model_code: Optional[str] = Query(None, max_length=128),
    db: Session = Depends(get_db),
):
    return complaint_dashboard_stats(
        db,
        year_month=year_month or "",
        customer=customer or "",
        station=station or "",
        dept=dept or "",
        model_code=model_code or "",
    )


@router.get("/complaints/details")
def api_complaint_details(
    year_month: Optional[str] = Query(None, max_length=7),
    customer: Optional[str] = Query(None, max_length=64),
    station: Optional[str] = Query(None, max_length=64),
    dept: Optional[str] = Query(None, max_length=64),
    model_code: Optional[str] = Query(None, max_length=128),
    phenomenon: Optional[str] = Query(None, max_length=128),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    return complaint_list_details(
        db,
        year_month=year_month or "",
        customer=customer or "",
        station=station or "",
        dept=dept or "",
        model_code=model_code or "",
        phenomenon=phenomenon or "",
        limit=limit,
        offset=offset,
    )


@router.get("/complaints/images/{image_id}")
def api_complaint_image(image_id: int, db: Session = Depends(get_db)):
    try:
        path, content_type = complaint_get_image_file(db, image_id)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return FileResponse(path, media_type=content_type)


@router.get("/barcode-trace")
def api_barcode_trace(
    barcode: str = Query(..., min_length=4, max_length=128),
    db: Session = Depends(get_db),
):
    """兼容旧入口：转发生产日追溯摘要。"""
    return lookup_barcode_trace(db, barcode)


@router.get("/barcode-trace/production-day")
def api_barcode_trace_production_day(
    barcode: str = Query(..., min_length=4, max_length=128),
    scope: str = Query("board", max_length=16, description="board=仅本板；order=同日同工单；line=同日同线"),
    db: Session = Depends(get_db),
):
    """板码追溯：序列号 → 生产日 → 同日同行序列号明细。"""
    try:
        return trace_production_day(db, barcode, scope=scope, include_items=True)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/barcode-trace/production-day/export")
def api_barcode_trace_production_day_export(
    barcode: str = Query(..., min_length=4, max_length=128),
    scope: str = Query("order", max_length=16),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_quality),
):
    """导出同日序列号明细 Excel，并记审计。"""
    from io import BytesIO
    from urllib.parse import quote

    from fastapi.responses import StreamingResponse
    from ops_audit_service import write_audit

    try:
        data = trace_production_day(db, barcode, scope=scope, include_items=True)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    if not data.get("can_list_peers"):
        raise HTTPException(
            status_code=400,
            detail=data.get("peers_note") or "无过站实绩，不能导出同行明细",
        )
    if not (data.get("items") or []):
        raise HTTPException(status_code=400, detail="同行明细为空，无需导出")

    payload = build_production_day_xlsx(data)
    target = data.get("target") or {}
    actor = principal.display_name or principal.username or str(principal.user_id)
    write_audit(
        db,
        action="qc_barcode_trace_export",
        actor=actor,
        target_type="barcode",
        target_id=str(data.get("barcode") or barcode),
        detail={
            "production_day": target.get("production_day"),
            "scope": data.get("scope"),
            "scope_label": data.get("scope_label"),
            "purchase_no": target.get("purchase_no"),
            "work_line": target.get("work_line"),
            "total": data.get("total"),
        },
    )
    day = target.get("production_day") or "day"
    scope_tag = "line" if (data.get("scope") == "line") else "order"
    filename = f"板码追溯_{data.get('barcode') or barcode}_{day}_{scope_tag}.xlsx"
    buf = BytesIO(payload)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


@router.get("/barcode-trace/options")
def api_barcode_trace_options(
    keyword: str = Query(..., min_length=2, max_length=128),
    limit: int = Query(40, ge=1, le=100),
    db: Session = Depends(get_db),
):
    """订单/机型候选列表（只读）。"""
    return search_batch_trace_options(db, keyword, limit=limit)


@router.get("/barcode-trace/batch-summary")
def api_barcode_trace_batch_summary(
    purchase_no: str = Query(..., min_length=1, max_length=128),
    model_code: str = Query("", max_length=128),
    db: Session = Depends(get_db),
):
    """选定订单+机型后的分站汇总（只读）。"""
    try:
        return batch_trace_summary(db, purchase_no, model_code)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/barcode-trace/batch-barcodes")
def api_barcode_trace_batch_barcodes(
    purchase_no: str = Query(..., min_length=1, max_length=128),
    model_code: str = Query("", max_length=128),
    station: str = Query(..., min_length=1, max_length=32),
    scope: str = Query("passed", max_length=16),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    """分站已过/未过条码分页（只读）。"""
    try:
        return batch_trace_barcodes(
            db,
            purchase_no=purchase_no,
            model_code=model_code,
            station=station,
            scope=scope,
            page=page,
            page_size=page_size,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


# ---------- DIP 首件（品质查询） ----------


@router.get("/dip-first-article/sessions")
def api_quality_dip_fai_list(
    keyword: Optional[str] = Query(None, max_length=128),
    status: Optional[str] = Query(None, max_length=24),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    from dip_first_article_service import list_sessions

    return list_sessions(
        db,
        keyword=keyword or "",
        status=status or "",
        limit=limit,
        offset=offset,
    )


@router.get("/dip-first-article/sessions/{session_id}")
def api_quality_dip_fai_detail(
    session_id: int,
    db: Session = Depends(get_db),
):
    from dip_first_article_service import get_session

    try:
        return get_session(db, session_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/dip-first-article/sessions/{session_id}/board-image")
def api_quality_dip_fai_board_image(
    session_id: int,
    db: Session = Depends(get_db),
):
    from dip_first_article_service import resolve_image_path
    from models import DipFirstArticleSession

    sess = db.query(DipFirstArticleSession).filter(DipFirstArticleSession.id == session_id).first()
    if not sess or not sess.board_image_rel:
        raise HTTPException(status_code=404, detail="无首件总图")
    try:
        path = resolve_image_path(sess.board_image_rel)
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return FileResponse(path, media_type=sess.board_image_content_type or "image/jpeg")


@router.get("/dip-first-article/lines/{line_id}/image")
def api_quality_dip_fai_line_image(
    line_id: int,
    db: Session = Depends(get_db),
):
    from dip_first_article_service import resolve_image_path
    from models import DipFirstArticleLine

    line = db.query(DipFirstArticleLine).filter(DipFirstArticleLine.id == line_id).first()
    if not line or not line.material_image_rel:
        raise HTTPException(status_code=404, detail="无物料核对图")
    try:
        path = resolve_image_path(line.material_image_rel)
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return FileResponse(path, media_type="image/jpeg")


@router.delete("/dip-first-article/sessions/{session_id}")
def api_quality_dip_fai_delete(
    session_id: int,
    db: Session = Depends(get_db),
):
    from dip_first_article_service import delete_session

    try:
        return delete_session(db, session_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


# ---------- SMT 巡检查料（品质查询） ----------


@router.get("/smt-ipqc/sessions")
def api_quality_smt_ipqc_list(
    keyword: Optional[str] = Query(None, max_length=128),
    status: Optional[str] = Query(None, max_length=24),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    from smt_ipqc_service import list_sessions

    return list_sessions(
        db,
        keyword=keyword or "",
        status=status or "",
        limit=limit,
        offset=offset,
    )


@router.get("/smt-ipqc/sessions/{session_id}")
def api_quality_smt_ipqc_detail(
    session_id: int,
    db: Session = Depends(get_db),
):
    from smt_ipqc_service import get_session

    try:
        return get_session(db, session_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/smt-ipqc/lines/{line_id}/image")
def api_quality_smt_ipqc_line_image(
    line_id: int,
    db: Session = Depends(get_db),
):
    from models import SmtIpqcLine
    from smt_ipqc_service import resolve_image_path

    line = db.query(SmtIpqcLine).filter(SmtIpqcLine.id == line_id).first()
    if not line or not line.material_image_rel:
        raise HTTPException(status_code=404, detail="无物料核对图")
    try:
        path = resolve_image_path(line.material_image_rel)
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return FileResponse(path, media_type="image/jpeg")


@router.delete("/smt-ipqc/sessions/{session_id}")
def api_quality_smt_ipqc_delete(
    session_id: int,
    db: Session = Depends(get_db),
):
    from smt_ipqc_service import delete_session

    try:
        return delete_session(db, session_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


# —— 文控月度品质报表（实时同步） ——


@router.get("/monthly/sync/status")
def api_qa_monthly_sync_status(db: Session = Depends(get_db)):
    from qa_monthly_sync import sync_status

    return sync_status(db)


@router.post("/monthly/sync/run")
def api_qa_monthly_sync_run(
    year_month: str = Query("", max_length=7),
    force_all: bool = Query(False),
    db: Session = Depends(get_db),
):
    from qa_monthly_sync import sync_qa_monthly_from_share

    try:
        return sync_qa_monthly_from_share(
            db,
            year_month=(year_month or "").strip(),
            force_all=force_all,
            trigger="manual",
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.get("/monthly/dashboard/summary")
def api_qa_monthly_dashboard_summary(
    year_month: str = Query("", max_length=7),
    customer_code: str = Query("", max_length=32),
    db: Session = Depends(get_db),
):
    from qa_monthly_sync import dashboard_summary

    return dashboard_summary(
        db,
        year_month=(year_month or "").strip(),
        customer_code=(customer_code or "").strip(),
    )


@router.get("/monthly/types/{report_type}/summary")
def api_qa_monthly_type_summary(
    report_type: int,
    year_month: str = Query("", max_length=7),
    customer_code: str = Query("", max_length=32),
    db: Session = Depends(get_db),
):
    from qa_monthly_sync import type_report_summary

    if report_type < 1 or report_type > 9:
        raise HTTPException(status_code=400, detail="报表类型须为 1–9")
    try:
        return type_report_summary(
            db,
            report_type=report_type,
            year_month=(year_month or "").strip(),
            customer_code=(customer_code or "").strip(),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/monthly/repairs")
def api_qa_monthly_repairs(
    year_month: str = Query("", max_length=7),
    customer_code: str = Query("", max_length=32),
    barcode: str = Query("", max_length=64),
    keyword: str = Query("", max_length=64),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    from qa_monthly_sync import list_repairs

    return list_repairs(
        db,
        year_month=year_month or "",
        customer_code=customer_code or "",
        barcode=barcode or "",
        keyword=keyword or "",
        limit=limit,
        offset=offset,
    )


@router.get("/monthly/lot-inspects")
def api_qa_monthly_lot_inspects(
    report_type: int = Query(4, ge=4, le=7),
    year_month: str = Query("", max_length=7),
    customer_code: str = Query("", max_length=32),
    judge: str = Query("", max_length=16),
    process_name: str = Query("", max_length=64),
    keyword: str = Query("", max_length=64),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    from qa_monthly_sync import list_lot_inspects

    return list_lot_inspects(
        db,
        report_type=report_type,
        year_month=year_month or "",
        customer_code=customer_code or "",
        judge=judge or "",
        process_name=process_name or "",
        keyword=keyword or "",
        limit=limit,
        offset=offset,
    )
