"""全库：加工单缺 BOM 从销售/计划回填；已下达有 BOM 无发料单的补开草稿。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from database import SessionLocal
from models import ProdMaterialDoc, ProductionOrder
from production_service import create_bom_issue_docs_by_mount, ensure_mo_bom_bound


def main() -> int:
    db = SessionLocal()
    filled = 0
    issue_created = 0
    issue_skip = 0
    try:
        mos = (
            db.query(ProductionOrder)
            .filter(~ProductionOrder.status.in_(("void",)))
            .order_by(ProductionOrder.id.asc())
            .all()
        )
        for mo in mos:
            before = mo.bom_model_id
            ensure_mo_bom_bound(db, mo)
            if not before and mo.bom_model_id:
                filled += 1
                print(f"[BOM] {mo.mo_no} <- bom_model_id={mo.bom_model_id} so={mo.source_so_no} mat={mo.material_code}")

        db.flush()

        active = [
            m
            for m in mos
            if (m.status or "") in ("released", "issuing", "in_process", "qa") and m.bom_model_id
        ]
        for mo in active:
            has = (
                db.query(ProdMaterialDoc.id)
                .filter(
                    ProdMaterialDoc.mo_id == mo.id,
                    ProdMaterialDoc.kind.in_(("issue", "supplement")),
                    ProdMaterialDoc.status != "void",
                )
                .first()
            )
            if has:
                continue
            try:
                docs = create_bom_issue_docs_by_mount(
                    db,
                    mo_id=int(mo.id),
                    user="repair-mo-bom",
                    remark="缺发料单自动补开",
                )
                if docs:
                    issue_created += len(docs)
                    print(
                        f"[ISSUE] {mo.mo_no} +{len(docs)} "
                        f"{','.join(d.doc_no for d in docs)}"
                    )
                else:
                    issue_skip += 1
            except ValueError as e:
                issue_skip += 1
                print(f"[SKIP] {mo.mo_no}: {e}")

        db.commit()
        print(f"done filled_bom={filled} issue_docs={issue_created} skip={issue_skip}")
        return 0
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
