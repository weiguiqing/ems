# -*- coding: utf-8 -*-
"""测试：操作列权限——只读角色无 ops；有写动作角色回填后有 ops；前端接线存在。"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from database import SessionLocal
from models import OrgRole, User
from module_perm_service import effective_actions, parse_perm_blob


def _ok(n: str, d: str = "") -> None:
    print(f"PASS {n}" + (f" | {d}" if d else ""))


def _fail(n: str, d: str) -> None:
    print(f"FAIL {n}: {d}")


def main() -> int:
    fails = 0
    db = SessionLocal()
    try:
        # 生产班长：维修管理仅查看 → 无操作列
        role = db.query(OrgRole).filter(OrgRole.code == "smtlineleader").first()
        if not role:
            _fail("find_smtlineleader", "missing role")
            fails += 1
        else:
            m = parse_perm_blob(role.page_keys)
            acts = m.get("qc-repair") or []
            if "view" in acts and "ops" not in acts:
                _ok("班长_qc-repair_无ops", str(acts))
            else:
                _fail("班长_qc-repair_无ops", str(acts))
                fails += 1
            user = (
                db.query(User)
                .filter(User.role == "smtlineleader", User.is_active.is_(True))
                .order_by(User.id.asc())
                .first()
            )
            if user:
                eff, _ = effective_actions(user, db)
                eacts = eff.get("qc-repair") or []
                if "ops" not in eacts:
                    _ok("班长_effective_无ops", f"user={user.username}")
                else:
                    _fail("班长_effective_无ops", str(eacts))
                    fails += 1

        # 品质：维修管理应有 ops（回填或全权）
        q = db.query(OrgRole).filter(OrgRole.code == "quality").first()
        if q:
            acts = (parse_perm_blob(q.page_keys).get("qc-repair") or [])
            if "ops" in acts:
                _ok("品质_qc-repair_有ops", str(acts))
            else:
                _fail("品质_qc-repair_有ops", str(acts))
                fails += 1

        # MRS 含操作列
        from module_perm_service import MRS_ACTIONS, ALL_ACTIONS

        if ("ops", "操作列") in MRS_ACTIONS and "ops" in ALL_ACTIONS:
            _ok("MRS_含操作列")
        else:
            _fail("MRS_含操作列", str(MRS_ACTIONS))
            fails += 1
    finally:
        db.close()

    # 前端：维修管理页有 canOps 门闩
    repairs = (REPO / "frontend" / "src" / "views" / "quality" / "QualityRepairsView.vue").read_text(
        encoding="utf-8"
    )
    if 'v-if="canOps"' in repairs and "usePagePerms('qc-repair')" in repairs:
        _ok("前端_维修管理_canOps")
    else:
        _fail("前端_维修管理_canOps", "missing gate")
        fails += 1

    perms = (REPO / "frontend" / "src" / "perms.ts").read_text(encoding="utf-8")
    if "key: 'ops'" in perms and "操作列" in perms:
        _ok("前端_MRS_操作列")
    else:
        _fail("前端_MRS_操作列", "missing")
        fails += 1

    # 抽样：操作列接线覆盖率
    vue_files = list((REPO / "frontend" / "src").rglob("*.vue"))
    with_ops_label = [p for p in vue_files if 'label="操作"' in p.read_text(encoding="utf-8", errors="ignore")]
    gated = 0
    ungated = []
    for p in with_ops_label:
        t = p.read_text(encoding="utf-8", errors="ignore")
        # 每个 label=操作 的开标签应带 canOps
        tags = re.findall(r"<el-table-column\b[^>]*\blabel=\"操作\"[^>]*>", t, flags=re.S)
        bad = [x for x in tags if "canOps" not in x]
        if not bad:
            gated += 1
        else:
            ungated.append(str(p.relative_to(REPO / "frontend" / "src")))
    if not ungated:
        _ok("操作列_全接线", f"files={gated}")
    else:
        _fail("操作列_全接线", f"ungated={ungated[:8]}")
        fails += 1

    print("---")
    if fails:
        print(f"RESULT FAIL count={fails}")
        return 1
    print("RESULT PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
