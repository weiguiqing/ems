"""自查：同一成品编码仅保留一条启用 BOM，其余停用。

保留规则（同编码多条启用时）：
1. 已被销售行/加工单/SRM/计划引用的优先
2. 否则比版本号（purchase_no / remark 里的 Vxx）
3. 半成品/SMT/PCBA 父件：电子料明细（PCB/阻容）优于组装件明细（成品板/钣金）
4. 明细行数更多、同步更晚、id 更大

用法：
  python scripts/audit_bom_one_per_model_code.py           # 仅报告
  python scripts/audit_bom_one_per_model_code.py --apply   # 停用多余
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import func, text
from sqlalchemy.orm import Session

from database import SessionLocal
from models import BomLine, BomModel

_VER_EXPLICIT = re.compile(r"(?:^|[-_/\s])(V\d+(?:\.\d+){0,3})(?:$|[-_/\s(（])", re.I)
_VER_LETTER = re.compile(r"(?:^|[-_/])(([A-Z])(\d{1,3}))(?:$|[-_/\s(（.])", re.I)
_VER_C_REV = re.compile(r"(?:^|[-_/])(\d+C(?:-\d+)?)(?:$|[-_/\s(（])", re.I)
_BOARD_PARENT = ("半成品", "PCBA", "SMT", "DIP", "制成板", "电路板", "单板", "成品板")
_ELEC_CHILD = ("PCB", "电阻", "电容", "电感", "晶振", "IC", "芯片", "二极管", "三极管", "MOS")
_ASSY_CHILD = ("成品板", "结构钣金", "钣金", "底壳", "组装", "整机", "铜排", "环氧板")


def _usage_map(db: Session) -> Counter:
    usage: Counter = Counter()
    for sql in (
        "select bom_model_id, count(*) from erp_sales_order_lines where bom_model_id is not null group by 1",
        "select bom_model_id, count(*) from production_orders where bom_model_id is not null group by 1",
        "select bom_model_id, count(*) from srm_orders where bom_model_id is not null group by 1",
        "select bom_model_id, count(*) from production_plan_lines where bom_model_id is not null group by 1",
    ):
        for bid, n in db.execute(text(sql)):
            if bid:
                usage[int(bid)] += int(n or 0)
    return usage


def _version_tuple(bom: BomModel) -> tuple:
    """从 BOM 编号后缀/备注解析版本；避免把成品编码里的数字当版本。"""
    code = (bom.model_code or "").strip()
    pn = (bom.purchase_no or "").strip() or (bom.folder_name or "").strip()
    # 优先：BOM编号去掉成品编码后的后缀
    suffix = pn
    if code and pn.startswith(code):
        suffix = pn[len(code) :].lstrip("-_/")
    rem = (bom.remark or "").replace("version=", " ").replace("Version=", " ")
    blob = f"{suffix} {rem} {bom.model_spec or ''}"

    m = _VER_EXPLICIT.search(f"-{suffix}") or _VER_EXPLICIT.search(blob)
    if m:
        raw = m.group(1).upper().lstrip("V")
        parts = []
        for p in raw.split("."):
            try:
                parts.append(int(p))
            except ValueError:
                parts.append(0)
        return (4, tuple(parts))  # V 系列最高优先按数值比

    m = _VER_LETTER.search(f"-{suffix}") or _VER_LETTER.search(blob)
    if m:
        letter, num = m.group(2).upper(), int(m.group(3) or 0)
        return (3, (ord(letter), num))

    m = _VER_C_REV.search(f"-{suffix}") or _VER_C_REV.search(blob)
    if m:
        nums = [int(x) for x in re.findall(r"\d+", m.group(1))]
        return (2, tuple(nums))

    # 后缀整段兜底（如 组装、旧料号）
    if suffix:
        return (1, (suffix.upper(),))
    return (0, ())


def _content_score(db: Session, bom: BomModel) -> int:
    """半成品父件：电子料明细加分，组装件明细减分。"""
    name = f"{bom.model_name or ''} {bom.model_spec or ''}"
    parent_board = any(k.upper() in name.upper() or k in name for k in _BOARD_PARENT)
    if not parent_board:
        return 0
    lines = (
        db.query(BomLine.material_name, BomLine.remark)
        .filter(BomLine.bom_model_id == bom.id)
        .limit(40)
        .all()
    )
    elec = assy = 0
    for nm, rem in lines:
        blob = f"{nm or ''} {rem or ''}"
        if any(k in blob for k in _ELEC_CHILD):
            elec += 1
        if any(k in blob for k in _ASSY_CHILD):
            assy += 1
    if elec >= 3 and assy <= 1:
        return 50
    if assy >= 3 and elec <= 1:
        return -50
    return elec - assy


def _keep_score(db: Session, bom: BomModel, usage: Counter) -> tuple:
    ver_kind, ver_parts = _version_tuple(bom)
    return (
        usage.get(bom.id, 0),
        _content_score(db, bom),
        0 if (bom.line_count or 0) <= 1 else 1,
        ver_kind,
        ver_parts,
        int(bom.line_count or 0),
        bom.synced_at or datetime.min,
        bom.id,
    )


def audit_and_fix(db: Session, *, apply: bool) -> dict:
    usage = _usage_map(db)
    groups = (
        db.query(BomModel.model_code)
        .filter(BomModel.is_active.is_(True), BomModel.model_code != "")
        .group_by(BomModel.model_code)
        .having(func.count(BomModel.id) > 1)
        .all()
    )
    report_rows: list[dict] = []
    deactivate_ids: list[int] = []
    keep_ids: list[int] = []

    for (code,) in groups:
        boms = (
            db.query(BomModel)
            .filter(BomModel.is_active.is_(True), BomModel.model_code == code)
            .all()
        )
        if len(boms) <= 1:
            continue
        ranked = sorted(boms, key=lambda b: _keep_score(db, b, usage), reverse=True)
        keep = ranked[0]
        losers = ranked[1:]
        keep_ids.append(keep.id)
        row = {
            "model_code": code,
            "keep_id": keep.id,
            "keep_bom_no": keep.purchase_no,
            "keep_lines": keep.line_count,
            "keep_usage": usage.get(keep.id, 0),
            "keep_reason_score": list(_keep_score(db, keep, usage)[:6]),
            "deactivate": [
                {
                    "id": x.id,
                    "bom_no": x.purchase_no,
                    "lines": x.line_count,
                    "usage": usage.get(x.id, 0),
                }
                for x in losers
            ],
        }
        report_rows.append(row)
        for x in losers:
            deactivate_ids.append(x.id)
            if apply:
                x.is_active = False
                x.updated_at = datetime.utcnow()
                if not (x.remark or "").startswith("dup_off:"):
                    note = f"dup_off:{keep.id}:{keep.purchase_no or keep.model_code}"
                    x.remark = ((x.remark or "") + f" | {note}")[:256]

    if apply and deactivate_ids:
        db.commit()
    elif apply:
        db.rollback()

    summary = {
        "ok": True,
        "apply": apply,
        "dup_groups": len(report_rows),
        "keep": len(keep_ids),
        "deactivate": len(deactivate_ids),
        "at": datetime.now().isoformat(timespec="seconds"),
        "rows": report_rows,
    }
    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="停用多余启用 BOM")
    ap.add_argument(
        "--out",
        default="",
        help="报告 JSON 路径（默认 data/bom_one_per_code_audit.json）",
    )
    args = ap.parse_args()
    out = Path(args.out) if args.out else ROOT / "data" / "bom_one_per_code_audit.json"
    out.parent.mkdir(parents=True, exist_ok=True)

    db = SessionLocal()
    try:
        summary = audit_and_fix(db, apply=bool(args.apply))
    finally:
        db.close()

    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(
        json.dumps(
            {
                "ok": summary["ok"],
                "apply": summary["apply"],
                "dup_groups": summary["dup_groups"],
                "keep": summary["keep"],
                "deactivate": summary["deactivate"],
                "report": str(out),
            },
            ensure_ascii=False,
        )
    )
    # 抽查目标料号
    hit = [r for r in summary["rows"] if r["model_code"] == "40001-00100"]
    if hit:
        print("check_40001-00100", json.dumps(hit[0], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
