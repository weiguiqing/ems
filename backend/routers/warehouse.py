import json
from datetime import datetime
from io import BytesIO
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from config import get_warehouse_share_path, load_config
from database import get_db
from material_inbound_service import list_material_inbounds
from models import ExcelImportLog, ErpCustomer, ErpSalesOrder, StockInRecord, StockIssue, StockLedger, StockReturn, WarehouseMaterial, WarehouseMovement, WarehouseSheetSnapshot, WarehouseWorkbookSnapshot
from schemas import (
    BatchInboundIn,
    BatchInboundLineIn,
    BatchInboundParseOut,
    BatchInboundScanIn,
    BatchInboundScanOut,
    BatchIssueIn,
    BatchIssueParseOut,
    BatchIssueImportLineOut,
    BatchOperationResultOut,
    ExcelImportResult,
    FinishedGoodsRowOut,
    OrderIssuePreviewOut,
    SheetSnapshotDataOut,
    SheetSnapshotMetaOut,
    StockInIn,
    StockInRecordOut,
    StockIssueIn,
    StockIssueOut,
    StockLedgerOut,
    StockReturnIn,
    StockReturnOut,
    WarehouseBomModelCandidateOut,
    WarehouseMaterialEnsureIn,
    WarehouseMaterialOut,
    WarehouseMaterialDetailOut,
    WarehouseModelMaterialLineOut,
    WarehouseModelMaterialsOut,
    WarehouseMovementOut,
    WarehouseOpenOrderOut,
    WarehouseOperationIn,
    WorkbookSnapshotOut,
)
from system_auth import AuthPrincipal, deny_unless_action, require_system_auth
from warehouse_excel import build_template_workbook, export_inventory_workbook, resolve_share_dir, sync_all_from_share
from warehouse_inbound_excel import build_inbound_template_workbook, parse_inbound_excel
from warehouse_issue_excel import build_issue_template_workbook, issue_template_filename, parse_issue_excel
from warehouse_batch import (
    approve_inbound_receipt,
    approve_inbound_receipts_batch,
    batch_inbound,
    batch_issue_order,
    change_inbound_lines_owner,
    change_inbound_owner,
    delete_inbound_lines,
    fill_goods_profiles,
    get_order_issue_preview,
    reverse_inbound_receipt,
    update_inbound_lines,
)
from warehouse_material_detail import get_material_detail
from warehouse_movements import MOVEMENT_LABELS
from warehouse_operation import apply_movement
from warehouse_sync import sync_warehouse_materials
from warehouse_service import (
    INBOUND_SOURCE_LABELS,
    ISSUE_STATUS_PENDING,
    RETURN_STATUS_PENDING,
    confirm_issue,
    confirm_return,
    create_issue,
    create_return,
    get_material,
    reject_issue,
    reject_return,
    reverse_issue,
    reverse_return,
    stock_in,
)
from substitution_service import resolve_group_stock
from engineering_service import normalize_code

router = APIRouter(prefix="/api/warehouse", tags=["warehouse"], dependencies=[Depends(require_system_auth)])


def _movement_out(row: WarehouseMovement) -> WarehouseMovementOut:
    return WarehouseMovementOut(
        id=row.id,
        customer_id=row.customer_id,
        customer_name=row.customer_name,
        movement_type=row.movement_type,
        movement_type_name=MOVEMENT_LABELS.get(row.movement_type, row.movement_type),
        material_code=row.material_code,
        material_name=row.material_name,
        spec=row.spec,
        unit=row.unit or "PCS",
        qty=row.qty,
        qty_delta=row.qty_delta,
        order_no=row.order_no or "",
        product_model=row.product_model or "",
        order_qty=row.order_qty,
        process=row.process,
        doc_date=row.doc_date or "",
        ref_no=row.ref_no or "",
        source=row.source,
        operator=row.operator,
        giver=getattr(row, "giver", None),
        receiver=getattr(row, "receiver", None),
        remark=row.remark,
        created_at=row.created_at,
    )


def _batch_result_out(result: dict) -> BatchOperationResultOut:
    return BatchOperationResultOut(
        ref_no=result["ref_no"],
        success_count=result["success_count"],
        movements=[_movement_out(m) for m in result.get("movements") or []],
        errors=result.get("errors") or [],
        skipped=result.get("skipped") or [],
        created_count=int(result.get("created_count") or 0),
        created_codes=list(result.get("created_codes") or []),
    )


def _stock_maps_for_page_rows(
    db: Session, rows: list[WarehouseMaterial]
) -> dict[str, dict[str, WarehouseMaterial]]:
    """Sprint-4：只 hydrate 当前页料号 + 替代料 + 货主别名，禁止拉客户全仓。"""
    from planning_service import stock_owner_aliases
    from substitution_service import get_substitute_group
    from substitution_service import normalize_code as _norm

    by_cid: dict[str, list[WarehouseMaterial]] = {}
    for row in rows:
        by_cid.setdefault((row.customer_id or "").strip(), []).append(row)

    out: dict[str, dict[str, WarehouseMaterial]] = {cid: {} for cid in by_cid}
    for cid, mats in by_cid.items():
        owners = stock_owner_aliases(cid) or ([cid] if cid else [])
        if not owners:
            for m in mats:
                out[cid][_norm(m.material_code)] = m
            continue
        raw_codes: set[str] = set()
        need_norm: set[str] = set()
        for m in mats:
            raw = (m.material_code or "").strip()
            if raw:
                raw_codes.add(raw)
            nk = _norm(m.material_code)
            if nk:
                need_norm.add(nk)
                raw_codes.add(nk)
            for alt in get_substitute_group(nk, cid) or set():
                a = (alt or "").strip()
                if a:
                    raw_codes.add(a)
                    need_norm.add(_norm(a))
        if not raw_codes:
            for m in mats:
                out[cid][_norm(m.material_code)] = m
            continue
        from master_data_service import exclude_line_side_stock_sql, is_line_side_owner

        fetched = (
            db.query(WarehouseMaterial)
            .filter(
                WarehouseMaterial.customer_id.in_(owners),
                WarehouseMaterial.material_code.in_(list(raw_codes)),
                exclude_line_side_stock_sql(WarehouseMaterial.customer_id),
            )
            .all()
        )
        bucket: dict[str, WarehouseMaterial] = {}
        for mat in fetched:
            if is_line_side_owner(mat.customer_id or ""):
                continue
            key = _norm(mat.material_code)
            if need_norm and key not in need_norm:
                # 仍保留：raw 命中但 normalize 后不在 need 的极少见情况
                if (mat.material_code or "").strip() not in raw_codes:
                    continue
            prev = bucket.get(key)
            avail = float(mat.qty or 0) - float(mat.locked_qty or 0)
            if prev is None:
                bucket[key] = mat
                continue
            prev_avail = float(prev.qty or 0) - float(prev.locked_qty or 0)
            if avail > prev_avail:
                bucket[key] = mat
        for m in mats:
            key = _norm(m.material_code)
            if key not in bucket:
                bucket[key] = m
        out[cid] = bucket
    return out


def _customer_stock_map(db: Session, customer_id: str) -> dict[str, WarehouseMaterial]:
    """按客户码拉库存；展开 A096-1↔A096 别名，同料号取可用量更高的行。"""
    from planning_service import stock_owner_aliases

    cid = (customer_id or "").strip()
    owners = stock_owner_aliases(cid) or ([cid] if cid else [])
    if not owners:
        return {}
    from master_data_service import is_line_side_owner

    rows = db.query(WarehouseMaterial).filter(WarehouseMaterial.customer_id.in_(owners)).all()
    out: dict[str, WarehouseMaterial] = {}
    for row in rows:
        if is_line_side_owner(row.customer_id or ""):
            continue
        key = normalize_code(row.material_code)
        prev = out.get(key)
        avail = float(row.qty or 0) - float(row.locked_qty or 0)
        if prev is None:
            out[key] = row
            continue
        prev_avail = float(prev.qty or 0) - float(prev.locked_qty or 0)
        if avail > prev_avail:
            out[key] = row
    return out


def _expand_owner_filter(owner: str) -> list[str]:
    """货主筛选：客户码展开别名；internal/kgw 保持精确。"""
    own = (owner or "").strip()
    if not own:
        return []
    if own.lower() in ("internal", "kgw"):
        return [own]
    from planning_service import stock_owner_aliases

    return stock_owner_aliases(own) or [own]


