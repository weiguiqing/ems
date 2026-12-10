import json
import os
import re
from collections import Counter
from datetime import datetime

from timeutil import now_shanghai
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import quote

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from barcode_quality import purge_truncated_suffixes, validate_packing_barcode
from board_gate import _so_id_from_line_key, check_packing_gate
from laser_service import resolve_packing_line_by_laser
from models import OrderScan, Shipment, ShipmentBox, ShipmentSlip, SrmOrder

SCAN_LOG_DIR = Path(__file__).parent / "data" / "scans"
SCAN_STATUS_PENDING = "pending"
SCAN_STATUS_AWAITING = "awaiting_approve"  # 已点发货、待 dxgc/dxgc002/WGQ 确认
SCAN_STATUS_SHIPPED = "shipped"

BOX_STATUS_OPEN = "open"
BOX_STATUS_SEALED = "sealed"
BOX_STATUS_AWAITING = "awaiting"
BOX_STATUS_SHIPPED = "shipped"

SHIP_APPROVAL_PENDING = "pending"
SHIP_APPROVAL_APPROVED = "approved"

# 历史发货补录：合成条码前缀（不走 register_scan；勿用 legacy: 否则 get_scan_stats 不计）
BACKFILL_BARCODE_PREFIX = "__EMS_BF__"
BACKFILL_OPERATOR_PREFIX = "backfill:"
BACKFILL_REMARK_TAG = "【历史发货补录】"

COMPANY_NAME = "惠州市景立创科技有限公司"
COMPANY_ADDRESS = (
    "地址：惠州市惠阳区镇隆镇甘陂村地段(惠州市创祥投资运营有限公司厂区内)厂房A栋8楼"
)


def expand_box_qtys(total: int, boxes: int, per: int) -> list[int]:
    """按箱数×每箱展开本箱数量；最后一箱可少于每箱（尾数）。"""
    try:
        total_n = int(total or 0)
        boxes_n = int(boxes or 1)
        per_n = int(per or 1)
    except (TypeError, ValueError) as exc:
        raise ValueError("箱数 / 每箱数量无效") from exc
    if total_n <= 0:
        raise ValueError("发货数量须大于 0")
    if boxes_n < 1:
        raise ValueError("箱数须大于 0")
    if per_n < 1:
        raise ValueError("每箱数量须大于 0")
    if boxes_n * per_n < total_n:
        raise ValueError(
            f"箱数×每箱数量 {boxes_n}×{per_n}={boxes_n * per_n} 小于发货数 {total_n}"
        )
    if boxes_n > 1 and (boxes_n - 1) * per_n >= total_n:
        raise ValueError(
            f"箱数偏多：前 {boxes_n - 1} 箱按每箱 {per_n} 已能装完 {total_n}，请减少箱数"
        )
    out: list[int] = []
    remain = total_n
    for i in range(boxes_n):
        left = boxes_n - i
        q = remain if left == 1 else min(per_n, remain)
        if q <= 0:
            raise ValueError("装箱数量无效")
        out.append(q)
        remain -= q
    if remain != 0:
        raise ValueError("装箱数量与发货数不一致")
    return out


def expand_pack_specs(specs: list, remainder: int = 0) -> list[int]:
    """多种棉规格展开为每箱数量；尾数单独一箱。不改扫码入库。"""
    out: list[int] = []
    rows = specs if isinstance(specs, list) else []
    for i, spec in enumerate(rows, start=1):
        if not isinstance(spec, dict):
            continue
        try:
            qty = int(spec.get("qty") or 0)
            per = int(spec.get("qty_per_box") or spec.get("per") or 0)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"第{i}种棉数量无效") from exc
        if qty <= 0:
            continue
        if per < 1:
            raise ValueError(f"第{i}种棉请填写每箱数量")
        try:
            boxes = int(spec.get("box_count") or 0)
        except (TypeError, ValueError):
            boxes = 0
        if boxes < 1:
            boxes = (qty + per - 1) // per
        try:
            chunk = expand_box_qtys(qty, boxes, per)
        except ValueError as exc:
            raise ValueError(f"第{i}种棉：{exc}") from exc
        out.extend(chunk)
    try:
        rem = int(remainder or 0)
    except (TypeError, ValueError):
        rem = 0
    if rem < 0:
        raise ValueError("尾数不能为负数")
    if rem > 0:
        out.append(rem)
    if not out:
        raise ValueError("请至少填写一种棉的装箱数量")
    return out


def format_pack_note(specs: list, remainder: int = 0) -> str:
    parts: list[str] = []
    rows = specs if isinstance(specs, list) else []
    for spec in rows:
        if not isinstance(spec, dict):
            continue
        try:
            qty = int(spec.get("qty") or 0)
            per = int(spec.get("qty_per_box") or spec.get("per") or 0)
        except (TypeError, ValueError):
            continue
        if qty <= 0 or per < 1:
            continue
        try:
            boxes = int(spec.get("box_count") or 0)
        except (TypeError, ValueError):
            boxes = 0
        if boxes < 1:
            boxes = (qty + per - 1) // per
        parts.append(f"{qty}={per}/箱({boxes}箱)")
    try:
        rem = int(remainder or 0)
    except (TypeError, ValueError):
        rem = 0
    if rem > 0:
        parts.append(f"尾数1箱×{rem}")
    if not parts:
        return ""
    return "装箱：" + " + ".join(parts)


def format_pack_note_from_qtys(qtys: list[int]) -> str:
    """按实际每箱片数汇总，给审核人打标签看。"""
    vals = [int(x) for x in qtys if int(x or 0) > 0]
    if not vals:
        return ""
    total = sum(vals)
    grouped = Counter(vals)
    if len(grouped) == 1:
        per, n = next(iter(grouped.items()))
        return f"装箱：{total}={per}/箱({n}箱)"
    parts = [f"{per}/箱({n}箱)" for per, n in sorted(grouped.items(), key=lambda x: (-x[1], -x[0]))]
    return f"装箱：{total}=" + " + ".join(parts)


def _typical_qty_per_box(qtys: list[int]) -> int:
    vals = [int(x) for x in qtys if int(x or 0) > 0]
    if not vals:
        return 1
    return int(Counter(vals).most_common(1)[0][0])


def _public_base_url() -> str:
    return (os.environ.get("EMS_PUBLIC_URL") or "http://192.168.2.168:8888").rstrip("/")


def box_trace_url(box_no: str) -> str:
    no = quote((box_no or "").strip(), safe="")
    return f"{_public_base_url()}/static/box_trace.html?no={no}"


def _next_box_no(db: Session) -> str:
    """新箱号：JL-YYYYMMDD-######（历史 BX- 仍可查询，不再新发）。"""
    today = datetime.now().strftime("%Y%m%d")
    prefix = f"JL-{today}-"
    last = (
        db.query(ShipmentBox)
        .filter(ShipmentBox.box_no.like(f"{prefix}%"))
        .order_by(ShipmentBox.id.desc())
        .first()
    )
    seq = 1
    if last and last.box_no:
        try:
            seq = int(str(last.box_no).split("-")[-1]) + 1
        except ValueError:
            seq = 1
    return f"{prefix}{seq:06d}"


def _create_boxes_for_shipment(
    db: Session,
    shipment: Shipment,
    scans: list[OrderScan],
    box_qtys: Optional[list[int]] = None,
) -> list[ShipmentBox]:
    if box_qtys:
        try:
            qtys = [int(x) for x in box_qtys if int(x) > 0]
        except (TypeError, ValueError) as exc:
            raise ValueError("装箱数量无效") from exc
        if sum(qtys) != int(shipment.qty or 0):
            raise ValueError("装箱数量与发货数不一致")
    else:
        try:
            qtys = expand_box_qtys(
                int(shipment.qty or 0),
                int(shipment.box_count or 1),
                int(getattr(shipment, "qty_per_box", None) or 1),
            )
        except ValueError:
            qty = int(shipment.qty or 0)
            qtys = [qty] if qty > 0 else []
    if not qtys:
        return []
    boxes: list[ShipmentBox] = []
    offset = 0
    total_boxes = len(qtys)
    for idx, box_qty in enumerate(qtys, start=1):
        box = ShipmentBox(
            box_no=_next_box_no(db),
            shipment_id=shipment.id,
            slip_id=shipment.slip_id,
            line_key=shipment.line_key,
            purchase_no=shipment.purchase_no or "",
            product_goods_no=shipment.product_goods_no,
            product_goods_name=shipment.product_goods_name,
            customer_name=shipment.customer_name,
            box_index=idx,
            box_count=total_boxes,
            qty=int(box_qty),
            qty_target=int(box_qty),
            status=BOX_STATUS_SEALED,
            pack_mode="ship",
            ship_date=shipment.ship_date or "",
            created_at=datetime.utcnow(),
        )
        db.add(box)
        db.flush()
        chunk = scans[offset : offset + int(box_qty)]
        for scan in chunk:
            scan.box_id = box.id
        offset += int(box_qty)
        boxes.append(box)
    return boxes


def ensure_shipment_boxes(db: Session, shipment: Shipment) -> list[ShipmentBox]:
    existing = (
        db.query(ShipmentBox)
        .filter(ShipmentBox.shipment_id == shipment.id)
        .order_by(ShipmentBox.box_index.asc(), ShipmentBox.id.asc())
        .all()
    )
    if existing:
        return existing
    scans = (
        db.query(OrderScan)
        .filter(OrderScan.shipment_id == shipment.id)
        .order_by(OrderScan.id.asc())
        .all()
    )
    return _create_boxes_for_shipment(db, shipment, scans)


def _box_payload(db: Session, box: ShipmentBox, *, with_codes: bool = False) -> dict:
    filled = (
        db.query(func.count(OrderScan.id))
        .filter(OrderScan.box_id == box.id)
        .scalar()
        or 0
    )
    target = int(box.qty_target or box.qty or 0)
    data = {
        "id": box.id,
        "box_no": box.box_no,
        "line_key": box.line_key,
        "purchase_no": box.purchase_no or "",
        "goods_no": box.product_goods_no or "",
        "goods_name": box.product_goods_name or "",
        "customer_name": box.customer_name or "",
        "qty": int(filled),
        "qty_target": target,
        "status": box.status or BOX_STATUS_SEALED,
        "pack_mode": box.pack_mode or "ship",
        "shipment_id": box.shipment_id,
        "ship_date": box.ship_date or "",
        "created_at": box.created_at.isoformat(sep=" ", timespec="seconds") if box.created_at else None,
        "label_printed_at": box.label_printed_at.isoformat(sep=" ", timespec="seconds")
        if getattr(box, "label_printed_at", None)
        else None,
        "label_printed_by": getattr(box, "label_printed_by", None) or "",
        "printed": bool(getattr(box, "label_printed_at", None)),
        "trace_url": box_trace_url(box.box_no),
        "full": bool(target and int(filled) >= target),
    }
    if with_codes:
        rows = (
            db.query(OrderScan)
            .filter(OrderScan.box_id == box.id)
            .order_by(OrderScan.id.asc())
            .all()
        )
        data["barcodes"] = [s.barcode for s in rows]
    return data


def get_open_pack_box(db: Session, line_key: str) -> Optional[ShipmentBox]:
    key = (line_key or "").strip()
    if not key:
        return None
    return (
        db.query(ShipmentBox)
        .filter(
            ShipmentBox.line_key == key,
            ShipmentBox.status == BOX_STATUS_OPEN,
            ShipmentBox.pack_mode == "scan",
        )
        .order_by(ShipmentBox.id.desc())
        .first()
    )


def open_pack_box(
    db: Session,
    *,
    line_key: str,
    qty_target: int,
    operator: str = "",
    force_new: bool = False,
) -> dict:
    order = get_order_or_404(db, line_key)
    target = int(qty_target or 0)
    if target < 1:
        raise ValueError("每箱数量须大于 0")
    existing = get_open_pack_box(db, order.line_key)
    if existing and not force_new:
        # 幂等：已有开箱直接续扫，避免前端重复点「开始扫码」报错闪一下
        filled = int(existing.qty or 0)
        if filled < 1 and int(existing.qty_target or 0) != target:
            existing.qty_target = target
            db.flush()
        return _box_payload(db, existing, with_codes=True)
    if existing and force_new:
        raise ValueError(
            f"已有未封箱 {existing.box_no}（{existing.qty}/{existing.qty_target}），请先封箱或继续往这箱扫"
        )
    sealed_n = (
        db.query(func.count(ShipmentBox.id))
        .filter(ShipmentBox.line_key == order.line_key, ShipmentBox.pack_mode == "scan")
        .scalar()
        or 0
    )
    box = ShipmentBox(
        box_no=_next_box_no(db),
        shipment_id=None,
        slip_id=None,
        line_key=order.line_key,
        purchase_no=order.purchase_no or "",
        product_goods_no=order.product_goods_no,
        product_goods_name=order.product_goods_name,
        customer_name=order.customer_name,
        box_index=int(sealed_n) + 1,
        box_count=0,
        qty=0,
        qty_target=target,
        status=BOX_STATUS_OPEN,
        pack_mode="scan",
        ship_date="",
        created_at=datetime.utcnow(),
    )
    db.add(box)
    db.flush()
    append_scan_log(
        {
            "event": "box_open",
            "box_no": box.box_no,
            "line_key": order.line_key,
            "qty_target": target,
            "operator": operator,
            "at": datetime.utcnow().isoformat(),
        }
    )
    return _box_payload(db, box, with_codes=True)


def _enqueue_label_print(box_no: str, reason: str = "seal") -> None:
    try:
        from label_print_queue import enqueue_box_label_print

        enqueue_box_label_print(box_no, reason=reason)
    except Exception:
        pass


def set_pack_box_qty_target(
    db: Session, *, box_id: int, qty_target: int, operator: str = ""
) -> dict:
    """开箱中改每箱目标数；不可小于已装片数。"""
    box = db.query(ShipmentBox).filter(ShipmentBox.id == int(box_id)).first()
    if not box:
        raise ValueError("箱子不存在")
    if (box.pack_mode or "") != "scan":
        raise ValueError("只能改扫码装箱的每箱数量")
    if box.status != BOX_STATUS_OPEN:
        raise ValueError("该箱已封箱，不能改每箱数量")
    target = int(qty_target or 0)
    if target < 1:
        raise ValueError("每箱数量须大于 0")
    filled = (
        db.query(func.count(OrderScan.id)).filter(OrderScan.box_id == box.id).scalar() or 0
    )
    filled_n = int(filled)
    if target < filled_n:
        raise ValueError(f"已装 {filled_n} 片，每箱数量不能小于已装数")
    box.qty_target = target
    box.qty = filled_n
    db.flush()
    append_scan_log(
        {
            "event": "box_set_target",
            "box_no": box.box_no,
            "line_key": box.line_key,
            "qty": filled_n,
            "qty_target": target,
            "operator": operator,
            "at": datetime.utcnow().isoformat(),
        }
    )
    return _box_payload(db, box, with_codes=True)


def cancel_empty_open_box(db: Session, *, box_id: int, operator: str = "") -> dict:
    """作废空的开箱中箱子，便于重新设每箱数量。"""
    box = db.query(ShipmentBox).filter(ShipmentBox.id == int(box_id)).first()
    if not box:
        raise ValueError("箱子不存在")
    if (box.pack_mode or "") != "scan":
        raise ValueError("只能作废扫码装箱空箱")
    if box.status != BOX_STATUS_OPEN:
        raise ValueError("只能作废开箱中的空箱")
    filled = (
        db.query(func.count(OrderScan.id)).filter(OrderScan.box_id == box.id).scalar() or 0
    )
    if int(filled) > 0:
        raise ValueError(f"箱内已有 {int(filled)} 片，请先删板或封箱，不能直接作废")
    return delete_pack_box(db, box_id=box.id, operator=operator)


def seal_pack_box(db: Session, *, box_id: int, operator: str = "") -> dict:
    box = db.query(ShipmentBox).filter(ShipmentBox.id == int(box_id)).first()
    if not box:
        raise ValueError("箱子不存在")
    if box.status != BOX_STATUS_OPEN:
        raise ValueError("该箱已封箱")
    filled = (
        db.query(func.count(OrderScan.id)).filter(OrderScan.box_id == box.id).scalar() or 0
    )
    if int(filled) < 1:
        raise ValueError("箱子是空的，请先扫板再封箱")
    box.qty = int(filled)
    box.status = BOX_STATUS_SEALED
    db.flush()
    append_scan_log(
        {
            "event": "box_seal",
            "box_no": box.box_no,
            "line_key": box.line_key,
            "qty": box.qty,
            "operator": operator,
            "at": datetime.utcnow().isoformat(),
        }
    )
    _enqueue_label_print(box.box_no or "", "seal")
    return _box_payload(db, box, with_codes=True)


def resume_pack_box(db: Session, *, box_id: int, operator: str = "") -> dict:
    """未装满的箱子可再打开继续扫。不改 register_scan 写库。"""
    box = db.query(ShipmentBox).filter(ShipmentBox.id == int(box_id)).first()
    if not box:
        raise ValueError("箱子不存在")
    if (box.pack_mode or "") != "scan":
        raise ValueError("只能继续扫码入箱记录")
    st = (box.status or "").strip()
    if box.shipment_id or st in (BOX_STATUS_AWAITING, BOX_STATUS_SHIPPED):
        raise ValueError("已发货的箱子不能再入箱")
    filled = (
        db.query(func.count(OrderScan.id)).filter(OrderScan.box_id == box.id).scalar() or 0
    )
    target = int(box.qty_target or 0)
    if target and int(filled) >= target:
        raise ValueError(f"{box.box_no} 已满 {target} 片，请开新箱")
    other = get_open_pack_box(db, box.line_key)
    if other and other.id != box.id:
        raise ValueError(
            f"该订单还有装箱中的 {other.box_no}（{other.qty}/{other.qty_target}），"
            "请先封箱或先继续那一箱"
        )
    if st == BOX_STATUS_OPEN:
        return _box_payload(db, box, with_codes=True)
    if st != BOX_STATUS_SEALED:
        raise ValueError("该箱当前状态不能继续入箱")
    box.status = BOX_STATUS_OPEN
    box.qty = int(filled)
    db.flush()
    append_scan_log(
        {
            "event": "box_resume",
            "box_no": box.box_no,
            "line_key": box.line_key,
            "qty": int(filled),
            "qty_target": target,
            "operator": operator,
            "at": datetime.utcnow().isoformat(),
        }
    )
    return _box_payload(db, box, with_codes=True)


def delete_pack_box(db: Session, *, box_id: int, operator: str = "") -> dict:
    """删除扫码入箱记录。不删入库板码，只解开箱绑定。已发货须先撤销。"""
    box = db.query(ShipmentBox).filter(ShipmentBox.id == int(box_id)).first()
    if not box:
        raise ValueError("箱子不存在")
    if (box.pack_mode or "") != "scan":
        raise ValueError("只能删除扫码入箱记录")
    st = (box.status or "").strip()
    if box.shipment_id or st in (BOX_STATUS_AWAITING, BOX_STATUS_SHIPPED):
        raise ValueError("已发货的箱子请先到成品发货撤销后再删除")
    filled = (
        db.query(func.count(OrderScan.id)).filter(OrderScan.box_id == box.id).scalar() or 0
    )
    info = {
        "id": box.id,
        "box_no": box.box_no,
        "line_key": box.line_key,
        "purchase_no": box.purchase_no or "",
        "qty": int(filled),
    }
    db.query(OrderScan).filter(OrderScan.box_id == box.id).update(
        {OrderScan.box_id: None},
        synchronize_session=False,
    )
    db.delete(box)
    db.flush()
    append_scan_log(
        {
            "event": "box_delete",
            "box_no": info["box_no"],
            "line_key": info["line_key"],
            "qty": info["qty"],
            "operator": operator,
            "at": datetime.utcnow().isoformat(),
        }
    )
    return info


def delete_inbound_scan_by_barcode(db: Session, *, barcode: str, operator: str = "") -> dict:
    """删除一片的入库，并从所在箱拿掉。不改产线过站，不改 register_scan。空箱才删箱。"""
    scan = _find_scan_by_barcode(db, barcode)
    if not scan:
        raise ValueError("未找到该编码（未入库）")
    st = (scan.status or "").strip()
    if st in (SCAN_STATUS_AWAITING, SCAN_STATUS_SHIPPED) or scan.shipment_id:
        raise ValueError("该板码已发货，请先到成品发货撤销后再删除")
    box = None
    if scan.box_id:
        box = db.query(ShipmentBox).filter(ShipmentBox.id == int(scan.box_id)).first()
    if box:
        bst = (box.status or "").strip()
        if box.shipment_id or bst in (BOX_STATUS_AWAITING, BOX_STATUS_SHIPPED):
            raise ValueError("已发货的箱子请先到成品发货撤销后再删除")
    info = {
        "barcode": scan.barcode,
        "line_key": scan.line_key,
        "purchase_no": scan.purchase_no or "",
        "box_no": box.box_no if box else "",
        "box_deleted": False,
        "box_remaining": 0,
    }
    db.delete(scan)
    db.flush()
    if box:
        remaining = (
            db.query(func.count(OrderScan.id)).filter(OrderScan.box_id == box.id).scalar() or 0
        )
        info["box_remaining"] = int(remaining)
        if int(remaining) <= 0:
            db.delete(box)
            info["box_deleted"] = True
        else:
            box.qty = int(remaining)
    append_scan_log(
        {
            "event": "scan_delete",
            "barcode": info["barcode"],
            "line_key": info["line_key"],
            "purchase_no": info["purchase_no"],
            "box_no": info["box_no"],
            "box_deleted": info["box_deleted"],
            "box_remaining": info["box_remaining"],
            "operator": operator,
            "at": datetime.utcnow().isoformat(),
        }
    )
    db.flush()
    return info


