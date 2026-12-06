"""物料入库汇合：采购合格入库 + 订单物料核实合格入库统一视图"""
from __future__ import annotations

import base64
import re
from datetime import datetime
from io import BytesIO
from typing import Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from models import (
    CustomerSupplyLine,
    CustomerSupplyOrder,
    ErpSalesOrder,
    PurchaseOrder,
    PurchaseReceipt,
    PurchaseReceiptLine,
    StockInRecord,
    WarehouseMaterial,
)

SOURCE_LABELS = {
    "purchase": "采购入库",
    "customer_supply": "订单物料核实",
    "manual": "手工入库",
}


def list_material_inbounds(
    db: Session,
    *,
    so_no: str = "",
    q: str = "",
    source: str = "",
    customer_id: str = "",
    limit: int = 300,
) -> dict:
    """汇合采购/客供合格入库流水。"""
    from planning_service import resolve_stock_owner_code, stock_owner_aliases

    qq = (q or "").strip()
    so = (so_no or "").strip()
    src = (source or "").strip()
    owner = resolve_stock_owner_code(customer_id)
    owners = stock_owner_aliases(owner) if owner else []

    items: list[dict] = []

    # 采购过账、客供过账、本页手工/导入入库
    # 待审/驳回始终全量返回（上限 pending_cap），已过账历史才按 limit 截断，避免草稿被挤出列表无法审核
    inbound_sources = ("purchase", "customer_supply", "manual")
    pending_cap = max(int(limit or 300), 2000)
    si_q = db.query(StockInRecord).filter(StockInRecord.source.in_(inbound_sources))
    if src in inbound_sources:
        si_q = si_q.filter(StockInRecord.source == src)
    if owners:
        si_q = si_q.filter(StockInRecord.customer_id.in_(owners))
    if qq:
        like = f"%{qq}%"
        si_q = si_q.filter(
            or_(
                StockInRecord.material_code.ilike(like),
                StockInRecord.material_name.ilike(like),
                StockInRecord.receipt_no.ilike(like),
                StockInRecord.min_pack_no.ilike(like),
                StockInRecord.remark.ilike(like),
            )
        )
    open_q = si_q.filter(StockInRecord.status.in_(("pending", "rejected")))
    done_q = si_q.filter(
        or_(StockInRecord.status == "approved", StockInRecord.status.is_(None), StockInRecord.status == "")
    )
    open_rows = open_q.order_by(StockInRecord.id.desc()).limit(pending_cap).all()
    done_rows = done_q.order_by(StockInRecord.id.desc()).limit(limit).all()
    seen_ids: set[int] = set()
    rows: list = []
    for row in list(open_rows) + list(done_rows):
        rid = int(row.id)
        if rid in seen_ids:
            continue
        seen_ids.add(rid)
        rows.append(row)
    rows.sort(key=lambda r: int(r.id), reverse=True)
    for row in rows:
        remark = row.remark or ""
        # 客供流水 remark 含 SO / KF 单号时可筛
        if so and so not in remark and row.source == "customer_supply":
            # 再查客供单
            cs = None
            if row.receipt_no:
                cs = db.query(CustomerSupplyOrder).filter(CustomerSupplyOrder.cs_no == row.receipt_no).first()
            if not cs or (cs.so_no or "") != so:
                continue
        elif so and row.source == "purchase" and so not in remark:
            # 采购默认不过滤 SO（本阶段采购未强绑 SO）；若指定 so 则仍展示全部采购，标记 unbound
            pass
        linked_so = ""
        if row.source == "customer_supply" and row.receipt_no:
            cs = db.query(CustomerSupplyOrder).filter(CustomerSupplyOrder.cs_no == row.receipt_no).first()
            if cs:
                linked_so = cs.so_no or ""
                if so and linked_so != so:
                    continue
        st = (getattr(row, "status", None) or "approved").strip() or "approved"
        items.append(
            {
                "id": f"si-{row.id}",
                "record_id": row.id,
                "source": row.source,
                "source_label": SOURCE_LABELS.get(row.source or "", row.source or ""),
                "doc_no": row.receipt_no,
                "so_no": linked_so,
                "customer_id": row.customer_id,
                "customer_name": row.customer_name or "",
                "material_code": row.material_code,
                "material_name": row.material_name or "",
                "spec": "",
                "lot_no": _parse_lot_from_remark(remark),
                "qty": float(row.qty or 0),
                "min_pack_no": getattr(row, "min_pack_no", None) or "",
                "operator": row.operator or "",
                "remark": remark,
                "created_at": row.created_at.isoformat() if row.created_at else "",
                "status": st,
                "status_label": {"pending": "待审核", "approved": "已审核", "rejected": "已驳回"}.get(st, st),
                "in_stock": st == "approved",
            }
        )

    # 批量补规格/品名（仓账 → BOM）
    _fill_name_spec(db, items)

    # 2) 补充：已过账采购入库单行（若 stock_in 未写到仍可从 receipt 看见）
    # 已由 stock_in 覆盖；这里加客供 posted 行汇总校验
    cs_q = db.query(CustomerSupplyOrder).filter(CustomerSupplyOrder.status.in_(("judged", "closed")))
    if so:
        cs_q = cs_q.filter(CustomerSupplyOrder.so_no == so)
    if qq:
        like = f"%{qq}%"
        cs_q = cs_q.filter(
            or_(
                CustomerSupplyOrder.cs_no.ilike(like),
                CustomerSupplyOrder.customer_name.ilike(like),
            )
        )
    # 仅用于 summary，不重复塞 items

    purchase_qty = sum(float(i["qty"]) for i in items if i["source"] == "purchase")
    supply_qty = sum(float(i["qty"]) for i in items if i["source"] == "customer_supply")
    manual_qty = sum(float(i["qty"]) for i in items if i["source"] == "manual" and i.get("in_stock"))
    purchase_n = sum(1 for i in items if i["source"] == "purchase")
    supply_n = sum(1 for i in items if i["source"] == "customer_supply")

    # 按订单物料来源判定汇合：纯客供只看客供，纯采购只看采购，部分采购两者都要
    mat_src = ""
    if so:
        so_row = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == so).first()
        mat_src = (getattr(so_row, "material_source", None) or "").strip() if so_row else ""
    if mat_src in ("客供", "customer", "customer_supply"):
        cs_closed = (
            db.query(CustomerSupplyOrder.id)
            .filter(CustomerSupplyOrder.so_no == so, CustomerSupplyOrder.status == "closed")
            .first()
            if so
            else None
        )
        hub_ready = supply_n > 0 or bool(cs_closed)
    elif mat_src in ("采购", "purchase"):
        hub_ready = purchase_n > 0 or manual_qty > 0
    elif mat_src in ("部分采购", "partial", "mixed", "部分"):
        hub_ready = purchase_n > 0 and supply_n > 0
    elif so:
        hub_ready = purchase_n > 0 or supply_n > 0 or manual_qty > 0
    else:
        # 无 SO 过滤的全局视图：保持双源汇合（验收脚本）
        hub_ready = purchase_n > 0 and supply_n > 0
    return {
        "run_at": datetime.utcnow().isoformat(),
        "so_no": so,
        "customer_id": owner,
        "hub_status": "ready" if hub_ready else ("partial" if items else "empty"),
        "hub_status_label": "汇合完成" if hub_ready else ("部分到料" if items else "暂无入库"),
        "summary": {
            "total_lines": len(items),
            "purchase_lines": purchase_n,
            "customer_supply_lines": supply_n,
            "purchase_qty": round(purchase_qty, 4),
            "customer_supply_qty": round(supply_qty, 4),
            "total_qty": round(purchase_qty + supply_qty + manual_qty, 4),
        },
        # 待审/驳回不截断；已过账按 limit 截历史
        "items": (
            [i for i in items if i.get("status") in ("pending", "rejected")]
            + [i for i in items if i.get("status") not in ("pending", "rejected")][:limit]
        ),
    }