def _material_out(
    row: WarehouseMaterial,
    last_in: Optional[StockInRecord] = None,
    stock_map: Optional[dict[str, WarehouseMaterial]] = None,
    last_op: Optional[StockLedger] = None,
) -> WarehouseMaterialOut:
    source_name = INBOUND_SOURCE_LABELS.get(last_in.source, last_in.source) if last_in else None
    if stock_map is None:
        stock_map = {normalize_code(row.material_code): row}
    stock_info = resolve_group_stock(row.material_code, stock_map, row.customer_id or "")
    own_available = max(row.qty - row.locked_qty, 0)
    op_type = last_op.movement_type if last_op else None
    op_labels = {
        "stock_in": "来料",
        "issue_out": "发料",
        "return_in": "退料",
        "excel_sync": "共享盘同步",
    }
    return WarehouseMaterialOut(
        id=row.id,
        customer_id=row.customer_id,
        customer_name=row.customer_name,
        material_code=row.material_code,
        material_name=row.material_name,
        spec=row.spec,
        unit=row.unit or "PCS",
        qty=row.qty,
        locked_qty=row.locked_qty,
        available_qty=own_available,
        group_available_qty=float(stock_info.get("group_available_qty") or own_available),
        stock_primary_code=str(stock_info.get("stock_primary_code") or row.material_code),
        substitute_codes=list(stock_info.get("substitute_codes") or []),
        is_substitute_alias=bool(stock_info.get("is_substitute_alias")),
        excel_count_qty=row.excel_count_qty,
        excel_in_qty=row.excel_in_qty,
        excel_demand_qty=row.excel_demand_qty,
        excel_synced_at=row.excel_synced_at,
        remark=row.remark,
        last_inbound_at=last_in.created_at if last_in else None,
        last_inbound_qty=last_in.qty if last_in else None,
        last_inbound_source=last_in.source if last_in else None,
        last_inbound_source_name=source_name,
        last_op_at=last_op.created_at if last_op else None,
        last_op_type=op_type,
        last_op_type_name=op_labels.get(op_type or "", op_type) if op_type else None,
        last_op_giver=getattr(last_op, "giver", None) if last_op else None,
        last_op_receiver=getattr(last_op, "receiver", None) if last_op else None,
        last_op_operator=last_op.operator if last_op else None,
    )


def _latest_inbound_map(db: Session, material_ids: list[int]) -> dict[int, StockInRecord]:
    if not material_ids:
        return {}
    rows = (
        db.query(StockInRecord)
        .filter(StockInRecord.material_id.in_(material_ids))
        .order_by(StockInRecord.created_at.desc())
        .all()
    )
    result: dict[int, StockInRecord] = {}
    for row in rows:
        if row.material_id not in result:
            result[row.material_id] = row
    return result


def _latest_ledger_map(db: Session, material_ids: list[int]) -> dict[int, StockLedger]:
    if not material_ids:
        return {}
    rows = (
        db.query(StockLedger)
        .filter(StockLedger.material_id.in_(material_ids))
        .order_by(StockLedger.created_at.desc(), StockLedger.id.desc())
        .all()
    )
    result: dict[int, StockLedger] = {}
    for row in rows:
        if row.material_id not in result:
            result[row.material_id] = row
    return result


def _stock_in_out(row: StockInRecord) -> StockInRecordOut:
    return StockInRecordOut(
        id=row.id,
        receipt_no=row.receipt_no,
        material_id=row.material_id,
        customer_id=row.customer_id,
        customer_name=row.customer_name,
        material_code=row.material_code,
        material_name=row.material_name,
        qty=row.qty,
        source=row.source,
        source_name=INBOUND_SOURCE_LABELS.get(row.source, row.source),
        operator=row.operator,
        giver=getattr(row, "giver", None),
        receiver=getattr(row, "receiver", None),
        min_pack_no=getattr(row, "min_pack_no", None) or "",
        remark=row.remark,
        created_at=row.created_at,
    )


def _require_warehouse(principal: AuthPrincipal) -> None:
    if not principal.is_warehouse:
        raise HTTPException(status_code=403, detail="仅仓库管理员可操作")


@router.get("/config")
def warehouse_config(principal: AuthPrincipal = Depends(require_system_auth)):
    from warehouse_excel import _path_is_dir_quick

    share_path = get_warehouse_share_path()
    try:
        share_dir = resolve_share_dir()
        accessible = _path_is_dir_quick(share_dir)
        resolved = str(share_dir)
    except Exception:
        accessible = False
        resolved = share_path
    return {
        "share_path": share_path,
        "share_resolved": resolved,
        "share_accessible": accessible,
        "role": principal.role,
        "department": principal.department,
    }


