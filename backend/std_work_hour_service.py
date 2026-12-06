"""工程标准工时：共享产能表同步 + CRUD + PMC 标产/人数查询。"""
from __future__ import annotations

import json
import logging
import re
import shutil
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Optional

from openpyxl import Workbook, load_workbook
from sqlalchemy import or_
from sqlalchemy.orm import Session

from engineering_service import normalize_code
from models import EngStdWorkHour

logger = logging.getLogger(__name__)

DEFAULT_SHARE_ROOT = r"\\192.168.0.10\nas2-工程SOP\工程SOP\5、标准工时"
_BACKEND_ROOT = Path(__file__).resolve().parent
_UPLOAD_ROOT = _BACKEND_ROOT / "static" / "uploads" / "std-hours"
# 超过此大小只同步数值，图片走手工导入（避免 GB 级 xlsx 拖垮 API）
_IMAGE_SYNC_MAX_BYTES = 80 * 1024 * 1024

_SKIP_NAME_RE = re.compile(
    r"(模板|登记表|汇总|焊屏|测时明细|条码|SOP|二次点胶|二次三防)",
    re.I,
)
_CUST_RE = re.compile(r"(A\d{2,4})", re.I)

_HEADER_MAP = {
    "机型": "model_name",
    "插件人数": "plugin_heads",
    "qc": "qc_heads",
    "过炉人数": "oven_heads",
    "工时": "std_seconds",
    "后焊人数": "post_solder_heads",
    "每小时产能": "upc_per_hour",
    "总人数": "total_heads",
    "线体": "line_body",
    "波峰焊锡膏用量/g": "solder_paste_g",
    "波峰焊锡膏用量": "solder_paste_g",
}


def _share_root() -> Path:
    import os

    raw = (os.environ.get("EMS_STD_WORK_HOUR_SHARE") or DEFAULT_SHARE_ROOT).strip()
    return Path(raw)


def _num(v: Any) -> Optional[float]:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "")
    if not s or s in {"/", "-", "无", "—", "–"}:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _str(v: Any) -> str:
    if v is None:
        return ""
    s = str(v).strip()
    if s in {"/", "-", "无", "None"}:
        return ""
    return s


def _customer_from_filename(name: str) -> str:
    m = _CUST_RE.search(name or "")
    return (m.group(1) if m else "").upper()


def _model_key(model_name: str) -> str:
    raw = (model_name or "").strip()
    if not raw:
        return ""
    # 取编码优先段（空格/下划线/破折号前）
    head = re.split(r"[\s_]+", raw, maxsplit=1)[0].strip()
    return normalize_code(head) or normalize_code(raw)