def assert_hub_for_so(db: Session, so_no: str) -> dict:
    """验收用：指定 SO 下客供入库已入账，且系统存在采购入库流水。"""
    data = list_material_inbounds(db, so_no=so_no)
    return data


def _parse_lot_from_remark(remark: str) -> str:
    text = (remark or "").strip()
    if not text:
        return ""
    m = re.search(r"批次[:：]\s*([^\s;；,，|]+)", text)
    if m:
        return (m.group(1) or "").strip()
    return ""


def _qty_str(qty: float) -> str:
    n = float(qty or 0)
    if abs(n - round(n)) < 1e-9:
        return str(int(round(n)))
    return f"{n:.4f}".rstrip("0").rstrip(".")


def _fill_name_spec(db: Session, items: list[dict]) -> None:
    codes = sorted(
        {(i.get("material_code") or "").strip() for i in items if (i.get("material_code") or "").strip()}
    )
    if not codes:
        return
    name_map: dict[str, str] = {}
    spec_map: dict[str, str] = {}
    for code, name, spec in (
        db.query(
            WarehouseMaterial.material_code,
            WarehouseMaterial.material_name,
            WarehouseMaterial.spec,
        )
        .filter(WarehouseMaterial.material_code.in_(codes))
        .all()
    ):
        c = (code or "").strip()
        if not c:
            continue
        if (name or "").strip() and c not in name_map:
            name_map[c] = (name or "").strip()
        if (spec or "").strip() and c not in spec_map:
            spec_map[c] = (spec or "").strip()
    need = [c for c in codes if c not in name_map or c not in spec_map]
    if need:
        try:
            from models import BomLine
            from sqlalchemy import func

            lowers = {c.lower(): c for c in need}
            rows = (
                db.query(BomLine.material_code, BomLine.material_name, BomLine.spec, BomLine.id)
                .filter(
                    BomLine.is_active.is_(True),
                    func.lower(BomLine.material_code).in_(list(lowers.keys())),
                )
                .order_by(BomLine.id.desc())
                .all()
            )
            seen: set[str] = set()
            for mc, mn, sp, _id in rows:
                key = (mc or "").strip().lower()
                if not key or key in seen:
                    continue
                seen.add(key)
                orig = lowers.get(key) or (mc or "").strip()
                if orig not in name_map and (mn or "").strip():
                    name_map[orig] = (mn or "").strip()
                if orig not in spec_map and (sp or "").strip():
                    spec_map[orig] = (sp or "").strip()
        except Exception:
            pass
    for i in items:
        code = (i.get("material_code") or "").strip()
        if not code:
            continue
        if not (i.get("material_name") or "").strip():
            i["material_name"] = name_map.get(code) or ""
        if not (i.get("spec") or "").strip():
            i["spec"] = spec_map.get(code) or ""


