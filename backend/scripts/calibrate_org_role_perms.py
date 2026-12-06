"""一次性：把过宽 OrgRole 校准为 ROLE_DEFAULT_PAGES（鉴权去别名后）。"""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from database import SessionLocal  # noqa: E402
from org_service import calibrate_org_roles_to_defaults  # noqa: E402


def main() -> None:
    db = SessionLocal()
    try:
        changed = calibrate_org_roles_to_defaults(db)
        db.commit()
        if not changed:
            print("OK: no OrgRole pages needed calibration")
            return
        print(f"OK: calibrated {len(changed)} role(s)")
        for row in changed:
            print(
                f"  - {row['code']}/{row['name']}: "
                f"{row['before_count']} -> {row['after_count']} "
                f"removed={row['removed'][:12]}{'...' if len(row['removed']) > 12 else ''}"
            )
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