def _find_scan_by_barcode(db: Session, keyword: str) -> Optional[OrderScan]:
    text = (keyword or "").strip()
    if not text:
        return None
    # 扫枪常把 D0 扫成 DO
    if text.upper().startswith("DO") and len(text) > 2 and text[2].isdigit():
        text = "D0" + text[2:]
    row = db.query(OrderScan).filter(OrderScan.barcode == text).first()
    if row:
        return row
    row = (
        db.query(OrderScan)
        .filter(func.lower(OrderScan.barcode) == text.lower())
        .first()
    )
    if row:
        return row
    # 扫枪漏位时整码对不上，用末尾日期+流水唯一定位
    for n in (11, 10, 5):
        if len(text) < n:
            continue
        suffix = text[-n:]
        rows = (
            db.query(OrderScan)
            .filter(OrderScan.barcode.like(f"%{suffix}"))
            .order_by(OrderScan.id.desc())
            .limit(8)
            .all()
        )
        if len(rows) == 1:
            return rows[0]
        boxed = [r for r in rows if r.box_id]
        if len(boxed) == 1:
            return boxed[0]
    return None


def pack_box_barcode_hint(db: Session, keyword: str) -> dict:
    scan = _find_scan_by_barcode(db, keyword)
    if not scan:
        return {}
    if not scan.box_id:
        return {
            "matched_barcode": scan.barcode,
            "matched_box_no": None,
            "barcode_hint": f"板码 {scan.barcode} 已入库，但还没有入箱",
        }
    box = db.query(ShipmentBox).filter(ShipmentBox.id == int(scan.box_id)).first()
    if not box:
        return {
            "matched_barcode": scan.barcode,
            "matched_box_no": None,
            "barcode_hint": f"板码 {scan.barcode} 已入库，但还没有入箱",
        }
    return {
        "matched_barcode": scan.barcode,
        "matched_box_no": box.box_no,
        "barcode_hint": f"板码 {scan.barcode} 在箱 {box.box_no}",
    }


_BOX_STATUS_LABELS = {
    BOX_STATUS_OPEN: "装箱中",
    BOX_STATUS_SEALED: "已封待发",
    BOX_STATUS_AWAITING: "已发待审",
    BOX_STATUS_SHIPPED: "已发货",
}


def _normalize_box_query(raw: str) -> str:
    """扫枪可能扫到箱号，或旧版追溯 URL（…box_trace.html?no=JL-…）。"""
    text = (raw or "").strip()
    if not text:
        return ""
    # 从追溯页 URL 抽出箱号
    m = re.search(r"[?&]no=([^&#]+)", text, re.I)
    if m:
        from urllib.parse import unquote

        text = unquote(m.group(1)).strip()
    # 路径末段误带 /static/... 时再兜底
    if "box_trace" in text.lower() and "/" in text:
        text = text.rstrip("/").split("/")[-1]
    return text.strip()


def _box_no_lookup_candidates(box_no: str) -> list[str]:
    """箱号查询候选：兼容漏扫年份首位（JL-0261127 → JL-20261127）。"""
    no = (box_no or "").strip()
    if not no:
        return []
    out: list[str] = [no]
    up = no.upper()
    if up != no:
        out.append(up)
    # JL-/BX- + 0YYMMDD-序号 → 补成 20YYMMDD（标签/手输常漏掉 2）
    m = re.match(r"^((?:JL|BX)-)0(\d{6}-\d+)$", up, re.I)
    if m:
        fixed = f"{m.group(1).upper()}20{m.group(2)}"
        if fixed not in out:
            out.append(fixed)
    # 互换 JL/BX 前缀
    if up.startswith("JL-"):
        alt = "BX-" + up[3:]
        if alt not in out:
            out.append(alt)
    elif up.startswith("BX-"):
        alt = "JL-" + up[3:]
        if alt not in out:
            out.append(alt)
    return out


def _find_shipment_box(db: Session, box_no: str) -> ShipmentBox | None:
    for cand in _box_no_lookup_candidates(box_no):
        hit = db.query(ShipmentBox).filter(ShipmentBox.box_no == cand).first()
        if hit is not None:
            return hit
    return None


def lookup_pack_box_query(db: Session, raw: str, *, category: str = "") -> dict:
    """PDA 查箱号：扫板码或箱号，只读，不写库。"""
    text = _normalize_box_query(raw)
    if not text:
        raise ValueError("请扫描板码")
    box = _find_shipment_box(db, text)
    matched = ""
    if not box:
        scan = _find_scan_by_barcode(db, text)
        if not scan:
            raise ValueError("未找到该编码（未入库或未入箱）")
        matched = scan.barcode or text
        if not scan.box_id:
            raise ValueError("该板码已入库，但还没有入箱")
        box = db.query(ShipmentBox).filter(ShipmentBox.id == int(scan.box_id)).first()
        if not box:
            raise ValueError("该板码已入库，但还没有入箱")
    order_category = resolve_pack_order_category(
        db, purchase_no=box.purchase_no or "", line_key=box.line_key or ""
    )
    assert_pack_category(order_category, category)
    filled = (
        db.query(func.count(OrderScan.id)).filter(OrderScan.box_id == box.id).scalar() or 0
    )
    st = (box.status or "").strip()
    return {
        "box_no": box.box_no,
        "qty": int(filled),
        "qty_target": int(box.qty_target or box.qty or 0),
        "status": st,
        "status_label": _BOX_STATUS_LABELS.get(st, st or "—"),
        "purchase_no": box.purchase_no or "",
        "goods_no": box.product_goods_no or "",
        "goods_name": box.product_goods_name or "",
        "matched_barcode": matched or text,
        "order_category": order_category,
    }


def attach_inbound_barcode_to_open_box(
    db: Session, *, barcode: str, line_key: str = ""
) -> Tuple[OrderScan, dict]:
    """已入库散板再扫一次，只补入当前开箱。不改 register_scan。"""
    scan = _find_scan_by_barcode(db, barcode)
    if not scan:
        raise ValueError("未找到该编码（未入库）")
    st = (scan.status or "").strip()
    if st != SCAN_STATUS_PENDING:
        raise ValueError("该条码已发货或待审核，不能再入箱")
    if scan.box_id:
        box = db.query(ShipmentBox).filter(ShipmentBox.id == int(scan.box_id)).first()
        raise ValueError(f"该条码已在箱 {box.box_no if box else scan.box_id}")
    info = attach_scan_to_open_box(db, scan, line_key=scan.line_key or line_key)
    return scan, info


def attach_scan_to_open_box(db: Session, scan: OrderScan, *, line_key: str) -> dict:
    """扫码成功后挂到当前开着的箱。不改 register_scan 写库。"""
    box = get_open_pack_box(db, line_key or scan.line_key)
    if not box:
        raise ValueError("请先开箱，再往这只箱子里扫板")
    filled = (
        db.query(func.count(OrderScan.id)).filter(OrderScan.box_id == box.id).scalar() or 0
    )
    target = int(box.qty_target or 0)
    if target and int(filled) >= target:
        raise ValueError(f"本箱已满 {target} 片，请先封箱或开新箱")
    scan.box_id = box.id
    box.qty = int(filled) + 1
    sealed = False
    if target and box.qty >= target:
        box.status = BOX_STATUS_SEALED
        sealed = True
        append_scan_log(
            {
                "event": "box_seal",
                "auto": True,
                "box_no": box.box_no,
                "line_key": box.line_key,
                "qty": box.qty,
                "at": datetime.utcnow().isoformat(),
            }
        )
    db.flush()
    if sealed:
        _enqueue_label_print(box.box_no or "", "auto_seal")
    payload = _box_payload(db, box, with_codes=False)
    payload["sealed"] = sealed
    return payload


def absorb_loose_pending_into_box(
    db: Session,
    *,
    box_id: int,
    operator: str = "",
) -> dict:
    """把本单未入箱散板并入当前开着的箱。不改 register_scan，只补 box_id。"""
    box = db.query(ShipmentBox).filter(ShipmentBox.id == int(box_id)).first()
    if not box:
        raise ValueError("箱子不存在")
    if (box.pack_mode or "") != "scan":
        raise ValueError("只能把散板并入扫码入箱")
    if (box.status or "").strip() != BOX_STATUS_OPEN:
        raise ValueError("请先继续入箱，再并入散板")
    filled = int(
        db.query(func.count(OrderScan.id)).filter(OrderScan.box_id == box.id).scalar() or 0
    )
    target = int(box.qty_target or 0)
    if target and filled >= target:
        raise ValueError(f"本箱已满 {target} 片，请先封箱或开新箱")
    room = (target - filled) if target else 10_000
    if room < 1:
        raise ValueError("本箱没有空位")
    q = (
        db.query(OrderScan)
        .filter(
            OrderScan.line_key == box.line_key,
            OrderScan.status == SCAN_STATUS_PENDING,
            OrderScan.box_id.is_(None),
            ~OrderScan.barcode.like(f"{BACKFILL_BARCODE_PREFIX}%"),
        )
        .order_by(OrderScan.id.asc())
    )
    loose = q.limit(int(room)).all()
    if not loose:
        raise ValueError("没有未入箱的散板")
    for scan in loose:
        scan.box_id = box.id
    absorbed = len(loose)
    box.qty = filled + absorbed
    db.flush()
    sealed = False
    if target and box.qty >= target:
        box.status = BOX_STATUS_SEALED
        sealed = True
        append_scan_log(
            {
                "event": "box_seal",
                "auto": True,
                "reason": "absorb_loose",
                "box_no": box.box_no,
                "line_key": box.line_key,
                "qty": box.qty,
                "at": datetime.utcnow().isoformat(),
            }
        )
        _enqueue_label_print(box.box_no or "", "absorb_seal")
    remaining = count_loose_pending(db, box.line_key)
    append_scan_log(
        {
            "event": "box_absorb_loose",
            "box_no": box.box_no,
            "line_key": box.line_key,
            "absorbed": absorbed,
            "remaining_loose": remaining,
            "operator": operator,
            "at": datetime.utcnow().isoformat(),
        }
    )
    db.flush()
    payload = _box_payload(db, box, with_codes=True)
    payload["sealed"] = sealed
    payload["absorbed"] = absorbed
    payload["remaining_loose"] = remaining
    return payload


def list_pack_boxes(
    db: Session,
    *,
    line_key: str = "",
    line_keys: Optional[list[str]] = None,
    status: str = "",
    available: bool = False,
    scan_only: bool = False,
    keyword: str = "",
    limit: int = 300,
) -> list[dict]:
    q = db.query(ShipmentBox)
    keys = [k for k in (line_keys or []) if (k or "").strip()]
    key = (line_key or "").strip()
    if keys:
        q = q.filter(ShipmentBox.line_key.in_(keys))
    elif key:
        q = q.filter(ShipmentBox.line_key == key)
    elif not scan_only:
        return []
    if scan_only:
        q = q.filter(ShipmentBox.pack_mode == "scan")
    if available:
        q = q.filter(
            ShipmentBox.status == BOX_STATUS_SEALED,
            ShipmentBox.shipment_id.is_(None),
            ShipmentBox.pack_mode == "scan",
        )
    else:
        st = (status or "").strip()
        if st:
            q = q.filter(ShipmentBox.status == st)
    kw = (keyword or "").strip()
    hit_box = None
    scan_hit = _find_scan_by_barcode(db, kw) if kw else None
    if scan_hit and scan_hit.box_id:
        cand = db.query(ShipmentBox).filter(ShipmentBox.id == int(scan_hit.box_id)).first()
        if cand and (not scan_only or (cand.pack_mode or "") == "scan"):
            hit_box = cand
    if kw:
        like = f"%{kw}%"
        barcode_match = or_(
            OrderScan.barcode == kw,
            func.lower(OrderScan.barcode) == kw.lower(),
        )
        if len(kw) >= 6:
            barcode_match = or_(barcode_match, OrderScan.barcode.like(like))
        barcode_ids = (
            db.query(OrderScan.box_id)
            .filter(OrderScan.box_id.isnot(None), barcode_match)
        )
        q = q.filter(
            or_(
                ShipmentBox.box_no.like(like),
                ShipmentBox.purchase_no.like(like),
                ShipmentBox.product_goods_no.like(like),
                ShipmentBox.product_goods_name.like(like),
                ShipmentBox.id.in_(barcode_ids),
            )
        )
    cap = max(1, min(int(limit or 300), 1000))
    rows = q.order_by(ShipmentBox.id.desc()).limit(cap).all()
    if hit_box:
        rows = [hit_box] + [b for b in rows if b.id != hit_box.id]
    return [_box_payload(db, b) for b in rows]


def count_loose_pending(db: Session, line_key: str) -> int:
    key = (line_key or "").strip()
    if not key:
        return 0
    return int(
        db.query(func.count(OrderScan.id))
        .filter(
            OrderScan.line_key == key,
            OrderScan.status == SCAN_STATUS_PENDING,
            OrderScan.box_id.is_(None),
        )
        .scalar()
        or 0
    )


def list_sealed_pending_boxes(db: Session, line_key: str) -> list[ShipmentBox]:
    """已封箱、尚未挂出库单的箱子（按箱号发货时可直接勾选，不必再填数量）。"""
    key = (line_key or "").strip()
    if not key:
        return []
    return (
        db.query(ShipmentBox)
        .filter(
            ShipmentBox.line_key == key,
            ShipmentBox.status == BOX_STATUS_SEALED,
            ShipmentBox.shipment_id.is_(None),
        )
        .order_by(ShipmentBox.id.asc())
        .all()
    )


def list_pending_boxes_for_ship(db: Session, line_key: str) -> list[ShipmentBox]:
    """发货可带走的箱子：仅已封箱、未挂出库单（未封箱不算待出库）。"""
    return list_sealed_pending_boxes(db, line_key)


def count_line_pending(db: Session, line_key: str) -> int:
    """待出库/可发货数：仅已封箱待发数量（散板、未封箱都不算）。"""
    key = (line_key or "").strip()
    if not key:
        return 0
    sealed = list_sealed_pending_boxes(db, key)
    if not sealed:
        return 0
    sealed_ids = [int(b.id) for b in sealed]
    # 以箱内 pending 扫码为准（比箱子 qty 字段更稳）
    return int(
        db.query(func.count(OrderScan.id))
        .filter(
            OrderScan.line_key == key,
            OrderScan.status == SCAN_STATUS_PENDING,
            OrderScan.box_id.in_(sealed_ids),
        )
        .scalar()
        or 0
    )


def line_box_summary_map(
    db: Session,
    line_keys: list[str],
    *,
    max_nos: int = 12,
) -> dict[str, dict[str, Any]]:
    """批量：按订单行汇总包装箱（箱数/箱号/已封待发箱数）。"""
    keys = [(k or "").strip() for k in line_keys if (k or "").strip()]
    if not keys:
        return {}
    empty = {
        "box_count": 0,
        "sealed_box_count": 0,
        "open_box_count": 0,
        "box_nos": "",
        "sealed_box_nos": "",
    }
    out: dict[str, dict[str, Any]] = {k: dict(empty) for k in keys}
    rows = (
        db.query(ShipmentBox)
        .filter(
            ShipmentBox.line_key.in_(keys),
            ShipmentBox.pack_mode == "scan",
        )
        .order_by(ShipmentBox.id.asc())
        .all()
    )
    nos: dict[str, list[str]] = {k: [] for k in keys}
    sealed_nos: dict[str, list[str]] = {k: [] for k in keys}
    for b in rows:
        lk = (b.line_key or "").strip()
        if lk not in out:
            continue
        st = (b.status or "").strip()
        no = (b.box_no or "").strip()
        if st == BOX_STATUS_SEALED:
            out[lk]["box_count"] = int(out[lk]["box_count"] or 0) + 1
            if b.shipment_id is None:
                # 已封箱且未挂出库 = 在库封箱
                out[lk]["sealed_box_count"] = int(out[lk]["sealed_box_count"] or 0) + 1
                if no:
                    nos[lk].append(no)
                    sealed_nos[lk].append(no)
            elif no:
                nos[lk].append(no)
        elif st == BOX_STATUS_OPEN or st == "open":
            out[lk]["open_box_count"] = int(out[lk]["open_box_count"] or 0) + 1
            out[lk]["box_count"] = int(out[lk]["box_count"] or 0) + 1
            if no:
                nos[lk].append(no)
        else:
            # shipped / void 等：仍计入总箱数与箱号便于追溯
            out[lk]["box_count"] = int(out[lk]["box_count"] or 0) + 1
            if no:
                nos[lk].append(no)

    def _join(vals: list[str]) -> str:
        if not vals:
            return ""
        cap = max(1, int(max_nos or 12))
        if len(vals) <= cap:
            return "、".join(vals)
        return "、".join(vals[:cap]) + f" 等{len(vals)}箱"

    for lk in keys:
        out[lk]["box_nos"] = _join(nos.get(lk) or [])
        out[lk]["sealed_box_nos"] = _join(sealed_nos.get(lk) or [])
    return out


def count_line_pending_map(db: Session, line_keys: list[str]) -> dict[str, int]:
    """批量：待出库 = 仅已封箱内 pending（散板、未封箱都不算）。"""
    keys = [(k or "").strip() for k in line_keys if (k or "").strip()]
    if not keys:
        return {}
    out = {k: 0 for k in keys}
    sealed_ids = (
        db.query(ShipmentBox.id, ShipmentBox.line_key)
        .filter(
            ShipmentBox.line_key.in_(keys),
            ShipmentBox.status == BOX_STATUS_SEALED,
            ShipmentBox.shipment_id.is_(None),
        )
        .all()
    )
    if not sealed_ids:
        return out
    id_to_line = {int(i): str(lk) for i, lk in sealed_ids}
    boxed_rows = (
        db.query(OrderScan.box_id, func.count(OrderScan.id))
        .filter(
            OrderScan.line_key.in_(keys),
            OrderScan.status == SCAN_STATUS_PENDING,
            OrderScan.box_id.in_(list(id_to_line.keys())),
        )
        .group_by(OrderScan.box_id)
        .all()
    )
    for bid, n in boxed_rows:
        lk = id_to_line.get(int(bid or 0))
        if lk:
            out[lk] = int(out.get(lk) or 0) + int(n or 0)
    return out


def pack_box_station_state(db: Session, line_key: str) -> dict:
    key = (line_key or "").strip()
    box = get_open_pack_box(db, key)
    all_boxes = list_pack_boxes(db, line_key=key)
    records = [b for b in all_boxes if (b.get("pack_mode") or "") == "scan"]
    return {
        "box": _box_payload(db, box, with_codes=True) if box else None,
        "sealed_boxes": list_pack_boxes(db, line_key=key, available=True),
        "records": records,
        "loose_pending": count_loose_pending(db, key),
    }