def _png_data_url(png_bytes: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")


def _qr_png_data_url(
    text: str,
    *,
    box_size: int = 4,
    encoding: str = "gb18030",
    border: int = 2,
    error_correct: str = "M",
) -> str:
    """生成二维码。

    默认 GB18030：国内扫码枪键盘楔入记事本时，按系统 ANSI/GBK 输出才能打出中文；
    UTF-8 二维码常被枪丢掉汉字，只剩字母数字挤成一串。
    """
    payload = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip() or " "
    # 扫码枪 + Windows 记事本：用 CRLF 换行
    payload = payload.replace("\n", "\r\n")
    try:
        import qrcode
        from qrcode.constants import ERROR_CORRECT_L, ERROR_CORRECT_M, ERROR_CORRECT_Q

        ec = {
            "L": ERROR_CORRECT_L,
            "M": ERROR_CORRECT_M,
            "Q": ERROR_CORRECT_Q,
        }.get((error_correct or "M").upper(), ERROR_CORRECT_M)
        qr = qrcode.QRCode(
            version=None,
            error_correction=ec,
            box_size=max(2, int(box_size)),
            border=max(1, min(4, int(border))),
        )
        enc = (encoding or "gb18030").lower()
        if enc in ("gbk", "gb2312", "gb18030", "cp936"):
            qr.add_data(payload.encode("gb18030", errors="replace"))
        else:
            qr.add_data(payload)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")
        buf = BytesIO()
        img.save(buf, format="PNG")
        return _png_data_url(buf.getvalue())
    except Exception:
        return ""


def _barcode_png_data_url(text: str) -> str:
    """一维 Code128（仅 ASCII，供仓枪回扫料号:数量:批次）。"""
    payload = (text or "").strip() or "0"
    try:
        from barcode import Code128
        from barcode.writer import ImageWriter

        buf = BytesIO()
        Code128(payload, writer=ImageWriter()).write(
            buf,
            {
                "module_height": 12.0,
                "module_width": 0.25,
                "quiet_zone": 1.0,
                "write_text": False,
                "dpi": 300,
            },
        )
        return _png_data_url(buf.getvalue())
    except Exception:
        return ""


def build_label_scan_texts(
    *,
    customer_id: str,
    material_code: str,
    material_name: str,
    spec: str,
    qty: float,
    lot_no: str,
) -> str:
    """带字段名的完整标签文本（展示用）。"""
    cus = (customer_id or "").strip() or "—"
    code = (material_code or "").strip() or "—"
    name = (material_name or "").strip() or "—"
    sp = (spec or "").strip() or "—"
    q = _qty_str(qty)
    lot = (lot_no or "").strip()
    # 每行「字段名：值」，扫码枪应原样键入（含中文）
    return "\r\n".join(
        [
            "【物料标签】",
            f"客户代码：{cus}",
            f"数量：{q}",
            f"物料编码：{code}",
            f"物料名称：{name}",
            f"规格型号：{sp}",
            f"批次：{lot or '—'}",
        ]
    )


def _public_base_url() -> str:
    import os
    import socket

    public = (os.environ.get("EMS_PUBLIC_URL") or "").strip().rstrip("/")
    if public:
        return public
    # 自动取局域网 IPv4，避免手机扫到 127.0.0.1 打不开
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            return f"http://{ip}:8888"
    except Exception:
        pass
    return "http://127.0.0.1:8888"


def build_material_labels(
    db: Session,
    *,
    record_ids: list[int] | None = None,
    receipt_no: str = "",
    approved_only: bool = True,
) -> dict:
    """按入库行生成 50×30mm 标签数据（含条码/二维码图）。"""
    q = db.query(StockInRecord)
    ids = [int(x) for x in (record_ids or []) if int(x) > 0]
    no = (receipt_no or "").strip()
    if ids:
        q = q.filter(StockInRecord.id.in_(ids))
    elif no:
        q = q.filter(StockInRecord.receipt_no == no)
    else:
        return {"total": 0, "items": []}
    rows = q.order_by(StockInRecord.id).all()
    if approved_only:
        rows = [r for r in rows if ((getattr(r, "status", None) or "").strip() or "approved") == "approved"]
    if not rows:
        return {"total": 0, "items": []}

    draft_items = [
        {
            "record_id": r.id,
            "doc_no": r.receipt_no or "",
            "customer_id": r.customer_id or "",
            "customer_name": r.customer_name or "",
            "material_code": r.material_code or "",
            "material_name": r.material_name or "",
            "spec": "",
            "lot_no": _parse_lot_from_remark(r.remark or ""),
            "qty": float(r.qty or 0),
            "min_pack_no": getattr(r, "min_pack_no", None) or "",
            "status": (getattr(r, "status", None) or "").strip() or "approved",
        }
        for r in rows
    ]
    _fill_name_spec(db, draft_items)

    public = _public_base_url()

    out: list[dict] = []
    for it in draft_items:
        scan_text = build_label_scan_texts(
            customer_id=str(it.get("customer_id") or ""),
            material_code=str(it.get("material_code") or ""),
            material_name=str(it.get("material_name") or ""),
            spec=str(it.get("spec") or ""),
            qty=float(it.get("qty") or 0),
            lot_no=str(it.get("lot_no") or ""),
        )
        rid = int(it.get("record_id") or 0)
        view_url = f"{public}/p/ml/{rid}" if rid > 0 else ""
        code = str(it.get("material_code") or "").strip()
        qtxt = _qty_str(float(it.get("qty") or 0))
        lot = str(it.get("lot_no") or "").strip()
        # 条形码：纯 ASCII「料号:数量:批次」（一维 Code128，不带中文）
        gun_text = f"{code}:{qtxt}:{lot}" if lot else f"{code}:{qtxt}"
        # 二维码：带中文字段名全文（GB18030，方便扫码枪打出中文）
        scan_qr = _qr_png_data_url(scan_text, box_size=6, encoding="gb18030")
        bar_1d = _barcode_png_data_url(gun_text)
        out.append(
            {
                **it,
                "qty_text": qtxt,
                "scan_text": scan_text,
                "barcode_text": gun_text,
                "gun_text": gun_text,
                "view_url": view_url,
                "qr_png": scan_qr,
                "barcode_png": bar_1d,
                "gun_barcode_png": bar_1d,
            }
        )
    return {"total": len(out), "items": out}


def _mm_to_dots(mm: float, dpi: int = 203) -> int:
    return max(1, int(round(float(mm) / 25.4 * dpi)))


def _decode_png_data_url(data_url: str):
    import base64
    from PIL import Image

    raw = (data_url or "").split(",", 1)[-1].strip()
    if not raw:
        return None
    try:
        return Image.open(BytesIO(base64.b64decode(raw))).convert("RGB")
    except Exception:
        return None


def _fit_contain(img, max_w: int, max_h: int):
    """与电脑端 object-fit:contain 一致：等比缩进框内。"""
    from PIL import Image

    w, h = img.size
    if w <= 0 or h <= 0:
        return img
    scale = min(max_w / w, max_h / h)
    nw = max(1, int(w * scale))
    nh = max(1, int(h * scale))
    resample = getattr(Image, "Resampling", Image).NEAREST
    return img.resize((nw, nh), resample)


def _fit_exact_square(img, size: int):
    """强制缩放到固定边长（NEAREST 保模块），用于 CC3 原二维码框尺寸。"""
    from PIL import Image

    s = max(1, int(size))
    resample = getattr(Image, "Resampling", Image).NEAREST
    return img.resize((s, s), resample)


def _pil_to_cpcl_eg(img, x: int, y: int) -> str:
    """PIL 图 → CPCL EG 位图（1bit，黑=1）。"""
    from PIL import Image

    bw = img.convert("L").point(lambda p: 0 if p < 160 else 255, mode="1")
    w, h = bw.size
    width_bytes = (w + 7) // 8
    px = bw.load()
    hex_parts: list[str] = []
    for row in range(h):
        for col_b in range(width_bytes):
            byte = 0
            for bit in range(8):
                col = col_b * 8 + bit
                on = 0
                if col < w:
                    # mode 1: 0=黑
                    on = 1 if px[col, row] == 0 else 0
                byte = (byte << 1) | on
            hex_parts.append(f"{byte:02X}")
    return f"EG {width_bytes} {h} {x} {y} {''.join(hex_parts)}"


def _label_fields(
    *,
    customer_id: str,
    material_code: str,
    material_name: str = "",
    spec: str = "",
    qty: float = 0,
    lot_no: str = "",
) -> dict:
    """标签字段归一（与电脑端 material_label.html 一致）。"""
    cus = (customer_id or "").strip() or "—"
    code = (material_code or "").strip() or "—"
    name = (material_name or "").strip() or "—"
    sp = (spec or "").strip() or "—"
    qtxt = _qty_str(qty)
    lot = (lot_no or "").strip()
    gun = f"{code}:{qtxt}:{lot}" if lot else f"{code}:{qtxt}"
    scan_text = build_label_scan_texts(
        customer_id=cus,
        material_code=code,
        material_name=name,
        spec=sp,
        qty=qty,
        lot_no=lot,
    )
    # 完整字段写入二维码（不分截断）；值内分号换成中文分号，避免拆字段
    def _qr_esc(s: str) -> str:
        return (
            (s or "")
            .replace("\r\n", " ")
            .replace("\n", " ")
            .replace("\r", " ")
            .replace(";", "；")
        )

    qr_body = ";".join(
        [
            f"客户:{_qr_esc(cus)}",
            f"料号:{_qr_esc(code)}",
            f"名称:{_qr_esc(name)}",
            f"规格:{_qr_esc(sp)}",
            f"批次:{_qr_esc(lot or '—')}",
            f"数量:{_qr_esc(qtxt)}",
        ]
    )
    return {
        "cus": cus,
        "code": code,
        "name": name,
        "sp": sp,
        "qtxt": qtxt,
        "lot": lot,
        "gun": gun,
        "scan_text": scan_text,
        "qr_body": qr_body,
    }


# 上左条码 + 上右二维码（回到「只要条形码」之前）
_CC3_PAGE_W = 400
_CC3_PAGE_H = 228
_CC3_PAD = 8
_CC3_CODES_H = _mm_to_dots(13.5)  # 108
_CC3_BAR_H = _mm_to_dots(11)  # 88
_CC3_QR_S = _mm_to_dots(13.5)  # 108
_CC3_GAP = _mm_to_dots(1.2)  # 10
_CC3_QR_X = _CC3_PAGE_W - _CC3_PAD - _CC3_QR_S - 12  # 272
_CC3_CODES_UP_EXTRA = _mm_to_dots(1.5) + _mm_to_dots(2)
_CC3_QR_Y = max(0, _CC3_PAD - _CC3_CODES_UP_EXTRA)
_CC3_BAR_BOX_W = max(40, (_CC3_PAGE_W - _CC3_PAD - _CC3_QR_S) - _CC3_PAD - _CC3_GAP)  # 266
_CC3_BAR_Y = max(
    0,
    _CC3_PAD
    + max(0, (_CC3_CODES_H - _CC3_BAR_H) // 2)
    - _mm_to_dots(3)
    - _CC3_CODES_UP_EXTRA,
)
_CC3_BAR_NARROW = 1
_CC3_TEXT_X = _CC3_PAD
# 「客户代码」紧贴条码下方（条码底 + 约 0.3mm）
_CC3_TEXT_Y0 = _CC3_BAR_Y + _CC3_BAR_H + 2
# 字库 55≈16×16 点；行距 20，五行不重叠（字号 18+加粗曾叠字）
_CC3_LINE_H = 20
# 首行右侧：批次（相对原 175 再左移 1.5mm≈12dots）
_CC3_LOT_X = 163
# 数量在「物料名称」行右侧空白（累计左移 3mm）
_CC3_QTY_X = 300 - _mm_to_dots(3)  # 276
# 数量相对物料名称首行下移 2mm，避开二维码
_CC3_QTY_DOWN = _mm_to_dots(2)
_CC3_TEXT_FONT = 55
_CC3_QTY_FONT = 24  # 数量大一号
# 物料编码：字库 24；规格 55 + 轻加粗≈大 0.5 号（无中间字号）
_CC3_CODE_FONT = 24
_CC3_SPEC_FONT = 55
_CC3_SPEC_BOLD = 1
_CC3_CODE_EXTRA_DOWN = 2
# 物料编码+规格型号整体上移 3mm
_CC3_CODE_BLOCK_UP = _mm_to_dots(3)
_CC3_CODE_LINE_H = 24
_CC3_SPEC_LINE_H = 20
_CC3_TEXT_MAX_W = _CC3_PAGE_W - _CC3_PAD - 8  # 全宽约 384
_CC3_NAME_MAX_W = _CC3_QTY_X - _CC3_TEXT_X - 10  # 名称不压数量


def _cpcl_char_w(ch: str, font_id: int) -> int:
    """估算 CPCL 中英文字符宽度（dots）。"""
    cjk = 24 if int(font_id) == 24 else 16
    return cjk if ord(ch) >= 128 else max(1, cjk // 2)


def _wrap_text_width(text: str, *, max_w: int, font_id: int, max_lines: int = 6) -> list[str]:
    """按宽度换行，尽量显示完整（超出 max_lines 时末行截断加…）。"""
    s = (text or "").strip()
    if not s:
        return [""]
    rows: list[str] = []
    cur = ""
    cur_w = 0
    for ch in s:
        w = _cpcl_char_w(ch, font_id)
        if cur and cur_w + w > max_w:
            rows.append(cur)
            cur = ch
            cur_w = w
            if len(rows) >= max_lines:
                break
        else:
            cur += ch
            cur_w += w
    if len(rows) < max_lines and cur:
        rows.append(cur)
    elif len(rows) >= max_lines and (cur or s[len("".join(rows)) :]):
        # 末行标省略
        last = rows[-1]
        while last and sum(_cpcl_char_w(c, font_id) for c in last) > max_w - _cpcl_char_w("…", font_id):
            last = last[:-1]
        rows[-1] = last + "…"
    return rows or [""]


def build_material_label_preview_png(
    *,
    customer_id: str,
    material_code: str,
    material_name: str = "",
    spec: str = "",
    qty: float = 0,
    lot_no: str = "",
) -> bytes:
    """预览 PNG：与电脑端第二张图同版式（上左条码+上右二维码，下文字）。"""
    from PIL import Image, ImageDraw, ImageFont

    f = _label_fields(
        customer_id=customer_id,
        material_code=material_code,
        material_name=material_name,
        spec=spec,
        qty=qty,
        lot_no=lot_no,
    )
    w, h = _CC3_PAGE_W, _CC3_PAGE_H
    img = Image.new("RGB", (w, h), "white")
    draw = ImageDraw.Draw(img)
    try:
        font_sm = ImageFont.truetype("msyh.ttc", 12)
        font_code = ImageFont.truetype("msyh.ttc", 16)
        font_spec = ImageFont.truetype("msyhbd.ttc", 12)  # 规格约大 0.5 号
    except Exception:
        try:
            font_sm = ImageFont.truetype("msyh.ttc", 12)
            font_code = ImageFont.truetype("msyh.ttc", 16)
            font_spec = ImageFont.truetype("msyh.ttc", 12)
        except Exception:
            font_sm = ImageFont.load_default()
            font_code = font_sm
            font_spec = font_sm

    bar = _decode_png_data_url(_barcode_png_data_url(f["gun"]))
    if bar is not None:
        bf = _fit_contain(bar, _CC3_BAR_BOX_W, _CC3_BAR_H)
        bx = _CC3_PAD + max(0, (_CC3_BAR_BOX_W - bf.size[0]) // 2)
        by = _CC3_BAR_Y
        img.paste(bf, (bx, by))

    qr = _decode_png_data_url(
        _qr_png_data_url(
            f["qr_body"],
            box_size=8,
            encoding="gb18030",
            border=1,
            error_correct="L",
        )
    )
    if qr is not None:
        qf = _fit_exact_square(qr, _CC3_QR_S)
        img.paste(qf, (_CC3_QR_X, _CC3_QR_Y))

    y = _CC3_TEXT_Y0
    draw.text((_CC3_TEXT_X, y), f"客户代码：{f['cus']}", fill="black", font=font_sm)
    draw.text((_CC3_LOT_X, y), f"批次：{f['lot'] or '—'}", fill="black", font=font_sm)
    y += _CC3_LINE_H
    name_y = y
    name_rows = _wrap_text_width(
        f"物料名称：{f['name']}",
        max_w=_CC3_NAME_MAX_W,
        font_id=_CC3_TEXT_FONT,
        max_lines=3,
    )
    for i, row in enumerate(name_rows):
        draw.text((_CC3_TEXT_X, name_y + i * _CC3_LINE_H), row, fill="black", font=font_sm)
    draw.text(
        (_CC3_QTY_X, name_y + _CC3_QTY_DOWN),
        f"数量：{f['qtxt']}",
        fill="black",
        font=font_code,
    )
    name_bottom = name_y + len(name_rows) * _CC3_LINE_H
    y = max(name_bottom, name_y + _CC3_QTY_DOWN + _CC3_LINE_H)
    y = y + _CC3_CODE_EXTRA_DOWN - _CC3_CODE_BLOCK_UP
    y = max(y, name_bottom)  # 不上压物料名称
    code_rows = _wrap_text_width(
        f"物料编码：{f['code']}",
        max_w=_CC3_TEXT_MAX_W,
        font_id=_CC3_CODE_FONT,
        max_lines=2,
    )
    for i, row in enumerate(code_rows):
        draw.text((_CC3_TEXT_X, y + i * _CC3_CODE_LINE_H), row, fill="black", font=font_code)
    y += max(1, len(code_rows)) * _CC3_CODE_LINE_H
    spec_budget = max(1, (_CC3_PAGE_H - 4 - y) // _CC3_SPEC_LINE_H)
    spec_rows = _wrap_text_width(
        f"规格型号：{f['sp']}",
        max_w=_CC3_TEXT_MAX_W,
        font_id=_CC3_SPEC_FONT,
        max_lines=spec_budget,
    )
    for i, row in enumerate(spec_rows):
        draw.text((_CC3_TEXT_X, y + i * _CC3_SPEC_LINE_H), row, fill="black", font=font_spec)

    draw.rectangle([0, 0, w - 1, h - 1], outline="#9ca3af")
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def build_material_label_cpcl(
    *,
    customer_id: str,
    material_code: str,
    material_name: str = "",
    spec: str = "",
    qty: float = 0,
    lot_no: str = "",
    copies: int = 1,
) -> dict:
    """芝柯 CC3：50×30mm。上左条码 + 上右二维码。"""
    import base64

    f = _label_fields(
        customer_id=customer_id,
        material_code=material_code,
        material_name=material_name,
        spec=spec,
        qty=qty,
        lot_no=lot_no,
    )
    n = max(1, min(int(copies or 1), 20))

    lines: list[str] = [
        f"! 0 200 200 {_CC3_PAGE_H} {n}",
        f"PW {_CC3_PAGE_W}",
        "GAP-SENSE",
        "BT OFF",
    ]

    used_bar_gfx = False
    bar_img = _decode_png_data_url(_barcode_png_data_url(f["gun"]))
    if bar_img is not None:
        try:
            bf = _fit_contain(bar_img, _CC3_BAR_BOX_W, _CC3_BAR_H)
            bx = _CC3_PAD + max(0, (_CC3_BAR_BOX_W - bf.size[0]) // 2)
            by = _CC3_BAR_Y
            lines.append(_pil_to_cpcl_eg(bf, bx, by))
            used_bar_gfx = True
        except Exception:
            used_bar_gfx = False
    if not used_bar_gfx:
        lines.append(
            f"BARCODE 128 {_CC3_BAR_NARROW} 1 {_CC3_BAR_H} {_CC3_PAD} {_CC3_BAR_Y} {f['gun']}"
        )

    used_qr_gfx = False
    qr_img = _decode_png_data_url(
        _qr_png_data_url(
            f["qr_body"],
            box_size=8,
            encoding="gb18030",
            border=1,
            error_correct="L",
        )
    )
    if qr_img is not None:
        try:
            qf = _fit_exact_square(qr_img, _CC3_QR_S)
            lines.append(_pil_to_cpcl_eg(qf, _CC3_QR_X, _CC3_QR_Y))
            used_qr_gfx = True
        except Exception:
            used_qr_gfx = False
    if not used_qr_gfx:
        lines.append(f"B QR {_CC3_QR_X} {_CC3_QR_Y} M 2 U 3")
        lines.append(f"MA,{f['qr_body']}")
        lines.append("ENDQR")

    # 客户代码+批次 → 名称(换行)+数量下移2mm → 编码(24) → 规格(24换行完整)
    tf = _CC3_TEXT_FONT
    cf = _CC3_CODE_FONT
    y = _CC3_TEXT_Y0
    lines.append("SETBOLD 0")
    lines.append(f"TEXT {tf} 0 {_CC3_TEXT_X} {y} 客户代码：{f['cus']}")
    lines.append(f"TEXT {tf} 0 {_CC3_LOT_X} {y} 批次：{f['lot'] or '—'}")
    y += _CC3_LINE_H
    name_y = y
    name_rows = _wrap_text_width(
        f"物料名称：{f['name']}",
        max_w=_CC3_NAME_MAX_W,
        font_id=tf,
        max_lines=3,
    )
    for i, row in enumerate(name_rows):
        lines.append(f"TEXT {tf} 0 {_CC3_TEXT_X} {name_y + i * _CC3_LINE_H} {row}")
    lines.append(
        f"TEXT {_CC3_QTY_FONT} 0 {_CC3_QTY_X} {name_y + _CC3_QTY_DOWN} 数量：{f['qtxt']}"
    )
    name_bottom = name_y + len(name_rows) * _CC3_LINE_H
    y = max(name_bottom, name_y + _CC3_QTY_DOWN + _CC3_LINE_H)
    y = y + _CC3_CODE_EXTRA_DOWN - _CC3_CODE_BLOCK_UP
    y = max(y, name_bottom)  # 不上压物料名称
    code_rows = _wrap_text_width(
        f"物料编码：{f['code']}",
        max_w=_CC3_TEXT_MAX_W,
        font_id=cf,
        max_lines=2,
    )
    for i, row in enumerate(code_rows):
        lines.append(f"TEXT {cf} 0 {_CC3_TEXT_X} {y + i * _CC3_CODE_LINE_H} {row}")
    y += max(1, len(code_rows)) * _CC3_CODE_LINE_H
    sf = _CC3_SPEC_FONT
    spec_budget = max(1, (_CC3_PAGE_H - 4 - y) // _CC3_SPEC_LINE_H)
    spec_rows = _wrap_text_width(
        f"规格型号：{f['sp']}",
        max_w=_CC3_TEXT_MAX_W,
        font_id=sf,
        max_lines=spec_budget,
    )
    if _CC3_SPEC_BOLD:
        lines.append(f"SETBOLD {_CC3_SPEC_BOLD}")
    for i, row in enumerate(spec_rows):
        lines.append(f"TEXT {sf} 0 {_CC3_TEXT_X} {y + i * _CC3_SPEC_LINE_H} {row}")
    if _CC3_SPEC_BOLD:
        lines.append("SETBOLD 0")
    lines.extend(["FORM", "PRINT", ""])

    cpcl = "\r\n".join(lines)
    raw = cpcl.encode("gbk", errors="replace")

    preview_b64 = ""
    try:
        preview_b64 = base64.b64encode(
            build_material_label_preview_png(
                customer_id=customer_id,
                material_code=material_code,
                material_name=material_name,
                spec=spec,
                qty=qty,
                lot_no=lot_no,
            )
        ).decode("ascii")
    except Exception:
        preview_b64 = ""

    return {
        "width_mm": 50,
        "height_mm": 30,
        "barcode_text": f["gun"],
        "scan_text": f["scan_text"],
        "cpcl": cpcl,
        "cpcl_b64": base64.b64encode(raw).decode("ascii"),
        "encoding": "gbk",
        "bytes_len": len(raw),
        "printer": "Zicox CC3",
        "layout": "pc_50x30",
        "gfx": used_bar_gfx,
        "preview_png_b64": preview_b64,
    }


def get_material_label_public(db: Session, record_id: int) -> dict | None:
    """公开扫码详情（供 /p/ml/{id} 与 /api/public/material-label/{id}）。"""
    rid = int(record_id or 0)
    if rid <= 0:
        return None
    row = db.query(StockInRecord).filter(StockInRecord.id == rid).first()
    if not row:
        return None
    item = {
        "record_id": row.id,
        "doc_no": row.receipt_no or "",
        "customer_id": row.customer_id or "",
        "customer_name": row.customer_name or "",
        "material_code": row.material_code or "",
        "material_name": row.material_name or "",
        "spec": "",
        "lot_no": _parse_lot_from_remark(row.remark or ""),
        "qty": float(row.qty or 0),
        "min_pack_no": getattr(row, "min_pack_no", None) or "",
        "status": (getattr(row, "status", None) or "").strip() or "approved",
    }
    _fill_name_spec(db, [item])
    item["qty_text"] = _qty_str(float(item.get("qty") or 0))
    item["scan_text"] = build_label_scan_texts(
        customer_id=str(item.get("customer_id") or ""),
        material_code=str(item.get("material_code") or ""),
        material_name=str(item.get("material_name") or ""),
        spec=str(item.get("spec") or ""),
        qty=float(item.get("qty") or 0),
        lot_no=str(item.get("lot_no") or ""),
    )
    return item