def row_to_dict(row: EngStdWorkHour) -> dict[str, Any]:
    return {
        "id": row.id,
        "customer_code": row.customer_code or "",
        "model_name": row.model_name or "",
        "model_key": row.model_key or "",
        "plugin_heads": row.plugin_heads,
        "qc_heads": row.qc_heads,
        "oven_heads": row.oven_heads,
        "std_seconds": row.std_seconds,
        "post_solder_heads": row.post_solder_heads,
        "upc_per_hour": row.upc_per_hour,
        "total_heads": row.total_heads,
        "line_body": row.line_body or "",
        "solder_paste_g": row.solder_paste_g,
        "img_t_path": row.img_t_path or "",
        "img_b_path": row.img_b_path or "",
        "img_t_name": row.img_t_name or "",
        "img_b_name": row.img_b_name or "",
        "img_t_url": f"/static/{row.img_t_path}" if row.img_t_path else "",
        "img_b_url": f"/static/{row.img_b_path}" if row.img_b_path else "",
        "source_file": row.source_file or "",
        "source_mtime": row.source_mtime,
        "source_row": row.source_row or 0,
        "remark": row.remark or "",
        "synced_at": row.synced_at.isoformat() if row.synced_at else None,
        "updated_by": row.updated_by or "",
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def list_std_work_hours(
    db: Session,
    *,
    q: str = "",
    customer_code: str = "",
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    page = max(1, int(page or 1))
    page_size = min(200, max(1, int(page_size or 50)))
    query = db.query(EngStdWorkHour)
    cust = (customer_code or "").strip().upper()
    if cust:
        query = query.filter(EngStdWorkHour.customer_code == cust)
    kw = (q or "").strip()
    if kw:
        like = f"%{kw}%"
        query = query.filter(
            or_(
                EngStdWorkHour.model_name.ilike(like),
                EngStdWorkHour.model_key.ilike(like),
                EngStdWorkHour.customer_code.ilike(like),
                EngStdWorkHour.line_body.ilike(like),
                EngStdWorkHour.source_file.ilike(like),
            )
        )
    total = query.count()
    rows = (
        query.order_by(
            EngStdWorkHour.customer_code.asc(),
            EngStdWorkHour.model_key.asc(),
            EngStdWorkHour.id.asc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return {"total": total, "page": page, "page_size": page_size, "items": [row_to_dict(r) for r in rows]}


def get_std_work_hour(db: Session, row_id: int) -> Optional[dict[str, Any]]:
    row = db.query(EngStdWorkHour).filter(EngStdWorkHour.id == int(row_id)).first()
    return row_to_dict(row) if row else None


def upsert_manual(
    db: Session,
    *,
    payload: dict[str, Any],
    operator: str = "",
) -> dict[str, Any]:
    rid = int(payload.get("id") or 0)
    customer = (payload.get("customer_code") or "").strip().upper()
    model_name = (payload.get("model_name") or "").strip()
    if not customer or not model_name:
        raise ValueError("客户代码与机型必填")
    key = _model_key(model_name)
    row: Optional[EngStdWorkHour] = None
    if rid:
        row = db.query(EngStdWorkHour).filter(EngStdWorkHour.id == rid).first()
        if not row:
            raise ValueError("记录不存在")
    else:
        row = EngStdWorkHour(
            customer_code=customer,
            model_name=model_name,
            model_key=key,
            source_file=(payload.get("source_file") or "manual").strip() or "manual",
        )
        db.add(row)
    row.customer_code = customer
    row.model_name = model_name
    row.model_key = key
    for f in (
        "plugin_heads",
        "qc_heads",
        "oven_heads",
        "std_seconds",
        "post_solder_heads",
        "upc_per_hour",
        "total_heads",
        "solder_paste_g",
    ):
        if f in payload:
            setattr(row, f, _num(payload.get(f)))
    if "line_body" in payload:
        row.line_body = _str(payload.get("line_body"))
    if "remark" in payload:
        row.remark = _str(payload.get("remark"))[:512]
    row.updated_by = (operator or "").strip()[:64]
    row.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(row)
    return row_to_dict(row)


def delete_std_work_hour(db: Session, row_id: int) -> None:
    row = db.query(EngStdWorkHour).filter(EngStdWorkHour.id == int(row_id)).first()
    if not row:
        raise ValueError("记录不存在")
    for rel in (row.img_t_path, row.img_b_path):
        if not rel:
            continue
        p = _BACKEND_ROOT / "static" / rel.replace("\\", "/").lstrip("/")
        # uploads/std-hours/... stored without leading static/
        if not p.is_file():
            p = _BACKEND_ROOT / "static" / "uploads" / "std-hours" / Path(rel).name
        try:
            if p.is_file() and "std-hours" in str(p).replace("\\", "/"):
                p.unlink(missing_ok=True)
        except Exception:
            pass
    db.delete(row)
    db.commit()


def save_image(
    db: Session,
    *,
    row_id: int,
    side: str,
    filename: str,
    data: bytes,
    operator: str = "",
) -> dict[str, Any]:
    side = (side or "").strip().lower()
    if side not in ("t", "b"):
        raise ValueError("side 须为 t 或 b")
    row = db.query(EngStdWorkHour).filter(EngStdWorkHour.id == int(row_id)).first()
    if not row:
        raise ValueError("记录不存在")
    if not data:
        raise ValueError("空文件")
    ext = Path(filename or "img.png").suffix.lower() or ".png"
    if ext not in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}:
        ext = ".png"
    folder = _UPLOAD_ROOT / (row.customer_code or "X") / (row.model_key or f"id{row.id}")
    folder.mkdir(parents=True, exist_ok=True)
    stored = f"{side}{ext}"
    path = folder / stored
    path.write_bytes(data)
    rel = f"uploads/std-hours/{row.customer_code or 'X'}/{row.model_key or f'id{row.id}'}/{stored}"
    if side == "t":
        row.img_t_path = rel
        row.img_t_name = (filename or stored)[:256]
    else:
        row.img_b_path = rel
        row.img_b_name = (filename or stored)[:256]
    row.updated_by = (operator or "").strip()[:64]
    row.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(row)
    return row_to_dict(row)


def export_std_work_hours_xlsx(
    db: Session,
    *,
    q: str = "",
    customer_code: str = "",
) -> bytes:
    data = list_std_work_hours(db, q=q, customer_code=customer_code, page=1, page_size=200)
    # 导出最多翻页拉全量
    items = list(data["items"])
    total = int(data["total"] or 0)
    page = 2
    while len(items) < total and page <= 50:
        more = list_std_work_hours(db, q=q, customer_code=customer_code, page=page, page_size=200)
        items.extend(more["items"])
        page += 1
    wb = Workbook()
    ws = wb.active
    ws.title = "标准工时"
    headers = [
        "客户代码",
        "机型",
        "机型键",
        "插件人数",
        "QC",
        "过炉人数",
        "工时",
        "后焊人数",
        "每小时产能",
        "总人数",
        "线体",
        "锡膏g",
        "来源文件",
        "备注",
        "T面图",
        "B面图",
    ]
    ws.append(headers)
    for r in items:
        ws.append(
            [
                r.get("customer_code"),
                r.get("model_name"),
                r.get("model_key"),
                r.get("plugin_heads"),
                r.get("qc_heads"),
                r.get("oven_heads"),
                r.get("std_seconds"),
                r.get("post_solder_heads"),
                r.get("upc_per_hour"),
                r.get("total_heads"),
                r.get("line_body"),
                r.get("solder_paste_g"),
                r.get("source_file"),
                r.get("remark"),
                r.get("img_t_path"),
                r.get("img_b_path"),
            ]
        )
    bio = BytesIO()
    wb.save(bio)
    return bio.getvalue()


def lookup_for_pmc(
    db: Session,
    *,
    material_code: str,
    customer_code: str = "",
) -> dict[str, Any]:
    """PMC 排线：按机型/料号查标产(upc)与人数。"""
    code = normalize_code(material_code)
    cust = (customer_code or "").strip().upper()
    empty = {
        "material_code": code,
        "customer_code": cust,
        "upc_per_hour": None,
        "total_heads": None,
        "std_seconds": None,
        "line_body": "",
        "model_name": "",
        "source": "",
        "id": None,
    }
    if not code:
        return empty

    q = db.query(EngStdWorkHour).filter(
        or_(
            EngStdWorkHour.model_key == code,
            EngStdWorkHour.model_key.ilike(f"{code}%"),
            EngStdWorkHour.model_name.ilike(f"%{code}%"),
        )
    )
    rows = q.order_by(EngStdWorkHour.updated_at.desc()).limit(80).all()
    if not rows:
        return empty
    hit: Optional[EngStdWorkHour] = None
    if cust:
        for r in rows:
            if (r.customer_code or "").upper() == cust:
                hit = r
                break
    if hit is None:
        # 精确 model_key 优先
        for r in rows:
            if (r.model_key or "") == code:
                hit = r
                break
    if hit is None:
        hit = rows[0]
    return {
        "material_code": code,
        "customer_code": hit.customer_code or "",
        "upc_per_hour": hit.upc_per_hour,
        "total_heads": hit.total_heads,
        "std_seconds": hit.std_seconds,
        "line_body": hit.line_body or "",
        "model_name": hit.model_name or "",
        "source": "eng_std_work_hour",
        "id": hit.id,
    }


def _map_header_row(cells: list[Any]) -> dict[str, int]:
    out: dict[str, int] = {}
    for i, c in enumerate(cells):
        label = _str(c).lower().replace(" ", "")
        if not label:
            continue
        for k, field in _HEADER_MAP.items():
            if k.lower().replace(" ", "") == label or label.startswith(k.lower()):
                out[field] = i
                break
    return out


def _parse_bom_sheet_rows(path: Path) -> tuple[list[dict[str, Any]], list[tuple[int, str, Any]]]:
    """返回 (数据行, 图片候选[(excel_row0based, side, image_obj)])。"""
    rows_out: list[dict[str, Any]] = []
    images: list[tuple[int, str, Any]] = []
    size = path.stat().st_size
    # 数值：read_only
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb["BOM"] if "BOM" in wb.sheetnames else wb[wb.sheetnames[0]]
        header_map: dict[str, int] = {}
        for i, row in enumerate(ws.iter_rows(values_only=True), start=1):
            cells = list(row or ())
            if i <= 3 and "model_name" not in header_map:
                hm = _map_header_row(cells)
                if "model_name" in hm:
                    header_map = hm
                    continue
            if not header_map:
                continue
            mi = header_map.get("model_name")
            if mi is None or mi >= len(cells):
                continue
            model_name = _str(cells[mi])
            if not model_name:
                continue
            item: dict[str, Any] = {"model_name": model_name, "source_row": i}
            for field, idx in header_map.items():
                if field == "model_name":
                    continue
                val = cells[idx] if idx < len(cells) else None
                if field == "line_body":
                    item[field] = _str(val)
                else:
                    item[field] = _num(val)
            rows_out.append(item)
    finally:
        wb.close()

    if size <= _IMAGE_SYNC_MAX_BYTES and rows_out:
        try:
            wb2 = load_workbook(path, read_only=False, data_only=False)
            ws2 = wb2["BOM"] if "BOM" in wb2.sheetnames else wb2[wb2.sheetnames[0]]
            # 找 T/B 列
            header_cells = [c.value for c in next(ws2.iter_rows(min_row=2, max_row=2))]
            t_col = b_col = None
            for idx, v in enumerate(header_cells):
                lab = _str(v)
                if "T面" in lab:
                    t_col = idx
                if "B面" in lab:
                    b_col = idx
            for img in list(getattr(ws2, "_images", []) or []):
                try:
                    anchor = img.anchor
                    fr = anchor._from
                    r = int(fr.row)  # 0-based
                    c = int(fr.col)
                except Exception:
                    continue
                side = ""
                if t_col is not None and c == t_col:
                    side = "t"
                elif b_col is not None and c == b_col:
                    side = "b"
                elif t_col is not None and b_col is not None:
                    side = "t" if abs(c - t_col) <= abs(c - b_col) else "b"
                else:
                    side = "t"
                images.append((r + 1, side, img))  # 1-based excel row
            wb2.close()
        except Exception:
            logger.exception("extract images fail %s", path.name)
    return rows_out, images


def _store_openpyxl_image(img: Any, dest: Path) -> bool:
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        data = getattr(img, "_data", None)
        raw = data() if callable(data) else None
        if not raw and hasattr(img, "ref"):
            return False
        if not raw:
            # fallback path
            p = getattr(img, "path", None)
            if p and Path(p).is_file():
                shutil.copyfile(p, dest)
                return True
            return False
        dest.write_bytes(raw)
        return True
    except Exception:
        logger.exception("save image fail %s", dest)
        return False


def _upsert_parsed_row(
    db: Session,
    *,
    customer: str,
    source_file: str,
    mtime: float,
    item: dict[str, Any],
    operator: str,
) -> EngStdWorkHour:
    model_name = item["model_name"]
    key = _model_key(model_name)
    row = (
        db.query(EngStdWorkHour)
        .filter(
            EngStdWorkHour.customer_code == customer,
            EngStdWorkHour.model_key == key,
            EngStdWorkHour.source_file == source_file,
        )
        .first()
    )
    if not row:
        # 同客户同机型键手工行可被共享覆盖绑定
        row = (
            db.query(EngStdWorkHour)
            .filter(
                EngStdWorkHour.customer_code == customer,
                EngStdWorkHour.model_key == key,
            )
            .order_by(EngStdWorkHour.id.asc())
            .first()
        )
    if not row:
        row = EngStdWorkHour(customer_code=customer, model_key=key, model_name=model_name)
        db.add(row)
    row.customer_code = customer
    row.model_name = model_name
    row.model_key = key
    row.plugin_heads = item.get("plugin_heads")
    row.qc_heads = item.get("qc_heads")
    row.oven_heads = item.get("oven_heads")
    row.std_seconds = item.get("std_seconds")
    row.post_solder_heads = item.get("post_solder_heads")
    row.upc_per_hour = item.get("upc_per_hour")
    row.total_heads = item.get("total_heads")
    row.line_body = item.get("line_body") or ""
    row.solder_paste_g = item.get("solder_paste_g")
    row.source_file = source_file
    row.source_mtime = mtime
    row.source_row = int(item.get("source_row") or 0)
    row.synced_at = datetime.utcnow()
    row.updated_by = (operator or "share-sync")[:64]
    row.updated_at = datetime.utcnow()
    return row


def sync_from_share(
    db: Session,
    *,
    force_all: bool = False,
    only_customers: str = "",
    operator: str = "",
) -> dict[str, Any]:
    root = _share_root()
    if not root.is_dir():
        raise ValueError(f"共享目录不可用：{root}")
    allow = {
        x.strip().upper()
        for x in (only_customers or "").replace("，", ",").split(",")
        if x.strip()
    }
    # 「(新)」产能表后处理：同客户同机型以新表数值为准，旧大表其余机型仍保留
    files = sorted(
        root.glob("*.xlsx"),
        key=lambda p: (1 if "(新)" in p.name or "（新）" in p.name else 0, p.name.lower()),
    )
    stats = {
        "root": str(root),
        "files_seen": 0,
        "files_ok": 0,
        "files_skip": 0,
        "rows_upserted": 0,
        "images_saved": 0,
        "errors": [],
    }
    for fp in files:
        name = fp.name
        if name.startswith("~$"):
            continue
        if _SKIP_NAME_RE.search(name) and "产能表" not in name:
            stats["files_skip"] += 1
            continue
        if "产能表" not in name and "产能板" not in name:
            stats["files_skip"] += 1
            continue
        cust = _customer_from_filename(name)
        if not cust:
            stats["files_skip"] += 1
            continue
        if allow and cust not in allow:
            continue
        stats["files_seen"] += 1
        try:
            mtime = fp.stat().st_mtime
            if not force_all:
                existed = (
                    db.query(EngStdWorkHour)
                    .filter(
                        EngStdWorkHour.customer_code == cust,
                        EngStdWorkHour.source_file == name,
                        EngStdWorkHour.source_mtime == mtime,
                    )
                    .first()
                )
                if existed:
                    stats["files_skip"] += 1
                    continue
            parsed, images = _parse_bom_sheet_rows(fp)
            row_by_excel: dict[int, EngStdWorkHour] = {}
            for item in parsed:
                row = _upsert_parsed_row(
                    db,
                    customer=cust,
                    source_file=name,
                    mtime=mtime,
                    item=item,
                    operator=operator,
                )
                db.flush()
                row_by_excel[int(item.get("source_row") or 0)] = row
                stats["rows_upserted"] += 1
            for excel_row, side, img in images:
                row = row_by_excel.get(excel_row)
                if not row:
                    # 邻近行容错
                    row = row_by_excel.get(excel_row + 1) or row_by_excel.get(excel_row - 1)
                if not row:
                    continue
                folder = _UPLOAD_ROOT / cust / (row.model_key or f"id{row.id}")
                dest = folder / f"{side}.png"
                if _store_openpyxl_image(img, dest):
                    rel = f"uploads/std-hours/{cust}/{row.model_key or f'id{row.id}'}/{side}.png"
                    if side == "t":
                        row.img_t_path = rel
                        row.img_t_name = f"{side}.png"
                    else:
                        row.img_b_path = rel
                        row.img_b_name = f"{side}.png"
                    stats["images_saved"] += 1
            db.commit()
            stats["files_ok"] += 1
        except Exception as exc:
            db.rollback()
            logger.exception("sync std hour file fail %s", name)
            stats["errors"].append(f"{name}: {exc}")
    return stats
