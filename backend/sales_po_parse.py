"""销售订单 PDF 识别预填：委托加工合同（WWJGD）等版式，仅解析不落库。"""
from __future__ import annotations

import logging
import re
from typing import Any, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

_CONTRACT_NO = re.compile(r"\b(WWJGD-\d{8}-\d+)\b", re.I)
_CONTRACT_SPLIT = re.compile(r"(WWJGD-\d{8}-)\s*\n\s*(\d+)", re.I)
_PARTY_A = re.compile(
    r"甲方\s*(?:\(\s*来料[^）)]*\)\s*)?[：:]\s*([^\n]{4,80}?(?:公司|厂|有限|集团))",
    re.I,
)
_TAX_RATE = re.compile(r"含\s*(\d{1,2})\s*%\s*增|增值税\s*(\d{1,2})\s*%|税率\s*[：:]?\s*(\d{1,2})\s*%")
_SIGN_DATE = re.compile(r"(?:签约日期|签订日期|日期)\s*[：:]?\s*(\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2})")
_ISO_DATE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
_MAT_CODE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._/-]{2,64}$")


def _extract_po_text(filename: str, data: bytes) -> tuple[str, str]:
    """优先 PDF 文本；过短再 OCR。返回 (text, source)。"""
    from material_control_parse import (
        _extract_pdf_text,
        _normalize_text,
        _ocr_image,
        _render_pdf_images,
        _load_image,
    )

    name = (filename or "").lower()
    is_pdf = name.endswith(".pdf") or (data[:5] == b"%PDF-")
    if is_pdf:
        raw = _extract_pdf_text(data)
        chars = len(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", raw or ""))
        if chars >= 80:
            return _normalize_text(raw), "pdf_text"
        ocr_parts: list[str] = []
        try:
            for img in _render_pdf_images(data, max_pages=3):
                ocr_parts.append(_ocr_image(img))
        except Exception as exc:  # noqa: BLE001
            logger.exception("PO PDF OCR 失败: %s", exc)
        merged = _normalize_text(((raw or "") + "\n" + "\n".join(ocr_parts)).strip())
        return merged, "mixed" if (raw or "").strip() else "ocr"

    img = _load_image(data)
    from material_control_parse import _normalize_text as norm

    return norm(_ocr_image(img)), "ocr"


def _norm_date(raw: str) -> str:
    s = (raw or "").strip()
    s = s.replace("年", "-").replace("月", "-").replace("日", "").replace("/", "-").replace(".", "-")
    m = re.match(r"(20\d{2})-(\d{1,2})-(\d{1,2})", s)
    if not m:
        return ""
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"


def _contract_no(text: str) -> str:
    t = _CONTRACT_SPLIT.sub(r"\1\2", text or "")
    m = _CONTRACT_NO.search(t)
    return (m.group(1) if m else "").upper()


def _party_a_name(text: str) -> str:
    m = _PARTY_A.search(text or "")
    if not m:
        return ""
    name = re.sub(r"\s+", "", m.group(1).strip())
    # 去掉尾部噪声
    name = re.split(r"[联地签合]", name, 1)[0].strip()
    return name


def _tax_rate(text: str) -> float:
    m = _TAX_RATE.search(text or "")
    if not m:
        return 0.0
    for g in m.groups():
        if g:
            try:
                return float(g)
            except ValueError:
                continue
    return 0.0


def _doc_date(text: str) -> str:
    m = _SIGN_DATE.search(text or "")
    if m:
        d = _norm_date(m.group(1))
        if d:
            return d
    # 页末常单独一行日期在「签约日期」附近
    near = re.search(r"(\d{4}-\d{2}-\d{2})\s*\n\s*签约日期", text or "")
    if near:
        return near.group(1)
    dates = _ISO_DATE.findall(text or "")
    return dates[-1] if dates else ""


def _parse_detail_rows(text: str) -> list[dict[str, Any]]:
    """解析明细：序号 / 料号 / 品名(可多行) / 数量 / 含税单价 / 合计金额。"""
    t = text or ""
    start = re.search(r"系统委托加工单号\s*\n", t)
    end = re.search(r"\n合计\b", t)
    if start and end and end.start() > start.end():
        chunk = t[start.end() : end.start()]
    else:
        # 兜底：料号表头后到合计
        start2 = re.search(r"\n料号\s*\n", t)
        if not start2 or not end:
            return []
        chunk = t[start2.end() : end.start()]

    raw_lines = [ln.strip() for ln in chunk.splitlines() if ln.strip()]
    # 丢掉残留表头
    while raw_lines and raw_lines[0] in ("序号", "料号", "品名", "数量", "含税单价", "合计金额", "（元）", "工序", "系统委托加工单号"):
        raw_lines.pop(0)

    rows: list[dict[str, Any]] = []
    i = 0
    while i < len(raw_lines):
        if not re.fullmatch(r"\d{1,4}", raw_lines[i]):
            i += 1
            continue
        i += 1  # skip 序号
        if i >= len(raw_lines) or not _MAT_CODE.match(raw_lines[i]):
            continue
        code = raw_lines[i]
        i += 1
        name_parts: list[str] = []
        while i < len(raw_lines):
            if (
                i + 2 < len(raw_lines)
                and re.fullmatch(r"\d+(?:\.\d+)?", raw_lines[i])
                and re.fullmatch(r"\d+\.\d{1,4}", raw_lines[i + 1])
                and re.fullmatch(r"\d+(?:\.\d{1,2})?", raw_lines[i + 2])
            ):
                break
            # 合同号碎片勿当品名
            if _CONTRACT_NO.search(raw_lines[i]) or re.fullmatch(r"WWJGD-\d{8}-", raw_lines[i], re.I):
                break
            name_parts.append(raw_lines[i])
            i += 1
        if i + 2 >= len(raw_lines):
            break
        try:
            qty = float(raw_lines[i])
            price = float(raw_lines[i + 1])
            amount = float(raw_lines[i + 2])
        except ValueError:
            i += 1
            continue
        i += 3
        # 跳过行尾合同号碎片
        while i < len(raw_lines):
            tok = raw_lines[i]
            if re.fullmatch(r"\d{1,4}", tok):
                break
            if _CONTRACT_NO.search(tok) or re.match(r"^WWJGD-", tok, re.I) or re.fullmatch(r"\d{4,6}", tok):
                i += 1
                continue
            break
        name = "".join(name_parts).strip()
        rows.append(
            {
                "material_code": code,
                "material_name": name,
                "qty": qty,
                "unit_price": price,
                "amount": amount,
            }
        )
    return rows


def _resolve_customer(db: Session, name: str) -> tuple[str, str, Optional[int], list[str]]:
    from models import ErpCustomer

    warnings: list[str] = []
    key = (name or "").strip()
    if not key:
        return "", "", None, ["未识别到甲方客户名称"]

    exact = (
        db.query(ErpCustomer)
        .filter(ErpCustomer.is_active.is_(True), ErpCustomer.name == key)
        .order_by(ErpCustomer.id.asc())
        .first()
    )
    if exact:
        return (exact.code or "", exact.name or key, exact.id, warnings)

    # 去空白后再精确
    compact = re.sub(r"\s+", "", key)
    rows = (
        db.query(ErpCustomer)
        .filter(ErpCustomer.is_active.is_(True))
        .order_by(ErpCustomer.id.asc())
        .limit(500)
        .all()
    )
    for c in rows:
        if re.sub(r"\s+", "", c.name or "") == compact:
            return (c.code or "", c.name or key, c.id, warnings)

    # 模糊：名称包含 / 被包含
    fuzzy: list[Any] = []
    for c in rows:
        cn = (c.name or "").strip()
        if not cn:
            continue
        if key in cn or cn in key or compact in re.sub(r"\s+", "", cn):
            fuzzy.append(c)
    if len(fuzzy) == 1:
        c = fuzzy[0]
        return (c.code or "", c.name or key, c.id, warnings)
    if len(fuzzy) > 1:
        warnings.append(f"客户名称匹配到多家，请手工确认：{key}")
        return "", key, None, warnings

    warnings.append(f"客户档案未找到：{key}，请手工选客户")
    return "", key, None, warnings


def parse_sales_po_file(db: Session, filename: str, data: bytes) -> dict[str, Any]:
    """识别委托加工合同 PDF/图片 → 预填字段（不落库）。"""
    if not data:
        raise ValueError("空文件")
    text, source = _extract_po_text(filename, data)
    if not (text or "").strip():
        raise ValueError("未能从文件提取文字，请确认 PDF 可复制或图片清晰")

    warnings: list[str] = []
    contract = _contract_no(text)
    party = _party_a_name(text)
    tax = _tax_rate(text)
    doc_date = _doc_date(text)
    lines = _parse_detail_rows(text)

    if not contract:
        warnings.append("未识别到合同号（如 WWJGD-…）")
    if not lines:
        warnings.append("未识别到明细行，请核对 PDF 版式或手工录入")

    cust_code, cust_name, cust_id, cw = _resolve_customer(db, party)
    warnings.extend(cw)

    fields: dict[str, Any] = {
        "so_no": contract,
        "external_po_no": contract,
        "customer_name": cust_name or party,
        "customer_code": cust_code,
        "customer_id": cust_id,
        "doc_date": doc_date,
        "tax_rate": tax,
        "tax_method": "应税内含" if tax > 0 else "",
        "remark": f"来自PDF合同 {contract}".strip() if contract else "",
        "lines": lines,
    }
    preview = (text or "")[:2000]
    return {
        "fields": fields,
        "warnings": warnings,
        "raw_text_preview": preview,
        "source": source,
    }
