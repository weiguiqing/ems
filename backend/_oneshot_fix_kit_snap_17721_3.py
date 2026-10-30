"""一次性：拆单后齐套锁快照里的 so_id/so_no 仍指向旧单，导致明细被前端滤空。"""
from __future__ import annotations

import json

from sqlalchemy import text

from database import SessionLocal

OLD_SO_ID = 3
NEW_SO_ID = 5
OLD_NO = "100CGDD26091517721"
NEW_NO = "100CGDD26091517721-3"


def main() -> None:
    db = SessionLocal()
    try:
        rows = list(
            db.execute(
                text(
                    "SELECT id, lock_no, so_id, so_no, kit_shortage_count, kit_snapshot_json "
                    "FROM so_material_locks WHERE so_id=:sid ORDER BY id"
                ),
                {"sid": NEW_SO_ID},
            ).mappings()
        )
        if not rows:
            raise SystemExit(f"no locks on so_id={NEW_SO_ID}")
        for row in rows:
            raw = (row.get("kit_snapshot_json") or "").strip()
            if not raw:
                print(f"lock {row['lock_no']}: no snapshot")
                continue
            snap = json.loads(raw)
            if not isinstance(snap, dict):
                print(f"lock {row['lock_no']}: bad snap")
                continue
            n_fix = 0
            for it in snap.get("items") or []:
                if not isinstance(it, dict):
                    continue
                if int(it.get("so_id") or 0) == OLD_SO_ID:
                    it["so_id"] = NEW_SO_ID
                    n_fix += 1
                if (it.get("so_no") or "") == OLD_NO:
                    it["so_no"] = NEW_NO
                    n_fix += 1
            # 顶层若有 so 字段一并改
            if int(snap.get("so_id") or 0) == OLD_SO_ID:
                snap["so_id"] = NEW_SO_ID
                n_fix += 1
            if (snap.get("so_no") or "") == OLD_NO:
                snap["so_no"] = NEW_NO
                n_fix += 1
            db.execute(
                text(
                    "UPDATE so_material_locks SET kit_snapshot_json=:j, so_no=:nno WHERE id=:id"
                ),
                {"j": json.dumps(snap, ensure_ascii=False), "nno": NEW_NO, "id": row["id"]},
            )
            items = snap.get("items") or []
            print(
                f"lock {row['lock_no']}: patched fields={n_fix}, "
                f"items={len(items)}, shortage_hdr={row['kit_shortage_count']}"
            )
            # 抽样 so_id
            sids = sorted({int(it.get("so_id") or 0) for it in items if isinstance(it, dict)})
            print(f"  item so_ids now={sids}")
        db.commit()
        print("OK")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
