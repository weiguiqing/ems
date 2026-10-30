"""BOM 类型推断：单板 board / 组装 assembly。"""
from __future__ import annotations

from typing import Any, Iterable, Optional

from sqlalchemy.orm import Session


def infer_bom_kind(
    *,
    model_name: str = "",
    model_spec: str = "",
    remark: str = "",
    bom_version: str = "",
    catalog_name: str = "",
    goods_type_name: str = "",
    line_hints: Optional[Iterable[str]] = None,
) -> str:
    """
    返回 board | assembly。
    规则优先看名称/版本/类别里的「组装/整机」；半成品/PCBA/电路板等偏单板。
    """
    name = (model_name or "").strip()
    spec = (model_spec or "").strip()
    rem = (remark or "").strip()
    ver = (bom_version or "").strip()
    if not ver and "version=" in rem.lower():
        for part in rem.replace("Version=", "version=").split("version=", 1)[1:]:
            ver = part.strip().split()[0] if part.strip() else ""
            break
    cat = f"{catalog_name or ''} {goods_type_name or ''}".strip()
    blob = f"{name} {spec} {rem} {ver} {cat}"
    name_u = name.upper()

    # 包装/治具等不按组装
    if any(k in name for k in ("包装", "纸箱", "治具", "钢网", "夹具")) and "组装" not in name:
        return "board"

    # 明确组装
    if any(k in blob for k in ("成品组装", "整机组装", "整机测试", "整机装配")):
        return "assembly"
    if "整机" in name or "整机" in cat:
        return "assembly"
    if ver.startswith("组装") or ver in ("成品组装", "整机"):
        return "assembly"
    if ("组装" in cat) or ("整机" in cat):
        return "assembly"
    if "组装" in name and "半成品" not in name and "PCBA" not in name_u:
        return "assembly"
    if "组装" in rem and "半成品" not in name and "PCBA" not in name_u:
        return "assembly"

    # 明细含 PCBA 子件、父件像成品 → 组装
    hints = [str(x or "") for x in (line_hints or [])]
    parent_board = any(
        k in name_u or k in name
        for k in ("PCBA", "半成品", "单板", "电路板", "贴片", "制成板", "成品板")
    )
    parent_finished = any(k in name for k in ("成品", "整机", "逆变器", "组装", "电源", "模块机"))
    child_pcba = any("PCBA" in h.upper() for h in hints)
    if child_pcba and parent_finished and not parent_board:
        return "assembly"

    return "board"


def classify_bom_row_fields(head: dict[str, Any], model: dict[str, Any] | None = None) -> str:
    """从库管王 BOM 头/明细接口字段推断。"""
    m = model or {}
    details = m.get("infoBomDetail") or []
    hints: list[str] = []
    if isinstance(details, list):
        for ln in details[:80]:
            hints.append(
                f"{ln.get('materialGoodsSerial') or ''} {ln.get('materialGoodsName') or ''} "
                f"{ln.get('materialGoodsCatalogName') or ''}"
            )
    return infer_bom_kind(
        model_name=str(m.get("goodsName") or head.get("goodsName") or ""),
        model_spec=str(m.get("specValue") or head.get("specValue") or ""),
        remark=str(head.get("notes") or m.get("notes") or f"version={head.get('bomVersion') or ''}"),
        bom_version=str(head.get("bomVersion") or m.get("bomVersion") or ""),
        catalog_name=str(
            head.get("catalogName")
            or head.get("goodsCatalogName")
            or m.get("catalogName")
            or m.get("goodsCatalogName")
            or ""
        ),
        goods_type_name=str(head.get("goodsTypeName") or m.get("goodsTypeName") or ""),
        line_hints=hints,
    )


def backfill_bom_kinds(db: Session, *, force: bool = False) -> dict[str, int]:
    """按现有名称/备注/明细回填 bom_kind。默认只改空值或 board（历史默认同步值）。"""
    from models import BomLine, BomModel

    q = db.query(BomModel)
    if not force:
        q = q.filter((BomModel.bom_kind.is_(None)) | (BomModel.bom_kind == "") | (BomModel.bom_kind == "board"))
    scanned = updated_assembly = kept_board = 0
    for bom in q.yield_per(400):
        scanned += 1
        lines = (
            db.query(BomLine.material_code, BomLine.material_name)
            .filter(BomLine.bom_model_id == bom.id)
            .limit(80)
            .all()
        )
        hints = [f"{c or ''} {n or ''}" for c, n in lines]
        kind = infer_bom_kind(
            model_name=bom.model_name or "",
            model_spec=bom.model_spec or "",
            remark=bom.remark or "",
            line_hints=hints,
        )
        if (bom.bom_kind or "board") != kind:
            bom.bom_kind = kind
            if kind == "assembly":
                updated_assembly += 1
        elif kind == "board":
            kept_board += 1
        if scanned % 500 == 0:
            db.flush()
    db.flush()
    return {
        "scanned": scanned,
        "marked_assembly": updated_assembly,
        "board_or_unchanged": kept_board,
    }