def _qr_png_data_url(text: str) -> str:
    payload = (text or "").strip() or " "
    try:
        import base64
        from io import BytesIO

        import qrcode

        qr = qrcode.QRCode(border=1, box_size=4)
        qr.add_data(payload)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")
        buf = BytesIO()
        img.save(buf, format="PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return ""


def is_backfill_scan(scan: OrderScan) -> bool:
    bc = (scan.barcode or "").strip()
    op = (scan.operator or "").strip()
    return bc.startswith(BACKFILL_BARCODE_PREFIX) or op.startswith(BACKFILL_OPERATOR_PREFIX)


def is_backfill_shipment(shipment: Shipment) -> bool:
    remark = (shipment.remark or "").strip()
    op = (shipment.operator or "").strip()
    return remark.startswith(BACKFILL_REMARK_TAG) or op.startswith(BACKFILL_OPERATOR_PREFIX)


def detect_code_type(barcode: str) -> str:
    text = (barcode or "").strip()
    if not text:
        return "unknown"
    if text.isdigit() and len(text) >= 12:
        return "1d"
    return "qr"


def append_scan_log(record: dict) -> None:
    SCAN_LOG_DIR.mkdir(parents=True, exist_ok=True)
    daily = SCAN_LOG_DIR / f"scans_{datetime.now().strftime('%Y%m%d')}.jsonl"
    with open(daily, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def get_scan_stats(
    db: Session,
    line_keys: list[str],
    *,
    exclude_legacy: bool = True,
) -> Dict[str, Dict[str, int]]:
    """按订单行统计包装扫码。

    exclude_legacy=True（默认）：不计旧站迁移（operator 以 legacy: 开头），
    避免历史数据当成「现在的入库/已发」。
    """
    if not line_keys:
        return {}
    from sqlalchemy import or_

    q = db.query(
        OrderScan.line_key,
        OrderScan.status,
        func.count(OrderScan.id),
    ).filter(OrderScan.line_key.in_(line_keys))
    if exclude_legacy:
        q = q.filter(
            or_(OrderScan.operator.is_(None), ~OrderScan.operator.like("legacy:%"))
        )
    # 补录合成条码不按片计数，改由补录出库单 qty 计入（避免几十万假码）
    q = q.filter(~OrderScan.barcode.like(f"{BACKFILL_BARCODE_PREFIX}%"))
    rows = q.group_by(OrderScan.line_key, OrderScan.status).all()
    stats: Dict[str, Dict[str, int]] = {}
    for line_key, status, count in rows:
        bucket = stats.setdefault(
            line_key, {"pending": 0, "awaiting": 0, "shipped": 0}
        )
        st = (status or "").strip()
        if st == SCAN_STATUS_AWAITING:
            bucket["awaiting"] = int(count)
        elif st == SCAN_STATUS_SHIPPED:
            bucket["shipped"] = int(count)
        elif st == SCAN_STATUS_PENDING:
            bucket["pending"] = int(count)
        else:
            # 未知状态并入 pending 以免丢数
            bucket["pending"] = int(bucket.get("pending") or 0) + int(count)
    bf_rows = (
        db.query(Shipment.line_key, func.coalesce(func.sum(Shipment.qty), 0))
        .filter(
            Shipment.line_key.in_(line_keys),
            or_(
                Shipment.operator.like(f"{BACKFILL_OPERATOR_PREFIX}%"),
                Shipment.remark.like(f"{BACKFILL_REMARK_TAG}%"),
            ),
        )
        .group_by(Shipment.line_key)
        .all()
    )
    for line_key, qty in bf_rows:
        bucket = stats.setdefault(
            line_key, {"pending": 0, "awaiting": 0, "shipped": 0}
        )
        bucket["shipped"] = int(bucket.get("shipped") or 0) + int(qty or 0)
    return stats


def get_order_or_404(db: Session, line_key: str) -> SrmOrder:
    key = (line_key or "").strip()
    if not key:
        raise ValueError("订单不存在")
    order = db.query(SrmOrder).filter(SrmOrder.line_key == key).first()
    if order:
        return order
    # EMS 销售行投影：ems_so|{so_id}|{line_id} — 现场按需生成，不再强制先有 SRM 同步行
    if key.startswith("ems_so|"):
        try:
            from progress_bridge_service import ensure_progress_for_so_line_key

            row = ensure_progress_for_so_line_key(db, key)
            if row:
                return row
        except Exception:
            pass
    raise ValueError("订单不存在")


def format_print_laser_conflict(print_pn: str, laser_pn: str) -> str:
    """打印单号与镭雕单号不一致时，并列两边单号。一致或只有一边则返回空串。"""
    left = (print_pn or "").strip()
    right = (laser_pn or "").strip()
    if not left or not right or left == right:
        return ""
    return f"打印单号 {left} 与镭雕单号 {right} 冲突"


def _lookup_print_purchase(db: Session, barcode: str) -> str:
    """条码打印登记上的订单号。查不到或查询失败时返回空，不拿它改单。"""
    hit = _lookup_print_hit(db, barcode)
    if not hit:
        return ""
    return (hit.get("purchase_no") or hit.get("order_no") or "").strip()


def _lookup_print_hit(db: Session, barcode: str) -> dict:
    """条码打印登记完整命中：订单号 + 料号 + 号段数量。"""
    try:
        from barcode_print_service import lookup_barcode

        hit = lookup_barcode(db, barcode) or {}
    except Exception:
        return {}
    if not hit.get("ok"):
        return {}
    return hit


def _print_hit_qty(hit: dict) -> int:
    """打印登记数量：优先号段长度，其次记录 qty。"""
    if not hit:
        return 0
    try:
        sf = int(hit.get("seq_from") or 0)
        st = int(hit.get("seq_to") or 0)
        if st >= sf > 0:
            return st - sf + 1
    except Exception:
        pass
    try:
        q = hit.get("qty")
        if q is not None and str(q).strip() != "":
            return int(round(float(q)))
    except Exception:
        pass
    return 0


def _assert_selected_matches_print_register(db: Session, order, barcode: str) -> None:
    """挂单权威：条码打印登记的 订单号 + 料号（+数量）必须与当前认单行一致。"""
    hit = _lookup_print_hit(db, barcode)
    if not hit:
        return
    print_pn = (hit.get("purchase_no") or hit.get("order_no") or "").strip()
    print_model = (hit.get("pcba_code") or hit.get("model_code") or "").strip()
    print_qty = _print_hit_qty(hit)
    if print_pn and print_model:
        try:
            from aoi_match_service import refine_purchase_with_model

            print_pn = refine_purchase_with_model(db, print_pn, print_model) or print_pn
        except Exception:
            pass

    sel_pn = (getattr(order, "purchase_no", None) or "").strip()
    sel_model = (getattr(order, "product_goods_no", None) or "").strip()
    sel_qty = int(
        round(
            float(
                getattr(order, "batch_pur_qty", None)
                or getattr(order, "output_qty", None)
                or 0
            )
        )
    )

    try:
        from engineering_service import normalize_code
    except Exception:

        def normalize_code(v: str) -> str:
            return (v or "").strip().upper().replace(" ", "")

    # 料号必须一致（同 PO 不同料号也要拦）
    if print_model and sel_model and normalize_code(print_model) != normalize_code(sel_model):
        qty_s = print_qty or "—"
        raise ValueError(
            f"该板打印登记为订单 {print_pn or '—'} 料号 {print_model}（数量 {qty_s}），"
            f"当前认单为 {sel_pn or '—'} / {sel_model}，请换到对应订单行再扫"
        )

    # 订单号：允许同族父子（拆单），但不允许跨到无关单
    if print_pn and sel_pn and print_pn != sel_pn:
        try:
            from aoi_match_service import same_po_family

            po_ok = same_po_family(print_pn, sel_pn)
        except Exception:
            po_ok = False
        if not po_ok:
            raise ValueError(
                f"该板打印登记为订单 {print_pn} 料号 {print_model or '—'}（数量 {print_qty or '—'}），"
                f"当前认单为 {sel_pn}，请换单后再扫"
            )

    # 系统必须存在「打印订单号+料号」对应行；没有则硬拦，禁止挂到其它料号
    if print_pn and print_model:
        target = _srm_by_purchase_model(
            db, print_pn, print_model, require_model=True, print_qty=print_qty or None
        )
        if target is None:
            raise ValueError(
                f"打印登记为订单 {print_pn} 料号 {print_model}（数量 {print_qty or '—'}），"
                f"系统无对应订单行，请核对打印登记或先建单"
            )
        # 有数量时：优先要求认单数量一致（多行同料时防挂错行）
        if print_qty and sel_qty and print_qty != sel_qty:
            t_qty = int(
                round(
                    float(
                        getattr(target, "batch_pur_qty", None)
                        or getattr(target, "output_qty", None)
                        or 0
                    )
                )
            )
            if t_qty == print_qty and (getattr(target, "line_key", None) or "") != (
                getattr(order, "line_key", None) or ""
            ):
                raise ValueError(
                    f"该板打印登记为订单 {print_pn} 料号 {print_model} 数量 {print_qty}，"
                    f"当前认单数量为 {sel_qty}，请换到数量 {print_qty} 的订单行再扫"
                )


def _so_id_from_pack_line(row) -> int:
    """从进度行 line_key（ems_so|{so_id}|{line_id}）取销售单 id。"""
    lk = (getattr(row, "line_key", None) or "").strip()
    if not lk.startswith("ems_so|"):
        return 0
    parts = lk.split("|")
    if len(parts) < 2:
        return 0
    try:
        return int(parts[1])
    except (TypeError, ValueError):
        return 0


def _pack_line_same_mo_pcba(a, b) -> bool:
    """同工单+同PCBA，或无工单时同销售单+同PCBA：采购单号不同也可同箱（拆单/-2），不算串单。"""
    if a is None or b is None:
        return False
    m_a = (getattr(a, "product_goods_no", None) or "").strip().upper()
    m_b = (getattr(b, "product_goods_no", None) or "").strip().upper()
    if not (m_a and m_a == m_b):
        return False
    wo_a = (getattr(a, "workorder_no", None) or "").strip()
    wo_b = (getattr(b, "workorder_no", None) or "").strip()
    if wo_a and wo_b and wo_a == wo_b:
        return True
    # 销售直装未建加工单：勿因双方工单皆空误报「工单不同」
    if not wo_a and not wo_b:
        sa = _so_id_from_pack_line(a)
        sb = _so_id_from_pack_line(b)
        if sa and sa == sb:
            return True
    return False


def _format_pack_po_mismatch(selected, other_pn: str, other_wo: str = "", other_model: str = "") -> str:
    """打印登记挂到另一张采购单时的提示（勿再误写成「镭雕」）。"""
    sel_pn = (getattr(selected, "purchase_no", None) or "").strip() or "—"
    sel_wo = (getattr(selected, "workorder_no", None) or "").strip()
    sel_m = (getattr(selected, "product_goods_no", None) or "").strip()
    right = (other_pn or "").strip() or "—"
    right_wo = (other_wo or "").strip()
    right_m = (other_model or "").strip() or sel_m
    left = f"{sel_pn}" + (f"（工单 {sel_wo}）" if sel_wo else "")
    right_s = f"{right}" + (f"（工单 {right_wo}）" if right_wo else "")
    if sel_m and right_m and sel_m.upper() == right_m.upper():
        reason = (
            "工单不同不能混装"
            if (sel_wo or right_wo)
            else "订单不同不能混装"
        )
        return (
            f"该板打印登记为 {right_s}，当前包装单为 {left}；"
            f"虽同为 PCBA {sel_m}，{reason}，请换单后再扫"
        )
    return f"该板打印登记为 {right_s}，当前包装单为 {left}，请换单后再扫"


def _srm_by_purchase_model(
    db: Session,
    purchase_no: str,
    model_code: str = "",
    *,
    require_model: bool = False,
    print_qty: int | None = None,
):
    """按采购单号+料号找进度行。require_model=True 时料号对不上不回退其它料号。"""
    from models import SrmOrder

    pn = (purchase_no or "").strip()
    if not pn:
        return None
    q = db.query(SrmOrder).filter(SrmOrder.purchase_no == pn)
    model = (model_code or "").strip()
    if model:
        rows = q.filter(SrmOrder.product_goods_no == model).all()
        if rows:
            if print_qty and len(rows) > 1:
                pq = int(print_qty)
                qty_hits = [
                    r
                    for r in rows
                    if int(round(float(r.batch_pur_qty or r.output_qty or 0))) == pq
                ]
                if qty_hits:
                    return qty_hits[0]
            return rows[0]
        if require_model:
            return None
    if require_model and model:
        return None
    return q.order_by(SrmOrder.id.desc()).first()


def register_scan(
    db: Session,
    *,
    line_key: str,
    barcode: str,
    code_type: Optional[str] = None,
    operator: str = "",
) -> Tuple[OrderScan, Dict[str, int]]:
    raw = (barcode or "").strip()
    if not raw:
        raise ValueError("条码不能为空")
    if len(raw) > 128:
        raise ValueError("条码过长")

    order = get_order_or_404(db, line_key)
    if order.is_completed:
        raise ValueError("订单已结案，不能继续扫码")

    # 残码/半截码直接拦截，不计入库（db 仅作兼容旧调用位，当前校验不读库）
    barcode = validate_packing_barcode(
        raw,
        customer_id=(order.customer_id or "").strip(),
        purchase_no=(order.purchase_no or "").strip(),
        line_key=line_key,
    )

    # 权威：条码打印登记（订单号 + 料号 + 数量/号段）必须与当前认单一致
    _assert_selected_matches_print_register(db, order, barcode)

    # 权威：条码按镭雕/打印登记对应订单行。真镭雕与打印单号冲突时硬拦；打印桥接批次不跟「镭雕」互比。
    selected_model = (order.product_goods_no or "").strip()
    selected_pn = (order.purchase_no or "").strip()
    print_hit = _lookup_print_hit(db, barcode)
    print_qty = _print_hit_qty(print_hit) or None
    laser_order, laser_batch, laser_err = resolve_packing_line_by_laser(
        db, barcode=barcode, selected_line_key=line_key, print_qty=print_qty
    )
    is_print_bridge = bool(
        laser_batch is not None
        and (getattr(laser_batch, "customer_id", None) or "") == "barcode_print"
    )
    laser_pn = ""
    # 打印桥接进来的批次不是独立镭雕单，不拿它和打印单号互比
    if laser_batch is not None and not is_print_bridge:
        laser_pn = (getattr(laser_batch, "purchase_no", None) or "").strip()
    # 始终查打印登记：对不上当前包装单则硬拦（与是否有镭雕无关）
    print_pn = _lookup_print_purchase(db, barcode)
    if print_pn and selected_pn and print_pn != selected_pn:
        try:
            from aoi_match_service import same_po_family

            print_ok = same_po_family(print_pn, selected_pn)
        except Exception:
            print_ok = False
        if not print_ok:
            print_model = (
                (print_hit.get("pcba_code") or print_hit.get("model_code") or "").strip()
                if print_hit
                else ""
            )
            other = _srm_by_purchase_model(
                db,
                print_pn,
                print_model or selected_model,
                require_model=bool(print_model),
                print_qty=print_qty,
            )
            if not _pack_line_same_mo_pcba(order, other):
                raise ValueError(
                    _format_pack_po_mismatch(
                        order,
                        print_pn,
                        other_wo=(getattr(other, "workorder_no", None) or "") if other else "",
                        other_model=(
                            print_model
                            or ((getattr(other, "product_goods_no", None) or "") if other else "")
                        ),
                    )
                )
    conflict = format_print_laser_conflict(print_pn or selected_pn, laser_pn)
    if conflict:
        raise ValueError(conflict)
    if laser_err:
        # 打印登记挂到另一采购单：同工单+同 PCBA 视为可同箱；否则明确提示换单（不再误报「镭雕冲突」）
        if is_print_bridge:
            other_pn = (getattr(laser_batch, "purchase_no", None) or "").strip()
            other = _srm_by_purchase_model(
                db,
                other_pn,
                (getattr(laser_batch, "model_code", None) or selected_model),
                require_model=True,
                print_qty=print_qty,
            )
            if _pack_line_same_mo_pcba(order, other):
                laser_err = None
            else:
                raise ValueError(
                    _format_pack_po_mismatch(
                        order,
                        other_pn,
                        other_wo=(getattr(other, "workorder_no", None) or "") if other else "",
                        other_model=(getattr(laser_batch, "model_code", None) or ""),
                    )
                )
        if laser_err:
            err_laser = laser_pn or (getattr(laser_batch, "purchase_no", None) or "").strip()
            conflict = format_print_laser_conflict(print_pn or selected_pn, err_laser)
            if conflict:
                raise ValueError(conflict)
            raise ValueError(laser_err)
    if laser_order is not None:
        new_pn = (laser_order.purchase_no or "").strip()
        same_line = (laser_order.line_key or "") == (line_key or "")
        switched = (not same_line) or bool(selected_pn and new_pn and selected_pn != new_pn)
        if switched and _pack_line_same_mo_pcba(order, laser_order):
            # 同工单同料：留在当前已开箱行，不改挂、不报冲突
            switched = False
            laser_order = None
        if switched:
            # 硬拦：不把包装行静默改到另一张单
            if is_print_bridge:
                raise ValueError(
                    _format_pack_po_mismatch(
                        order,
                        new_pn or (getattr(laser_batch, "purchase_no", None) or ""),
                        other_wo=(getattr(laser_order, "workorder_no", None) or ""),
                        other_model=(getattr(laser_order, "product_goods_no", None) or ""),
                    )
                )
            raise ValueError(
                format_print_laser_conflict(print_pn or selected_pn, new_pn or laser_pn)
                or f"打印单号 {selected_pn or '—'} 与镭雕单号 {new_pn or '—'} 冲突"
            )
        if laser_order is not None:
            order = laser_order
            line_key = order.line_key

    # 防串机型：对照「操作员选中的行」（勿用纠正后的行，否则同单错机型会被放过）
    # 工序卡控带上 line_key/so，按本单工程工序（有三防才验三防）
    resolved_key = line_key or (order.line_key or "")
    gate = check_packing_gate(
        db,
        barcode,
        model_code=selected_model or (order.product_goods_no or "").strip(),
        customer_id=(order.customer_id or "").strip(),
        purchase_no=selected_pn or (order.purchase_no or "").strip(),
        line_key=resolved_key,
        so_id=_so_id_from_line_key(resolved_key),
    )
    if not gate.get("ok"):
        raise ValueError(gate.get("message") or "工序卡控未通过")

    existing = db.query(OrderScan).filter(OrderScan.barcode == barcode).first()
    if existing:
        if existing.line_key == line_key:
            raise ValueError("该条码已扫过")
        raise ValueError(f"该条码已属于其他订单（{existing.line_key}）")

    pending = (
        db.query(func.count(OrderScan.id))
        .filter(OrderScan.line_key == line_key, OrderScan.status == SCAN_STATUS_PENDING)
        .scalar()
        or 0
    )
    order_qty = int(order.batch_pur_qty or order.output_qty or 0)
    if order_qty > 0 and pending >= order_qty:
        raise ValueError(f"已达订单量 {order_qty}，请先发货或检查是否扫错单")

    resolved_type = (code_type or detect_code_type(barcode)).strip() or "unknown"
    scan = OrderScan(
        line_key=line_key,
        purchase_no=order.purchase_no,
        barcode=barcode,
        code_type=resolved_type,
        status=SCAN_STATUS_PENDING,
        operator=(operator or "").strip() or None,
        scanned_at=now_shanghai(),
    )
    db.add(scan)
    db.flush()
    # 完整码入库后清掉同单半截残码（不计发货）
    purge_truncated_suffixes(
        db,
        barcode,
        purchase_no=(order.purchase_no or "").strip(),
        line_key=line_key,
        model="order_scan",
    )
    db.flush()

    stats = get_scan_stats(db, [line_key]).get(line_key, {"pending": 0, "shipped": 0})
    # flush 后 get_scan_stats 已含本条，勿再 +1（否则弹窗会多显示 1）
    pending_now = int(stats.get("pending", 0) or 0)
    shipped_now = int(stats.get("shipped", 0) or 0)
    append_scan_log(
        {
            "event": "scan",
            "line_key": line_key,
            "purchase_no": order.purchase_no,
            "barcode": barcode,
            "code_type": resolved_type,
            "operator": operator,
            "pending_qty": pending_now,
            "at": datetime.utcnow().isoformat(),
        }
    )
    return scan, {
        "pending": pending_now,
        "shipped": shipped_now,
        "line_key": line_key,
        "purchase_no": order.purchase_no or "",
        "product_goods_no": (order.product_goods_no or "").strip(),
    }


def _next_shipment_no(db: Session) -> str:
    today = datetime.now().strftime("%Y%m%d")
    prefix = f"SH-{today}-"
    last = (
        db.query(Shipment)
        .filter(Shipment.shipment_no.like(f"{prefix}%"))
        .order_by(Shipment.id.desc())
        .first()
    )
    last_slip = (
        db.query(ShipmentSlip)
        .filter(ShipmentSlip.slip_no.like(f"{prefix}%"))
        .order_by(ShipmentSlip.id.desc())
        .first()
    )
    seq = 1
    for row_no in (
        last.shipment_no if last else None,
        last_slip.slip_no if last_slip else None,
    ):
        if not row_no:
            continue
        try:
            # SH-YYYYMMDD-001 or SH-YYYYMMDD-001-02
            parts = row_no.split("-")
            seq = max(seq, int(parts[2]) + 1)
        except (ValueError, IndexError):
            pass
    return f"{prefix}{seq:03d}"


def create_shipment(
    db: Session,
    *,
    line_key: str,
    ship_date: str,
    box_count: int = 1,
    qty_per_box: int = 1,
    qty: Optional[int] = None,
    logistics: str = "",
    remark: str = "",
    operator: str = "",
    slip_id: Optional[int] = None,
    shipment_no: Optional[str] = None,
    auto_approve: bool = False,
    approved_by: str = "",
    box_ids: Optional[list[int]] = None,
    pack_specs: Optional[list] = None,
    remainder_qty: int = 0,
    ship_plan_id: Optional[int] = None,
) -> Shipment:
    """创建出库单。

    默认 auto_approve=False：扫码进入 awaiting_approve，出库单 approval_status=pending，
    须 dxgc/dxgc002/WGQ 确认后才计入已发货。不影响 register_scan。
    """
    order = get_order_or_404(db, line_key)
    pack_boxes: list[ShipmentBox] = []
    box_qtys: Optional[list[int]] = None
    extra_loose: list[OrderScan] = []
    id_list = [int(x) for x in (box_ids or []) if int(x) > 0]
    # 未指定箱号时：自动带已封箱待发；数量可空=全部已封待出（散板不算待出库）
    if not id_list:
        auto_boxes = list_pending_boxes_for_ship(db, line_key)
        if auto_boxes:
            id_list = [int(b.id) for b in auto_boxes]
            boxed_sum = sum(int(b.qty or 0) for b in auto_boxes)
            if qty is None or int(qty) <= 0:
                remainder_qty = 0
            else:
                want = int(qty)
                if want < boxed_sum:
                    running = 0
                    keep: list[int] = []
                    for b in auto_boxes:
                        qn = int(b.qty or 0)
                        if running + qn <= want:
                            keep.append(int(b.id))
                            running += qn
                        else:
                            break
                    id_list = keep
                    remainder_qty = 0
                else:
                    # 超出已封箱部分不再自动带散板
                    remainder_qty = 0
    if id_list:
        pack_boxes = (
            db.query(ShipmentBox)
            .filter(ShipmentBox.id.in_(id_list))
            .order_by(ShipmentBox.id.asc())
            .all()
        )
        if len(pack_boxes) != len(set(id_list)):
            raise ValueError("所选箱子不存在")
        for b in pack_boxes:
            if b.line_key != line_key:
                raise ValueError(f"箱子 {b.box_no} 不属于本订单")
            if (b.status or "").strip() != BOX_STATUS_SEALED:
                raise ValueError(f"箱子 {b.box_no} 不是已封箱待发（当前 {b.status}）；未封箱不算待出库")
            if b.shipment_id:
                raise ValueError(f"箱子 {b.box_no} 已在出库单中")
        pending_scans = (
            db.query(OrderScan)
            .filter(
                OrderScan.line_key == line_key,
                OrderScan.status == SCAN_STATUS_PENDING,
                OrderScan.box_id.in_([b.id for b in pack_boxes]),
            )
            .order_by(OrderScan.id.asc())
            .all()
        )
        if not pending_scans:
            raise ValueError("所选箱子没有待发板码")
        ship_n = len(pending_scans)
        to_ship = list(pending_scans)
        boxes_n = len(pack_boxes)
        extra_loose: list[OrderScan] = []
        try:
            rem_n = int(remainder_qty or 0)
        except (TypeError, ValueError):
            rem_n = 0
        if rem_n > 0:
            extra_loose = (
                db.query(OrderScan)
                .filter(
                    OrderScan.line_key == line_key,
                    OrderScan.status == SCAN_STATUS_PENDING,
                    OrderScan.box_id.is_(None),
                )
                .order_by(OrderScan.id.asc())
                .limit(rem_n)
                .all()
            )
            if len(extra_loose) < rem_n:
                raise ValueError(
                    f"尾数 {rem_n} 超过散板待发 {len(extra_loose)}"
                )
            to_ship = to_ship + extra_loose
            ship_n = len(to_ship)
            boxes_n = len(pack_boxes) + 1
        box_qty_list = [int(b.qty or 0) for b in pack_boxes]
        if extra_loose:
            box_qty_list.append(len(extra_loose))
        per_n = _typical_qty_per_box(box_qty_list)
        note = format_pack_note_from_qtys(box_qty_list)
        if note and "装箱" not in (remark or ""):
            base = (remark or "").strip()
            remark = f"{base}；{note}" if base else note
    else:
        pending_scans = (
            db.query(OrderScan)
            .filter(
                OrderScan.line_key == line_key,
                OrderScan.status == SCAN_STATUS_PENDING,
                OrderScan.box_id.is_(None),
            )
            .order_by(OrderScan.id.asc())
            .all()
        )
        if not pending_scans:
            raise ValueError("没有待发的散板（已封箱请勾选箱子发货）")

        pending_n = len(pending_scans)
        if qty is None or int(qty) <= 0:
            ship_n = pending_n
        else:
            ship_n = int(qty)
            if ship_n > pending_n:
                raise ValueError(f"出货数 {ship_n} 超过已入库待出 {pending_n}")
        to_ship = pending_scans[:ship_n]
        spec_rows = [s for s in (pack_specs or []) if isinstance(s, dict)]
        if spec_rows or int(remainder_qty or 0) > 0:
            try:
                rem_n = int(remainder_qty or 0)
            except (TypeError, ValueError):
                rem_n = 0
            box_qtys = expand_pack_specs(spec_rows, rem_n)
            packed_n = sum(box_qtys)
            if packed_n != ship_n:
                raise ValueError(
                    f"各棉片数+尾数 {packed_n} 与发货数 {ship_n} 不一致"
                )
            boxes_n = len(box_qtys)
            pers = []
            for s in spec_rows:
                try:
                    if int(s.get("qty") or 0) > 0:
                        pers.append(int(s.get("qty_per_box") or s.get("per") or 0))
                except (TypeError, ValueError):
                    continue
            per_n = max(pers) if pers else 1
            note = format_pack_note(spec_rows, rem_n)
            if note:
                base = (remark or "").strip()
                remark = f"{base}；{note}" if base else note
        else:
            boxes_n = max(int(box_count or 1), 1)
            try:
                per_n = int(qty_per_box or 0)
            except (TypeError, ValueError):
                per_n = 0
            if per_n < 1:
                per_n = ship_n if boxes_n <= 1 else max(1, (ship_n + boxes_n - 1) // boxes_n)
            expand_box_qtys(ship_n, boxes_n, per_n)

    now = datetime.utcnow()
    if auto_approve:
        approval = SHIP_APPROVAL_APPROVED
        scan_status = SCAN_STATUS_SHIPPED
        appr_by = (approved_by or operator or "").strip() or None
        appr_at = now
    else:
        approval = SHIP_APPROVAL_PENDING
        scan_status = SCAN_STATUS_AWAITING
        appr_by = None
        appr_at = None

    plan_id = int(ship_plan_id) if ship_plan_id else 0
    if plan_id <= 0:
        try:
            from ship_plan_service import find_open_plan_line

            open_ln = find_open_plan_line(db, line_key)
            if open_ln is not None:
                plan_id = int(open_ln.plan_id)
        except Exception:
            plan_id = 0

    shipment = Shipment(
        shipment_no=(shipment_no or "").strip() or _next_shipment_no(db),
        slip_id=int(slip_id) if slip_id else None,
        ship_plan_id=plan_id or None,
        line_key=line_key,
        purchase_no=order.purchase_no,
        customer_name=order.customer_name,
        product_goods_no=order.product_goods_no,
        product_goods_name=order.product_goods_name,
        qty=ship_n,
        ship_date=ship_date,
        box_count=boxes_n,
        qty_per_box=per_n,
        logistics=(logistics or "").strip() or None,
        remark=(remark or "").strip() or None,
        operator=(operator or "").strip() or None,
        approval_status=approval,
        approved_by=appr_by,
        approved_at=appr_at,
        created_at=now,
    )
    db.add(shipment)
    db.flush()

    # 计划完成率仅在审核通过后回写；提交待审不记入计划已发
    if plan_id > 0 and auto_approve:
        from ship_plan_service import apply_shipment_to_plan

        apply_shipment_to_plan(
            db, ship_plan_id=plan_id, line_key=line_key, qty=int(ship_n)
        )

    for scan in to_ship:
        scan.status = scan_status
        scan.shipment_id = shipment.id
        scan.shipped_at = now if auto_approve else None
    if pack_boxes:
        box_status = BOX_STATUS_SHIPPED if auto_approve else BOX_STATUS_AWAITING
        for b in pack_boxes:
            b.shipment_id = shipment.id
            b.slip_id = int(slip_id) if slip_id else b.slip_id
            b.ship_date = ship_date
            b.status = box_status
        if extra_loose:
            rem_box = ShipmentBox(
                box_no=_next_box_no(db),
                shipment_id=shipment.id,
                slip_id=int(slip_id) if slip_id else None,
                line_key=line_key,
                purchase_no=order.purchase_no or "",
                product_goods_no=order.product_goods_no,
                product_goods_name=order.product_goods_name,
                customer_name=order.customer_name,
                box_index=len(pack_boxes) + 1,
                box_count=int(boxes_n),
                qty=len(extra_loose),
                qty_target=len(extra_loose),
                status=box_status,
                pack_mode="ship",
                ship_date=ship_date or "",
                created_at=now,
            )
            db.add(rem_box)
            db.flush()
            for s in extra_loose:
                s.box_id = rem_box.id
    else:
        _create_boxes_for_shipment(db, shipment, to_ship, box_qtys=box_qtys)

    append_scan_log(
        {
            "event": "ship",
            "shipment_no": shipment.shipment_no,
            "slip_id": shipment.slip_id,
            "line_key": line_key,
            "purchase_no": order.purchase_no,
            "qty": ship_n,
            "operator": operator,
            "approval_status": approval,
            "at": now.isoformat(),
        }
    )
    return shipment


def create_multi_shipment(
    db: Session,
    *,
    customer_id: str,
    ship_date: str,
    lines: list[dict],
    logistics: str = "",
    remark: str = "",
    operator: str = "",
    ship_plan_id: Optional[int] = None,
) -> dict:
    """同客户多订单合并发货：手填每单数量，不得超过该单待发。

    lines: [{line_key, qty, box_count?, qty_per_box?, pack_specs?, remainder_qty?}]
    不改扫码入库逻辑，仅消费 pending 扫码。
    """
    cid = (customer_id or "").strip()
    if not cid:
        raise ValueError("请指定客户")
    if not lines:
        raise ValueError("请至少选择一个订单并填写发货数量")

    # 规范化并校验
    normalized: list[tuple[SrmOrder, int, int, int, list[int], list[dict], int]] = []
    seen: set[str] = set()
    for raw in lines:
        key = str((raw or {}).get("line_key") or "").strip()
        if not key:
            raise ValueError("存在空的订单行")
        if key in seen:
            raise ValueError(f"订单行重复：{key}")
        seen.add(key)
        raw_ids = (raw or {}).get("box_ids") or []
        box_id_list: list[int] = []
        for x in raw_ids:
            try:
                n = int(x)
            except (TypeError, ValueError):
                continue
            if n > 0:
                box_id_list.append(n)
        try:
            qty = int((raw or {}).get("qty") or 0)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"发货数量无效：{key}") from exc
        try:
            boxes = int((raw or {}).get("box_count") or 0)
        except (TypeError, ValueError):
            boxes = 0
        try:
            per = int((raw or {}).get("qty_per_box") or 0)
        except (TypeError, ValueError):
            per = 0
        spec_rows: list[dict] = []
        for s in (raw or {}).get("pack_specs") or []:
            if not isinstance(s, dict):
                continue
            try:
                spec_rows.append(
                    {
                        "qty": int(s.get("qty") or 0),
                        "qty_per_box": int(s.get("qty_per_box") or s.get("per") or 0),
                        "box_count": int(s.get("box_count") or 0),
                    }
                )
            except (TypeError, ValueError) as exc:
                raise ValueError(f"订单装箱规格无效：{key}") from exc
        try:
            rem = int((raw or {}).get("remainder_qty") or 0)
        except (TypeError, ValueError):
            rem = 0
        order = get_order_or_404(db, key)
        ocid = (order.customer_id or "").strip()
        if ocid != cid:
            raise ValueError(
                f"订单 {order.purchase_no} 客户不一致（要求同一客户合并发货）"
            )
        if order.is_completed:
            raise ValueError(f"订单 {order.purchase_no} 已结案，不能发货")
        if box_id_list:
            sealed = (
                db.query(ShipmentBox)
                .filter(ShipmentBox.id.in_(box_id_list), ShipmentBox.line_key == key)
                .all()
            )
            if len(sealed) != len(set(box_id_list)):
                raise ValueError(f"订单 {order.purchase_no} 所选箱子无效")
            qty = sum(int(b.qty or 0) for b in sealed)
            boxes = len(sealed)
            per = _typical_qty_per_box([int(b.qty or 0) for b in sealed])
            spec_rows = []
            if rem < 0:
                rem = 0
            if rem > 0:
                pending_n = count_loose_pending(db, key)
                if rem > int(pending_n):
                    raise ValueError(
                        f"订单 {order.purchase_no} 尾数 {rem} 超过散板待发 {pending_n}"
                    )
                qty += rem
                boxes += 1
            if qty <= 0:
                raise ValueError(f"订单 {order.purchase_no} 所选箱子数量为 0")
        else:
            # 未勾选箱号：自动带封箱+散板；数量可空=全部待发（不必为箱号再填数量）
            pending_all = count_line_pending(db, key)
            if qty <= 0:
                qty = int(pending_all)
            if qty <= 0:
                raise ValueError(f"订单 {order.purchase_no} 没有待发数量")
            if qty > int(pending_all):
                raise ValueError(
                    f"订单 {order.purchase_no} 出货数 {qty} 超过待发 {pending_all}"
                )
            # 箱数/每箱可不填：交给 create_shipment 自动按已封箱分解
            if boxes < 1:
                boxes = 1
            if per < 1:
                per = 0
            rem = 0
            spec_rows = []
        normalized.append((order, qty, max(boxes, 1), per, box_id_list, spec_rows, rem))

    slip_no = _next_shipment_no(db)
    first = normalized[0][0]
    slip = ShipmentSlip(
        slip_no=slip_no,
        customer_id=cid,
        customer_name=first.customer_name or cid,
        ship_date=ship_date,
        logistics=(logistics or "").strip() or None,
        remark=(remark or "").strip() or None,
        operator=(operator or "").strip() or None,
        line_count=0,
        total_qty=0,
        created_at=datetime.utcnow(),
    )
    db.add(slip)
    db.flush()

    shipments: list[Shipment] = []
    total_qty = 0
    for idx, (order, qty, boxes, per, box_id_list, spec_rows, rem) in enumerate(
        normalized, start=1
    ):
        ship = create_shipment(
            db,
            line_key=order.line_key,
            ship_date=ship_date,
            box_count=boxes,
            qty_per_box=per,
            qty=qty,
            logistics=logistics,
            remark=remark,
            operator=operator,
            slip_id=slip.id,
            shipment_no=f"{slip_no}-{idx:02d}",
            box_ids=box_id_list,
            pack_specs=spec_rows,
            remainder_qty=rem,
            ship_plan_id=ship_plan_id,
        )
        shipments.append(ship)
        total_qty += int(ship.qty or 0)

    slip.line_count = len(shipments)
    slip.total_qty = total_qty
    db.flush()
    append_scan_log(
        {
            "event": "ship_multi",
            "slip_no": slip.slip_no,
            "slip_id": slip.id,
            "customer_id": cid,
            "line_count": slip.line_count,
            "total_qty": total_qty,
            "operator": operator,
            "approval_status": SHIP_APPROVAL_PENDING,
            "at": datetime.utcnow().isoformat(),
        }
    )
    return {
        "slip_id": slip.id,
        "slip_no": slip.slip_no,
        "customer_id": slip.customer_id,
        "customer_name": slip.customer_name or "",
        "ship_date": slip.ship_date,
        "logistics": slip.logistics or "",
        "remark": slip.remark or "",
        "operator": slip.operator or "",
        "line_count": slip.line_count,
        "total_qty": slip.total_qty,
        "shipment_ids": [s.id for s in shipments],
        "approval_status": SHIP_APPROVAL_PENDING,
        "message": "已提交发货，待 dxgc / dxgc002 / WGQ 确认后计入已发货",
    }


def get_latest_shipment(db: Session, line_key: str) -> Optional[Shipment]:
    key = (line_key or "").strip()
    if not key:
        return None
    return (
        db.query(Shipment)
        .filter(Shipment.line_key == key)
        .order_by(Shipment.id.desc())
        .first()
    )


def revoke_shipment(
    db: Session,
    *,
    shipment_id: Optional[int] = None,
    line_key: str = "",
    operator: str = "",
) -> dict:
    """撤销出库：将关联包装扫码改回 pending，并删除出库单。

    默认撤销该订单行最近一次出库；也可指定 shipment_id。
    """
    shipment: Optional[Shipment] = None
    if shipment_id:
        shipment = db.query(Shipment).filter(Shipment.id == int(shipment_id)).first()
        if not shipment:
            raise ValueError("发货单不存在")
    else:
        key = (line_key or "").strip()
        if not key:
            raise ValueError("请指定订单行或发货单")
        shipment = get_latest_shipment(db, key)
        if not shipment:
            raise ValueError("该订单没有可撤销的出库记录")

    scans = (
        db.query(OrderScan)
        .filter(OrderScan.shipment_id == shipment.id)
        .order_by(OrderScan.id.asc())
        .all()
    )
    restored = 0
    deleted_backfill = 0
    # 历史补录：删除合成条码，勿回 pending（避免假码占待发）
    # 待审核 awaiting / 已确认 shipped：普通扫码改回 pending
    for scan in scans:
        if is_backfill_scan(scan) or is_backfill_shipment(shipment):
            db.delete(scan)
            deleted_backfill += 1
        else:
            scan.status = SCAN_STATUS_PENDING
            scan.shipment_id = None
            scan.shipped_at = None
            restored += 1

    keep_box_ids: set[int] = set()
    for box in (
        db.query(ShipmentBox).filter(ShipmentBox.shipment_id == shipment.id).all()
    ):
        if (box.pack_mode or "") == "scan":
            keep_box_ids.add(box.id)
            box.shipment_id = None
            box.slip_id = None
            box.status = BOX_STATUS_SEALED
            box.ship_date = ""
        else:
            db.delete(box)
    for scan in scans:
        if is_backfill_scan(scan) or is_backfill_shipment(shipment):
            continue
        if scan.box_id and int(scan.box_id) not in keep_box_ids:
            scan.box_id = None

    info = {
        "id": shipment.id,
        "shipment_no": shipment.shipment_no,
        "line_key": shipment.line_key,
        "purchase_no": shipment.purchase_no,
        "qty": int(shipment.qty or 0),
        "restored_qty": restored,
        "deleted_backfill_qty": deleted_backfill,
        "ship_date": shipment.ship_date,
        "is_backfill": bool(deleted_backfill or is_backfill_shipment(shipment)),
    }
    try:
        from ship_plan_service import reverse_shipment_from_plan

        reverse_shipment_from_plan(
            db,
            ship_plan_id=getattr(shipment, "ship_plan_id", None),
            line_key=shipment.line_key or "",
            qty=int(shipment.qty or 0),
        )
    except Exception:
        pass
    append_scan_log(
        {
            "event": "ship_revoke",
            "shipment_no": shipment.shipment_no,
            "line_key": shipment.line_key,
            "purchase_no": shipment.purchase_no,
            "qty": info["qty"],
            "restored_qty": restored,
            "deleted_backfill_qty": deleted_backfill,
            "operator": operator,
            "at": datetime.utcnow().isoformat(),
        }
    )
    db.delete(shipment)
    db.flush()
    return info


def create_historical_ship_backfill(
    db: Session,
    *,
    line_key: str,
    ship_date: str,
    remark: str = "",
    operator: str = "",
    add_qty: Optional[int] = None,
    target_shipped_qty: Optional[int] = None,
) -> dict:
    """上线前历史发货补录：默认按「追加数量」计入累计已发（不进今日发）。

    - 优先 add_qty：在当前已发基础上再追加 N 片
    - 兼容 target_shipped_qty：把累计已发补到目标数
    - 不调用、不修改 register_scan
    """
    key = (line_key or "").strip()
    if not key:
        raise ValueError("请指定订单行")

    order = get_order_or_404(db, key)
    # 结案单允许历史补录（对齐交货），不影响扫码（结案本身已禁止扫码）

    qtys = compute_internal_ship_qtys(db, key, order=order)
    order_qty = int(round(float(qtys.get("order_qty") or 0)))
    current_shipped = int(qtys.get("shipped_qty") or 0)
    if order_qty <= 0:
        raise ValueError("订单数量无效，无法补录")

    add_n: int
    target: int
    if add_qty is not None:
        try:
            add_n = int(add_qty)
        except (TypeError, ValueError) as exc:
            raise ValueError("追加数量无效") from exc
        if add_n < 1:
            raise ValueError("追加数量须大于 0")
        target = current_shipped + add_n
        if target > order_qty:
            raise ValueError(
                f"追加 {add_n} 后累计已发 {target} 超过订单数 {order_qty}（当前已发 {current_shipped}）"
            )
    elif target_shipped_qty is not None:
        try:
            target = int(target_shipped_qty)
        except (TypeError, ValueError) as exc:
            raise ValueError("目标已发数量无效") from exc
        if target < 1:
            raise ValueError("目标已发数量须大于 0")
        if target > order_qty:
            raise ValueError(f"目标已发 {target} 不能超过订单数 {order_qty}")
        if target <= current_shipped:
            raise ValueError(
                f"当前已发已是 {current_shipped}，目标须大于当前已发（当前未发完 {qtys.get('unshipped_qty')}）"
            )
        add_n = target - current_shipped
    else:
        raise ValueError("请填写追加数量")

    op_name = (operator or "").strip() or "系统"
    ship_op = f"{BACKFILL_OPERATOR_PREFIX}{op_name}"[:64]
    extra = (remark or "").strip()
    ship_remark = f"{BACKFILL_REMARK_TAG}追加{add_n}·累计至{target}"
    if extra:
        ship_remark = f"{ship_remark}；{extra}"[:256]

    shipment = Shipment(
        shipment_no=_next_shipment_no(db),
        slip_id=None,
        line_key=key,
        purchase_no=order.purchase_no,
        customer_name=order.customer_name,
        product_goods_no=order.product_goods_no,
        product_goods_name=order.product_goods_name,
        qty=add_n,
        ship_date=(ship_date or "").strip() or datetime.now().strftime("%Y-%m-%d"),
        box_count=1,
        logistics=None,
        remark=ship_remark,
        operator=ship_op,
        approval_status=SHIP_APPROVAL_APPROVED,
        approved_by=op_name[:64],
        approved_at=datetime.utcnow(),
        created_at=datetime.utcnow(),
    )
    db.add(shipment)
    db.flush()
    # 不写逐片合成条码，累计发按出库单 qty 计入；生产扫码路径不动

    after = compute_internal_ship_qtys(db, key, order=order)
    append_scan_log(
        {
            "event": "ship_backfill",
            "shipment_no": shipment.shipment_no,
            "line_key": key,
            "purchase_no": order.purchase_no,
            "added_qty": add_n,
            "target_shipped_qty": target,
            "shipped_after": after.get("shipped_qty"),
            "unshipped_after": after.get("unshipped_qty"),
            "operator": op_name,
            "at": datetime.utcnow().isoformat(),
        }
    )
    return {
        "shipment_id": shipment.id,
        "shipment_no": shipment.shipment_no,
        "line_key": key,
        "purchase_no": order.purchase_no or "",
        "added_qty": add_n,
        "target_shipped_qty": target,
        "shipped_qty": int(after.get("shipped_qty") or 0),
        "pending_qty": int(after.get("pending_qty") or 0),
        "unshipped_qty": int(after.get("unshipped_qty") or 0),
        "order_qty": order_qty,
        "ship_date": shipment.ship_date,
        "message": (
            f"已追加历史发货 {add_n} 片：累计已发 {after.get('shipped_qty')}，"
            f"未发完 {after.get('unshipped_qty')}（不计入今日发）"
        ),
    }


def compute_internal_ship_qtys(
    db: Session,
    line_key: str,
    *,
    order: Optional[SrmOrder] = None,
) -> dict:
    """订单行内部发货口径（只读，不影响扫码）。

    订单数 / 已入库 / 待发货 / 待审核 / 已发货 / 未发完。
    已发货仅计确认后的 shipped；待审核 awaiting 不算已发。
    """
    key = (line_key or "").strip()
    if not order:
        order = db.query(SrmOrder).filter(SrmOrder.line_key == key).first()
    stats = get_scan_stats(db, [key]).get(key, {"pending": 0, "awaiting": 0, "shipped": 0})
    pending = int(stats.get("pending") or 0)
    awaiting = int(stats.get("awaiting") or 0)
    shipped = int(stats.get("shipped") or 0)
    inbound = pending + awaiting + shipped
    order_qty = float((order.batch_pur_qty if order else 0) or (order.output_qty if order else 0) or 0)
    unshipped = max(int(round(order_qty)) - shipped, 0) if order_qty else 0
    balanced = inbound == pending + awaiting + shipped
    if awaiting > 0:
        status = "awaiting_approve"
        status_label = "待审核"
    elif pending > 0:
        status = "pending_ship"
        status_label = "待发货"
    elif shipped > 0 and unshipped <= 0:
        status = "shipped_done"
        status_label = "已发完"
    elif shipped > 0:
        status = "partial"
        status_label = "部分已发"
    elif inbound <= 0:
        status = "await_pack"
        status_label = "待包装"
    else:
        status = "other"
        status_label = "—"
    return {
        "line_key": key,
        "order_qty": order_qty,
        "inbound_qty": inbound,
        "pending_qty": pending,
        "awaiting_qty": awaiting,
        "shipped_qty": shipped,
        "unshipped_qty": unshipped,
        "balanced": balanced,
        "can_close": bool(unshipped <= 0 and pending <= 0 and awaiting <= 0 and shipped > 0),
        "status": status,
        "status_label": status_label,
    }


def _next_delivery_slip_no(db: Session) -> str:
    """送货单号：FH + 日期 + 流水（与 ERP 发货单号规则一致，区别于批次 SH-）。"""
    try:
        from doc_number import next_doc_number

        return next_doc_number(db, "delivery_note")
    except Exception:
        today = datetime.now().strftime("%Y%m%d")
        prefix = f"FH{today}"
        last = (
            db.query(ShipmentSlip)
            .filter(ShipmentSlip.slip_no.like(f"{prefix}%"))
            .order_by(ShipmentSlip.id.desc())
            .first()
        )
        seq = 1
        if last and last.slip_no and last.slip_no.startswith(prefix):
            try:
                seq = int(last.slip_no[len(prefix) :]) + 1
            except ValueError:
                seq = 1
        return f"{prefix}{seq:04d}"


def ensure_outbound_delivery_slip(
    db: Session,
    shipment: Shipment,
    *,
    operator: str = "",
) -> ShipmentSlip:
    """出库批次审核后绑定送货单号（ShipmentSlip.slip_no）；已有则复用。"""
    if getattr(shipment, "slip_id", None):
        slip = db.query(ShipmentSlip).filter(ShipmentSlip.id == int(shipment.slip_id)).first()
        if slip:
            return slip
    who = (operator or shipment.operator or shipment.approved_by or "").strip()
    ship_date = (shipment.ship_date or "").strip() or datetime.now().strftime("%Y-%m-%d")
    slip = ShipmentSlip(
        slip_no=_next_delivery_slip_no(db),
        customer_id=(shipment.customer_name or shipment.purchase_no or "outbound")[:64],
        customer_name=shipment.customer_name or "",
        ship_date=ship_date,
        logistics=shipment.logistics,
        remark=(shipment.remark or "")[:256] or None,
        operator=who[:64] or None,
        line_count=1,
        total_qty=int(shipment.qty or 0),
        created_at=datetime.utcnow(),
    )
    db.add(slip)
    db.flush()
    shipment.slip_id = int(slip.id)
    db.flush()
    return slip


def approve_shipments(
    db: Session,
    *,
    shipment_id: Optional[int] = None,
    slip_id: Optional[int] = None,
    approver: str = "",
) -> dict:
    """确认已发货：仅将 awaiting_approve → shipped，并标记出库单 approved。"""
    from system_auth import is_ship_approver_username

    who = (approver or "").strip()
    if not is_ship_approver_username(who):
        raise ValueError("无发货确认权限")

    shipments: list[Shipment] = []
    if shipment_id:
        row = db.query(Shipment).filter(Shipment.id == int(shipment_id)).first()
        if not row:
            raise ValueError("发货单不存在")
        shipments = [row]
    elif slip_id:
        shipments = (
            db.query(Shipment)
            .filter(Shipment.slip_id == int(slip_id))
            .order_by(Shipment.id.asc())
            .all()
        )
        if not shipments:
            raise ValueError("合并送货单下没有出库明细")
    else:
        raise ValueError("请指定出库单或合并送货单")

    now = datetime.utcnow()
    approved_ids: list[int] = []
    total_qty = 0
    for ship in shipments:
        st = (ship.approval_status or SHIP_APPROVAL_APPROVED).strip()
        if st == SHIP_APPROVAL_APPROVED:
            continue
        scans = (
            db.query(OrderScan)
            .filter(OrderScan.shipment_id == ship.id)
            .order_by(OrderScan.id.asc())
            .all()
        )
        for scan in scans:
            if (scan.status or "") == SCAN_STATUS_AWAITING or is_backfill_scan(scan):
                scan.status = SCAN_STATUS_SHIPPED
                scan.shipped_at = now
            elif (scan.status or "") != SCAN_STATUS_SHIPPED:
                # 容错：挂在本单上的仍记为已发
                scan.status = SCAN_STATUS_SHIPPED
                scan.shipped_at = now
        ship.approval_status = SHIP_APPROVAL_APPROVED
        ship.approved_by = who[:64]
        ship.approved_at = now
        db.query(ShipmentBox).filter(ShipmentBox.shipment_id == ship.id).update(
            {ShipmentBox.status: BOX_STATUS_SHIPPED},
            synchronize_session=False,
        )
        # 审核通过 = 真正出货：回写发货计划完成率
        pid = int(getattr(ship, "ship_plan_id", None) or 0)
        if pid > 0 and int(ship.qty or 0) > 0:
            try:
                from ship_plan_service import apply_shipment_to_plan

                apply_shipment_to_plan(
                    db,
                    ship_plan_id=pid,
                    line_key=str(ship.line_key or ""),
                    qty=int(ship.qty or 0),
                )
            except Exception:
                pass
        # 审核后自动生成/绑定送货单号（与批次号绑定，供打印二维码）
        if not getattr(ship, "slip_id", None):
            ensure_outbound_delivery_slip(db, ship, operator=who)
        approved_ids.append(ship.id)
        total_qty += int(ship.qty or 0)

    if not approved_ids:
        raise ValueError("没有待确认的出库单（可能已确认）")

    bound_slip_id = (
        int(slip_id)
        if slip_id
        else (int(shipments[0].slip_id) if shipments and shipments[0].slip_id else None)
    )
    slip_no = ""
    if bound_slip_id:
        slip = db.query(ShipmentSlip).filter(ShipmentSlip.id == int(bound_slip_id)).first()
        slip_no = (slip.slip_no if slip else "") or ""

    append_scan_log(
        {
            "event": "ship_approve",
            "shipment_ids": approved_ids,
            "slip_id": bound_slip_id,
            "slip_no": slip_no,
            "qty": total_qty,
            "approver": who,
            "at": now.isoformat(),
        }
    )
    return {
        "approved_count": len(approved_ids),
        "shipment_ids": approved_ids,
        "total_qty": total_qty,
        "approver": who,
        "message": (
            f"已确认发货 {len(approved_ids)} 单，共 {total_qty} 片"
            + (f"；送货单号 {slip_no}" if slip_no else "")
        ),
        "slip_id": bound_slip_id,
        "slip_no": slip_no,
    }


def merge_and_approve_shipments(
    db: Session,
    *,
    shipment_ids: list[int],
    approver: str = "",
) -> dict:
    """销售出库：勾选待审出库单，同客户合并到一张送货单并审核。"""
    from system_auth import is_ship_approver_username

    who = (approver or "").strip()
    if not is_ship_approver_username(who):
        raise ValueError("无发货确认权限")

    ids: list[int] = []
    seen: set[int] = set()
    for raw in shipment_ids or []:
        try:
            n = int(raw)
        except (TypeError, ValueError):
            continue
        if n > 0 and n not in seen:
            seen.add(n)
            ids.append(n)
    if not ids:
        raise ValueError("请勾选待审核的出库批次")

    rows = (
        db.query(Shipment)
        .filter(Shipment.id.in_(ids))
        .order_by(Shipment.id.asc())
        .all()
    )
    if len(rows) != len(ids):
        raise ValueError("部分出库批次不存在，请刷新后重试")

    for ship in rows:
        st = (ship.approval_status or "").strip()
        if st != SHIP_APPROVAL_PENDING:
            raise ValueError(
                f"{ship.shipment_no} 不是待审核状态（当前 {st or '未知'}）"
            )

    cust_keys = {(ship.customer_name or "").strip() for ship in rows}
    if len(cust_keys) > 1:
        raise ValueError("只能合并同一客户的待审出库，请按客户勾选")

    customer_name = next(iter(cust_keys)) if cust_keys else ""
    customer_id = ""
    for ship in rows:
        order = (
            db.query(SrmOrder)
            .filter(SrmOrder.line_key == (ship.line_key or "").strip())
            .first()
        )
        if order and (order.customer_id or "").strip():
            customer_id = (order.customer_id or "").strip()
            if not customer_name:
                customer_name = (order.customer_name or customer_id).strip()
            break
    if not customer_id:
        customer_id = customer_name or "merge"

    slip_ids = {int(s.slip_id) for s in rows if s.slip_id}
    reuse_slip: Optional[ShipmentSlip] = None
    if len(slip_ids) == 1:
        sid = next(iter(slip_ids))
        pending_on_slip = (
            db.query(Shipment)
            .filter(
                Shipment.slip_id == sid,
                Shipment.approval_status == SHIP_APPROVAL_PENDING,
            )
            .all()
        )
        pending_ids = {int(x.id) for x in pending_on_slip}
        if pending_ids == set(ids):
            reuse_slip = db.query(ShipmentSlip).filter(ShipmentSlip.id == sid).first()

    if reuse_slip is None:
        slip_no = _next_delivery_slip_no(db)
        ship_date = (rows[0].ship_date or "").strip() or datetime.now().strftime(
            "%Y-%m-%d"
        )
        logistics = next(
            ((s.logistics or "").strip() for s in rows if (s.logistics or "").strip()),
            "",
        )
        remark = next(
            ((s.remark or "").strip() for s in rows if (s.remark or "").strip()),
            "",
        )
        reuse_slip = ShipmentSlip(
            slip_no=slip_no,
            customer_id=customer_id,
            customer_name=customer_name or customer_id,
            ship_date=ship_date,
            logistics=logistics or None,
            remark=remark or None,
            operator=who[:64] or None,
            line_count=0,
            total_qty=0,
            created_at=datetime.utcnow(),
        )
        db.add(reuse_slip)
        db.flush()

    target_slip_id = int(reuse_slip.id)
    total_qty = 0
    for ship in rows:
        ship.slip_id = target_slip_id
        total_qty += int(ship.qty or 0)
        db.query(ShipmentBox).filter(ShipmentBox.shipment_id == ship.id).update(
            {ShipmentBox.slip_id: target_slip_id},
            synchronize_session=False,
        )

    reuse_slip.line_count = len(rows)
    reuse_slip.total_qty = total_qty
    if customer_name and not (reuse_slip.customer_name or "").strip():
        reuse_slip.customer_name = customer_name
    if customer_id and not (reuse_slip.customer_id or "").strip():
        reuse_slip.customer_id = customer_id
    db.flush()

    result = approve_shipments(
        db,
        slip_id=target_slip_id,
        approver=who,
    )
    result["slip_id"] = target_slip_id
    result["slip_no"] = reuse_slip.slip_no or ""
    result["message"] = (
        f"已审核合并发货单 {reuse_slip.slip_no}："
        f"{result.get('approved_count') or 0} 单 / {result.get('total_qty') or 0} 片"
    )
    append_scan_log(
        {
            "event": "ship_approve_merge",
            "slip_id": target_slip_id,
            "slip_no": reuse_slip.slip_no,
            "shipment_ids": result.get("shipment_ids") or ids,
            "qty": result.get("total_qty") or total_qty,
            "approver": who,
            "at": datetime.utcnow().isoformat(),
        }
    )
    return result


def reverse_ship_approve(
    db: Session,
    *,
    shipment_id: Optional[int] = None,
    slip_id: Optional[int] = None,
    operator: str = "",
) -> dict:
    """反审确认已发货：approved → pending，扫码/箱态回 awaiting_approve。不改动产线扫码写入。"""
    from system_auth import is_ship_approver_username

    who = (operator or "").strip()
    if not is_ship_approver_username(who):
        raise ValueError("无发货确认反审权限")

    shipments: list[Shipment] = []
    if shipment_id:
        row = db.query(Shipment).filter(Shipment.id == int(shipment_id)).first()
        if not row:
            raise ValueError("发货单不存在")
        shipments = [row]
    elif slip_id:
        shipments = (
            db.query(Shipment)
            .filter(Shipment.slip_id == int(slip_id))
            .order_by(Shipment.id.asc())
            .all()
        )
        if not shipments:
            raise ValueError("合并送货单下没有出库明细")
    else:
        raise ValueError("请指定出库单或合并送货单")

    now = datetime.utcnow()
    reversed_ids: list[int] = []
    total_qty = 0
    for ship in shipments:
        st = (ship.approval_status or "").strip()
        if st != SHIP_APPROVAL_APPROVED:
            continue
        scans = (
            db.query(OrderScan)
            .filter(OrderScan.shipment_id == ship.id)
            .order_by(OrderScan.id.asc())
            .all()
        )
        for scan in scans:
            if (scan.status or "") == SCAN_STATUS_SHIPPED:
                scan.status = SCAN_STATUS_AWAITING
                scan.shipped_at = None
        ship.approval_status = SHIP_APPROVAL_PENDING
        ship.approved_by = ""
        ship.approved_at = None
        db.query(ShipmentBox).filter(ShipmentBox.shipment_id == ship.id).update(
            {ShipmentBox.status: BOX_STATUS_AWAITING},
            synchronize_session=False,
        )
        # 反审：回退计划已发
        pid = int(getattr(ship, "ship_plan_id", None) or 0)
        if pid > 0 and int(ship.qty or 0) > 0:
            try:
                from ship_plan_service import reverse_shipment_from_plan

                reverse_shipment_from_plan(
                    db,
                    ship_plan_id=pid,
                    line_key=str(ship.line_key or ""),
                    qty=int(ship.qty or 0),
                )
            except Exception:
                pass
        reversed_ids.append(ship.id)
        total_qty += int(ship.qty or 0)

    if not reversed_ids:
        raise ValueError("没有可反审的已确认出库单")

    append_scan_log(
        {
            "event": "ship_approve_reverse",
            "shipment_ids": reversed_ids,
            "slip_id": slip_id,
            "qty": total_qty,
            "operator": who,
            "at": now.isoformat(),
        }
    )
    return {
        "reversed_count": len(reversed_ids),
        "shipment_ids": reversed_ids,
        "total_qty": total_qty,
        "operator": who,
        "message": f"已反审发货确认 {len(reversed_ids)} 单，共 {total_qty} 片",
    }


def list_pending_ship_approvals(db: Session, *, limit: int = 200) -> list[dict]:
    """待审核出库单列表（成品发货页）。"""
    rows = (
        db.query(Shipment)
        .filter(Shipment.approval_status == SHIP_APPROVAL_PENDING)
        .order_by(Shipment.id.desc())
        .limit(max(1, min(int(limit or 200), 500)))
        .all()
    )
    ids = [int(s.id) for s in rows]
    box_qtys: dict[int, list[int]] = {}
    if ids:
        for b in (
            db.query(ShipmentBox)
            .filter(ShipmentBox.shipment_id.in_(ids))
            .order_by(ShipmentBox.box_index.asc(), ShipmentBox.id.asc())
            .all()
        ):
            box_qtys.setdefault(int(b.shipment_id), []).append(int(b.qty or 0))
    out: list[dict] = []
    for s in rows:
        qtys = box_qtys.get(int(s.id)) or []
        pack_note = format_pack_note_from_qtys(qtys)
        remark = pack_note or (s.remark or "").strip()
        out.append(
            {
                "id": s.id,
                "shipment_no": s.shipment_no,
                "slip_id": s.slip_id,
                "line_key": s.line_key,
                "purchase_no": s.purchase_no or "",
                "customer_name": s.customer_name or "",
                "product_goods_no": s.product_goods_no or "",
                "product_goods_name": s.product_goods_name or "",
                "qty": int(s.qty or 0),
                "ship_date": s.ship_date or "",
                "box_count": len(qtys) if qtys else int(s.box_count or 0),
                "qty_per_box": _typical_qty_per_box(qtys)
                if qtys
                else int(getattr(s, "qty_per_box", None) or 1),
                "operator": s.operator or "",
                "remark": remark,
                "pack_note": pack_note or remark,
                "approval_status": s.approval_status or SHIP_APPROVAL_PENDING,
                "created_at": s.created_at.isoformat(sep=" ", timespec="seconds")
                if s.created_at
                else None,
            }
        )
    return out


def shipped_qty_by_ship_date(
    db: Session,
    line_keys: list[str],
    *,
    ship_date: str,
) -> Dict[str, int]:
    """按送货日汇总已确认发货数量（approval_status=approved）。

    不含历史发货补录（backfill），补录只进累计已发，不进「今日发」。
    """
    from sqlalchemy import and_, not_, or_

    keys = [k for k in {(x or "").strip() for x in line_keys} if k]
    if not keys or not (ship_date or "").strip():
        return {}
    day = ship_date.strip()
    not_backfill = and_(
        or_(Shipment.operator.is_(None), ~Shipment.operator.like(f"{BACKFILL_OPERATOR_PREFIX}%")),
        or_(Shipment.remark.is_(None), ~Shipment.remark.like(f"{BACKFILL_REMARK_TAG}%")),
    )
    rows = (
        db.query(Shipment.line_key, func.coalesce(func.sum(Shipment.qty), 0))
        .filter(
            Shipment.line_key.in_(keys),
            Shipment.ship_date == day,
            Shipment.approval_status == SHIP_APPROVAL_APPROVED,
            not_backfill,
        )
        .group_by(Shipment.line_key)
        .all()
    )
    return {str(lk): int(qty or 0) for lk, qty in rows}


def list_shipments_for_line(db: Session, line_key: str, *, limit: int = 100) -> list[Shipment]:
    key = (line_key or "").strip()
    if not key:
        return []
    return (
        db.query(Shipment)
        .filter(Shipment.line_key == key)
        .order_by(Shipment.id.desc())
        .limit(max(1, min(int(limit or 100), 500)))
        .all()
    )


def get_line_reconcile(db: Session, line_key: str) -> dict:
    """内部对账：EMS 入库/发货闭合 + 历次出库单。SRM 数量仅只读旁注。"""
    order = get_order_or_404(db, line_key)
    qtys = compute_internal_ship_qtys(db, line_key, order=order)
    shipments = list_shipments_for_line(db, line_key)
    return {
        **qtys,
        "purchase_no": order.purchase_no or "",
        "customer_id": order.customer_id or "",
        "customer_name": order.customer_name or "",
        "model_code": order.product_goods_no or "",
        "model_name": order.product_goods_name or "",
        "product_spec": order.product_spec or "",
        "is_completed": bool(order.is_completed),
        # 客户侧只读，不参与对账结论
        "srm_delivery_qty": float(order.delivery_qty or 0),
        "srm_receive_qty": float(order.receive_qty or 0),
        "srm_un_delivery_qty": float(order.un_delivery_qty or 0),
        "shipments": [
            {
                "id": s.id,
                "shipment_no": s.shipment_no,
                "ship_date": s.ship_date,
                "qty": int(s.qty or 0),
                "box_count": int(s.box_count or 0),
                "qty_per_box": int(getattr(s, "qty_per_box", None) or 1),
                "logistics": s.logistics or "",
                "remark": s.remark or "",
                "operator": s.operator or "",
                "created_at": s.created_at.isoformat(sep=" ", timespec="seconds")
                if s.created_at
                else None,
            }
            for s in shipments
        ],
    }


def _pack_note_for_shipment(db: Session, shipment: Shipment) -> str:
    """备注保留装箱自动核算：优先单据备注中的装箱句，否则按本单箱明细重算。"""
    raw = (shipment.remark or "").strip()
    if "装箱：" in raw:
        return raw
    qtys = [
        int(b.qty or 0)
        for b in (
            db.query(ShipmentBox)
            .filter(ShipmentBox.shipment_id == int(shipment.id))
            .order_by(ShipmentBox.box_index.asc(), ShipmentBox.id.asc())
            .all()
        )
        if int(b.qty or 0) > 0
    ]
    note = format_pack_note_from_qtys(qtys)
    if note and raw:
        return f"{raw}；{note}"
    return note or raw


def _delivery_slip_qr_fields(*, delivery_no: str, batch_nos: list[str]) -> dict:
    """二维码暗码固定为「送货单号#批次号」（单个批次，不用 + 拼接多批）。"""
    delivery = (delivery_no or "").strip()
    seen: set[str] = set()
    batches: list[str] = []
    for x in batch_nos:
        b = (x or "").strip()
        if b and b not in seen:
            seen.add(b)
            batches.append(b)
    # 约定只绑一个批次号；合并历史单取首个出库批次
    batch = batches[0] if batches else ""
    qr_text = f"{delivery}#{batch}" if delivery and batch else (delivery or batch or "")
    return {
        "delivery_no": delivery,
        "batch_no": batch,
        "batch_nos": batches,
        "qr_text": qr_text,
        "qr_data_url": _qr_png_data_url(qr_text) if qr_text else "",
    }


def build_delivery_slip(db: Session, shipment_id: int) -> dict:
    """送货单打印数据（对齐《送货单.xlsx》模板）。

    若该出库单挂在合并送货单上，返回整张合并单；否则单行。
    本次送货数量=本单发货；累计送货数=确认已发合计；备注保留装箱核算。
    送货单号与批次号绑定；二维码暗码 = 送货单号#批次号。
    """
    shipment = db.query(Shipment).filter(Shipment.id == int(shipment_id)).first()
    if not shipment:
        raise ValueError("发货单不存在")
    # 已审核但未绑定送货单号时，打印前补建
    if (shipment.approval_status or "").strip() == SHIP_APPROVAL_APPROVED and not getattr(
        shipment, "slip_id", None
    ):
        ensure_outbound_delivery_slip(
            db,
            shipment,
            operator=(shipment.approved_by or shipment.operator or ""),
        )
        db.flush()
    if getattr(shipment, "slip_id", None):
        return build_delivery_slip_for_slip(db, int(shipment.slip_id))
    order = db.query(SrmOrder).filter(SrmOrder.line_key == shipment.line_key).first()
    qtys = compute_internal_ship_qtys(db, shipment.line_key, order=order)
    undelivered = int(qtys["unshipped_qty"])
    spec = ""
    unit = "PCS"
    if order:
        spec = (order.product_spec or order.product_goods_name or "").strip()
    goods_name = shipment.product_goods_name or (order.product_goods_name if order else "") or ""
    if not spec:
        spec = goods_name
    remark = _pack_note_for_shipment(db, shipment)
    batch_no = (shipment.shipment_no or "").strip()
    # 未审核且无送货单：仍可用批次号预览，但不能正式打印
    delivery_no = ""
    qr = _delivery_slip_qr_fields(delivery_no=delivery_no, batch_nos=[batch_no])
    return {
        "id": shipment.id,
        "slip_id": None,
        "shipment_no": delivery_no or batch_no,
        "delivery_no": delivery_no,
        "batch_no": batch_no,
        "ship_date": shipment.ship_date,
        "customer_name": shipment.customer_name
        or (order.customer_name if order else "")
        or "",
        "warehouse": "成品仓",
        "logistics": shipment.logistics or "",
        "address": COMPANY_ADDRESS,
        "operator": shipment.operator or "",
        "approver": shipment.approved_by or "",
        "remark": remark,
        "box_count": int(shipment.box_count or 0),
        "print_title": "送货单",
        "company_name": COMPANY_NAME,
        "company_address": COMPANY_ADDRESS,
        "can_print": (shipment.approval_status or "").strip() == SHIP_APPROVAL_APPROVED
        and bool(delivery_no),
        "status": shipment.approval_status or "",
        **qr,
        "lines": [
            {
                "seq": 1,
                "purchase_no": shipment.purchase_no or "",
                "goods_no": shipment.product_goods_no
                or (order.product_goods_no if order else "")
                or "",
                "goods_name": goods_name,
                "spec": spec,
                "unit": unit,
                "order_qty": qtys["order_qty"],
                "delivery_qty": int(shipment.qty or 0),
                # 累计送货：已确认 + 待审（含本单），与现场「已发出」口径一致
                "shipped_qty": int(qtys["shipped_qty"]) + int(qtys["awaiting_qty"]),
                "undelivered_qty": undelivered,
                "remark": remark,
                "shipment_id": shipment.id,
                "batch_no": batch_no,
            }
        ],
        "summary": qtys,
    }


def build_delivery_slip_for_slip(db: Session, slip_id: int) -> dict:
    """合并送货单打印：多订单多行。"""
    slip = db.query(ShipmentSlip).filter(ShipmentSlip.id == int(slip_id)).first()
    if not slip:
        raise ValueError("送货单不存在")
    shipments = (
        db.query(Shipment)
        .filter(Shipment.slip_id == slip.id)
        .order_by(Shipment.id.asc())
        .all()
    )
    if not shipments:
        raise ValueError("送货单无明细")
    lines = []
    batch_nos: list[str] = []
    all_approved = True
    for idx, shipment in enumerate(shipments, start=1):
        if (shipment.approval_status or "").strip() != SHIP_APPROVAL_APPROVED:
            all_approved = False
        batch_no = (shipment.shipment_no or "").strip()
        if batch_no:
            batch_nos.append(batch_no)
        order = db.query(SrmOrder).filter(SrmOrder.line_key == shipment.line_key).first()
        qtys = compute_internal_ship_qtys(db, shipment.line_key, order=order)
        spec = ""
        if order:
            spec = (order.product_spec or order.product_goods_name or "").strip()
        goods_name = (
            shipment.product_goods_name
            or (order.product_goods_name if order else "")
            or ""
        )
        if not spec:
            spec = goods_name
        remark = _pack_note_for_shipment(db, shipment) or (slip.remark or "")
        lines.append(
            {
                "seq": idx,
                "purchase_no": shipment.purchase_no or "",
                "goods_no": shipment.product_goods_no
                or (order.product_goods_no if order else "")
                or "",
                "goods_name": goods_name,
                "spec": spec,
                "unit": "PCS",
                "order_qty": qtys["order_qty"],
                "delivery_qty": int(shipment.qty or 0),
                "shipped_qty": int(qtys["shipped_qty"]) + int(qtys["awaiting_qty"]),
                "undelivered_qty": int(qtys["unshipped_qty"]),
                "remark": remark,
                "shipment_id": shipment.id,
                "batch_no": batch_no,
            }
        )
    delivery_no = (slip.slip_no or "").strip()
    # 历史 SH- 前缀的合并单号：打印仍可用，但新单用 FH
    qr = _delivery_slip_qr_fields(delivery_no=delivery_no, batch_nos=batch_nos)
    return {
        "id": shipments[0].id,
        "slip_id": slip.id,
        "shipment_no": delivery_no,
        "delivery_no": delivery_no,
        "batch_no": qr["batch_no"],
        "ship_date": slip.ship_date,
        "customer_name": slip.customer_name or "",
        "warehouse": "成品仓",
        "logistics": slip.logistics or "",
        "address": COMPANY_ADDRESS,
        "operator": slip.operator or "",
        "approver": (shipments[0].approved_by or "") if shipments else "",
        "remark": slip.remark or "",
        "box_count": sum(int(s.box_count or 0) for s in shipments),
        "print_title": "送货单",
        "company_name": COMPANY_NAME,
        "company_address": COMPANY_ADDRESS,
        "can_print": all_approved and bool(delivery_no),
        "status": "approved" if all_approved else "pending",
        **qr,
        "lines": lines,
        "summary": {
            "line_count": len(lines),
            "total_qty": int(slip.total_qty or 0),
        },
    }


def _label_fields_for_shipment(db: Session, shipment: Shipment, *, slip_no: str) -> dict:
    order = db.query(SrmOrder).filter(SrmOrder.line_key == shipment.line_key).first()
    goods_no = (
        shipment.product_goods_no
        or (order.product_goods_no if order else "")
        or ""
    ).strip()
    goods_name = (
        shipment.product_goods_name
        or (order.product_goods_name if order else "")
        or ""
    ).strip()
    spec = ""
    if order:
        spec = (order.product_spec or "").strip()
    if not spec:
        spec = goods_name
    slip_text = (slip_no or shipment.shipment_no or "").strip()
    return {
        "title": "产品标签",
        "goods_no": goods_no,
        "goods_name": goods_name,
        "spec": spec,
        "version": "",
        "bom": "",
        "approval_no": "",
        "brand": "",
        "slip_no": slip_text,
        "supplier": COMPANY_NAME,
        "purchase_no": (shipment.purchase_no or "").strip(),
        "iqc": "",
        "ship_date": shipment.ship_date or "",
        "customer_name": shipment.customer_name or "",
        "barcode_text": goods_no,
        "slip_qr_text": slip_text,
        "qr_barcode_png": _qr_png_data_url(goods_no),
        "qr_slip_png": _qr_png_data_url(slip_text),
        "shipment_id": shipment.id,
        "shipment_no": shipment.shipment_no or "",
        "box_no": "",
        "box_index": 0,
        "box_count": int(shipment.box_count or 0),
        "qr_box_png": "",
        "box_qr_text": "",
    }


def _labels_from_shipments(
    db: Session,
    shipments: list[Shipment],
    *,
    slip_no: str,
) -> list[dict]:
    labels: list[dict] = []
    for shipment in shipments:
        ship_boxes = ensure_shipment_boxes(db, shipment)
        base = _label_fields_for_shipment(db, shipment, slip_no=slip_no)
        if not ship_boxes:
            labels.append({**base, "qty": int(shipment.qty or 0), "unit": "PCS"})
            continue
        for box in ship_boxes:
            # 二维码内容=箱号本身，扫枪直接得到 JL-…；追溯页另用 box_trace_url
            qr_text = (box.box_no or "").strip()
            labels.append(
                {
                    **base,
                    "qty": int(box.qty or 0),
                    "unit": "PCS",
                    "box_no": box.box_no,
                    "box_index": int(box.box_index or 0),
                    "box_count": int(box.box_count or 0),
                    "qr_box_png": _qr_png_data_url(qr_text),
                    "box_qr_text": qr_text,
                    "trace_url": box_trace_url(box.box_no),
                    "barcode_text": box.box_no,
                    "qr_barcode_png": _qr_png_data_url(qr_text),
                }
            )
    return labels


def _fmt_label_date(raw: str = "", fallback_dt: Optional[datetime] = None) -> str:
    """内箱标签日期：YYYY/M/D。"""
    s = (raw or "").strip()
    m = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
    if m:
        return f"{int(m.group(1))}/{int(m.group(2))}/{int(m.group(3))}"
    if fallback_dt:
        return f"{fallback_dt.year}/{fallback_dt.month}/{fallback_dt.day}"
    now = datetime.now()
    return f"{now.year}/{now.month}/{now.day}"


_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_CODE_LIKE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-]{0,31}$")


def _normalize_customer_code(raw: str = "") -> str:
    """仅保留非中文客户代码（如 A061 / A037）；ems:A061 → A061。"""
    s = (raw or "").strip()
    if not s or _CJK_RE.search(s):
        return ""
    if ":" in s:
        s = s.split(":", 1)[-1].strip()
    s = s.strip()
    if not s or _CJK_RE.search(s):
        return ""
    if _CODE_LIKE_RE.match(s):
        return s.upper()
    return ""


def _box_label_customer_code(db: Session, box: ShipmentBox, order: Optional[SrmOrder]) -> str:
    """客户代码：工程码 / ems:Axxx / 销售单 customer_code；绝不回落中文名。"""
    candidates: list[str] = []
    if order:
        candidates.append((order.customer_id or "").strip())
        try:
            from config import get_engineering_customer_by_srm_id

            eng = get_engineering_customer_by_srm_id((order.customer_id or "").strip())
            if eng:
                candidates.append((eng.get("internal_code") or "").strip())
                candidates.append((eng.get("customer_id") or "").strip())
        except Exception:
            pass
    key = (box.line_key or "").strip()
    if key.startswith("ems_so|"):
        try:
            from models import ErpSalesOrder

            parts = key.split("|")
            so_id = int(parts[1]) if len(parts) > 1 else 0
            if so_id > 0:
                so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
                if so:
                    candidates.append((getattr(so, "customer_code", None) or "").strip())
        except Exception:
            pass
    pn = (box.purchase_no or (order.purchase_no if order else "") or "").strip()
    if pn:
        try:
            from models import ErpSalesOrder

            so = (
                db.query(ErpSalesOrder)
                .filter(ErpSalesOrder.so_no == pn)
                .order_by(ErpSalesOrder.id.desc())
                .first()
            )
            if so:
                candidates.append((getattr(so, "customer_code", None) or "").strip())
        except Exception:
            pass
    for raw in candidates:
        code = _normalize_customer_code(raw)
        if code:
            return code
    return ""


def _box_label_spec(order: Optional[SrmOrder], goods_no: str, goods_name: str) -> str:
    """产品规格：优先 product_spec，否则机型+品名。"""
    spec = (order.product_spec or "").strip() if order else ""
    if spec:
        return spec
    parts = [p for p in (goods_no, goods_name) if p]
    if len(parts) >= 2 and parts[0] != parts[1]:
        return f"{parts[0]}, {parts[1]}"
    return parts[0] if parts else ""


def build_product_label_for_box(db: Session, box_no: str) -> dict:
    no = (box_no or "").strip()
    box = db.query(ShipmentBox).filter(ShipmentBox.box_no == no).first()
    if not box:
        raise ValueError("箱号不存在")
    already = bool(getattr(box, "label_printed_at", None))
    order = db.query(SrmOrder).filter(SrmOrder.line_key == box.line_key).first()
    goods_no = (box.product_goods_no or (order.product_goods_no if order else "") or "").strip()
    goods_name = (
        box.product_goods_name or (order.product_goods_name if order else "") or ""
    ).strip()
    spec = _box_label_spec(order, goods_no, goods_name)
    customer_code = _box_label_customer_code(db, box, order)
    remark = (order.remark or "").strip() if order else ""
    label_date = _fmt_label_date(box.ship_date or "", box.created_at)
    slip_no = ""
    if box.slip_id:
        sl = db.query(ShipmentSlip).filter(ShipmentSlip.id == box.slip_id).first()
        slip_no = (sl.slip_no if sl else "") or ""
    if not slip_no and box.shipment_id:
        sh = db.query(Shipment).filter(Shipment.id == box.shipment_id).first()
        slip_no = (sh.shipment_no if sh else "") or ""
    qr_text = (box.box_no or "").strip()
    qr = _qr_png_data_url(qr_text)
    label = {
        "title": "出货标签",
        "goods_no": goods_no,
        "goods_name": goods_name,
        "spec": spec,
        "product_spec": spec,
        "version": "",
        "bom": "",
        "approval_no": "",
        "brand": "",
        "slip_no": slip_no,
        "supplier": COMPANY_NAME,
        "purchase_no": box.purchase_no or "",
        "iqc": "",
        "ship_date": box.ship_date or "",
        "label_date": label_date,
        "customer_name": box.customer_name or "",
        "customer_code": customer_code,
        "customer_id": (order.customer_id if order else "") or "",
        "remark": remark,
        "qty": int(box.qty or 0),
        "unit": "PCS",
        "box_no": box.box_no,
        "box_index": int(box.box_index or 0),
        "box_count": int(box.box_count or 0),
        "qr_box_png": qr,
        "box_qr_text": qr_text,
        "trace_url": box_trace_url(box.box_no),
        "barcode_text": box.box_no,
        "qr_barcode_png": qr,
        "qr_slip_png": _qr_png_data_url(slip_no or box.box_no),
        "slip_qr_text": slip_no or box.box_no,
        "shipment_id": box.shipment_id,
        "shipment_no": slip_no,
    }
    return {
        "slip_no": slip_no or box.box_no,
        "label_count": 1,
        "labels": [label],
        "already_printed": already,
        "reprint_allowed": True,
        "label_api_rev": "reprint-ok-20261110",
    }


def _label_fmt_customer_code(*cands: object) -> str:
    """与 ship_label.html fmtCustomerCode 一致：不要中文客户名。"""
    for raw in cands:
        s = ("" if raw is None else str(raw)).strip()
        if not s:
            continue
        if re.search(r"[\u4e00-\u9fff]", s):
            continue
        if ":" in s:
            s = s.split(":")[-1].strip()
        if not s or re.search(r"[\u4e00-\u9fff]", s):
            continue
        if re.match(r"^[A-Za-z0-9][A-Za-z0-9._\-]{0,31}$", s):
            return s.upper()
    return ""


def _label_fmt_qty(qty: object, unit: object = "PCS") -> str:
    n = "" if qty is None else str(qty).strip()
    if not n:
        return ""
    if re.search(r"\bPCS\b", n, re.I):
        return n
    u = (str(unit or "PCS").strip() or "PCS")
    return f"{n} {u}"


def _label_fmt_date(*cands: object) -> str:
    """与 ship_label.html fmtDate 一致：YYYY/M/D。"""
    today = datetime.now().strftime("%Y/%-m/%-d") if os.name != "nt" else (
        f"{datetime.now().year}/{datetime.now().month}/{datetime.now().day}"
    )
    for raw in cands:
        s = ("" if raw is None else str(raw)).strip()
        if not s or s == "—":
            continue
        m = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
        if m:
            return f"{int(m.group(1))}/{int(m.group(2))}/{int(m.group(3))}"
    return today


def build_box_label_html(label: dict, box_no: str = "") -> str:
    """与 static/ship_label.html 同一套 mm 版式（数据填好，可直接 Chrome 打印）。"""
    import html as html_lib

    def esc(v: object) -> str:
        return html_lib.escape("" if v is None else str(v))

    supplier = (label.get("supplier") or COMPANY_NAME or "").strip() or COMPANY_NAME
    bn = (label.get("box_no") or box_no or "").strip()
    customer = _label_fmt_customer_code(label.get("customer_code"), label.get("customer_id"))
    purchase = (label.get("purchase_no") or "").strip()
    goods = (label.get("goods_no") or label.get("product_goods_no") or "").strip()
    spec = (
        label.get("spec") or label.get("product_spec") or label.get("goods_name") or ""
    ).strip()
    qty = _label_fmt_qty(label.get("qty"), label.get("unit") or "PCS")
    date_s = _label_fmt_date(label.get("label_date"), label.get("ship_date"), label.get("created_at"))
    qr = (label.get("qr_box_png") or label.get("qr_barcode_png") or "").strip()
    qr_tag = f'<img class="qr" src="{esc(qr)}" alt="qr" />' if qr else ""

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8"/>
<title>出货标签 80×80</title>
<style>
*{{box-sizing:border-box}}
html,body{{
  margin:0;padding:0;width:80mm;height:80mm;overflow:hidden;background:#fff;color:#111;
  font-family:"SimHei","Heiti SC","Microsoft YaHei","PingFang SC",sans-serif;
  font-weight:700;
  -webkit-print-color-adjust:exact;print-color-adjust:exact;
}}
.label{{
  width:80mm;height:80mm;background:#fff;border:1.1px solid #111;
  display:grid;grid-template-columns:7.5mm 1fr;overflow:hidden;
}}
.side{{
  writing-mode:vertical-rl;text-orientation:upright;letter-spacing:.3em;
  font-size:12pt;font-weight:900;display:flex;align-items:center;justify-content:center;
  border-right:1.1px solid #111;background:#fff;
}}
.main{{display:flex;flex-direction:column;min-width:0;min-height:0}}
.head{{display:flex;align-items:stretch;border-bottom:1.1px solid #111;min-height:22mm}}
.co{{
  flex:1;display:flex;align-items:center;justify-content:center;
  padding:1.2mm .8mm;font-size:12pt;font-weight:900;letter-spacing:0;
  text-align:center;line-height:1.1;white-space:nowrap;overflow:hidden;
}}
.qr-cell{{
  width:22mm;border-left:1.1px solid #111;display:flex;flex-direction:column;
  align-items:center;justify-content:center;padding:1mm .8mm .6mm;flex-shrink:0;
}}
.qr{{width:16.5mm;height:16.5mm;object-fit:contain}}
.qr-text{{
  margin-top:.4mm;font-size:5.5pt;font-weight:700;line-height:1.05;
  text-align:center;word-break:break-all;max-width:20mm;
}}
table.grid{{width:100%;border-collapse:collapse;table-layout:fixed;flex:1}}
table.grid td{{
  border-bottom:1.1px solid #111;border-right:1.1px solid #111;
  padding:.8mm 1.2mm;vertical-align:middle;font-size:9.5pt;font-weight:700;line-height:1.2;
}}
table.grid tr:last-child td{{border-bottom:0}}
table.grid td:last-child{{border-right:0}}
.k{{width:17mm;text-align:center;font-weight:900;white-space:nowrap;background:#fff}}
.v{{word-break:break-word;overflow:hidden;font-weight:700}}
.v.spec{{font-size:8.5pt;line-height:1.15;max-height:12mm}}
.v.remark{{min-height:6mm}}
@page{{size:80mm 80mm;margin:0}}
@media print{{
  html,body{{margin:0!important;padding:0!important;width:80mm;height:80mm;background:#fff!important}}
  .label{{margin:0;page-break-inside:avoid}}
}}
</style></head><body>
<div class="label">
  <div class="side">出货标签</div>
  <div class="main">
    <div class="head">
      <div class="co">{esc(supplier)}</div>
      <div class="qr-cell">{qr_tag}<div class="qr-text">{esc(bn)}</div></div>
    </div>
    <table class="grid">
      <tr><td class="k">客户代码</td><td class="v">{esc(customer or "—")}</td></tr>
      <tr><td class="k">采购订单</td><td class="v">{esc(purchase or "—")}</td></tr>
      <tr><td class="k">产品料号</td><td class="v">{esc(goods or "—")}</td></tr>
      <tr><td class="k">产品规格</td><td class="v spec">{esc(spec or "—")}</td></tr>
      <tr><td class="k">数量</td><td class="v">{esc(qty or "—")}</td></tr>
      <tr><td class="k">日期</td><td class="v">{esc(date_s)}</td></tr>
      <tr><td class="k">备注</td><td class="v remark"></td></tr>
    </table>
  </div>
</div>
</body></html>"""


def _render_box_label_html_file(label: dict, box_no: str, out_html: Path) -> None:
    out_html.write_text(build_box_label_html(label, box_no), encoding="utf-8")


def _render_box_label_png_via_chrome(label: dict, box_no: str) -> bytes | None:
    """用 Chrome 无头截图，保证与网页模板一致。"""
    import subprocess
    import tempfile

    chrome_candidates = [
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
        / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
        / "Google/Chrome/Application/chrome.exe",
    ]
    chrome = next((p for p in chrome_candidates if p.is_file()), None)
    if not chrome:
        return None
    tmpdir = Path(tempfile.mkdtemp(prefix="ems_label_"))
    html_path = tmpdir / "label.html"
    png_path = tmpdir / "label.png"
    try:
        _render_box_label_html_file(label, box_no, html_path)
        uri = html_path.resolve().as_uri()
        # 80mm≈303 CSS px @96dpi；2x 缩放得到清晰位图再嵌入 80×80 PDF
        cmd = [
            str(chrome),
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--force-device-scale-factor=2",
            "--window-size=304,304",
            f"--screenshot={png_path}",
            uri,
        ]
        subprocess.run(cmd, capture_output=True, timeout=25, check=False)
        if png_path.is_file() and png_path.stat().st_size > 500:
            return png_path.read_bytes()
    except Exception:
        return None
    finally:
        try:
            for p in tmpdir.glob("*"):
                p.unlink(missing_ok=True)
            tmpdir.rmdir()
        except Exception:
            pass
    return None


def _render_box_label_png_pil(label: dict, box_no: str = "") -> bytes:
    """PIL 回退：版式按 ship_label.html 80×80 比例（640px）。"""
    from io import BytesIO

    from PIL import Image, ImageDraw, ImageFont

    # 8px/mm → 80mm=640
    w = h = 640
    side_w = 60          # 7.5mm
    head_h = 176         # 22mm
    qr_cell_w = 176      # 22mm
    qr_size = 132        # 16.5mm
    key_w = 136          # 17mm
    border = 3

    img = Image.new("RGB", (w, h), "white")
    draw = ImageDraw.Draw(img)
    try:
        font_co = ImageFont.truetype("C:/Windows/Fonts/simhei.ttf", 34)
        font_side = ImageFont.truetype("C:/Windows/Fonts/simhei.ttf", 34)
        font_k = ImageFont.truetype("C:/Windows/Fonts/simhei.ttf", 27)
        font_v = ImageFont.truetype("C:/Windows/Fonts/simhei.ttf", 27)
        font_spec = ImageFont.truetype("C:/Windows/Fonts/simhei.ttf", 24)
        font_qr = ImageFont.truetype("C:/Windows/Fonts/simhei.ttf", 15)
    except Exception:
        font_co = font_side = font_k = font_v = font_spec = font_qr = ImageFont.load_default()

    draw.rectangle((0, 0, w - 1, h - 1), outline="black", width=border)
    draw.line((side_w, 0, side_w, h - 1), fill="black", width=border)

    # 左侧竖排「出货标签」
    side_text = "出货标签"
    total_h = 0
    heights = []
    for ch in side_text:
        bbox = draw.textbbox((0, 0), ch, font=font_side)
        ch_h = bbox[3] - bbox[1]
        heights.append(ch_h)
        total_h += ch_h + 8
    total_h -= 8
    sy = max(border + 8, (h - total_h) // 2)
    for i, ch in enumerate(side_text):
        bbox = draw.textbbox((0, 0), ch, font=font_side)
        ch_w = bbox[2] - bbox[0]
        draw.text(((side_w - ch_w) // 2, sy), ch, fill="black", font=font_side)
        sy += heights[i] + 8

    # 头部分隔
    draw.line((side_w, head_h, w - 1, head_h), fill="black", width=border)
    qr_left = w - qr_cell_w
    draw.line((qr_left, 0, qr_left, head_h), fill="black", width=border)

    supplier = (label.get("supplier") or COMPANY_NAME or "").strip() or COMPANY_NAME
    # 公司名居中于二维码左侧区域
    co_box = (side_w, 0, qr_left, head_h)
    bbox = draw.textbbox((0, 0), supplier, font=font_co)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    cx = co_box[0] + (co_box[2] - co_box[0] - tw) // 2
    cy = co_box[1] + (co_box[3] - co_box[1] - th) // 2
    draw.text((cx, cy), supplier, fill="black", font=font_co)

    qr_b64 = (label.get("qr_box_png") or label.get("qr_barcode_png") or "").strip()
    if qr_b64.startswith("data:image"):
        try:
            import base64

            raw = qr_b64.split(",", 1)[1]
            qr_img = Image.open(BytesIO(base64.b64decode(raw))).convert("RGB").resize((qr_size, qr_size))
            qx = qr_left + (qr_cell_w - qr_size) // 2
            qy = 10
            img.paste(qr_img, (qx, qy))
        except Exception:
            pass
    bn = (label.get("box_no") or box_no or "").strip()
    bbox = draw.textbbox((0, 0), bn, font=font_qr)
    tw = bbox[2] - bbox[0]
    draw.text((qr_left + (qr_cell_w - tw) // 2, 10 + qr_size + 4), bn, fill="black", font=font_qr)

    customer = _label_fmt_customer_code(label.get("customer_code"), label.get("customer_id"))
    rows = [
        ("客户代码", customer or "—", font_v),
        ("采购订单", (label.get("purchase_no") or "").strip() or "—", font_v),
        ("产品料号", (label.get("goods_no") or label.get("product_goods_no") or "").strip() or "—", font_v),
        (
            "产品规格",
            (label.get("spec") or label.get("product_spec") or label.get("goods_name") or "").strip() or "—",
            font_spec,
        ),
        ("数量", _label_fmt_qty(label.get("qty"), label.get("unit") or "PCS") or "—", font_v),
        (
            "日期",
            _label_fmt_date(label.get("label_date"), label.get("ship_date"), label.get("created_at")),
            font_v,
        ),
        ("备注", "", font_v),
    ]
    y0 = head_h
    body_h = h - head_h
    row_h = body_h // len(rows)
    for i, (title, val, fnt) in enumerate(rows):
        y = y0 + i * row_h
        y2 = h - 1 if i == len(rows) - 1 else y + row_h
        if i > 0:
            draw.line((side_w, y, w - 1, y), fill="black", width=border)
        draw.line((side_w + key_w, y, side_w + key_w, y2), fill="black", width=border)

        kb = draw.textbbox((0, 0), title, font=font_k)
        kw, kh = kb[2] - kb[0], kb[3] - kb[1]
        draw.text(
            (side_w + (key_w - kw) // 2, y + (row_h - kh) // 2),
            title,
            fill="black",
            font=font_k,
        )

        text = val or ""
        vx = side_w + key_w + 10
        max_w = w - vx - 8
        if title == "产品规格" and text:
            # 简易换行
            lines = []
            cur = ""
            for ch in text:
                trial = cur + ch
                if draw.textbbox((0, 0), trial, font=fnt)[2] > max_w and cur:
                    lines.append(cur)
                    cur = ch
                else:
                    cur = trial
            if cur:
                lines.append(cur)
            lines = lines[:3]
            line_h = draw.textbbox((0, 0), "高", font=fnt)[3] + 2
            ty = y + max(4, (row_h - line_h * len(lines)) // 2)
            for ln in lines:
                draw.text((vx, ty), ln, fill="black", font=fnt)
                ty += line_h
        elif text:
            vb = draw.textbbox((0, 0), text, font=fnt)
            vh = vb[3] - vb[1]
            draw.text((vx, y + (row_h - vh) // 2), text, fill="black", font=fnt)

    out = BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def render_box_label_png_bytes(label: dict, box_no: str = "") -> bytes:
    """内箱标签 PNG：优先 Chrome 截网页模板，失败则用同版式 PIL。"""
    png = _render_box_label_png_via_chrome(label, box_no)
    if png:
        return png
    return _render_box_label_png_pil(label, box_no)


def render_box_label_pdf_bytes(label: dict, box_no: str = "") -> bytes:
    """精确 80×80mm PDF（零边距铺满），供助手按调好的网页模板出纸。"""
    from io import BytesIO

    import fitz  # PyMuPDF

    png = render_box_label_png_bytes(label, box_no)
    # 1 inch = 72 pt；80mm = 80/25.4*72
    side = 80.0 / 25.4 * 72.0
    doc = fitz.open()
    page = doc.new_page(width=side, height=side)
    page.insert_image(page.rect, stream=png, keep_proportion=False)
    out = BytesIO()
    doc.save(out, deflate=True)
    doc.close()
    return out.getvalue()


def mark_box_label_printed(db: Session, box_no: str, operator: str = "") -> dict:
    """记录打印时间；允许重复打印，每次覆盖最新打印人/时间。"""
    no = (box_no or "").strip()
    box = db.query(ShipmentBox).filter(ShipmentBox.box_no == no).first()
    if not box:
        raise ValueError("箱号不存在")
    box.label_printed_at = datetime.utcnow()
    box.label_printed_by = (operator or "").strip() or None
    db.flush()
    append_scan_log(
        {
            "event": "box_label_print",
            "box_no": box.box_no,
            "operator": operator,
            "at": datetime.utcnow().isoformat(),
        }
    )
    return _box_payload(db, box)


def build_product_labels(
    db: Session,
    *,
    slip_id: Optional[int] = None,
    shipment_id: Optional[int] = None,
) -> dict:
    """产品标签打印数据：每箱一张，数量为本箱 PCS。"""
    slip = None
    shipments: list[Shipment] = []
    if slip_id:
        slip = db.query(ShipmentSlip).filter(ShipmentSlip.id == int(slip_id)).first()
        if not slip:
            raise ValueError("送货单不存在")
        shipments = (
            db.query(Shipment)
            .filter(Shipment.slip_id == slip.id)
            .order_by(Shipment.id.asc())
            .all()
        )
        if not shipments:
            raise ValueError("送货单无明细")
        slip_no = slip.slip_no or ""
    elif shipment_id:
        shipment = db.query(Shipment).filter(Shipment.id == int(shipment_id)).first()
        if not shipment:
            raise ValueError("发货单不存在")
        if getattr(shipment, "slip_id", None):
            return build_product_labels(db, slip_id=int(shipment.slip_id))
        shipments = [shipment]
        slip_no = shipment.shipment_no or ""
    else:
        raise ValueError("缺少送货单或发货单")
    labels = _labels_from_shipments(db, shipments, slip_no=slip_no)
    return {
        "slip_id": slip.id if slip else None,
        "shipment_id": None if slip else shipments[0].id,
        "slip_no": slip_no,
        "customer_name": (slip.customer_name if slip else shipments[0].customer_name) or "",
        "ship_date": (slip.ship_date if slip else shipments[0].ship_date) or "",
        "label_count": len(labels),
        "labels": labels,
    }


def list_pending_label_jobs(db: Session, *, limit: int = 200) -> dict:
    """待审核出库单按送货单分组，供 dxgc/dxgc002 打印产品标签。"""
    rows = (
        db.query(Shipment)
        .filter(Shipment.approval_status == SHIP_APPROVAL_PENDING)
        .order_by(Shipment.id.desc())
        .limit(max(1, min(int(limit or 200), 500)))
        .all()
    )
    slip_ids = sorted({int(s.slip_id) for s in rows if s.slip_id})
    slips = {}
    if slip_ids:
        for sl in db.query(ShipmentSlip).filter(ShipmentSlip.id.in_(slip_ids)).all():
            slips[sl.id] = sl

    grouped: dict[str, dict] = {}
    order_ids: list[str] = []
    for s in rows:
        if s.slip_id:
            key = f"slip-{s.slip_id}"
        else:
            key = f"ship-{s.id}"
        if key not in grouped:
            sl = slips.get(int(s.slip_id)) if s.slip_id else None
            grouped[key] = {
                "key": key,
                "slip_id": s.slip_id,
                "shipment_id": None if s.slip_id else s.id,
                "slip_no": (sl.slip_no if sl else s.shipment_no) or "",
                "purchase_no": (s.purchase_no or "").strip(),
                "customer_name": (sl.customer_name if sl else s.customer_name) or "",
                "ship_date": (sl.ship_date if sl else s.ship_date) or "",
                "operator": (sl.operator if sl else s.operator) or "",
                "line_count": 0,
                "total_qty": 0,
                "total_boxes": 0,
            }
            order_ids.append(key)
        g = grouped[key]
        if not g.get("purchase_no") and (s.purchase_no or "").strip():
            g["purchase_no"] = (s.purchase_no or "").strip()
        g["line_count"] += 1
        g["total_qty"] += int(s.qty or 0)
        g["total_boxes"] += max(int(s.box_count or 0), 1)

    items = [grouped[k] for k in order_ids]
    return {
        "items": items,
        "slip_count": len(items),
        "label_count": sum(int(x["total_boxes"] or 0) for x in items),
        "total_qty": sum(int(x["total_qty"] or 0) for x in items),
    }


def build_pending_product_labels(db: Session, *, limit: int = 200) -> dict:
    jobs = list_pending_label_jobs(db, limit=limit)
    labels: list[dict] = []
    for job in jobs["items"]:
        try:
            if job.get("slip_id"):
                part = build_product_labels(db, slip_id=int(job["slip_id"]))
            else:
                part = build_product_labels(db, shipment_id=int(job["shipment_id"]))
        except ValueError:
            continue
        labels.extend(part.get("labels") or [])
    return {
        **jobs,
        "labels": labels,
        "label_count": len(labels),
    }


def _fmt_dt(v) -> Optional[str]:
    if not v:
        return None
    if hasattr(v, "isoformat"):
        return v.isoformat(sep=" ", timespec="seconds")
    return str(v)


def _scan_status_label(status: str) -> str:
    st = (status or "").strip()
    if st == SCAN_STATUS_PENDING:
        return "待发"
    if st == SCAN_STATUS_AWAITING:
        return "待审核"
    if st == SCAN_STATUS_SHIPPED:
        return "已出库"
    return st or "—"


def _shipment_status_label(shipment: Optional[Shipment]) -> str:
    if not shipment:
        return "—"
    st = (shipment.approval_status or SHIP_APPROVAL_APPROVED).strip()
    if st == SHIP_APPROVAL_PENDING:
        return "待审核"
    return "已出库"


def _shipment_record_row(db: Session, shipment: Shipment) -> dict:
    slip = None
    if getattr(shipment, "slip_id", None):
        slip = (
            db.query(ShipmentSlip)
            .filter(ShipmentSlip.id == int(shipment.slip_id))
            .first()
        )
    return {
        "id": int(shipment.id),
        "shipment_no": shipment.shipment_no or "",
        "slip_id": getattr(shipment, "slip_id", None),
        "slip_no": (slip.slip_no if slip else "") or "",
        "line_key": shipment.line_key or "",
        "purchase_no": shipment.purchase_no or "",
        "customer_name": shipment.customer_name or "",
        "product_goods_no": shipment.product_goods_no or "",
        "product_goods_name": shipment.product_goods_name or "",
        "qty": int(shipment.qty or 0),
        "ship_date": shipment.ship_date or "",
        "box_count": int(shipment.box_count or 0),
        "qty_per_box": int(getattr(shipment, "qty_per_box", None) or 1),
        "logistics": shipment.logistics or "",
        "remark": shipment.remark or "",
        "operator": shipment.operator or "",
        "approval_status": (shipment.approval_status or SHIP_APPROVAL_APPROVED).strip(),
        "status_label": _shipment_status_label(shipment),
        "approved_by": getattr(shipment, "approved_by", None) or "",
        "approved_at": _fmt_dt(getattr(shipment, "approved_at", None)),
        "created_at": _fmt_dt(shipment.created_at),
    }


def list_shipment_records(
    db: Session,
    *,
    keyword: str = "",
    status: str = "",
    limit: int = 200,
) -> dict:
    """出库批次列表（只读）。keyword 可搜 SH-/订单/品号/板码。"""
    kw = (keyword or "").strip()
    st = (status or "").strip().lower()
    highlight_id: Optional[int] = None
    barcode_hint = ""
    matched_barcode = ""
    matched_shipment_no = ""

    q = db.query(Shipment)
    if st == "pending":
        q = q.filter(Shipment.approval_status == SHIP_APPROVAL_PENDING)
    elif st in ("approved", "shipped"):
        q = q.filter(Shipment.approval_status == SHIP_APPROVAL_APPROVED)

    if kw:
        up = kw.upper()
        if up.startswith("SH-"):
            q = q.filter(Shipment.shipment_no.like(f"%{kw}%"))
            matched_shipment_no = kw
        elif up.startswith("JL-") or up.startswith("BX-"):
            box = _find_shipment_box(db, kw)
            if box and box.shipment_id:
                highlight_id = int(box.shipment_id)
                shipment = (
                    db.query(Shipment)
                    .filter(Shipment.id == int(box.shipment_id))
                    .first()
                )
                if shipment:
                    matched_shipment_no = shipment.shipment_no or ""
                    barcode_hint = (
                        f"箱号 {box.box_no} 在批次 {matched_shipment_no}"
                        f"（共 {int(shipment.qty or 0)} 片）"
                    )
                q = q.filter(Shipment.id == int(box.shipment_id))
            elif box:
                barcode_hint = f"箱号 {box.box_no} 已封待发，尚未入出库批次"
                return {
                    "items": [],
                    "highlight_id": None,
                    "barcode_hint": barcode_hint,
                    "matched_barcode": "",
                    "matched_shipment_no": "",
                }
            else:
                q = q.filter(Shipment.shipment_no.like(f"%{kw}%"))
        else:
            scan = _find_scan_by_barcode(db, kw)
            if scan and scan.shipment_id:
                highlight_id = int(scan.shipment_id)
                matched_barcode = scan.barcode or kw
                shipment = (
                    db.query(Shipment)
                    .filter(Shipment.id == int(scan.shipment_id))
                    .first()
                )
                if shipment:
                    matched_shipment_no = shipment.shipment_no or ""
                    barcode_hint = (
                        f"板码 {matched_barcode} 在批次 {matched_shipment_no}（共 {int(shipment.qty or 0)} 片）"
                    )
                q = q.filter(Shipment.id == int(scan.shipment_id))
            elif scan:
                matched_barcode = scan.barcode or kw
                barcode_hint = f"板码 {matched_barcode} 已入库待发，尚未出库"
                return {
                    "items": [],
                    "highlight_id": None,
                    "barcode_hint": barcode_hint,
                    "matched_barcode": matched_barcode,
                    "matched_shipment_no": "",
                }
            else:
                like = f"%{kw}%"
                q = q.filter(
                    or_(
                        Shipment.purchase_no.like(like),
                        Shipment.product_goods_no.like(like),
                        Shipment.product_goods_name.like(like),
                        Shipment.customer_name.like(like),
                        Shipment.shipment_no.like(like),
                    )
                )

    rows = q.order_by(Shipment.id.desc()).limit(max(1, min(int(limit or 200), 500))).all()
    return {
        "items": [_shipment_record_row(db, s) for s in rows],
        "highlight_id": highlight_id,
        "barcode_hint": barcode_hint,
        "matched_barcode": matched_barcode,
        "matched_shipment_no": matched_shipment_no,
    }


def lookup_shipment_record(db: Session, raw: str) -> dict:
    """扫/输入板码、JL-箱号或 SH 批次号；返回批次，并尽量带包装箱/订单/料号/箱内条码。"""
    text = (raw or "").strip()
    if not text:
        raise ValueError("请提供板码、箱号或批次号")

    shipment: Optional[Shipment] = None
    scan: Optional[OrderScan] = None
    box_payload: Optional[dict] = None
    lookup_type = "barcode"

    up = text.upper()
    if up.startswith("SH-"):
        lookup_type = "shipment_no"
        shipment = (
            db.query(Shipment)
            .filter(Shipment.shipment_no == text)
            .first()
        )
        if not shipment:
            shipment = (
                db.query(Shipment)
                .filter(Shipment.shipment_no.like(f"%{text}%"))
                .order_by(Shipment.id.desc())
                .first()
            )
        if not shipment:
            raise ValueError(f"未找到批次 {text}")
    elif up.startswith("JL-") or up.startswith("BX-"):
        lookup_type = "box_no"
        try:
            box_payload = get_box_trace(db, text)
        except ValueError as exc:
            raise ValueError(str(exc)) from exc
        ship_no = (box_payload.get("shipment_no") or "").strip()
        if ship_no:
            shipment = (
                db.query(Shipment)
                .filter(Shipment.shipment_no == ship_no)
                .first()
            )
    else:
        # 先按箱号模糊；再按板码
        box = _find_shipment_box(db, text)
        if box:
            lookup_type = "box_no"
            box_payload = get_box_trace(db, box.box_no or text)
            ship_no = (box_payload.get("shipment_no") or "").strip()
            if ship_no:
                shipment = (
                    db.query(Shipment)
                    .filter(Shipment.shipment_no == ship_no)
                    .first()
                )
        else:
            scan = _find_scan_by_barcode(db, text)
            if not scan:
                raise ValueError("未找到该板码/箱号/批次")
            if scan.shipment_id:
                shipment = (
                    db.query(Shipment)
                    .filter(Shipment.id == int(scan.shipment_id))
                    .first()
                )
            if scan.box_id:
                box_row = db.query(ShipmentBox).filter(ShipmentBox.id == int(scan.box_id)).first()
                if box_row:
                    box_payload = get_box_trace(db, box_row.box_no or "")
                    box_payload["matched_barcode"] = scan.barcode or text

    scan_payload = None
    if scan:
        order = db.query(SrmOrder).filter(SrmOrder.line_key == scan.line_key).first()
        scan_payload = {
            "barcode": scan.barcode or text,
            "status": scan.status or "",
            "status_label": _scan_status_label(scan.status or ""),
            "line_key": scan.line_key or "",
            "purchase_no": scan.purchase_no or (order.purchase_no if order else "") or "",
            "product_goods_no": (order.product_goods_no if order else "") or "",
            "product_goods_name": (order.product_goods_name if order else "") or "",
            "customer_name": (order.customer_name if order else "") or "",
            "operator": scan.operator or "",
            "scanned_at": _fmt_dt(scan.scanned_at),
            "shipped_at": _fmt_dt(scan.shipped_at),
            "shipment_id": scan.shipment_id,
            "box_id": scan.box_id,
            "box_no": (box_payload or {}).get("box_no") or "",
        }

    if not shipment:
        msg = ""
        if box_payload:
            msg = (
                f"箱号 {box_payload.get('box_no')} · 订单 {box_payload.get('purchase_no') or '—'} · "
                f"料号 {box_payload.get('goods_no') or '—'} · "
                f"{box_payload.get('pack_status_label') or box_payload.get('status_label') or '已包装'}"
            )
            if scan_payload and scan_payload.get("barcode"):
                msg = f"板码 {scan_payload['barcode']} 在{msg}"
        elif scan:
            msg = f"板码 {scan.barcode if scan else text} 已入库，尚未出库"
        else:
            msg = f"未找到出库批次：{text}"
        return {
            "lookup_type": lookup_type,
            "found": True,
            "scan": scan_payload,
            "box": box_payload,
            "shipment": None,
            "batch_barcodes": (box_payload or {}).get("barcodes") or [],
            "batch_total": int((box_payload or {}).get("barcode_count") or 0),
            "message": msg,
        }

    batch_scans = (
        db.query(OrderScan)
        .filter(OrderScan.shipment_id == int(shipment.id))
        .order_by(OrderScan.id.asc())
        .all()
    )
    if not scan_payload and batch_scans:
        first = batch_scans[0]
        order = db.query(SrmOrder).filter(SrmOrder.line_key == first.line_key).first()
        scan_payload = {
            "barcode": "",
            "status": first.status or "",
            "status_label": _scan_status_label(first.status or ""),
            "line_key": first.line_key or "",
            "purchase_no": first.purchase_no or (order.purchase_no if order else "") or "",
            "product_goods_no": (order.product_goods_no if order else "") or "",
            "product_goods_name": (order.product_goods_name if order else "") or "",
            "customer_name": (order.customer_name if order else "") or "",
            "operator": "",
            "scanned_at": None,
            "shipped_at": None,
            "shipment_id": shipment.id,
        }

    box_barcodes = (box_payload or {}).get("barcodes") or []
    # 按箱查时优先展示本箱条码；按批次查仍展示整批
    if lookup_type == "box_no" and box_barcodes:
        barcodes_out = [
            {
                "barcode": b.get("barcode") or "",
                "operator": b.get("operator") or "",
                "scanned_at": b.get("scanned_at"),
                "shipped_at": None,
                "status": b.get("status") or "",
                "status_label": "",
            }
            for b in box_barcodes
        ]
        total_out = len(barcodes_out)
        msg = (
            f"箱号 {box_payload.get('box_no')} · 订单 {box_payload.get('purchase_no') or '—'} · "
            f"料号 {box_payload.get('goods_no') or '—'} · 批次 {shipment.shipment_no}"
        )
    else:
        barcodes_out = [
            {
                "barcode": s.barcode,
                "operator": s.operator or "",
                "scanned_at": _fmt_dt(s.scanned_at),
                "shipped_at": _fmt_dt(s.shipped_at),
                "status": s.status or "",
                "status_label": _scan_status_label(s.status or ""),
            }
            for s in batch_scans
        ]
        total_out = len(batch_scans)
        msg = ""
        if box_payload and scan_payload:
            msg = (
                f"板码 {scan_payload.get('barcode')} 在箱 {box_payload.get('box_no')} · "
                f"订单 {box_payload.get('purchase_no') or '—'} · 料号 {box_payload.get('goods_no') or '—'}"
            )

    return {
        "lookup_type": lookup_type,
        "found": True,
        "scan": scan_payload,
        "box": box_payload,
        "shipment": _shipment_record_row(db, shipment),
        "batch_barcodes": barcodes_out,
        "batch_total": total_out,
        "message": msg,
    }


def get_shipment_record_barcodes(
    db: Session,
    shipment_id: int,
    *,
    limit: int = 20000,
) -> dict:
    shipment = db.query(Shipment).filter(Shipment.id == int(shipment_id)).first()
    if not shipment:
        raise ValueError("出库批次不存在")
    q = db.query(OrderScan).filter(OrderScan.shipment_id == int(shipment_id))
    total = q.count()
    rows = q.order_by(OrderScan.id.asc()).limit(max(1, min(int(limit or 20000), 20000))).all()
    return {
        "shipment": _shipment_record_row(db, shipment),
        "total": int(total),
        "items": [
            {
                "barcode": s.barcode,
                "operator": s.operator or "",
                "scanned_at": _fmt_dt(s.scanned_at),
                "shipped_at": _fmt_dt(s.shipped_at),
                "status": s.status or "",
                "status_label": _scan_status_label(s.status or ""),
            }
            for s in rows
        ],
    }


def resolve_pack_order_category(
    db: Session,
    *,
    purchase_no: str = "",
    line_key: str = "",
) -> str:
    """装箱订单类型：board=PCBA / finished=成品（与入库页 category 对齐）。"""
    from models import ErpSalesOrder
    from sales_service import normalize_so_category

    lk = (line_key or "").strip()
    if lk.startswith("ems_so|"):
        parts = lk.split("|")
        if len(parts) >= 2 and str(parts[1]).isdigit():
            so = db.get(ErpSalesOrder, int(parts[1]))
            if so is not None:
                return normalize_so_category(getattr(so, "order_category", None), default="board")
    pn = (purchase_no or "").strip()
    if pn:
        so = (
            db.query(ErpSalesOrder)
            .filter(or_(ErpSalesOrder.so_no == pn, ErpSalesOrder.external_po_no == pn))
            .order_by(ErpSalesOrder.id.desc())
            .first()
        )
        if so is not None:
            return normalize_so_category(getattr(so, "order_category", None), default="board")
    return "board"


def batch_pack_order_categories(
    db: Session,
    orders: list,
) -> dict[str, str]:
    """line_key → board|finished|…；订单进度「包装/整机包装」列分流用。"""
    from models import ErpSalesOrder
    from sales_service import normalize_so_category

    out: dict[str, str] = {}
    if not orders:
        return out
    so_ids: set[int] = set()
    pns: set[str] = set()
    for o in orders:
        lk = (getattr(o, "line_key", None) or "").strip()
        if lk.startswith("ems_so|"):
            parts = lk.split("|")
            if len(parts) >= 2 and str(parts[1]).isdigit():
                so_ids.add(int(parts[1]))
        pn = (getattr(o, "purchase_no", None) or "").strip()
        if pn:
            pns.add(pn)
    by_id: dict[int, str] = {}
    if so_ids:
        for so in db.query(ErpSalesOrder).filter(ErpSalesOrder.id.in_(list(so_ids))).all():
            by_id[int(so.id)] = normalize_so_category(
                getattr(so, "order_category", None), default="board"
            )
    by_pn: dict[str, str] = {}
    if pns:
        rows = (
            db.query(ErpSalesOrder)
            .filter(
                or_(
                    ErpSalesOrder.so_no.in_(list(pns)),
                    ErpSalesOrder.external_po_no.in_(list(pns)),
                )
            )
            .order_by(ErpSalesOrder.id.desc())
            .all()
        )
        for so in rows:
            cat = normalize_so_category(getattr(so, "order_category", None), default="board")
            for key in ((so.so_no or "").strip(), (so.external_po_no or "").strip()):
                if key and key not in by_pn:
                    by_pn[key] = cat
    for o in orders:
        lk = (getattr(o, "line_key", None) or "").strip()
        cat = "board"
        if lk.startswith("ems_so|"):
            parts = lk.split("|")
            if len(parts) >= 2 and str(parts[1]).isdigit():
                cat = by_id.get(int(parts[1])) or "board"
        if cat == "board":
            pn = (getattr(o, "purchase_no", None) or "").strip()
            if pn and pn in by_pn:
                cat = by_pn[pn]
        if lk:
            out[lk] = cat
    return out


def pack_category_matches(cat: str | None, want: str | None) -> bool:
    from production_service import _match_fg_category

    return _match_fg_category(cat, want)


def assert_pack_category(cat: str | None, want: str | None) -> None:
    """入库页按类型查箱：PCBA/成品互斥。"""
    w = (want or "").strip().lower()
    if not w or pack_category_matches(cat, w):
        return
    c = (cat or "board").strip().lower()
    if c in ("finished", "self_purchase"):
        raise ValueError("此箱属成品/整机订单，请到「整机包装」或「整机成品仓」查询")
    raise ValueError("此箱属PCBA订单，请到「PCBA包装」或「PCBA半成品仓」查询")


def get_box_trace(db: Session, box_no: str, *, category: str = "") -> dict:
    no = _normalize_box_query(box_no)
    if not no:
        raise ValueError("请提供箱号")
    box = _find_shipment_box(db, no)
    if not box:
        raise ValueError("箱号不存在")
    shipment = db.query(Shipment).filter(Shipment.id == box.shipment_id).first()
    slip = None
    if box.slip_id:
        slip = db.query(ShipmentSlip).filter(ShipmentSlip.id == box.slip_id).first()
    scans = (
        db.query(OrderScan)
        .filter(OrderScan.box_id == box.id)
        .order_by(OrderScan.id.asc())
        .all()
    )
    status = (shipment.approval_status if shipment else "") or ""
    if status == SHIP_APPROVAL_PENDING:
        status_label = "待审核"
    elif status == SHIP_APPROVAL_APPROVED:
        status_label = "已发货"
    else:
        status_label = status or "—"
    box_st = (box.status or "").strip()
    pack_label = _BOX_STATUS_LABELS.get(box_st, box_st or "—")
    if shipment:
        show_status = status_label
    else:
        show_status = pack_label
    order = db.query(SrmOrder).filter(SrmOrder.line_key == box.line_key).first()
    goods_no = (box.product_goods_no or (order.product_goods_no if order else "") or "").strip()
    goods_name = (
        box.product_goods_name or (order.product_goods_name if order else "") or ""
    ).strip()
    spec = _box_label_spec(order, goods_no, goods_name)
    customer_code = _box_label_customer_code(db, box, order)
    ship_date = box.ship_date or (shipment.ship_date if shipment else "") or ""
    qr_text = (box.box_no or "").strip()
    order_category = resolve_pack_order_category(
        db, purchase_no=box.purchase_no or "", line_key=box.line_key or ""
    )
    assert_pack_category(order_category, category)
    return {
        "box_no": box.box_no,
        "box_index": int(box.box_index or 0),
        "box_count": int(box.box_count or 0),
        "qty": int(box.qty or len(scans) or 0),
        "qty_target": int(box.qty_target or 0),
        "barcode_count": len(scans),
        "pack_status": box_st,
        "pack_status_label": pack_label,
        "ship_date": ship_date,
        "label_date": _fmt_label_date(ship_date, box.created_at),
        "purchase_no": box.purchase_no or "",
        "goods_no": goods_no,
        "goods_name": goods_name,
        "spec": spec,
        "product_spec": spec,
        "customer_name": box.customer_name or "",
        "customer_code": customer_code,
        "customer_id": (order.customer_id if order else "") or "",
        "remark": (order.remark or "").strip() if order else "",
        "supplier": COMPANY_NAME,
        "qr_box_png": _qr_png_data_url(qr_text) if qr_text else "",
        "line_key": box.line_key or "",
        "order_category": order_category,
        "slip_no": (slip.slip_no if slip else None)
        or (shipment.shipment_no if shipment else "")
        or "",
        "shipment_no": (shipment.shipment_no if shipment else "") or "",
        "operator": (shipment.operator if shipment else "") or "",
        "approval_status": status,
        "status_label": show_status,
        "approved_at": _fmt_dt(getattr(shipment, "approved_at", None) if shipment else None),
        "created_at": _fmt_dt(box.created_at),
        "barcodes": [
            {
                "barcode": s.barcode,
                "scanned_at": _fmt_dt(s.scanned_at),
                "operator": s.operator or "",
                "status": s.status,
            }
            for s in scans
        ],
    }


def get_box_trace_by_barcode(db: Session, barcode: str, *, category: str = "") -> dict:
    code = (barcode or "").strip()
    if not code:
        raise ValueError("请提供板码")
    scan = _find_scan_by_barcode(db, code)
    if not scan:
        raise ValueError("未找到该入库编码")
    if not scan.box_id:
        raise ValueError("该编码已入库，但尚未装入发货箱")
    box = db.query(ShipmentBox).filter(ShipmentBox.id == scan.box_id).first()
    if not box:
        raise ValueError("该编码已入库，但尚未装入发货箱")
    data = get_box_trace(db, box.box_no, category=category)
    data["matched_barcode"] = scan.barcode or code
    return data


def _outbound_batch_boxes(db: Session, shipment_id: int) -> list[dict]:
    boxes = (
        db.query(ShipmentBox)
        .filter(ShipmentBox.shipment_id == int(shipment_id))
        .order_by(ShipmentBox.id.asc())
        .all()
    )
    out: list[dict] = []
    for box in boxes:
        scans = (
            db.query(OrderScan)
            .filter(OrderScan.box_id == int(box.id))
            .order_by(OrderScan.id.asc())
            .all()
        )
        out.append(
            {
                "box_id": int(box.id),
                "box_no": box.box_no or "",
                "qty": int(box.qty or 0),
                "status": box.status or "",
                "status_label": _BOX_STATUS_LABELS.get((box.status or "").strip(), box.status or "—"),
                "barcodes": [
                    {
                        "barcode": s.barcode or "",
                        "operator": s.operator or "",
                        "scanned_at": _fmt_dt(s.scanned_at),
                        "shipped_at": _fmt_dt(s.shipped_at),
                        "status": s.status or "",
                        "status_label": _scan_status_label(s.status or ""),
                    }
                    for s in scans
                ],
            }
        )
    return out


def get_outbound_batch_detail(db: Session, shipment_id: int) -> dict:
    """出库批次详情：批次号 + 箱号 + 箱内编码 + 出库人/时间。"""
    shipment = db.query(Shipment).filter(Shipment.id == int(shipment_id)).first()
    if not shipment:
        raise ValueError("出库批次不存在")
    boxes = _outbound_batch_boxes(db, int(shipment.id))
    row = _shipment_record_row(db, shipment)
    row["boxes"] = boxes
    row["box_nos"] = [b["box_no"] for b in boxes if b.get("box_no")]
    row["barcode_total"] = sum(len(b.get("barcodes") or []) for b in boxes)
    return row


def resolve_outbound_box_scan(db: Session, raw: str) -> dict:
    """扫箱号二维码：锁定订单信息（不写库）。"""
    text = _normalize_box_query(raw)
    if not text:
        raise ValueError("请扫描箱号二维码")
    box = _find_shipment_box(db, text)
    if not box:
        scan = _find_scan_by_barcode(db, text)
        if scan and scan.box_id:
            box = db.query(ShipmentBox).filter(ShipmentBox.id == int(scan.box_id)).first()
        if not box:
            raise ValueError("未找到该箱号，请确认已封箱并贴有 JL- 标签")
    st = (box.status or "").strip()
    order = db.query(SrmOrder).filter(SrmOrder.line_key == (box.line_key or "")).first()
    open_batch = None
    if box.shipment_id:
        ship = db.query(Shipment).filter(Shipment.id == int(box.shipment_id)).first()
        if ship:
            open_batch = _shipment_record_row(db, ship)
    else:
        pending = (
            db.query(Shipment)
            .filter(
                Shipment.line_key == (box.line_key or ""),
                Shipment.approval_status == SHIP_APPROVAL_PENDING,
            )
            .order_by(Shipment.id.desc())
            .first()
        )
        if pending:
            open_batch = _shipment_record_row(db, pending)
    return {
        "box_id": int(box.id),
        "box_no": box.box_no or "",
        "qty": int(box.qty or 0),
        "status": st,
        "status_label": _BOX_STATUS_LABELS.get(st, st or "—"),
        "line_key": box.line_key or "",
        "purchase_no": box.purchase_no or (order.purchase_no if order else "") or "",
        "product_goods_no": box.product_goods_no
        or (order.product_goods_no if order else "")
        or "",
        "product_goods_name": box.product_goods_name
        or (order.product_goods_name if order else "")
        or "",
        "customer_name": box.customer_name or (order.customer_name if order else "") or "",
        "can_ship": st == BOX_STATUS_SEALED and not box.shipment_id,
        "shipment_id": int(box.shipment_id) if box.shipment_id else None,
        "open_batch": open_batch,
    }


def _append_sealed_box_to_shipment(
    db: Session,
    shipment: Shipment,
    box: ShipmentBox,
    *,
    operator: str = "",
) -> int:
    """把已封待发箱并入待审出库批次，返回本箱板码数。"""
    if (shipment.approval_status or "").strip() != SHIP_APPROVAL_PENDING:
        raise ValueError(f"批次 {shipment.shipment_no} 已审核，不能再扫箱")
    if (box.line_key or "") != (shipment.line_key or ""):
        raise ValueError(
            f"箱 {box.box_no} 属订单 {box.purchase_no or box.line_key}，"
            f"当前批次是 {shipment.purchase_no or shipment.line_key}"
        )
    if box.shipment_id:
        if int(box.shipment_id) == int(shipment.id):
            raise ValueError(f"箱 {box.box_no} 已在本批次中")
        raise ValueError(f"箱 {box.box_no} 已在其它出库批次中")
    if (box.status or "").strip() != BOX_STATUS_SEALED:
        raise ValueError(f"箱 {box.box_no} 不是已封待发（当前 {box.status}）")
    scans = (
        db.query(OrderScan)
        .filter(
            OrderScan.box_id == int(box.id),
            OrderScan.status == SCAN_STATUS_PENDING,
        )
        .order_by(OrderScan.id.asc())
        .all()
    )
    if not scans:
        raise ValueError(f"箱 {box.box_no} 没有待发板码")
    now = datetime.utcnow()
    who = (operator or shipment.operator or "").strip()
    for s in scans:
        s.status = SCAN_STATUS_AWAITING
        s.shipment_id = int(shipment.id)
        s.shipped_at = None
        if who and not (s.operator or "").strip():
            s.operator = who
    box.shipment_id = int(shipment.id)
    box.status = BOX_STATUS_AWAITING
    box.ship_date = shipment.ship_date or box.ship_date or now.strftime("%Y-%m-%d")
    shipment.qty = int(shipment.qty or 0) + len(scans)
    shipment.box_count = int(shipment.box_count or 0) + 1
    if who and not (shipment.operator or "").strip():
        shipment.operator = who
    db.flush()
    return len(scans)


def scan_box_into_outbound_batch(
    db: Session,
    raw: str,
    *,
    operator: str = "",
    shipment_id: Optional[int] = None,
) -> dict:
    """PDA 扫箱出库：首箱锁定订单并自动生成批次号，后续同订单连扫箱号入同一批次。"""
    info = resolve_outbound_box_scan(db, raw)
    if not info.get("can_ship"):
        if info.get("shipment_id"):
            raise ValueError(f"箱 {info.get('box_no')} 已出库到批次中")
        raise ValueError(f"箱 {info.get('box_no')} 不可出库（{info.get('status_label') or info.get('status')}）")
    box = db.query(ShipmentBox).filter(ShipmentBox.id == int(info["box_id"])).first()
    if not box:
        raise ValueError("箱子不存在")
    who = (operator or "").strip()
    ship: Optional[Shipment] = None
    created = False
    sid = int(shipment_id or 0)
    if sid > 0:
        ship = db.query(Shipment).filter(Shipment.id == sid).first()
        if not ship:
            raise ValueError("出库批次不存在")
        added = _append_sealed_box_to_shipment(db, ship, box, operator=who)
    else:
        # 同订单未审批次可续扫；没有则新建批次号
        ship = (
            db.query(Shipment)
            .filter(
                Shipment.line_key == (box.line_key or ""),
                Shipment.approval_status == SHIP_APPROVAL_PENDING,
            )
            .order_by(Shipment.id.desc())
            .first()
        )
        if ship:
            added = _append_sealed_box_to_shipment(db, ship, box, operator=who)
        else:
            ship = create_shipment(
                db,
                line_key=box.line_key or "",
                ship_date=datetime.now().strftime("%Y-%m-%d"),
                operator=who,
                box_ids=[int(box.id)],
                auto_approve=False,
            )
            created = True
            added = int(box.qty or 0)
    detail = get_outbound_batch_detail(db, int(ship.id))
    return {
        "created": created,
        "added_qty": int(added),
        "box_no": box.box_no or "",
        "message": (
            f"{'已建批次' if created else '已入批次'} {ship.shipment_no} · "
            f"本箱 {box.box_no} / {added} 片 · 出库人 {who or '—'}"
        ),
        "batch": detail,
    }
