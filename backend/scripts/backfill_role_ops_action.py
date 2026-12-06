# -*- coding: utf-8 -*-
"""一次性：OrgRole 矩阵有写动作但无 ops 的，补上「操作列」。不碰 8892。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from database import SessionLocal
from models import OrgRole
from module_perm_service import (
    backfill_ops_action,
    filter_auth_matrix,
    parse_perm_blob,
    serialize_perm_matrix,
)


def main() -> int:
    db = SessionLocal()
    changed = 0
    try:
        rows = db.query(OrgRole).order_by(OrgRole.id.asc()).all()
        for row in rows:
            raw = row.page_keys
            if not (raw or "").strip():
                continue
            matrix = filter_auth_matrix(parse_perm_blob(raw))
            if not matrix:
                continue
            nxt = {k: backfill_ops_action(list(v or [])) for k, v in matrix.items()}
            before = serialize_perm_matrix(matrix)
            after = serialize_perm_matrix(nxt)
            if before == after:
                continue
            row.page_keys = after
            changed += 1
            print(f"UPDATE {row.code} id={row.id}")
        db.commit()
        print(f"DONE changed={changed} total={len(rows)}")
        return 0
    except Exception as e:
        db.rollback()
        print(f"FAIL {e}")
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
