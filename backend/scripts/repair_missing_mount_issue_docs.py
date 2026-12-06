"""全库补建缺失的 SMT/DIP（及允许的组装）发料计划草稿。

此前按大工序门控会跳过 SMT（路线从后焊起的半成品等），导致只剩 DIP 发料单。
用法（backend 目录）:
  .venv/Scripts/python.exe scripts/repair_missing_mount_issue_docs.py
  .venv/Scripts/python.exe scripts/repair_missing_mount_issue_docs.py --commit
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from database import SessionLocal
from engineering_service import load_placement_index
from material_mount_service import load_mount_overrides
from models import BomLine, BomModel, ProdMaterialDoc, ProductionOrder
from mount_classification import classify_lines_mount
from production_service import (
    _allowed_issue_mount_groups_for_mo,
    create_material_doc,
    effective_pick_mount_group,
)


def _bom_mounts(db, bom_id: int) -> set[str]:
    bom = db.query(BomModel).filter(BomModel.id == int(bom_id)).first()
    if not bom:
        return set()
    lines = (
        db.query(BomLine)
        .filter(BomLine.bom_model_id == bom.id, BomLine.is_active.is_(True))
        .all()
    )
    if not lines:
        return set()
    _, mounts = classify_lines_mount(
        lines,
        placement_index=load_placement_index(db, bom),
        profile_override=getattr(bom, "mount_profile_override", None),
        master_overrides=load_mount_overrides(db, internal_code=bom.internal_code or ""),
        internal_code=bom.internal_code or "",
    )
    out: set[str] = set()
    for mt in mounts:
        k = (mt.get("mount_type") or "").strip().upper()
        if k in ("SMT", "DIP", "ASSY"):
            out.add(k)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--commit", action="store_true", help="写入库；默认只预览")
    args = ap.parse_args()

    db = SessionLocal()
    created: list[tuple[str, str, str, int]] = []
    skipped: list[tuple[str, str, str]] = []
    try:
        mos = (
            db.query(ProductionOrder)
            .filter(~ProductionOrder.status.in_(("void", "closed", "draft")))
            .order_by(ProductionOrder.id.asc())
            .all()
        )
        for mo in mos:
            if not mo.bom_model_id:
                continue
            need = _bom_mounts(db, int(mo.bom_model_id))
            allowed = _allowed_issue_mount_groups_for_mo(db, mo) or set()
            need &= allowed & {"SMT", "DIP", "ASSY"}
            if not need:
                continue
            docs = (
                db.query(ProdMaterialDoc)
                .filter(
                    ProdMaterialDoc.mo_id == mo.id,
                    ProdMaterialDoc.kind.in_(("issue", "supplement")),
                    ProdMaterialDoc.status != "void",
                )
                .all()
            )
            have = {effective_pick_mount_group(d) for d in docs}
            for mg in sorted(need - have):
                try:
                    doc = create_material_doc(
                        db,
                        mo_id=int(mo.id),
                        kind="issue",
                        from_bom=True,
                        mount_group=mg,
                        user="repair-mount-issue",
                        remark=f"补建{mg}发料计划",
                    )
                    from models import ProdMaterialLine

                    lines_n = (
                        db.query(ProdMaterialLine)
                        .filter(ProdMaterialLine.doc_id == doc.id)
                        .count()
                    )
                    created.append((mo.mo_no or "", mg, doc.doc_no or "", lines_n))
                    have.add(mg)
                    if not args.commit:
                        db.rollback()
                        db.expire_all()
                except Exception as e:
                    db.rollback()
                    skipped.append((mo.mo_no or "", mg, str(e)[:120]))

        if args.commit:
            db.commit()
        else:
            db.rollback()

        print(f"open_mos={len(mos)} created={len(created)} skipped={len(skipped)} commit={args.commit}")
        for row in created:
            print("CREATED", row[0], row[1], row[2], f"lines={row[3]}")
        for row in skipped[:30]:
            print("SKIP", row[0], row[1], row[2])
        if len(skipped) > 30:
            print(f"... skip more {len(skipped) - 30}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
