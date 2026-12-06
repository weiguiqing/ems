"""镭雕登记 + AOI 同步 + 订单板码查询"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from aoi_sync import sync_aoi_from_share
from aoi_yield_export import (
    aoi_yield_export_filename,
    build_aoi_yield_workbook,
    content_disposition_attachment,
)
from ate_report_export import (
    build_ate_report_xlsx_by_id,
    build_ate_reports_zip,
    content_disposition_attachment as ate_content_disposition_attachment,
)
from ate_sync import (
    boards_for_ate_purchase,
    get_ate_report,
    get_ate_report_by_barcode,
    ingest_ate_upload,
    rematch_ate_to_orders,
    repair_empty_ate_details_from_cache,
    sync_ate_from_shares,
)
from database import get_db
from enjiu_ats_sync import sync_enjiu_ats_from_shares
from ict_sync import boards_for_ict_purchase, rematch_ict_to_laser, sync_ict_from_shares
from laser_service import (
    boards_for_purchase,
    create_laser_batches,
    delete_laser_batch,
    import_enjiu_print_barcode_register,
    import_feilisi_print_barcode_register,
    import_laser_excel,
    list_laser_batches,
    rematch_aoi_to_laser,
)
from aoi_collector_service import boards_for_post_oven_purchase
from pre_oven_aoi_sync import boards_for_pre_oven_purchase
from tts_laser_sync import sync_laser_from_tts
from system_auth import AuthPrincipal, require_admin_or_planner, require_system_auth
from io import BytesIO

router = APIRouter(
    prefix="/api/laser",
    tags=["laser"],
    dependencies=[Depends(require_system_auth)],
)


class LaserBatchIn(BaseModel):
    customer_id: str = "feilisi"
    customer_name: str = "客户A"
    laser_date: str = Field(..., description="YYMMDD，可多日用 \\ 分隔")
    model_code: str
    purchase_no: str
    order_qty: float = 0
    seq_range: str = Field(..., description="如 00001-03000")
    remark: Optional[str] = None


class LaserBatchOut(BaseModel):
    id: int
    customer_id: str
    customer_name: Optional[str] = None
    laser_date: str
    model_code: str
    purchase_no: str
    order_qty: float
    seq_from: int
    seq_to: int
    barcode_prefix: Optional[str] = None
    remark: Optional[str] = None
    source: str
    created_by: Optional[str] = None

    class Config:
        from_attributes = True


@router.get("/batches", response_model=list[LaserBatchOut])
def api_list_batches(
    customer_id: str = "",
    purchase_no: str = "",
    model_code: str = "",
    date_from: str = "",
    date_to: str = "",
    limit: int = Query(500, ge=1, le=2000),
    db: Session = Depends(get_db),
):
    return list_laser_batches(
        db,
        customer_id=customer_id,
        purchase_no=purchase_no,
        model_code=model_code,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
    )


@router.post("/batches", response_model=list[LaserBatchOut])
def api_create_batch(
    payload: LaserBatchIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_admin_or_planner),
):
    try:
        rows = create_laser_batches(db, payload.model_dump(), created_by=principal.username)
        db.commit()
        for r in rows:
            db.refresh(r)
        return rows
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.delete("/batches/{batch_id}")
def api_delete_batch(
    batch_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_admin_or_planner),
):
    try:
        delete_laser_batch(db, batch_id)
        db.commit()
        return {"ok": True}
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/batches/import-excel")
async def api_import_excel(
    file: UploadFile = File(...),
    customer_id: str = Query("feilisi"),
    customer_name: str = Query("客户A"),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_admin_or_planner),
):
    raw = await file.read()
    tmp = Path(__file__).resolve().parent.parent / "data" / "uploads"
    tmp.mkdir(parents=True, exist_ok=True)
    path = tmp / (file.filename or "laser.xlsx")
    path.write_bytes(raw)
    try:
        result = import_laser_excel(
            db,
            path,
            customer_id=customer_id,
            customer_name=customer_name,
            created_by=principal.username,
        )
        db.commit()
        return result
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/batches/import-default")
def api_import_default_excel(
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_admin_or_planner),
):
    from config import get_laser_import_default_path

    path = Path(get_laser_import_default_path())
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"未找到文件：{path}")
    try:
        result = import_laser_excel(
            db,
            path,
            customer_id="feilisi",
            customer_name="客户A",
            created_by=principal.username,
        )
        db.commit()
        return result
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/batches/import-feilisi-print-register")
def api_import_feilisi_print_register(
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_admin_or_planner),
):
    """从共享盘 I-表格类/打印条码登记表 导入贴码表贴码/打印流水绑定。"""
    try:
        result = import_feilisi_print_barcode_register(db, created_by=principal.username)
        total_ict = 0
        total_aoi = 0
        offset = 0
        for _ in range(80):
            rematch = rematch_ict_to_laser(db, limit=5000, offset=offset)
            linked = int(rematch.get("linked") or 0)
            scanned = int(rematch.get("scanned") or 0)
            total_ict += linked
            if scanned == 0:
                break
            if linked == 0:
                offset += scanned
            else:
                offset = 0
        aoi = rematch_aoi_to_laser(db)
        total_aoi = int(aoi.get("matched") or 0)
        db.commit()
        result["ict_rematch_linked"] = total_ict
        result["aoi_rematch_matched"] = total_aoi
        return result
    except FileNotFoundError as e:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/batches/import-enjiu-print-register")
def api_import_enjiu_print_register(
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_admin_or_planner),
):
    """从共享盘 I-表格类/打印条码登记表 导入「客户B」贴码流水绑定。"""
    try:
        result = import_enjiu_print_barcode_register(db, created_by=principal.username)
        # 导入后立刻把库内未归属的 ICT 客户B条码挂上订单
        total_linked = 0
        offset = 0
        for _ in range(80):
            rematch = rematch_ict_to_laser(db, limit=5000, offset=offset)
            linked = int(rematch.get("linked") or 0)
            scanned = int(rematch.get("scanned") or 0)
            total_linked += linked
            if scanned == 0:
                break
            if linked == 0:
                offset += scanned
            else:
                offset = 0
        db.commit()
        result["ict_rematch_linked"] = total_linked
        return result
    except FileNotFoundError as e:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/aoi/sync")
def api_aoi_sync(
    force_all: bool = False,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_admin_or_planner),
):
    try:
        result = sync_aoi_from_share(db, force_all=force_all)
        rematch = rematch_aoi_to_laser(db)
        db.commit()
        result["rematch"] = rematch
        return result
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.post("/aoi/rematch")
def api_aoi_rematch(
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_admin_or_planner),
):
    result = rematch_aoi_to_laser(db)
    db.commit()
    return result


@router.post("/ict/sync")
def api_ict_sync(
    force_all: bool = False,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_admin_or_planner),
):
    try:
        result = sync_ict_from_shares(db, force_all=force_all)
        # 客户B ATS（192.168.2.156 Var_Type）一并拉取，写入同一 ICT 结果表
        try:
            ats = sync_enjiu_ats_from_shares(db, force_all=force_all)
            result["enjiu_ats"] = ats
        except Exception as e:
            result["enjiu_ats"] = {"status": "failed", "message": str(e)}
        rematch = rematch_ict_to_laser(db)
        db.commit()
        result["rematch"] = rematch
        return result
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.post("/enjiu-ats/sync")
def api_enjiu_ats_sync(
    force_all: bool = False,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_admin_or_planner),
):
    """单独抓取客户B ATS：\\\\IP\\ENJOY\\ATS\\log\\Var_Type。"""
    try:
        result = sync_enjiu_ats_from_shares(db, force_all=force_all)
        rematch = rematch_ict_to_laser(db)
        db.commit()
        result["rematch"] = rematch
        return result
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.post("/ict/rematch")
def api_ict_rematch(
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_admin_or_planner),
):
    result = rematch_ict_to_laser(db)
    db.commit()
    return result


@router.get("/orders/{purchase_no}/ict-boards")
def api_order_ict_boards(
    purchase_no: str,
    customer_id: str = "",
    model_code: str = "",
    keyword: str = "",
    result: str = "",
    include_items: bool = Query(True),
    limit: int = Query(3000, ge=1, le=20000),
    db: Session = Depends(get_db),
):
    return boards_for_ict_purchase(
        db,
        purchase_no,
        customer_id=customer_id,
        model_code=model_code,
        keyword=keyword,
        result=result,
        include_items=include_items,
        limit=limit,
    )


@router.post("/ate/sync")
def api_ate_sync(
    force_all: bool = False,
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_admin_or_planner),
):
    try:
        result = sync_ate_from_shares(db, force_all=force_all)
        db.commit()
        return result
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/ate/rematch")
def api_ate_rematch(
    limit: int = 100000,
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_admin_or_planner),
):
    """按板码打印区间重挂 ATE（条码优先）。默认扫最近 10 万条。"""
    result = rematch_ate_to_orders(db, limit=max(1, min(int(limit or 100000), 200000)))
    try:
        from board_progress import invalidate_device_count_maps_cache

        invalidate_device_count_maps_cache()
    except Exception:
        pass
    db.commit()
    return result


@router.post("/ate/repair-details")
def api_ate_repair_details(
    limit: int = Query(5000, ge=1, le=50000),
    machine_id: str = "",
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_admin_or_planner),
):
    """用机台 push 缓存重解析空明细（修 WPS dimension / 旧解析丢步骤）。"""
    try:
        result = repair_empty_ate_details_from_cache(
            db, limit=limit, machine_id=machine_id or ""
        )
        db.commit()
        return result
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/ate/upload")
async def api_ate_upload(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="空文件")
    try:
        result = ingest_ate_upload(db, raw, filename=file.filename or "ate.xlsx", user=principal.username)
        db.commit()
        return result
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/orders/{purchase_no}/ate-boards")
def api_order_ate_boards(
    purchase_no: str,
    customer_id: str = "",
    keyword: str = "",
    result: str = "",
    include_items: bool = Query(True),
    limit: int = Query(5000, ge=1, le=20000),
    kind: str = Query(
        "ate",
        description="ate=板级ATE；assy_fct=组装ATE/老化前；assy_aging=组装老化后",
    ),
    db: Session = Depends(get_db),
):
    return boards_for_ate_purchase(
        db,
        purchase_no,
        customer_id=customer_id,
        keyword=keyword,
        result=result,
        include_items=include_items,
        limit=limit,
        kind=kind,
    )


@router.get("/ate/reports/{report_id}")
def api_ate_report(report_id: int, db: Session = Depends(get_db)):
    try:
        return get_ate_report(db, report_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/ate/reports/{report_id}/export")
def api_ate_report_export(report_id: int, db: Session = Depends(get_db)):
    """单份 ATE 报告导出（一码一份 xlsx）。"""
    try:
        data, filename = build_ate_report_xlsx_by_id(db, report_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"导出失败: {e}") from e
    return StreamingResponse(
        BytesIO(data),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": ate_content_disposition_attachment(filename)},
    )


@router.get("/orders/{purchase_no}/ate-reports-export")
def api_order_ate_reports_export(
    purchase_no: str,
    keyword: str = "",
    result: str = "",
    limit: int = Query(5000, ge=1, le=20000),
    db: Session = Depends(get_db),
):
    """整批导出本单 ATE 报告：每个编码一份 xlsx，打包 zip。支持按关键字/结果过滤。"""
    pn = (purchase_no or "").strip()
    if not pn:
        raise HTTPException(status_code=400, detail="缺少采购单号")
    try:
        data, filename = build_ate_reports_zip(
            db,
            purchase_no=pn,
            keyword=keyword,
            result=result,
            limit=limit,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"导出失败: {e}") from e
    return StreamingResponse(
        BytesIO(data),
        media_type="application/zip",
        headers={"Content-Disposition": ate_content_disposition_attachment(filename)},
    )


@router.get("/ate/by-barcode/{barcode}")
def api_ate_by_barcode(barcode: str, db: Session = Depends(get_db)):
    try:
        return get_ate_report_by_barcode(db, barcode)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/orders/{purchase_no}/pre-oven-aoi-boards")
def api_order_pre_oven_aoi_boards(
    purchase_no: str,
    customer_id: str = "",
    model_code: str = "",
    keyword: str = "",
    result: str = "",
    include_items: bool = Query(True),
    limit: int = Query(5000, ge=1, le=20000),
    db: Session = Depends(get_db),
):
    return boards_for_pre_oven_purchase(
        db,
        purchase_no,
        customer_id=customer_id,
        model_code=model_code,
        keyword=keyword,
        result=result,
        include_items=include_items,
        limit=limit,
    )


@router.get("/orders/{purchase_no}/post-oven-aoi-boards")
def api_order_post_oven_aoi_boards(
    purchase_no: str,
    customer_id: str = "",
    model_code: str = "",
    keyword: str = "",
    result: str = "",
    include_items: bool = Query(True),
    limit: int = Query(5000, ge=1, le=20000),
    db: Session = Depends(get_db),
):
    return boards_for_post_oven_purchase(
        db,
        purchase_no,
        customer_id=customer_id,
        model_code=model_code,
        keyword=keyword,
        result=result,
        include_items=include_items,
        limit=limit,
    )


@router.post("/tts/sync")
def api_tts_laser_sync(
    rematch: bool = True,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_admin_or_planner),
):
    """从客户A TTS 拉取镭雕/补码流水段，写入镭雕登记并重挂 AOI。"""
    try:
        result = sync_laser_from_tts(
            db,
            rematch=rematch,
            created_by=principal.username or "tts",
        )
        db.commit()
        return result
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.get("/orders/{purchase_no}/boards")
def api_order_boards(
    purchase_no: str,
    customer_id: str = "",
    keyword: str = "",
    result: str = "",
    side: str = "",
    model_code: str = "",
    line_key: str = "",
    batch_pur_qty: float | None = None,
    include_items: bool = Query(True),
    limit: int = Query(3000, ge=1, le=20000),
    db: Session = Depends(get_db),
):
    return boards_for_purchase(
        db,
        purchase_no,
        customer_id=customer_id,
        keyword=keyword,
        result=result,
        side=side,
        model_code=model_code,
        line_key=line_key,
        batch_pur_qty=batch_pur_qty,
        include_items=include_items,
        limit=limit,
    )


@router.get("/orders/{purchase_no}/aoi-yield-export")
def api_order_aoi_yield_export(
    purchase_no: str,
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    """导出《SMT AOI良率统计表》三页：工单汇总 / 日报不良清单 / 合格率统计。"""
    pn = (purchase_no or "").strip()
    if not pn:
        raise HTTPException(status_code=400, detail="缺少采购单号")
    try:
        data = build_aoi_yield_workbook(db, pn)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"导出失败: {e}") from e
    filename = aoi_yield_export_filename(pn)
    return StreamingResponse(
        BytesIO(data),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": content_disposition_attachment(filename)},
    )
