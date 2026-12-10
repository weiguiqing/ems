"""镭雕登记：规则 CRUD、Excel 导入、条码归属匹配。"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from openpyxl import load_workbook
from sqlalchemy.orm import Session

from models import AoiBoardResult, LaserBatch
from pcba_barcode import normalize_yymmdd, parse_pcba_barcode, split_model_code

SEQ_RANGE_RE = re.compile(r"(?:(\d{2})/)?(\d{1,5})\s*[-–—~]\s*(\d{1,5})")


def _parse_dates(raw) -> list[str]:
    text = str(raw or "").strip()
    if not text:
        return []
    # 260303\260304 或 260303/260304
    parts = re.split(r"[\\/\n,，;；\s]+", text)
    out = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        try:
            out.append(normalize_yymmdd(p if not p.isdigit() else int(p) if len(p) <= 6 else p))
        except ValueError:
            # 仅 DD：结合上下文不处理，留给带前缀的流水行
            if re.fullmatch(r"\d{2}", p):
                out.append(p)
            else:
                raise
    return out


def _parse_seq_specs(seq_raw, dates: list[str]) -> list[tuple[str, int, int]]:
    """解析对应流水 → [(laser_date, seq_from, seq_to), ...]"""
    text = str(seq_raw or "").strip()
    if not text:
        raise ValueError("对应流水不能为空")
    matches = list(SEQ_RANGE_RE.finditer(text.replace("\r", "\n")))
    if not matches:
        raise ValueError(f"无法解析流水：{text}")

    full_dates = [d for d in dates if len(d) == 6]
    results: list[tuple[str, int, int]] = []
    for i, m in enumerate(matches):
        day_suffix, a, b = m.group(1), int(m.group(2)), int(m.group(3))
        seq_from, seq_to = (a, b) if a <= b else (b, a)
        laser_date = None
        if day_suffix and full_dates:
            for d in full_dates:
                if d.endswith(day_suffix):
                    laser_date = d
                    break
        if not laser_date:
            if len(matches) == 1 and len(full_dates) == 1:
                laser_date = full_dates[0]
            elif i < len(full_dates):
                laser_date = full_dates[i]
            elif len(full_dates) == 1:
                laser_date = full_dates[0]
        if not laser_date:
            raise ValueError(f"流水段无法对应日期：{m.group(0)}")
        results.append((laser_date, seq_from, seq_to))
    return results


def expand_laser_rows(
    *,
    customer_id: str,
    customer_name: str,
    date_raw,
    model_code: str,
    purchase_no: str,
    order_qty: float,
    seq_raw,
    remark: str = "",
    source: str = "manual",
    created_by: str = "",
) -> list[dict]:
    prefix, mid, ver = split_model_code(model_code)
    model = f"{prefix}-{mid}-{ver}"
    dates = _parse_dates(date_raw)
    if not dates:
        raise ValueError("日期不能为空")
    # 若只有 DD 占位，要求流水里带 DD/
    specs = _parse_seq_specs(seq_raw, dates)
    now = datetime.utcnow()
    rows = []
    for laser_date, seq_from, seq_to in specs:
        rows.append(
            {
                "customer_id": customer_id or "feilisi",
                "customer_name": customer_name or None,
                "laser_date": laser_date,
                "model_code": model,
                "model_mid": mid,
                "model_ver": ver,
                "purchase_no": (purchase_no or "").strip(),
                "order_qty": float(order_qty or 0),
                "seq_from": seq_from,
                "seq_to": seq_to,
                "remark": (remark or "").strip() or None,
                "source": source,
                "created_by": (created_by or "").strip() or None,
                "created_at": now,
                "updated_at": now,
            }
        )
    return rows


def create_laser_batches(db: Session, payload: dict, created_by: str = "") -> list[LaserBatch]:
    rows = expand_laser_rows(
        customer_id=payload.get("customer_id") or "feilisi",
        customer_name=payload.get("customer_name") or "",
        date_raw=payload.get("laser_date") or payload.get("date"),
        model_code=payload.get("model_code") or "",
        purchase_no=payload.get("purchase_no") or "",
        order_qty=payload.get("order_qty") or 0,
        seq_raw=payload.get("seq_range") or payload.get("seq_raw") or "",
        remark=payload.get("remark") or "",
        source=payload.get("source") or "manual",
        created_by=created_by,
    )
    if not rows[0]["purchase_no"]:
        raise ValueError("采购订单号不能为空")
    created = []
    for data in rows:
        # 同键覆盖更新
        existing = (
            db.query(LaserBatch)
            .filter(
                LaserBatch.customer_id == data["customer_id"],
                LaserBatch.laser_date == data["laser_date"],
                LaserBatch.model_mid == data["model_mid"],
                LaserBatch.model_ver == data["model_ver"],
                LaserBatch.purchase_no == data["purchase_no"],
                LaserBatch.seq_from == data["seq_from"],
                LaserBatch.seq_to == data["seq_to"],
            )
            .first()
        )
        if existing:
            existing.order_qty = data["order_qty"]
            existing.remark = data["remark"]
            existing.updated_at = datetime.utcnow()
            existing.source = data["source"]
            created.append(existing)
        else:
            row = LaserBatch(**data)
            db.add(row)
            created.append(row)
    db.flush()
    return created


def delete_laser_batch(db: Session, batch_id: int) -> None:
    row = db.query(LaserBatch).filter(LaserBatch.id == batch_id).first()
    if not row:
        raise ValueError("记录不存在")
    db.delete(row)


def list_laser_batches(
    db: Session,
    *,
    customer_id: str = "",
    purchase_no: str = "",
    model_code: str = "",
    date_from: str = "",
    date_to: str = "",
    limit: int = 500,
) -> list[LaserBatch]:
    q = db.query(LaserBatch)
    if customer_id:
        q = q.filter(LaserBatch.customer_id == customer_id)
    if purchase_no:
        q = q.filter(LaserBatch.purchase_no.like(f"%{purchase_no.strip()}%"))
    if model_code:
        q = q.filter(LaserBatch.model_code.like(f"%{model_code.strip()}%"))
    if date_from:
        q = q.filter(LaserBatch.laser_date >= normalize_yymmdd(date_from.replace("-", "")[-6:]))
    if date_to:
        q = q.filter(LaserBatch.laser_date <= normalize_yymmdd(date_to.replace("-", "")[-6:]))
    return q.order_by(LaserBatch.laser_date.desc(), LaserBatch.id.desc()).limit(limit).all()


def find_laser_batch_for_barcode(db: Session, barcode: str) -> Optional[LaserBatch]:
    parsed = parse_pcba_barcode(barcode)
    if parsed and parsed.get("seq") is not None:
        # 贴码（前缀+流水）：barcode_prefix(12) + 流水落入区间
        if parsed.get("kind") == "enjiu_manual":
            prefix = (parsed.get("barcode_prefix") or "").strip()
            if prefix:
                hit = (
                    db.query(LaserBatch)
                    .filter(
                        LaserBatch.customer_id.in_(("enjiu", "a116")),
                        LaserBatch.barcode_prefix == prefix,
                        LaserBatch.seq_from <= parsed["seq"],
                        LaserBatch.seq_to >= parsed["seq"],
                    )
                    .order_by(LaserBatch.id.desc())
                    .first()
                )
                if hit:
                    return hit
        else:
            hit = (
                db.query(LaserBatch)
                .filter(
                    LaserBatch.model_mid == parsed["model_mid"],
                    LaserBatch.model_ver == parsed["model_ver"],
                    LaserBatch.laser_date == parsed["laser_date"],
                    LaserBatch.seq_from <= parsed["seq"],
                    LaserBatch.seq_to >= parsed["seq"],
                )
                .order_by(LaserBatch.id.desc())
                .first()
            )
            if hit:
                return hit
    # 资材条码打印登记（A061/A139/客供等）
    try:
        from barcode_print_service import find_laser_batch_via_print_bind

        return find_laser_batch_via_print_bind(db, barcode)
    except Exception:
        return None


def _parse_enjiu_print_date(raw) -> str:
    """26.5.9 / 26.4.20 / datetime → YYMMDD；缺省用 000101。"""
    if raw is None or str(raw).strip() == "":
        return "000101"
    if hasattr(raw, "strftime"):
        return raw.strftime("%y%m%d")
    text = str(raw).strip()
    m = re.fullmatch(r"(\d{2})\.(\d{1,2})\.(\d{1,2})", text)
    if m:
        yy, mm, dd = m.group(1), int(m.group(2)), int(m.group(3))
        return f"{yy}{mm:02d}{dd:02d}"
    digits = re.sub(r"\D", "", text)
    if len(digits) >= 6:
        try:
            return normalize_yymmdd(digits[-6:])
        except ValueError:
            pass
    return "000101"


def _parse_enjiu_flow_range(raw) -> Optional[tuple[str, int, int]]:
    """0293841126170001-4000 → (prefix12, seq_from, seq_to)。"""
    text = str(raw or "").strip().replace("–", "-").replace("—", "-").replace("~", "-")
    if not text:
        return None
    m = re.fullmatch(r"(\d{12})(\d{4})\s*-\s*(\d{1,4})", text)
    if not m:
        return None
    prefix, start_s, end_s = m.group(1), m.group(2), m.group(3)
    seq_from, seq_to = int(start_s), int(end_s)
    if seq_from > seq_to:
        seq_from, seq_to = seq_to, seq_from
    return prefix, seq_from, seq_to


def _upsert_enjiu_print_batch(
    db: Session,
    *,
    model_code: str,
    purchase_no: str,
    order_qty: float,
    prefix: str,
    seq_from: int,
    seq_to: int,
    version: str,
    laser_date: str,
    remark: str,
    created_by: str,
) -> LaserBatch:
    now = datetime.utcnow()
    ver = (version or "").strip()[:8] or "-"
    mid = prefix[:6]
    existing = (
        db.query(LaserBatch)
        .filter(
            LaserBatch.customer_id == "enjiu",
            LaserBatch.barcode_prefix == prefix,
            LaserBatch.purchase_no == purchase_no,
            LaserBatch.seq_from == seq_from,
            LaserBatch.seq_to == seq_to,
        )
        .first()
    )
    if existing:
        existing.model_code = model_code
        existing.model_mid = mid
        existing.model_ver = ver
        existing.order_qty = order_qty
        existing.laser_date = laser_date
        existing.remark = remark or existing.remark
        existing.source = "print_barcode_xlsx"
        existing.updated_at = now
        return existing
    row = LaserBatch(
        customer_id="enjiu",
        customer_name="客户B",
        laser_date=laser_date,
        model_code=model_code,
        model_mid=mid,
        model_ver=ver,
        purchase_no=purchase_no,
        order_qty=order_qty,
        seq_from=seq_from,
        seq_to=seq_to,
        barcode_prefix=prefix,
        remark=remark or None,
        source="print_barcode_xlsx",
        created_by=created_by or "excel",
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    return row


def resolve_print_barcode_register_path() -> Path:
    from config import get_engineering_share_base, get_laser_print_register_path

    configured = get_laser_print_register_path()
    if configured:
        p = Path(configured)
        if p.is_file():
            return p
    base = (get_engineering_share_base() or "").strip()
    if base:
        # A-生产… 的上一级为「共享-测试软件资料」
        parent = Path(base).resolve().parent
        candidate = parent / "I-表格类" / "打印条码登记表.xlsx"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("未找到打印条码登记表.xlsx（请检查 LASER_PRINT_REGISTER_PATH / 共享盘 I-表格类）")


def _parse_feilisi_d0_flow_range(
    raw,
    *,
    inherit: Optional[tuple[str, str, str]] = None,
) -> Optional[tuple[str, str, str, int, int]]:
    """客户A打印登记流水 → (model_mid, model_ver, laser_date, seq_from, seq_to)。

    主形式：D02002700726011780001-85500 / DS5000170225122900001-00500
    补打仅流水：81214-81700（需 inherit 主段的 mid/ver/date）
    """
    text = str(raw or "").strip().replace("–", "-").replace("—", "-").replace("~", "-")
    if not text:
        return None
    m = re.fullmatch(
        r"(D[S0][0-9A-Za-z]{6}\d{2})(\d{6})(\d{1,6})\s*-\s*(\d{1,6})",
        text,
        re.I,
    )
    if m:
        head, date_s, start_s, end_s = m.group(1), m.group(2), m.group(3), m.group(4)
        head_u = head.upper()
        # D0/DS + mid6 + ver2
        mid = head_u[2:8]
        ver = head_u[8:10]
        seq_from, seq_to = int(start_s), int(end_s)
        # Excel 偶发 6 位流水：压到 5 位（取末 5 位）以贴合条码规则
        if seq_from > 99999:
            seq_from = int(str(seq_from)[-5:])
        if seq_to > 99999:
            seq_to = int(str(seq_to)[-5:])
        if seq_from > seq_to:
            seq_from, seq_to = seq_to, seq_from
        try:
            laser_date = normalize_yymmdd(date_s)
        except ValueError:
            return None
        return mid, ver, laser_date, seq_from, seq_to
    m2 = re.fullmatch(r"(\d{1,5})\s*-\s*(\d{1,5})", text)
    if m2 and inherit:
        mid, ver, laser_date = inherit
        seq_from, seq_to = int(m2.group(1)), int(m2.group(2))
        if seq_from > seq_to:
            seq_from, seq_to = seq_to, seq_from
        return mid, ver, laser_date, seq_from, seq_to
    return None


def _upsert_feilisi_print_batch(
    db: Session,
    *,
    model_code: str,
    purchase_no: str,
    order_qty: float,
    mid: str,
    ver: str,
    laser_date: str,
    seq_from: int,
    seq_to: int,
    remark: str,
    created_by: str,
) -> LaserBatch:
    now = datetime.utcnow()
    prefix, mid_n, ver_n = split_model_code(model_code)
    # 以条码解析出的 mid/ver 为准（与 ICT 一致）；机型展示仍用表内料号
    use_mid = (mid or mid_n).upper()
    use_ver = (ver or ver_n).zfill(2)
    existing = (
        db.query(LaserBatch)
        .filter(
            LaserBatch.customer_id == "feilisi",
            LaserBatch.laser_date == laser_date,
            LaserBatch.model_mid == use_mid,
            LaserBatch.model_ver == use_ver,
            LaserBatch.purchase_no == purchase_no,
            LaserBatch.seq_from == seq_from,
            LaserBatch.seq_to == seq_to,
        )
        .first()
    )
    if existing:
        existing.model_code = model_code
        existing.order_qty = order_qty
        existing.remark = remark or existing.remark
        existing.source = "print_barcode_xlsx"
        existing.updated_at = now
        return existing
    row = LaserBatch(
        customer_id="feilisi",
        customer_name="客户A",
        laser_date=laser_date,
        model_code=model_code,
        model_mid=use_mid,
        model_ver=use_ver,
        purchase_no=purchase_no,
        order_qty=order_qty,
        seq_from=seq_from,
        seq_to=seq_to,
        barcode_prefix=None,
        remark=remark or None,
        source="print_barcode_xlsx",
        created_by=created_by or "excel",
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    return row


def import_feilisi_print_barcode_register(
    db: Session,
    path: str | Path | None = None,
    *,
    sheet_name: str = "菲利斯",  # 共享盘工作表原名
    created_by: str = "excel",
) -> dict[str, Any]:
    """导入共享盘「打印条码登记表」对应 sheet → laser_batches。"""
    xlsx = Path(path) if path else resolve_print_barcode_register_path()
    wb = load_workbook(xlsx, data_only=True)
    if sheet_name not in wb.sheetnames:
        raise ValueError(f"工作表不存在：{sheet_name}，可选 {wb.sheetnames}")
    ws = wb[sheet_name]
    created = updated = skipped = 0
    errors: list[str] = []
    header_row = None
    headers: list[str] = []
    for i, row in enumerate(ws.iter_rows(min_row=1, max_row=5, values_only=True), start=1):
        vals = [str(c or "").strip() for c in row]
        if "机型" in vals and "订单号" in vals and any("流水" in v for v in vals):
            header_row = i
            headers = vals
            break
    if not header_row:
        raise ValueError("未找到表头（需含 机型/订单号/流水范围）")

    def col(*names: str) -> Optional[int]:
        for n in names:
            if n in headers:
                return headers.index(n)
        return None

    i_model = col("机型")
    i_po = col("订单号")
    i_qty = col("订单数", "订单数量", "数量")
    i_flow = col("流水范围", "流水")
    i_date = col("打印日期")
    i_remark = col("备注")
    i_patch = col("补")
    date_idxs = [i for i, h in enumerate(headers) if h == "打印日期"]
    i_patch_date = date_idxs[1] if len(date_idxs) >= 2 else None
    if None in (i_model, i_po, i_flow):
        raise ValueError(f"表头缺少必要列：{headers}")

    for ridx, row in enumerate(ws.iter_rows(min_row=header_row + 1, values_only=True), start=header_row + 1):
        if not row or all(v is None or str(v).strip() == "" for v in row):
            continue
        model = str(row[i_model] or "").strip()
        purchase_no = str(row[i_po] or "").strip()
        if (
            not model
            or not purchase_no
            or model == "机型"
            or "xxx" in model.lower()
            or "xxxxxx" in purchase_no.lower()
        ):
            skipped += 1
            continue
        try:
            qty = float(row[i_qty] or 0) if i_qty is not None else 0
            remark = str(row[i_remark] or "").strip() if i_remark is not None else ""
            main = _parse_feilisi_d0_flow_range(row[i_flow])
            if not main:
                raise ValueError(f"无法解析流水范围：{row[i_flow]}")
            ranges: list[tuple[str, str, str, int, int, str]] = []
            mid, ver, laser_date, seq_from, seq_to = main
            ranges.append((mid, ver, laser_date, seq_from, seq_to, remark))
            inherit = (mid, ver, laser_date)
            if i_patch is not None and row[i_patch]:
                patch = _parse_feilisi_d0_flow_range(row[i_patch], inherit=inherit)
                if patch:
                    pm, pv, pd, pf, pt = patch
                    # 补打若自带完整 D0，日期以条码内为准；仅流水则沿用主段日期
                    tag = (remark + " 补打").strip() if remark else "补打"
                    ranges.append((pm, pv, pd, pf, pt, tag))
            for mid_i, ver_i, date_i, sf, st, tag in ranges:
                before = (
                    db.query(LaserBatch.id)
                    .filter(
                        LaserBatch.customer_id == "feilisi",
                        LaserBatch.laser_date == date_i,
                        LaserBatch.model_mid == mid_i,
                        LaserBatch.model_ver == ver_i,
                        LaserBatch.purchase_no == purchase_no,
                        LaserBatch.seq_from == sf,
                        LaserBatch.seq_to == st,
                    )
                    .first()
                )
                _upsert_feilisi_print_batch(
                    db,
                    model_code=model,
                    purchase_no=purchase_no,
                    order_qty=qty,
                    mid=mid_i,
                    ver=ver_i,
                    laser_date=date_i,
                    seq_from=sf,
                    seq_to=st,
                    remark=tag,
                    created_by=created_by,
                )
                if before:
                    updated += 1
                else:
                    created += 1
        except Exception as e:
            errors.append(f"第{ridx}行: {e}")
            if len(errors) >= 40:
                break
    db.flush()
    return {
        "path": str(xlsx),
        "sheet": sheet_name,
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "errors": errors,
    }


def import_enjiu_print_barcode_register(
    db: Session,
    path: str | Path | None = None,
    *,
    sheet_name: str = "恩玖-鼎雄",  # 共享盘工作表原名
    created_by: str = "excel",
) -> dict[str, Any]:
    """导入共享盘「打印条码登记表」对应 sheet → laser_batches（含 barcode_prefix）。"""
    xlsx = Path(path) if path else resolve_print_barcode_register_path()
    wb = load_workbook(xlsx, data_only=True)
    if sheet_name not in wb.sheetnames:
        raise ValueError(f"工作表不存在：{sheet_name}，可选 {wb.sheetnames}")
    ws = wb[sheet_name]
    created = updated = skipped = 0
    errors: list[str] = []
    # 找表头行
    header_row = None
    for i, row in enumerate(ws.iter_rows(min_row=1, max_row=5, values_only=True), start=1):
        vals = [str(c or "").strip() for c in row]
        if "机型" in vals and "订单号" in vals and any("流水" in v for v in vals):
            header_row = i
            headers = vals
            break
    if not header_row:
        raise ValueError("未找到表头（需含 机型/订单号/流水范围）")

    def col(*names: str) -> Optional[int]:
        for n in names:
            if n in headers:
                return headers.index(n)
        return None

    i_model = col("机型")
    i_po = col("订单号")
    i_qty = col("订单数", "订单数量", "数量")
    i_flow = col("流水范围", "流水")
    i_ver = col("版本")
    i_date = col("打印日期")
    i_patch = col("补")
    i_patch_date = None
    # 第二组「打印日期」在补打列后
    date_idxs = [i for i, h in enumerate(headers) if h == "打印日期"]
    if len(date_idxs) >= 2:
        i_patch_date = date_idxs[1]
    if None in (i_model, i_po, i_flow):
        raise ValueError(f"表头缺少必要列：{headers}")

    for ridx, row in enumerate(ws.iter_rows(min_row=header_row + 1, values_only=True), start=header_row + 1):
        if not row or all(v is None or str(v).strip() == "" for v in row):
            continue
        model = str(row[i_model] or "").strip()
        purchase_no = str(row[i_po] or "").strip()
        if not model or not purchase_no or model == "机型" or "xxx" in purchase_no.lower() or purchase_no.endswith("xxxxxx"):
            skipped += 1
            continue
        try:
            qty = float(row[i_qty] or 0) if i_qty is not None else 0
            ver = str(row[i_ver] or "").strip() if i_ver is not None else ""
            laser_date = _parse_enjiu_print_date(row[i_date] if i_date is not None else None)
            ranges: list[tuple[str, int, int, str, str]] = []
            main = _parse_enjiu_flow_range(row[i_flow])
            if main:
                ranges.append((*main, laser_date, ""))
            else:
                raise ValueError(f"无法解析流水范围：{row[i_flow]}")
            if i_patch is not None and row[i_patch]:
                patch = _parse_enjiu_flow_range(row[i_patch])
                if patch:
                    pd = (
                        _parse_enjiu_print_date(row[i_patch_date])
                        if i_patch_date is not None
                        else laser_date
                    )
                    ranges.append((*patch, pd, "补打"))
            for prefix, seq_from, seq_to, d, tag in ranges:
                before = (
                    db.query(LaserBatch.id)
                    .filter(
                        LaserBatch.customer_id == "enjiu",
                        LaserBatch.barcode_prefix == prefix,
                        LaserBatch.purchase_no == purchase_no,
                        LaserBatch.seq_from == seq_from,
                        LaserBatch.seq_to == seq_to,
                    )
                    .first()
                )
                _upsert_enjiu_print_batch(
                    db,
                    model_code=model,
                    purchase_no=purchase_no,
                    order_qty=qty,
                    prefix=prefix,
                    seq_from=seq_from,
                    seq_to=seq_to,
                    version=ver,
                    laser_date=d,
                    remark=tag,
                    created_by=created_by,
                )
                if before:
                    updated += 1
                else:
                    created += 1
        except Exception as e:
            errors.append(f"第{ridx}行: {e}")
            if len(errors) >= 40:
                break
    db.flush()
    return {
        "path": str(xlsx),
        "sheet": sheet_name,
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "errors": errors,
    }


def rematch_aoi_to_laser(db: Session, limit: int = 5000) -> dict[str, int]:
    """按条码重挂 SMT-AOI：统一走 resolve_smt_purchase。

    面别一律按程序名 T/B。
    扫描空单/无批次，以及「当前采购单不含该料号」的错挂行。
    """
    from sqlalchemy import or_

    from aoi_match_service import (
        extract_model_code,
        extract_model_from_program,
        is_auto_device_sn,
        is_placeholder_prod_no,
        purchase_has_model,
        resolve_smt_purchase,
    )
    from aoi_sync import side_from_program_name

    rows = (
        db.query(AoiBoardResult)
        .filter(
            or_(
                AoiBoardResult.purchase_no.is_(None),
                AoiBoardResult.purchase_no == "",
                AoiBoardResult.laser_batch_id.is_(None),
            )
        )
        .order_by(AoiBoardResult.id.desc())
        .limit(limit)
        .all()
    )
    # 追加：已挂单但料号不在该采购单上的错挂（再扫一批最近记录）
    extra = (
        db.query(AoiBoardResult)
        .filter(
            AoiBoardResult.purchase_no.isnot(None),
            AoiBoardResult.purchase_no != "",
            AoiBoardResult.model_code.isnot(None),
            AoiBoardResult.model_code != "",
        )
        .order_by(AoiBoardResult.id.desc())
        .limit(min(limit, 3000))
        .all()
    )
    seen = {id(r) for r in rows}
    for r in extra:
        if id(r) in seen:
            continue
        pn = (r.purchase_no or "").strip()
        mc = (r.model_code or "").strip()
        if pn and mc and not purchase_has_model(db, pn, mc):
            rows.append(r)
            seen.add(id(r))

    matched = fixed = unmatched = 0

    for row in rows:
        bc = (row.barcode or "").strip()
        if not bc:
            unmatched += 1
            continue
        changed = False
        prog_mc = extract_model_from_program(row.program_name or "") or extract_model_code(
            {"programName": row.program_name or "", "program": row.program_name or ""},
            barcode=bc,
        )
        if prog_mc and (
            not (row.model_code or "").strip()
            or is_auto_device_sn(row.model_code or "")
        ):
            row.model_code = prog_mc
            changed = True

        raw_prod = (getattr(row, "prod_no", None) or "").strip()
        if raw_prod and is_placeholder_prod_no(raw_prod):
            raw_prod = ""
        hit = resolve_smt_purchase(
            db,
            barcode=bc,
            model_code=(row.model_code or prog_mc or "") or "",
            program_name=str(row.program_name or ""),
            device_pn=raw_prod,
            raw_pn=raw_prod,
        )
        if hit.source in ("print", "batch", "score"):
            matched += 1
        if hit.purchase_no and hit.purchase_no != (row.purchase_no or "").strip():
            row.purchase_no = hit.purchase_no
            changed = True
        if hit.customer_id and (row.customer_id or None) != hit.customer_id:
            row.customer_id = hit.customer_id
            changed = True
        if hit.laser_batch_id and row.laser_batch_id != hit.laser_batch_id:
            row.laser_batch_id = hit.laser_batch_id
            changed = True
        if hit.model_code and (
            not (row.model_code or "").strip() or is_auto_device_sn(row.model_code or "")
        ):
            row.model_code = hit.model_code
            changed = True

        # 面别：一律程序名 T/B
        forced = side_from_program_name(str(row.program_name or ""))
        if forced and (row.side or "").strip() != forced:
            row.side = forced
            changed = True

        if changed:
            fixed += 1
        elif not (row.purchase_no or "").strip():
            unmatched += 1
    if fixed:
        db.flush()
    return {
        "scanned": len(rows),
        "matched": matched,
        "fixed": fixed,
        "unmatched": unmatched,
    }


def import_laser_excel(
    db: Session,
    path: str | Path,
    *,
    customer_id: str = "feilisi",
    customer_name: str = "客户A",
    created_by: str = "excel",
) -> dict[str, Any]:
    wb = load_workbook(path, data_only=True)
    ws = wb.active
    headers = [str(c.value or "").strip() for c in next(ws.iter_rows(min_row=1, max_row=1))]
    # 期望：入系统 日期 机型 订单号 订单数 对应流水
    created = 0
    skipped = 0
    errors: list[str] = []
    for i, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        if not row or all(v is None or str(v).strip() == "" for v in row):
            continue
        try:
            date_raw = row[1]
            model = str(row[2] or "").strip()
            purchase_no = str(row[3] or "").strip()
            qty = float(row[4] or 0)
            seq_raw = row[5]
            if not model or not purchase_no:
                skipped += 1
                continue
            create_laser_batches(
                db,
                {
                    "customer_id": customer_id,
                    "customer_name": customer_name,
                    "laser_date": date_raw,
                    "model_code": model,
                    "purchase_no": purchase_no,
                    "order_qty": qty,
                    "seq_range": seq_raw,
                    "source": "excel",
                },
                created_by=created_by,
            )
            created += 1
        except Exception as e:
            errors.append(f"第{i}行: {e}")
            if len(errors) >= 30:
                break
    return {
        "sheet": ws.title,
        "headers": headers,
        "created_rows": created,
        "skipped": skipped,
        "errors": errors,
    }


def boards_for_purchase(
    db: Session,
    purchase_no: str,
    *,
    customer_id: str = "",
    keyword: str = "",
    result: str = "",
    side: str = "",
    model_code: str = "",
    line_key: str = "",
    batch_pur_qty: float | None = None,
    include_items: bool = True,
    limit: int = 5000,
) -> dict[str, Any]:
    """按采购单返回 SMT-AOI 合计 + 条码明细。

    与 ICT 一致：条码打印/挂单后 AOI.customer_id 常为 barcode_print，
    而订单行是 ems:A139，列表计数又不按客户过滤——此处**不按 customer_id
    过滤**，只按 purchase_no 圈定，避免「有数量无明细」。

    side=T|B 时按面别过滤合计与明细（AOI-T / AOI-B 列点进）。
    model_code 有值时按料号过滤，避免一单多机型混在明细里。
    line_key / batch_pur_qty：同料多行按打印区间锁本行，与进度列一致。
    """
    pn = (purchase_no or "").strip()
    _ = customer_id  # 保留参数兼容前端，故意不用作过滤
    from aoi_match_service import models_compatible, normalize_loose
    from aoi_sync import format_aoi_defect_summary
    from aoi_yield_export import (
        format_aoi_defect_items,
        format_aoi_defect_pairs,
        format_aoi_defect_phenomena,
    )
    from device_board_archive import (
        _purchase_family_keys,
        purchase_board_stats,
        resolve_line_laser_batch_ids,
    )
    from mrs_shopfloor_service import aoi_final_judgment
    from sqlalchemy import func, or_

    def aoi_final_of(row: Any) -> str | None:
        v = aoi_final_judgment(row)
        return v or None

    side_f = (side or "").strip().upper()
    if side_f not in ("T", "B"):
        side_f = ""
    model_f = (model_code or "").strip()
    lk = (line_key or "").strip()
    batch_ids = None
    if lk or (batch_pur_qty is not None and float(batch_pur_qty) > 1e-9):
        try:
            batch_ids = resolve_line_laser_batch_ids(
                db,
                purchase_no=pn,
                model_code=model_f,
                line_key=lk,
                batch_pur_qty=batch_pur_qty,
            )
        except Exception:
            batch_ids = None

    fam = list(_purchase_family_keys(pn) or [pn])
    pn_filter = or_(
        AoiBoardResult.purchase_no.in_(fam),
        AoiBoardResult.purchase_no.like(f"{pn}-%"),
    )
    base = db.query(AoiBoardResult)
    if batch_ids is not None:
        if not batch_ids:
            # 同料多行本行无打印区间：不展示其它行机台数
            base = base.filter(AoiBoardResult.id < 0)
        else:
            base = base.filter(AoiBoardResult.laser_batch_id.in_(batch_ids))
    else:
        base = base.filter(pn_filter)
    if model_f:
        model_norm = normalize_loose(model_f)
        cand_q = db.query(AoiBoardResult.model_code).filter(
            AoiBoardResult.model_code.isnot(None),
            AoiBoardResult.model_code != "",
        )
        if batch_ids:
            cand_q = cand_q.filter(AoiBoardResult.laser_batch_id.in_(batch_ids))
        else:
            cand_q = cand_q.filter(pn_filter)
        cand_models = {
            (r[0] or "").strip()
            for r in cand_q.distinct().all()
            if (r[0] or "").strip()
        }
        matched = [
            m
            for m in cand_models
            if models_compatible(model_f, m) or normalize_loose(m) == model_norm
        ]
        if matched:
            base = base.filter(AoiBoardResult.model_code.in_(matched))
        else:
            base = base.filter(AoiBoardResult.model_code == model_f)
    # 与 classify_aoi_tb_side 一致：明确 B → B；其余（空/乱码/历史）→ T
    _b_side = or_(
        AoiBoardResult.side.in_(
            ("B", "B面", "BOT", "BOTTOM", "Bot", "Bottom", "bot", "bottom")
        ),
        AoiBoardResult.side.ilike("B%"),
        AoiBoardResult.side.contains("底"),
    )
    if side_f == "T":
        base = base.filter(
            or_(
                AoiBoardResult.side.is_(None),
                AoiBoardResult.side == "",
                ~_b_side,
            )
        )
    elif side_f == "B":
        base = base.filter(_b_side)

    # 列表 AOI-T/B 会把「机台该面没有、但工序人工扫了 smt_t/smt_b」的板补进数量；
    # 明细若不并入，就会出现「有数量无明细」（本单 T=197 全是人工扫码）。
    from models import ProcessScanRecord
    from process_scan_service import _count_station_key

    side_station = "smt_t" if side_f == "T" else ("smt_b" if side_f == "B" else "")
    machine_side_codes = {
        (r.barcode or "").strip().upper()
        for r in base.with_entities(AoiBoardResult.barcode).all()
        if (r.barcode or "").strip()
    }
    scan_extras: list[ProcessScanRecord] = []
    if side_station and not (batch_ids is not None and not batch_ids):
        seen_scan: set[str] = set()
        scan_q = db.query(ProcessScanRecord)
        if batch_ids is not None:
            scan_q = scan_q.filter(ProcessScanRecord.laser_batch_id.in_(batch_ids))
        else:
            scan_q = scan_q.filter(
                or_(
                    ProcessScanRecord.purchase_no.in_(fam),
                    ProcessScanRecord.purchase_no.like(f"{pn}-%"),
                )
            )
        for s in scan_q.order_by(
            ProcessScanRecord.scanned_at.desc(), ProcessScanRecord.id.desc()
        ).all():
            if _count_station_key(s.station or "") != side_station:
                continue
            if model_f:
                sm = (s.model_code or "").strip()
                if sm and not (
                    models_compatible(model_f, sm) or normalize_loose(sm) == normalize_loose(model_f)
                ):
                    continue
                if not sm:
                    continue
            code = (s.barcode or "").strip().upper()
            if not code or code in machine_side_codes or code in seen_scan:
                continue
            seen_scan.add(code)
            scan_extras.append(s)

    def _scan_result_bucket(s: ProcessScanRecord) -> str:
        """人工过站无判定时按 PASS 计，与列表补差数量对齐。"""
        for v in (
            getattr(s, "final_result", None),
            getattr(s, "manual_result", None),
            getattr(s, "ori_result", None),
        ):
            u = (v or "").strip().upper()
            if u in ("FAIL", "FALL", "NG"):
                return "FAIL"
            if u == "PASS":
                return "PASS"
        return "PASS"

    if side_f:
        result_u0 = func.upper(AoiBoardResult.result)
        total_n = int(base.count() or 0) + len(scan_extras)
        pass_n = int(base.filter(result_u0 == "PASS").count() or 0)
        fail_n = int(base.filter(result_u0.in_(("FAIL", "FALL", "NG"))).count() or 0)
        for s in scan_extras:
            if _scan_result_bucket(s) == "FAIL":
                fail_n += 1
            else:
                pass_n += 1
    else:
        stats = purchase_board_stats(db, pn, kind="aoi", customer_id="")
        total_n = stats["total"]
        pass_n = stats["pass_count"]
        fail_n = stats["fail_count"]

    # 明细仍以热表为主；归档通过合计已计入 total/pass/fail（无面别过滤时）
    result_u = func.upper(AoiBoardResult.result)

    items: list[dict] = []
    items_truncated = False
    result_filter = (result or "").strip().upper()
    kw = (keyword or "").strip()
    # include_items=True 时直接返回编码明细（生产进度点 AOI 数字要看板码）
    if include_items:
        q = base
        if kw:
            q = q.filter(AoiBoardResult.barcode.like(f"%{kw}%"))
        if result_filter in ("FAIL", "FALL", "NG"):
            q = q.filter(result_u.in_(("FAIL", "FALL", "NG")))
        elif result_filter == "PASS":
            q = q.filter(result_u == "PASS")
        elif result_filter and result_filter != "ALL":
            q = q.filter(result_u == result_filter)
        item_total = q.count()
        rows = q.order_by(AoiBoardResult.tested_at.desc(), AoiBoardResult.id.desc()).limit(limit).all()
        items_truncated = item_total > limit
        items = []
        for r in rows:
            remark = (getattr(r, "aoi_remark", None) or "").strip()
            defect_summary = (getattr(r, "defect_summary", None) or "").strip() or (
                format_aoi_defect_summary(remark) or None
            )
            defect_detail = (getattr(r, "defect_detail", None) or "").strip() or (
                remark or None
            )
            # 不良现象：优先用机台原码/明细解中文（U5_4→反向）
            raw_for_ph = (defect_detail or remark or defect_summary or "").strip()
            defect_phenomenon = format_aoi_defect_phenomena(raw_for_ph) or None
            defect_pairs = format_aoi_defect_pairs(raw_for_ph) or None
            defect_items = format_aoi_defect_items(raw_for_ph)
            items.append(
                {
                    "barcode": r.barcode,
                    "main_pcb_seq": getattr(r, "main_pcb_seq", None),
                    "prod_no": getattr(r, "prod_no", None) or r.purchase_no,
                    "model_code": r.model_code,
                    "program_name": getattr(r, "program_name", None),
                    "laser_date": r.laser_date,
                    "seq": r.seq,
                    "side": r.side,
                    "result": ("FAIL" if (r.result or "").upper() == "FALL" else r.result),
                    "ori_result": getattr(r, "ori_result", None),
                    "manual_result": getattr(r, "manual_result", None),
                    "final_result": aoi_final_of(r),
                    "machine": r.machine,
                    "site_no": getattr(r, "site_no", None),
                    "operator_no": getattr(r, "operator_no", None),
                    "operator_name": getattr(r, "operator_name", None),
                    "line_name": r.line_name,
                    "part_sn": getattr(r, "part_sn", None),
                    "track_name": getattr(r, "track_name", None),
                    "company_no": getattr(r, "company_no", None),
                    "point_qty": getattr(r, "point_qty", None),
                    "bad_point_qty": getattr(r, "bad_point_qty", None),
                    "begin_time": getattr(r, "begin_time", None),
                    "end_time": getattr(r, "end_time", None),
                    "created_datetime": getattr(r, "created_datetime", None),
                    "aoi_remark": getattr(r, "aoi_remark", None),
                    "defect_summary": defect_summary,
                    "defect_detail": defect_detail,
                    "defect_phenomenon": defect_phenomenon,
                    "defect_pairs": defect_pairs,
                    "defect_items": defect_items,
                    "tested_at": r.tested_at.isoformat() if r.tested_at else None,
                    "source_file": r.source_file,
                    "source_kind": "machine",
                }
            )
        # 补入列表已计入、机台该面没有的工序人工扫码
        if side_station and len(items) < limit:
            kw_u = kw.upper()
            for s in scan_extras:
                if len(items) >= limit:
                    items_truncated = True
                    break
                code = (s.barcode or "").strip()
                if kw and kw_u not in code.upper():
                    continue
                bucket = _scan_result_bucket(s)
                if result_filter in ("FAIL", "FALL", "NG") and bucket != "FAIL":
                    continue
                if result_filter == "PASS" and bucket != "PASS":
                    continue
                if result_filter and result_filter not in ("ALL", "PASS", "FAIL", "FALL", "NG"):
                    continue
                items.append(
                    {
                        "barcode": code,
                        "main_pcb_seq": None,
                        "prod_no": s.purchase_no,
                        "model_code": s.model_code,
                        "program_name": None,
                        "laser_date": None,
                        "seq": None,
                        "side": "T面" if side_f == "T" else ("B面" if side_f == "B" else None),
                        "result": bucket,
                        "ori_result": getattr(s, "ori_result", None),
                        "manual_result": getattr(s, "manual_result", None),
                        "final_result": getattr(s, "final_result", None) or bucket,
                        "machine": None,
                        "site_no": None,
                        "operator_no": None,
                        "operator_name": getattr(s, "operator", None),
                        "line_name": None,
                        "part_sn": None,
                        "track_name": None,
                        "company_no": None,
                        "point_qty": None,
                        "bad_point_qty": None,
                        "begin_time": None,
                        "end_time": None,
                        "created_datetime": None,
                        "aoi_remark": "工序人工扫码（列表 AOI 补差）",
                        "defect_summary": None,
                        "defect_detail": None,
                        "defect_phenomenon": None,
                        "defect_pairs": None,
                        "defect_items": [],
                        "tested_at": s.scanned_at.isoformat() if s.scanned_at else None,
                        "source_file": f"process_scan:{s.station}",
                        "source_kind": "process_scan",
                    }
                )

    batches = (
        db.query(LaserBatch)
        .filter(LaserBatch.purchase_no == pn)
        .order_by(LaserBatch.laser_date.desc())
        .all()
    )
    return {
        "purchase_no": pn,
        "total": total_n,
        "pass_count": pass_n,
        "fail_count": fail_n,
        "unknown_count": max(0, total_n - pass_n - fail_n),
        "items_limit": limit,
        "items_truncated": items_truncated,
        "result_filter": result_filter or "",
        "laser_batches": [
            {
                "id": b.id,
                "laser_date": b.laser_date,
                "model_code": b.model_code,
                "seq_from": b.seq_from,
                "seq_to": b.seq_to,
                "order_qty": b.order_qty,
            }
            for b in batches
        ],
        "items": items,
    }


def resolve_packing_line_by_laser(db, barcode: str = "", selected_line_key: str = "", **_kwargs):
    """按镭雕/贴码登记匹配包装订单行（权威：订单号 + 料号，可选数量）。

    返回 (SrmOrder|None, LaserBatch|None, err|None)。
    无登记时不拦截（None, None, None），沿用操作员选中的行。
    有料号时绝不能回退到同 PO 下其它料号行（否则会串料）。
    """
    from models import SrmOrder

    batch = find_laser_batch_for_barcode(db, barcode or "")
    if not batch:
        return None, None, None
    pn = (getattr(batch, "purchase_no", None) or "").strip()
    model = (getattr(batch, "model_code", None) or "").strip()
    if not pn:
        return None, batch, None
    # 打印桥接：按料号纠正到真实子单（父单无此料号时）
    try:
        from aoi_match_service import refine_purchase_with_model

        pn = refine_purchase_with_model(db, pn, model) or pn
    except Exception:
        pass
    q = db.query(SrmOrder).filter(SrmOrder.purchase_no == pn)
    if model:
        rows = q.filter(SrmOrder.product_goods_no == model).all()
        if not rows:
            return (
                None,
                batch,
                f"打印/镭雕登记为订单 {pn} 料号 {model}，系统无对应订单行，不能挂到其他料号",
            )
    else:
        rows = q.all()
    if not rows:
        return None, batch, f"镭雕登记订单 {pn} 在系统中不存在"
    # 多行同料号时，优先数量与打印批次一致的行
    print_qty = _kwargs.get("print_qty")
    if print_qty is None:
        try:
            sf = int(getattr(batch, "seq_from", 0) or 0)
            st = int(getattr(batch, "seq_to", 0) or 0)
            if st >= sf > 0:
                print_qty = st - sf + 1
        except Exception:
            print_qty = None
    if print_qty and len(rows) > 1:
        pq = int(round(float(print_qty)))
        qty_hits = [
            r
            for r in rows
            if int(round(float(r.batch_pur_qty or r.output_qty or 0))) == pq
        ]
        if qty_hits:
            rows = qty_hits
    selected = (selected_line_key or "").strip()
    if selected:
        for r in rows:
            if (r.line_key or "") == selected:
                return r, batch, None
        hit = rows[0]
        qty_s = int(round(float(hit.batch_pur_qty or hit.output_qty or 0))) or "—"
        return (
            None,
            batch,
            f"该板码打印/镭雕登记为订单 {pn} 料号 {model or '—'}（数量 {qty_s}），"
            f"与当前选中行不一致，请换单后再扫",
        )
    return rows[0], batch, None


def filter_orders_by_laser_register(db, orders, *, preserve_keyword: str = ""):
    """开发补齐：无额外过滤，原样返回。"""
    _ = (db, preserve_keyword)
    return list(orders or [])