@router.get("/line-side")
def api_line_side_stock(
    bin: str = Query(""),
    q: str = Query(""),
    customer_code: str = Query(""),
    so_no: str = Query(""),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    """线边仓结存：按工序（SMT/DIP/组装）× 客户 × 订单分开。"""
    from sqlalchemy import or_

    from master_data_service import (
        LINE_SIDE_LABELS,
        LINE_SIDE_OWNERS,
        LINE_SIDE_PROCESS_LABELS,
        is_line_side_owner,
        line_side_bin,
        parse_line_side_owner,
    )

    owner = (bin or "").strip().upper()
    if owner and owner not in LINE_SIDE_OWNERS:
        raise HTTPException(status_code=400, detail="线边仓须为 LS-SMT / LS-DIP / LS-ASSY")
    cust_f = (customer_code or "").strip().upper()
    so_f = (so_no or "").strip()

    # 含旧货主 LS-SMT 与新货主 LS-SMT|客户|订单
    query = db.query(WarehouseMaterial).filter(
        or_(
            *[
                WarehouseMaterial.customer_id == c
                for c in ( [owner] if owner else list(LINE_SIDE_OWNERS) )
            ],
            *[
                WarehouseMaterial.customer_id.like(f"{c}|%")
                for c in ( [owner] if owner else list(LINE_SIDE_OWNERS) )
            ],
        )
    )
    # 关键字放到组装后过滤：物料编码优先，并覆盖成品/PCBA（库表行上没有 PCBA）
    kw = (q or "").strip().lower()
    rows = query.order_by(WarehouseMaterial.customer_id, WarehouseMaterial.material_code).all()
    # 缺规格的线边行：从主仓/主档/BOM 回填并落库
    need_fill = [
        r
        for r in rows
        if is_line_side_owner(str(r.customer_id or ""))
        and (not (r.spec or "").strip() or not (r.material_name or "").strip())
    ]
    if need_fill:
        from production_service import _material_profile_for_code

        for r in need_fill:
            prof = _material_profile_for_code(
                db, material_code=r.material_code or "", material_name=r.material_name or ""
            )
            dirty = False
            if not (r.material_name or "").strip() and prof["material_name"]:
                r.material_name = prof["material_name"]
                dirty = True
            if not (r.spec or "").strip() and prof["spec"]:
                r.spec = prof["spec"]
                dirty = True
            if not (r.unit or "").strip() and prof["unit"]:
                r.unit = prof["unit"]
                dirty = True
            if dirty:
                r.updated_at = datetime.utcnow()
        try:
            db.commit()
        except Exception:
            db.rollback()

    # 订单号 → 成品/PCBA（加工单优先，其次销售明细）
    so_nos = sorted(
        {
            parse_line_side_owner(str(r.customer_id or "")).get("so_no") or ""
            for r in rows
            if is_line_side_owner(str(r.customer_id or ""))
        }
        - {""}
    )
    pcba_by_so: dict[str, dict[str, str]] = {}
    if so_nos:
        from models import ErpSalesOrder, ErpSalesOrderLine, ProductionOrder

        for mo in (
            db.query(ProductionOrder)
            .filter(ProductionOrder.source_so_no.in_(tuple(so_nos)))
            .order_by(ProductionOrder.id.asc())
            .all()
        ):
            sn = (mo.source_so_no or "").strip()
            code = (mo.material_code or "").strip()
            if not sn or not code:
                continue
            bucket = pcba_by_so.setdefault(sn, {"codes": [], "names": [], "label": ""})
            if code not in bucket["codes"]:
                bucket["codes"].append(code)
                bucket["names"].append((mo.material_name or "").strip())
        missing = [s for s in so_nos if s not in pcba_by_so]
        if missing:
            so_rows = (
                db.query(ErpSalesOrder.id, ErpSalesOrder.so_no)
                .filter(ErpSalesOrder.so_no.in_(tuple(missing)))
                .all()
            )
            so_id_map = {int(i): (n or "").strip() for i, n in so_rows if (n or "").strip()}
            if so_id_map:
                for ln in (
                    db.query(ErpSalesOrderLine)
                    .filter(ErpSalesOrderLine.so_id.in_(tuple(so_id_map.keys())))
                    .order_by(ErpSalesOrderLine.id.asc())
                    .all()
                ):
                    sn = so_id_map.get(int(ln.so_id)) or ""
                    code = (ln.material_code or "").strip()
                    if not sn or not code:
                        continue
                    bucket = pcba_by_so.setdefault(sn, {"codes": [], "names": [], "label": ""})
                    if code not in bucket["codes"]:
                        bucket["codes"].append(code)
                        bucket["names"].append((ln.material_name or "").strip())
        for sn, bucket in pcba_by_so.items():
            codes = bucket["codes"]
            names = bucket["names"]
            if len(codes) == 1:
                label = codes[0] + (f" {names[0]}" if names and names[0] else "")
            else:
                label = "；".join(
                    c + (f" {n}" if n else "") for c, n in zip(codes, names)
                )
            bucket["label"] = label.strip()
            bucket["pcba_code"] = "；".join(codes)
            bucket["pcba_name"] = "；".join(n for n in names if n)

    items = []
    for r in rows:
        cid = str(r.customer_id or "")
        if not is_line_side_owner(cid):
            continue
        meta = parse_line_side_owner(cid)
        if cust_f and meta["customer_code"].upper() != cust_f:
            continue
        if so_f and so_f not in (meta["so_no"], cid):
            continue
        pcba = pcba_by_so.get(meta["so_no"] or "") or {}
        items.append(
            {
                "id": r.id,
                "bin": meta["bin"] or line_side_bin(cid),
                "bin_name": meta["bin_name"] or LINE_SIDE_LABELS.get(meta["bin"], cid),
                "process_label": meta["process_label"] or LINE_SIDE_PROCESS_LABELS.get(meta["bin"], ""),
                "customer_code": meta["customer_code"],
                "so_no": meta["so_no"],
                "slot_label": meta["label"],
                "pcba_code": pcba.get("pcba_code") or "",
                "pcba_name": pcba.get("pcba_name") or "",
                "pcba_label": pcba.get("label") or "",
                "material_code": r.material_code,
                "material_name": r.material_name or "",
                "spec": r.spec or "",
                "unit": r.unit or "PCS",
                "qty": float(r.qty or 0),
            }
        )
    if kw:
        def _hit(it: dict) -> bool:
            blob = " ".join(
                str(it.get(k) or "")
                for k in (
                    "material_code",
                    "material_name",
                    "spec",
                    "customer_code",
                    "so_no",
                    "slot_label",
                    "pcba_code",
                    "pcba_name",
                    "pcba_label",
                    "bin",
                    "bin_name",
                    "process_label",
                )
            ).lower()
            return kw in blob

        items = [it for it in items if _hit(it)]
    bins = [
        {"code": c, "name": LINE_SIDE_LABELS[c], "process_label": LINE_SIDE_PROCESS_LABELS[c]}
        for c in LINE_SIDE_OWNERS
    ]
    return {"bins": bins, "items": items}


@router.get("/material-inbounds")
def api_material_inbounds(
    so_no: str = Query(""),
    q: str = Query(""),
    source: str = Query(""),
    customer_id: str = Query(""),
    limit: int = Query(300, ge=1, le=1000),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """物料入库汇合。手工/导入单审核通过后才计入库存。按客户码过滤。"""
    data = list_material_inbounds(
        db, so_no=so_no, q=q, source=source, customer_id=customer_id, limit=limit
    )
    data["can_approve"] = bool(principal.can_approve_inbound)
    data["can_edit_owner"] = principal.role in ("admin", "pmc", "warehouse")
    return data


@router.get("/material-labels")
def api_material_labels(
    record_ids: str = Query("", description="逗号分隔的入库行 id"),
    receipt_no: str = Query("", description="单据号，打印本单全部已审核行"),
    include_pending: bool = Query(False, description="含未审核行（预览用）"),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """物料标签数据：50×30mm，含条码/二维码图。默认仅已审核行。"""
    from material_inbound_service import build_material_labels

    ids: list[int] = []
    for part in (record_ids or "").split(","):
        part = part.strip()
        if part.isdigit():
            ids.append(int(part))
    return build_material_labels(
        db,
        record_ids=ids or None,
        receipt_no=receipt_no,
        approved_only=not include_pending,
    )


class MaterialLabelCpclIn(BaseModel):
    customer_id: str = ""
    material_code: str
    material_name: str = ""
    spec: str = ""
    qty: float = 1
    lot_no: str = ""
    copies: int = 1


@router.post("/material-labels/cpcl")
def api_material_label_cpcl(
    body: MaterialLabelCpclIn,
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """芝柯 CC3：生成 50×30mm 物料标签 CPCL（GBK base64），供 PDA 蓝牙打印。"""
    from material_inbound_service import build_material_label_cpcl

    code = (body.material_code or "").strip()
    if not code:
        raise HTTPException(status_code=400, detail="物料编码不能为空")
    return build_material_label_cpcl(
        customer_id=body.customer_id or "",
        material_code=code,
        material_name=body.material_name or "",
        spec=body.spec or "",
        qty=float(body.qty or 0),
        lot_no=body.lot_no or "",
        copies=int(body.copies or 1),
    )


@router.get("/material-labels/preview.png")
def api_material_label_preview_png(
    customer_id: str = Query(""),
    material_code: str = Query(...),
    material_name: str = Query(""),
    spec: str = Query(""),
    qty: float = Query(1),
    lot_no: str = Query(""),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """浏览器可直接打开查看标签效果（PNG，不依赖打印机）。"""
    from fastapi.responses import Response
    from material_inbound_service import build_material_label_preview_png

    code = (material_code or "").strip()
    if not code:
        raise HTTPException(status_code=400, detail="物料编码不能为空")
    png = build_material_label_preview_png(
        customer_id=customer_id or "",
        material_code=code,
        material_name=material_name or "",
        spec=spec or "",
        qty=float(qty or 0),
        lot_no=lot_no or "",
    )
    return Response(content=png, media_type="image/png")


@router.post("/material-inbounds/{receipt_no}/approve")
def api_approve_material_inbound(
    receipt_no: str,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, "stock-inbound", "audit")
    if not principal.can_approve_inbound:
        raise HTTPException(status_code=403, detail="没有入库审核权限（管理员或 PMC 可审核）")
    try:
        result = approve_inbound_receipt(db, receipt_no, principal.display_name or principal.username)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    return result


class InboundApproveBatchIn(BaseModel):
    receipt_nos: list[str] = []


@router.post("/material-inbounds/approve-batch")
def api_approve_material_inbound_batch(
    body: InboundApproveBatchIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """勾选多张入库单一键批量审核。"""
    deny_unless_action(principal, "stock-inbound", "audit")
    if not principal.can_approve_inbound:
        raise HTTPException(status_code=403, detail="没有入库审核权限（管理员或 PMC 可审核）")
    try:
        # 逐单已在 service 内 commit/rollback，此处不再二次 commit
        return approve_inbound_receipts_batch(
            db,
            body.receipt_nos or [],
            principal.display_name or principal.username,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class OwnerChangeIn(BaseModel):
    customer_id: str = ""


class OwnerBatchIn(BaseModel):
    customer_id: str = ""
    record_ids: list[int] = []


class InboundLineEdit(BaseModel):
    record_id: int
    customer_id: str = ""
    material_code: str = ""
    material_name: str = ""
    qty: float = 0


class InboundLinesEdit(BaseModel):
    lines: list[InboundLineEdit] = []


class DeleteInboundIn(BaseModel):
    record_ids: list[int] = []


@router.post("/material-inbounds/lines")
def api_update_material_inbound_lines(
    body: InboundLinesEdit,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, "stock-inbound", "edit")
    if principal.role not in ("admin", "pmc", "warehouse"):
        raise HTTPException(status_code=403, detail="没有修改入库单的权限")
    try:
        dumped = [ln.model_dump() if hasattr(ln, "model_dump") else ln.dict() for ln in body.lines]
        result = update_inbound_lines(db, dumped, principal.display_name or principal.username)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    return result


@router.post("/material-inbounds/owner-batch")
def api_change_material_inbound_owner_batch(
    body: OwnerBatchIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    if principal.role not in ("admin", "pmc", "warehouse"):
        raise HTTPException(status_code=403, detail="没有修改货主的权限")
    try:
        result = change_inbound_lines_owner(
            db,
            body.record_ids,
            body.customer_id,
            principal.display_name or principal.username,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    return result


@router.post("/material-inbounds/delete")
def api_delete_material_inbounds(
    body: DeleteInboundIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, "stock-inbound", "delete")
    if principal.role not in ("admin", "pmc", "warehouse"):
        raise HTTPException(status_code=403, detail="没有删除入库行的权限")
    try:
        result = delete_inbound_lines(db, body.record_ids, principal.display_name or principal.username)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    return result


@router.post("/material-inbounds/{receipt_no}/reverse")
def api_reverse_material_inbound(
    receipt_no: str,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, "stock-inbound", "unaudit")
    if not principal.can_approve_inbound:
        raise HTTPException(status_code=403, detail="没有反审核权限（管理员或 PMC）")
    try:
        result = reverse_inbound_receipt(db, receipt_no, principal.display_name or principal.username)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    return result


@router.post("/material-inbounds/{receipt_no}/owner")
def api_change_material_inbound_owner(
    receipt_no: str,
    body: OwnerChangeIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    if principal.role not in ("admin", "pmc", "warehouse"):
        raise HTTPException(status_code=403, detail="没有修改货主的权限")
    try:
        result = change_inbound_owner(
            db,
            receipt_no,
            body.customer_id,
            principal.display_name or principal.username,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    return result


_OWNER_LABELS = {
    "internal": "自购(internal)",
}


@router.get("/owner-balances")
def api_owner_balances(
    q: str = Query("", description="料号/品名/规格/货主"),
    owner: str = Query("", description="货主精确匹配，如 internal / kgw / 客户码"),
    has_qty: bool = Query(True, description="仅显示有结存"),
    limit: int = Query(500, ge=1, le=2000),
    db: Session = Depends(get_db),
):
    """库存结存：料号 × 货主（customer_id）。不含线边仓。"""
    from sqlalchemy import or_

    from master_data_service import exclude_line_side_stock_sql

    qq = (q or "").strip()
    own = (owner or "").strip()
    query = db.query(WarehouseMaterial).filter(exclude_line_side_stock_sql(WarehouseMaterial.customer_id))
    if own:
        owners = _expand_owner_filter(own)
        if len(owners) == 1:
            query = query.filter(WarehouseMaterial.customer_id == owners[0])
        else:
            query = query.filter(WarehouseMaterial.customer_id.in_(owners))
    if qq:
        like = f"%{qq}%"
        query = query.filter(
            or_(
                WarehouseMaterial.material_code.ilike(like),
                WarehouseMaterial.material_name.ilike(like),
                WarehouseMaterial.spec.ilike(like),
                WarehouseMaterial.customer_id.ilike(like),
                WarehouseMaterial.customer_name.ilike(like),
            )
        )
    if has_qty:
        query = query.filter(WarehouseMaterial.qty != 0)
    rows = (
        query.order_by(WarehouseMaterial.material_code, WarehouseMaterial.customer_id)
        .limit(limit)
        .all()
    )
    items = []
    for row in rows:
        cid = (row.customer_id or "").strip() or "—"
        label = _OWNER_LABELS.get(cid)
        if not label:
            name = (row.customer_name or "").strip()
            label = f"{name}({cid})" if name and name != cid else cid
        qty = float(row.qty or 0)
        locked = float(row.locked_qty or 0)
        items.append(
            {
                "id": row.id,
                "material_code": row.material_code,
                "material_name": row.material_name or "",
                "spec": row.spec or "",
                "unit": row.unit or "PCS",
                "owner": cid,
                "owner_label": label,
                "customer_name": row.customer_name or "",
                "qty": qty,
                "locked_qty": locked,
                "available_qty": round(qty - locked, 4),
                "updated_at": row.updated_at.isoformat() if row.updated_at else "",
            }
        )
    owners = sorted({it["owner"] for it in items})
    return {
        "items": items,
        "total": len(items),
        "owners": owners,
        "truncated": True,
    }


@router.get("/customers")
def warehouse_customers(db: Session = Depends(get_db)):
    """仓库客户下拉：id=客户码（入库/筛选用），name=客户名称（界面展示，可模糊搜）。"""
    from config import get_engineering_customers
    from master_data_service import is_line_side_owner
    from models import SrmOrder
    from planning_service import resolve_stock_owner_code

    codes: set[str] = set()
    name_by_code: dict[str, str] = {}

    def _remember(code: str, name: str = "") -> None:
        c = (code or "").strip()
        if not c or c.lower() in ("internal", "kgw"):
            return
        codes.add(c)
        n = (name or "").strip()
        if n and n.upper() != c.upper() and (not name_by_code.get(c) or name_by_code[c] == c):
            name_by_code[c] = n

    for c in get_engineering_customers():
        code = resolve_stock_owner_code(c.get("customer_id") or c.get("name") or "")
        if code:
            _remember(code, str(c.get("name") or ""))

    for row in db.query(WarehouseMaterial.customer_id).distinct():
        raw = row[0] or ""
        if is_line_side_owner(raw):
            continue
        code = resolve_stock_owner_code(raw)
        if code:
            _remember(code)

    for customer in load_config().get("customers", []):
        code = resolve_stock_owner_code(customer.get("id") or "")
        if code:
            _remember(code, str(customer.get("name") or ""))

    for row in db.query(ErpCustomer).filter(ErpCustomer.is_active.is_(True)).all():
        code = resolve_stock_owner_code(row.code or "")
        if code:
            _remember(code, (row.name or "").strip())

    for (raw,) in db.query(ErpSalesOrder.customer_code).distinct():
        code = resolve_stock_owner_code(raw or "")
        if code:
            _remember(code)

    # 包装订单上的客户名优先补齐（PCBA半成品仓 / 整机成品仓常用）
    for cid, cname in (
        db.query(SrmOrder.customer_id, SrmOrder.customer_name).distinct().all()
    ):
        code = resolve_stock_owner_code(cid or "")
        if code:
            _remember(code, (cname or "").strip())

    out = []
    for cid in sorted(codes):
        label = (name_by_code.get(cid) or "").strip() or cid
        out.append({"id": cid, "name": label, "code": cid})
    # 按名称排序，便于按客户名找
    out.sort(key=lambda x: (str(x.get("name") or "").lower(), str(x.get("id") or "")))
    return out


_OPEN_ORDER_STATUS_LABELS = {
    "ready": "齐套",
    "partial": "部分",
    "shortage": "缺料",
    "unbound": "未绑 BOM",
    "unknown": "未知",
}


@router.get("/open-orders", response_model=list[WarehouseOpenOrderOut])
def list_open_orders(
    customer_id: str = Query(..., min_length=1, description="客户 ID"),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """物料明细：按客户列出在制订单 + 齐料摘要（读订单已存状态，不现场重算）。"""
    from customer_kitting import CUSTOMER_KIT_LABELS, compute_customer_kit_status
    from engineering_service import list_bom_order_catalog
    from models import SrmOrder

    catalog = list_bom_order_catalog(db, customer_id=customer_id.strip(), keyword="")
    line_keys = [str(r.get("line_key") or "").strip() for r in catalog if r.get("line_key")]
    order_map: dict[str, SrmOrder] = {}
    if line_keys:
        for row in db.query(SrmOrder).filter(SrmOrder.line_key.in_(line_keys)).all():
            order_map[row.line_key] = row

    out: list[WarehouseOpenOrderOut] = []
    for r in catalog:
        bom_status = r.get("bom_status") or "pending"
        order = order_map.get(str(r.get("line_key") or "").strip())
        order_qty = float(r.get("order_qty") or 0)
        if bom_status != "imported" or not r.get("id"):
            material_status = "unbound"
        else:
            material_status = (order.material_status if order else None) or "unknown"
        kit_status = compute_customer_kit_status(
            order.collected_sets_qty if order else None,
            order_qty,
            r.get("customer_id") or customer_id,
            material_status if material_status != "unbound" else None,
            delivery_qty=getattr(order, "delivery_qty", None) if order else None,
            un_delivery_qty=getattr(order, "un_delivery_qty", None) if order else None,
            receive_qty=getattr(order, "receive_qty", None) if order else None,
            is_completed=bool(getattr(order, "is_completed", False)) if order else False,
        )
        out.append(
            WarehouseOpenOrderOut(
                line_key=str(r.get("line_key") or ""),
                purchase_no=str(r.get("purchase_no") or ""),
                model_code=str(r.get("model_code") or ""),
                model_name=r.get("model_name"),
                customer_id=str(r.get("customer_id") or customer_id),
                customer_name=str(r.get("customer_name") or ""),
                order_qty=order_qty,
                bom_model_id=int(r["id"]) if r.get("id") else None,
                bom_status=bom_status,
                line_count=int(r.get("line_count") or 0),
                material_status=material_status,
                material_status_label=_OPEN_ORDER_STATUS_LABELS.get(material_status, material_status or "—"),
                customer_kit_status=kit_status,
                customer_kit_status_label=CUSTOMER_KIT_LABELS.get(kit_status, "—"),
            )
        )
    # 缺料/部分优先，便于仓管先看
    rank = {"shortage": 0, "partial": 1, "unknown": 2, "unbound": 3, "ready": 4}
    out.sort(key=lambda x: (rank.get(x.material_status, 9), x.purchase_no, x.model_code))
    return out


@router.get("/finished-goods", response_model=list[FinishedGoodsRowOut])
def finished_goods_list(
    customer_id: str = "",
    keyword: str = "",
    include_completed: bool = Query(False),
    only_with_inbound: bool = Query(False),
    category: str = Query("", description="board=PCBA库存 / finished=成品库存；空=不限"),
    ship_plan_id: int = Query(0, description="按 PMC 发货计划过滤（已确认）"),
    pack_today: bool = Query(
        False, description="True=按已确认发货计划展示包装任务（订单/计划/已包装/待完成）"
    ),
    plan_date: str = Query("", description="发货计划日期 YYYY-MM-DD；空=今天"),
    limit: int = Query(2000, ge=1, le=5000),
    db: Session = Depends(get_db),
):
    """PCBA/成品库存列表（查询展示）：客户/订单/机型/订单量/客户收货/入库/结存。"""
    from finished_goods_service import list_finished_goods

    try:
        rows = list_finished_goods(
            db,
            customer_id=customer_id,
            keyword=keyword,
            include_completed=include_completed,
            only_with_inbound=only_with_inbound,
            category=category,
            ship_plan_id=ship_plan_id,
            pack_today=pack_today,
            plan_date=plan_date,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return [FinishedGoodsRowOut(**row) for row in rows]


@router.get("/materials")
def list_materials(
    customer_id: Optional[str] = None,
    keyword: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    limit: int = Query(0, ge=0, le=100, description="兼容旧参：>0 时等同 page_size，且只取第 1 页"),
    db: Session = Depends(get_db),
):
    from engineering_service import compute_kitting, find_bom_models_by_code, normalize_code as eng_norm

    size = limit if limit > 0 else page_size
    size = max(1, min(int(size), 100))
    page_n = 1 if limit > 0 else max(1, int(page or 1))

    from master_data_service import exclude_line_side_stock_sql

    q = db.query(WarehouseMaterial).order_by(WarehouseMaterial.customer_name, WarehouseMaterial.material_code)
    # 仓库库存不含线边仓（线边属各部门）
    q = q.filter(exclude_line_side_stock_sql(WarehouseMaterial.customer_id))
    if customer_id:
        owners = _expand_owner_filter(customer_id)
        if len(owners) == 1:
            q = q.filter(WarehouseMaterial.customer_id == owners[0])
        elif owners:
            q = q.filter(WarehouseMaterial.customer_id.in_(owners))
        else:
            q = q.filter(WarehouseMaterial.customer_id == customer_id)
    kw = (keyword or "").strip()
    if kw:
        like = f"%{kw}%"
        q = q.filter(
            (WarehouseMaterial.material_code.like(like))
            | (WarehouseMaterial.material_name.like(like))
            | (WarehouseMaterial.spec.like(like))
        )

    # 料号未命中时，若关键字是机型号：优先按「已确认 BOM 的在制订单」展开（排除旧机型级共用）
    # 机型展开不分页（BOM 行通常有限），走原逻辑后截断到 size
    bom_mode = False
    rows: list[WarehouseMaterial] = []
    total = 0
    if kw:
        probe = q.limit(1).all()
        if not probe:
            from engineering_service import list_bom_order_catalog

            needle = eng_norm(kw)
            order_rows = [
                r
                for r in list_bom_order_catalog(db, customer_id=customer_id or "", keyword=kw)
                if eng_norm(r.get("model_code")) == needle and r.get("id") and r.get("bom_status") == "imported"
            ]
            pick_id = order_rows[0]["id"] if len(order_rows) == 1 else None
            if pick_id is None and not order_rows:
                matches = find_bom_models_by_code(db, kw, customer_id or None)
                exact = [
                    m
                    for m in matches
                    if eng_norm(m.model_code) == needle and (m.purchase_no or "").strip()
                ]
                if len(exact) == 1:
                    pick_id = exact[0].id
            if pick_id is not None:
                try:
                    kit = compute_kitting(db, int(pick_id), 1.0)
                except ValueError:
                    kit = None
                if kit:
                    from models import BomModel as _Bom

                    bom_row = db.query(_Bom).filter(_Bom.id == pick_id).first()
                    cid = (bom_row.customer_id if bom_row else "") or kit.get("customer_id") or ""
                    stock_map = _customer_stock_map(db, cid)
                    seen: set[int] = set()
                    bom_rows: list[WarehouseMaterial] = []
                    for line in kit.get("lines") or []:
                        code = eng_norm(line.get("material_code"))
                        primary = eng_norm(line.get("stock_primary_code") or line.get("material_code"))
                        mat = stock_map.get(code) or stock_map.get(primary)
                        if mat and mat.id not in seen:
                            seen.add(mat.id)
                            bom_rows.append(mat)
                    bom_mode = True
                    total = len(bom_rows)
                    start = (page_n - 1) * size
                    rows = bom_rows[start : start + size]

    if not bom_mode:
        total = int(q.count())
        rows = q.offset((page_n - 1) * size).limit(size).all()

    ids = [row.id for row in rows]
    last_map = _latest_inbound_map(db, ids)
    last_op_map = _latest_ledger_map(db, ids)

    # Sprint-4：仅当前页料号+替代料+货主别名，禁止按客户拉全仓
    stock_maps = _stock_maps_for_page_rows(db, rows)

    # 预热替代料缓存，避免每行重复打开 Session 查库
    from substitution_service import _ensure_loaded

    for cid in {row.customer_id for row in rows}:
        try:
            _ensure_loaded(cid or "")
        except Exception:
            pass
    items = [
        _material_out(row, last_map.get(row.id), stock_maps.get(row.customer_id), last_op_map.get(row.id))
        for row in rows
    ]
    # 兼容旧前端：仍返回数组；带分页元数据时用包装（Accept 可选）
    # 默认返回包装，前端同步升级；若只要数组可传 legacy=1 —— 为简单起见统一包装
    return {
        "items": items,
        "total": total,
        "page": page_n,
        "page_size": size,
    }


@router.get("/materials/by-model", response_model=WarehouseModelMaterialsOut)
def list_materials_by_model(
    model_code: Optional[str] = Query(None, description="机型号；已传 bom_model_id 时可省略"),
    order_qty: float = Query(1, ge=0, description="按套数换算需求量；选中订单后可用订单数量"),
    customer_id: Optional[str] = None,
    bom_model_id: Optional[int] = Query(None, ge=1),
    purchase_no: Optional[str] = Query(None, description="采购订单号，优先按订单确认的 BOM"),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """按机型/在制订单展开 BOM 用料。同机型多订单时按订单号区分，不共用机型级 BOM。"""
    from engineering_service import compute_kitting, list_bom_order_catalog, normalize_code as eng_norm
    from models import BomModel

    def _out_from_bom(bom_id: int, qty: float, purchase: str = "") -> WarehouseModelMaterialsOut:
        try:
            kit = compute_kitting(db, bom_id, qty)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        out = _kit_to_warehouse_model_out(db, kit)
        bom = db.query(BomModel).filter(BomModel.id == bom_id).first()
        out.purchase_no = (purchase or (bom.purchase_no if bom else "") or "") or None
        return out

    if bom_model_id:
        bom = db.query(BomModel).filter(BomModel.id == bom_model_id).first()
        pn = (purchase_no or (bom.purchase_no if bom else "") or "").strip()
        return _out_from_bom(bom_model_id, order_qty, pn)

    code = (model_code or "").strip()
    if not code:
        raise HTTPException(status_code=400, detail="请提供机型号或 bom_model_id")

    needle = eng_norm(code)
    pn_filter = (purchase_no or "").strip()

    order_rows = [
        r
        for r in list_bom_order_catalog(db, customer_id=customer_id or "", keyword=code)
        if eng_norm(r.get("model_code")) == needle
    ]
    if pn_filter:
        order_rows = [r for r in order_rows if (r.get("purchase_no") or "").strip() == pn_filter]

    imported = [r for r in order_rows if r.get("id") and r.get("bom_status") == "imported"]
    pending = [r for r in order_rows if r.get("bom_status") != "imported"]

    def _cand(r: dict) -> WarehouseBomModelCandidateOut:
        return WarehouseBomModelCandidateOut(
            id=int(r["id"] or 0),
            model_code=r.get("model_code") or "",
            model_name=r.get("model_name"),
            customer_id=r.get("customer_id") or "",
            customer_name=r.get("customer_name") or "",
            line_count=int(r.get("line_count") or 0),
            purchase_no=r.get("purchase_no") or "",
            order_qty=float(r.get("order_qty") or 0),
            bom_status=r.get("bom_status") or "pending",
        )

    # 仅 1 个在制且已确认 → 直接展开，并带上候选订单便于看清订单号
    if len(order_rows) == 1 and imported:
        row = imported[0]
        out = _out_from_bom(int(row["id"]), order_qty, row.get("purchase_no") or "")
        out.candidates = [_cand(r) for r in order_rows]
        return out

    if order_rows:
        all_cands = [_cand(r) for r in order_rows]
        msg = (
            f"机型「{code}」共 {len(order_rows)} 个在制订单"
            f"（已确认 BOM {len(imported)} / 待导入 {len(pending)}），请按订单号选择"
        )
        if not imported:
            msg = (
                f"机型「{code}」有 {len(pending)} 个在制订单，均尚未确认 BOM，"
                f"请先到工程管理按订单导入后再查用料"
            )
        return WarehouseModelMaterialsOut(
            matched=False,
            order_qty=order_qty,
            message=msg,
            candidates=all_cands,
        )

    return WarehouseModelMaterialsOut(
        matched=False,
        order_qty=order_qty,
        message=f"未找到机型「{code}」对应的在制订单",
    )


def _kit_to_warehouse_model_out(db: Session, kit: dict) -> WarehouseModelMaterialsOut:
    from engineering_service import normalize_code as eng_norm
    from models import BomModel

    cid = kit.get("customer_id") or ""
    stock_map = _customer_stock_map(db, cid) if cid else {}
    lines: list[WarehouseModelMaterialLineOut] = []
    for line in kit.get("lines") or []:
        code = eng_norm(line.get("material_code"))
        primary = eng_norm(line.get("stock_primary_code") or line.get("material_code"))
        mat = stock_map.get(code) or stock_map.get(primary)
        lines.append(
            WarehouseModelMaterialLineOut(
                material_id=mat.id if mat else None,
                material_code=line.get("material_code") or "",
                material_name=line.get("material_name"),
                spec=line.get("spec"),
                unit=line.get("unit") or "PCS",
                qty_per=float(line.get("qty_per") or 0),
                position=line.get("position"),
                required_qty=float(line.get("required_qty") or 0),
                stock_qty=float(line.get("stock_qty") or 0),
                available_qty=float(line.get("available_qty") or 0),
                shortage_qty=float(line.get("shortage_qty") or 0),
                status=str(line.get("status") or "unknown"),
                substitute_codes=list(line.get("substitute_codes") or []),
                excel_count_qty=line.get("excel_count_qty"),
                excel_in_qty=line.get("excel_in_qty"),
                excel_demand_qty=line.get("excel_demand_qty"),
                stock_primary_code=str(line.get("stock_primary_code") or ""),
            )
        )
    purchase_no = None
    bom_id = kit.get("bom_model_id")
    if bom_id:
        bom = db.query(BomModel).filter(BomModel.id == bom_id).first()
        if bom:
            purchase_no = (bom.purchase_no or "") or None
    return WarehouseModelMaterialsOut(
        matched=True,
        bom_model_id=kit.get("bom_model_id"),
        model_code=kit.get("model_code"),
        model_name=kit.get("model_name"),
        customer_id=kit.get("customer_id"),
        customer_name=kit.get("customer_name"),
        purchase_no=purchase_no,
        order_qty=float(kit.get("order_qty") or 1),
        material_status=str(kit.get("material_status") or "unknown"),
        ready_count=int(kit.get("ready_count") or 0),
        partial_count=int(kit.get("partial_count") or 0),
        shortage_count=int(kit.get("shortage_count") or 0),
        total_lines=int(kit.get("total_lines") or len(lines)),
        message=None,
        lines=lines,
    )


@router.get("/materials/{material_id}/detail", response_model=WarehouseMaterialDetailOut)
def get_material_detail_api(
    material_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_warehouse(principal)
    row = get_material(db, material_id)
    stock_map = _customer_stock_map(db, row.customer_id)
    last_map = _latest_inbound_map(db, [row.id])
    last_op_map = _latest_ledger_map(db, [row.id])
    detail = get_material_detail(db, material_id)
    detail["material"] = _material_out(row, last_map.get(row.id), stock_map, last_op_map.get(row.id))
    return detail


@router.post("/materials/ensure", response_model=WarehouseMaterialOut)
def ensure_warehouse_material(
    payload: WarehouseMaterialEnsureIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """BOM 用料点开：若无库存账则建零库存档案，便于查看明细/来料。不影响产线扫码。"""
    _require_warehouse(principal)
    from warehouse_batch import _resolve_or_create_material

    mat, created = _resolve_or_create_material(
        db,
        payload.customer_id,
        payload.material_code,
        material_name=payload.material_name or "",
        spec=payload.spec or "",
        unit=payload.unit or "PCS",
    )
    if created:
        mat.remark = "BOM点开自动建档"
    db.commit()
    db.refresh(mat)
    stock_map = _customer_stock_map(db, mat.customer_id)
    return _material_out(mat, None, stock_map, None)

@router.get("/stock-ins", response_model=list[StockInRecordOut])
def list_stock_ins(
    customer_id: Optional[str] = None,
    material_id: Optional[int] = None,
    material_code: Optional[str] = None,
    source: Optional[str] = None,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    if not principal.is_warehouse and not principal.is_dept:
        raise HTTPException(status_code=403, detail="无权限")
    q = db.query(StockInRecord).order_by(StockInRecord.created_at.desc())
    if customer_id:
        q = q.filter(StockInRecord.customer_id == customer_id)
    if material_id:
        q = q.filter(StockInRecord.material_id == material_id)
    if material_code:
        q = q.filter(StockInRecord.material_code == material_code.strip())
    if source:
        q = q.filter(StockInRecord.source == source.strip())
    return [_stock_in_out(row) for row in q.limit(300).all()]


@router.post("/stock-in")
def api_stock_in(
    payload: StockInIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_warehouse(principal)
    deny_unless_action(principal, "stock-inbound", "add")
    stock_in(
        db,
        payload.material_id,
        payload.qty,
        principal.display_name or principal.username,
        payload.remark,
    )
    db.commit()
    return {"message": "来料入账成功"}


@router.post("/issues", response_model=StockIssueOut)
def api_create_issue(
    payload: StockIssueIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_warehouse(principal)
    deny_unless_action(principal, "scan-wh-issue", "add", "edit")
    issue = create_issue(
        db,
        payload.material_id,
        payload.qty,
        payload.department,
        principal.display_name or principal.username,
        payload.remark,
    )
    db.commit()
    db.refresh(issue)
    return issue


@router.get("/issues", response_model=list[StockIssueOut])
def list_issues(
    status: Optional[str] = None,
    department: Optional[str] = None,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    q = db.query(StockIssue).order_by(StockIssue.created_at.desc())
    if principal.is_dept:
        q = q.filter(StockIssue.department == principal.department)
    elif department:
        q = q.filter(StockIssue.department == department.strip().lower())
    if status:
        q = q.filter(StockIssue.status == status)
    return q.limit(200).all()


@router.post("/issues/{issue_id}/confirm", response_model=StockIssueOut)
def api_confirm_issue(
    issue_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    if not principal.is_warehouse and not principal.is_dept:
        raise HTTPException(status_code=403, detail="无权限")
    issue = confirm_issue(db, issue_id, principal)
    db.commit()
    db.refresh(issue)
    return issue


@router.post("/issues/{issue_id}/reject", response_model=StockIssueOut)
def api_reject_issue(
    issue_id: int,
    remark: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    if not principal.is_warehouse and not principal.is_dept:
        raise HTTPException(status_code=403, detail="无权限")
    issue = reject_issue(db, issue_id, principal, remark)
    db.commit()
    db.refresh(issue)
    return issue


@router.post("/issues/{issue_id}/reverse", response_model=StockIssueOut)
def api_reverse_issue(
    issue_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    if not principal.is_warehouse and not principal.is_dept:
        raise HTTPException(status_code=403, detail="无权限")
    issue = reverse_issue(db, issue_id, principal)
    db.commit()
    db.refresh(issue)
    return issue


@router.post("/returns", response_model=StockReturnOut)
def api_create_return(
    payload: StockReturnIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    if not principal.is_dept:
        raise HTTPException(status_code=403, detail="仅部门账号可申请退料")
    row = create_return(
        db,
        payload.material_id,
        payload.qty,
        principal.department or "",
        principal.display_name or principal.username,
        payload.remark,
    )
    db.commit()
    db.refresh(row)
    return row


@router.get("/returns", response_model=list[StockReturnOut])
def list_returns(
    status: Optional[str] = None,
    department: Optional[str] = None,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    q = db.query(StockReturn).order_by(StockReturn.created_at.desc())
    if principal.is_dept:
        q = q.filter(StockReturn.department == principal.department)
    elif department:
        q = q.filter(StockReturn.department == department.strip().lower())
    if status:
        q = q.filter(StockReturn.status == status)
    return q.limit(200).all()


@router.post("/returns/{return_id}/confirm", response_model=StockReturnOut)
def api_confirm_return(
    return_id: int,
    remark: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_warehouse(principal)
    row = confirm_return(db, return_id, principal.display_name or principal.username, remark)
    db.commit()
    db.refresh(row)
    return row


@router.post("/returns/{return_id}/reject", response_model=StockReturnOut)
def api_reject_return(
    return_id: int,
    remark: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_warehouse(principal)
    row = reject_return(db, return_id, principal.display_name or principal.username, remark)
    db.commit()
    db.refresh(row)
    return row


@router.post("/returns/{return_id}/reverse", response_model=StockReturnOut)
def api_reverse_return(
    return_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_warehouse(principal)
    row = reverse_return(db, return_id, principal.display_name or principal.username)
    db.commit()
    db.refresh(row)
    return row
    return row


@router.get("/ledger", response_model=list[StockLedgerOut])
def list_ledger(
    customer_id: Optional[str] = None,
    material_code: Optional[str] = None,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_warehouse(principal)
    q = db.query(StockLedger).order_by(StockLedger.created_at.desc())
    if customer_id:
        q = q.filter(StockLedger.customer_id == customer_id)
    if material_code:
        q = q.filter(StockLedger.material_code == material_code)
    return q.limit(300).all()


@router.get("/movements", response_model=list[WarehouseMovementOut])
def list_movements(
    customer_id: Optional[str] = None,
    order_no: Optional[str] = None,
    product_model: Optional[str] = None,
    movement_type: Optional[str] = None,
    material_id: Optional[int] = None,
    material_code: Optional[str] = None,
    keyword: Optional[str] = None,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_warehouse(principal)
    q = db.query(WarehouseMovement).order_by(
        WarehouseMovement.doc_date.desc(),
        WarehouseMovement.id.desc(),
    )
    if customer_id:
        q = q.filter(WarehouseMovement.customer_id == customer_id)
    if order_no:
        q = q.filter(WarehouseMovement.order_no.contains(order_no.strip()))
    if product_model:
        q = q.filter(WarehouseMovement.product_model.contains(product_model.strip()))
    if movement_type:
        q = q.filter(WarehouseMovement.movement_type == movement_type.strip())
    if material_id:
        mat = get_material(db, material_id)
        q = q.filter(
            WarehouseMovement.customer_id == mat.customer_id,
            WarehouseMovement.material_code == mat.material_code,
        )
    elif material_code:
        q = q.filter(WarehouseMovement.material_code.contains(material_code.strip()))
    if keyword:
        kw = keyword.strip()
        q = q.filter(
            (WarehouseMovement.material_code.contains(kw))
            | (WarehouseMovement.material_name.contains(kw))
            | (WarehouseMovement.order_no.contains(kw))
            | (WarehouseMovement.product_model.contains(kw))
        )
    rows = q.limit(500).all()
    return [
        WarehouseMovementOut(
            id=row.id,
            customer_id=row.customer_id,
            customer_name=row.customer_name,
            movement_type=row.movement_type,
            movement_type_name=MOVEMENT_LABELS.get(row.movement_type, row.movement_type),
            material_code=row.material_code,
            material_name=row.material_name,
            spec=row.spec,
            unit=row.unit or "PCS",
            qty=row.qty,
            qty_delta=row.qty_delta,
            order_no=row.order_no or "",
            product_model=row.product_model or "",
            order_qty=row.order_qty,
            process=row.process,
            doc_date=row.doc_date or "",
            ref_no=row.ref_no or "",
            source=row.source,
            operator=row.operator,
            remark=row.remark,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.get("/operation-types")
def list_operation_types(
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_warehouse(principal)
    return [{"type": k, "label": v} for k, v in MOVEMENT_LABELS.items()]


@router.get("/snapshots", response_model=list[WorkbookSnapshotOut])
def list_workbook_snapshots(
    customer_id: Optional[str] = None,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_warehouse(principal)
    q = db.query(WarehouseWorkbookSnapshot).order_by(WarehouseWorkbookSnapshot.synced_at.desc())
    if customer_id:
        q = q.filter(WarehouseWorkbookSnapshot.customer_id == customer_id)
    rows = q.limit(50).all()
    result = []
    for row in rows:
        try:
            names = json.loads(row.sheet_names or "[]")
        except json.JSONDecodeError:
            names = []
        result.append(
            WorkbookSnapshotOut(
                id=row.id,
                customer_id=row.customer_id,
                customer_name=row.customer_name,
                source_file=row.source_file,
                file_name=row.file_name,
                sheet_count=row.sheet_count,
                sheet_names=names,
                synced_at=row.synced_at,
            )
        )
    return result


@router.get("/snapshots/{snapshot_id}/sheets", response_model=list[SheetSnapshotMetaOut])
def list_snapshot_sheets(
    snapshot_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_warehouse(principal)
    rows = (
        db.query(WarehouseSheetSnapshot)
        .filter(WarehouseSheetSnapshot.snapshot_id == snapshot_id)
        .order_by(WarehouseSheetSnapshot.id)
        .all()
    )
    return [
        SheetSnapshotMetaOut(
            id=r.id,
            snapshot_id=r.snapshot_id,
            sheet_name=r.sheet_name,
            row_count=r.row_count,
            col_count=r.col_count,
        )
        for r in rows
    ]


@router.get("/snapshots/{snapshot_id}/sheets/{sheet_name}/data", response_model=SheetSnapshotDataOut)
def get_snapshot_sheet_data(
    snapshot_id: int,
    sheet_name: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(300, ge=1, le=2000),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_warehouse(principal)
    row = (
        db.query(WarehouseSheetSnapshot)
        .filter(
            WarehouseSheetSnapshot.snapshot_id == snapshot_id,
            WarehouseSheetSnapshot.sheet_name == sheet_name,
        )
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="工作表不存在")
    try:
        grid = json.loads(row.data_json or "[]")
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=500, detail="工作表数据损坏") from exc
    return SheetSnapshotDataOut(
        id=row.id,
        snapshot_id=row.snapshot_id,
        sheet_name=row.sheet_name,
        row_count=row.row_count,
        col_count=row.col_count,
        offset=offset,
        limit=limit,
        rows=grid[offset : offset + limit],
    )


@router.post("/operations", response_model=WarehouseMovementOut)
def create_operation(
    body: WarehouseOperationIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_warehouse(principal)
    deny_unless_action(principal, "stock-inbound", "edit", "add")
    row = apply_movement(
        db,
        body.material_id,
        body.movement_type,
        body.qty,
        principal.display_name or principal.username,
        order_no=body.order_no or "",
        product_model=body.product_model or "",
        order_qty=body.order_qty,
        process=body.process,
        ref_no=body.ref_no or "",
        remark=body.remark or "",
        doc_date=body.doc_date,
        department=body.department,
        giver=body.giver or "",
        receiver=body.receiver or "",
    )
    db.commit()
    db.refresh(row)
    return _movement_out(row)


@router.post("/batch-inbound", response_model=BatchOperationResultOut)
def api_batch_inbound(
    body: BatchInboundIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_warehouse(principal)
    deny_unless_action(principal, "stock-inbound", "add")
    result = batch_inbound(
        db,
        body.customer_id.strip(),
        [item.model_dump() for item in body.items],
        principal.display_name or principal.username,
        ref_no=body.ref_no or "",
        remark=body.remark or "",
        giver=body.giver or "",
        receiver=body.receiver or "",
        so_id=body.so_id,
        entry=body.entry or "",
    )
    db.commit()
    return _batch_result_out(result)


@router.post("/batch-inbound/scan-resolve", response_model=BatchInboundScanOut)
def api_batch_inbound_scan(
    body: BatchInboundScanIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """选客户后扫码：解析料号/数量/条码号，库存归属该客户货主。"""
    from warehouse_inbound_scan import resolve_inbound_scan

    _require_warehouse(principal)
    data = resolve_inbound_scan(
        db,
        customer_id=body.customer_id.strip(),
        barcode=body.barcode,
        default_qty=body.default_qty,
        receipt_no=body.receipt_no or "",
    )
    return BatchInboundScanOut(**data)


@router.post("/batch-inbound/check-min-pack")
def api_check_min_pack(
    body: dict,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """绑定最小包装码前：检查是否已在其他入库单使用。"""
    from warehouse_inbound_scan import _pack_already_used

    _require_warehouse(principal)
    pack = str((body or {}).get("min_pack_no") or "").strip()
    if not pack:
        raise HTTPException(status_code=400, detail="最小包装码不能为空")
    receipt = str((body or {}).get("receipt_no") or "").strip()
    dup = _pack_already_used(db, pack, exclude_receipt=receipt)
    if dup:
        raise HTTPException(
            status_code=400,
            detail=f"最小包装码已在单据 {dup.receipt_no} 使用过（{dup.material_code}）",
        )
    return {"ok": True, "min_pack_no": pack}


@router.get("/material-profile")
def api_material_profile(
    code: str = "",
    customer_id: str = "",
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """按料号带出品名/规格：客户仓物料 → 库存产品 → BOM。"""
    from warehouse_inbound_scan import _profile_for_code

    _require_warehouse(principal)
    raw = (code or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail="物料编码不能为空")
    profile = _profile_for_code(db, (customer_id or "").strip(), raw)
    return {
        "material_code": profile["material_code"],
        "material_name": profile["material_name"],
        "spec": profile["spec"],
        "known_material": bool(profile["material_name"] or profile["spec"]),
        "match_hint": profile.get("match_hint") or "",
        "scanned_code": profile.get("scanned_code") or raw,
    }


@router.post("/batch-inbound/parse-excel", response_model=BatchInboundParseOut)
async def api_parse_inbound_excel(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_warehouse(principal)
    filename = (file.filename or "").lower()
    if not filename.endswith((".xlsx", ".xlsm")):
        raise HTTPException(status_code=400, detail="请上传 Excel 文件（.xlsx）")
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="文件为空")
    try:
        parsed = parse_inbound_excel(content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    fill_goods_profiles(db, parsed["items"])
    return BatchInboundParseOut(
        items=[BatchInboundLineIn(**item) for item in parsed["items"]],
        errors=parsed.get("errors") or [],
        parsed_count=parsed.get("parsed_count") or 0,
        header_row=parsed.get("header_row"),
    )


@router.get("/inbound-template")
def download_inbound_template(principal: AuthPrincipal = Depends(require_system_auth)):
    _require_warehouse(principal)
    wb = build_inbound_template_workbook()
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="inbound_template.xlsx"'},
    )


@router.get("/orders/{line_key}/issue-preview", response_model=OrderIssuePreviewOut)
def api_order_issue_preview(
    line_key: str,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_warehouse(principal)
    return get_order_issue_preview(db, line_key)


@router.get("/orders/{line_key}/issue-template")
def download_issue_template(
    line_key: str,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_warehouse(principal)
    preview = get_order_issue_preview(db, line_key)
    if not preview.get("lines"):
        raise HTTPException(status_code=400, detail=preview.get("message") or "无发料清单可导出")
    wb = build_issue_template_workbook(preview)
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    filename = issue_template_filename(preview)
    from urllib.parse import quote

    ascii_name = quote(filename)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{ascii_name}"},
    )


@router.post("/orders/{line_key}/batch-issue/parse-excel", response_model=BatchIssueParseOut)
async def api_parse_issue_excel(
    line_key: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_warehouse(principal)
    filename = (file.filename or "").lower()
    if not filename.endswith((".xlsx", ".xlsm")):
        raise HTTPException(status_code=400, detail="请上传 Excel 文件（.xlsx）")
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="文件为空")
    preview = get_order_issue_preview(db, line_key)
    try:
        parsed = parse_issue_excel(content, preview)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return BatchIssueParseOut(
        lines=[BatchIssueImportLineOut(**line) for line in parsed["lines"]],
        errors=parsed.get("errors") or [],
        parsed_count=parsed.get("parsed_count") or 0,
        header_row=parsed.get("header_row"),
    )


@router.post("/orders/{line_key}/batch-issue", response_model=BatchOperationResultOut)
def api_batch_issue(
    line_key: str,
    body: BatchIssueIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_warehouse(principal)
    result = batch_issue_order(
        db,
        line_key,
        [item.model_dump() for item in body.lines],
        principal.display_name or principal.username,
        ref_no=body.ref_no or "",
        remark=body.remark or "",
        skip_shortage=body.skip_shortage,
        giver=body.giver or "",
        receiver=body.receiver or "",
    )
    db.commit()
    return _batch_result_out(result)


@router.post("/sync-now")
def api_sync_now(
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_warehouse(principal)
    raise HTTPException(
        status_code=400,
        detail="已停用共享盘导入：仓库库存以系统录入为准（来料/发料/退料等）。如需历史参考请联系管理员。",
    )


@router.post("/import-excel", response_model=list[ExcelImportResult])
def api_import_excel(
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """兼容旧接口：已停用共享盘同步。"""
    _require_warehouse(principal)
    raise HTTPException(
        status_code=400,
        detail="已停用共享盘导入：仓库库存以系统录入为准（来料/发料/退料等）。如需历史参考请联系管理员。",
    )


@router.get("/import-logs", response_model=list[ExcelImportResult])
def import_logs(db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_system_auth)):
    _require_warehouse(principal)
    rows = db.query(ExcelImportLog).order_by(ExcelImportLog.created_at.desc()).limit(50).all()
    return [
        ExcelImportResult(
            source_file=r.source_file,
            customer_name=r.customer_name,
            rows_imported=r.rows_imported,
            rows_updated=r.rows_updated,
            status=r.status,
            message=r.message,
        )
        for r in rows
    ]


@router.get("/template")
def download_template(principal: AuthPrincipal = Depends(require_system_auth)):
    _require_warehouse(principal)
    wb = build_template_workbook()
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="_模板.xlsx"'},
    )


@router.get("/export-inventory")
def export_inventory(
    customer_id: Optional[str] = None,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_warehouse(principal)
    wb = export_inventory_workbook(db, customer_id)
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="库存导出.xlsx"'},
    )


@router.get("/dept/summary")
def dept_summary(db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_system_auth)):
    # 部门领料菜单已下线（计划书清理死入口）；接口保留 410 避免静默误用
    raise HTTPException(status_code=410, detail="部门领料模块已下线，请改用仓库管理相关功能")


@router.get("/material-progress")
def api_material_progress(
    keyword: str = Query(""),
    customer_id: str = Query(""),
    workorder_filter: str = Query("has", pattern="^(all|has|missing)$"),
    completed: str = Query("incomplete", pattern="^(all|incomplete|completed)$"),
    stuck: str = Query(
        "all",
        pattern="^(all|open|inbound|kit|lock|smt|dip|assy|mo|done)$",
        description="卡点：open=未齐备；或具体节点",
    ),
    beat: str = Query(
        "command",
        description="排序：command=跟指挥台节拍；today=仅今日有计划；released=按下达时间",
    ),
    so_id: Optional[int] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """仓库物料进度：入库→齐套→锁料→SMT/DIP/组装调拨（领用在订单进度）。默认跟指挥台节拍。"""
    _require_warehouse(principal)
    from material_progress_service import list_material_progress

    return list_material_progress(
        db,
        keyword=keyword,
        customer_id=customer_id,
        workorder_filter=workorder_filter,
        completed=completed,
        stuck=stuck,
        beat=beat,
        so_id=so_id,
        page=page,
        page_size=page_size,
    )


class MaterialProgressRecalcKitIn(BaseModel):
    so_ids: list[int] = []


@router.post("/material-progress/recalc-kit")
def api_material_progress_recalc_kit(
    body: MaterialProgressRecalcKitIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """按销售单重算已锁行齐套快照（入库后自愈 / 物料进度手工刷新）。不改占库。"""
    _require_warehouse(principal)
    deny_unless_action(principal, "stock-material-progress", "edit")
    from mc_kitting_lock import refresh_kit_locks_after_inbound

    so_ids = [int(x) for x in (body.so_ids or []) if int(x or 0) > 0]
    if not so_ids:
        from models import SoMaterialLock
        from sqlalchemy import or_

        so_ids = [
            int(r[0])
            for r in (
                db.query(SoMaterialLock.so_id)
                .filter(
                    SoMaterialLock.status == "posted",
                    or_(
                        SoMaterialLock.kit_shortage_count > 0,
                        SoMaterialLock.kit_status.in_(("partial", "shortage", "short")),
                    ),
                )
                .distinct()
                .limit(40)
                .all()
            )
            if r[0]
        ]
    try:
        kit = refresh_kit_locks_after_inbound(
            db,
            so_ids=so_ids,
            material_codes=[],
            operator=principal.display_name or principal.username or "物料进度",
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    return {"kit": kit}
