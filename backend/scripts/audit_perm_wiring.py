# -*- coding: utf-8 -*-
"""扫描前端未接权限的危险模式（只读审计）。含 views + planning/org 等关键组件。"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FRONTEND_SRC = ROOT / "frontend" / "src"
VIEWS = FRONTEND_SRC / "views"
COMPONENTS = FRONTEND_SRC / "components"

sys.path.insert(0, str(ROOT / "backend"))

SHOW_ADD_HARD = re.compile(r"(?<!:)show-add\b")
USE_PERMS = re.compile(r"usePagePerms|usePerms|can\(")
DANGER_BTN = re.compile(
    r"<el-button[^>]{0,240}>(\s*新增|\s*新建|\s*删除|\s*反审|\s*审核|\s*下达|\s*运算|\s*解锁|\s*排线|\s*锁料|\s*撤回)",
    re.I,
)

# 组件目录中必须扫权限的路径
COMPONENT_GLOBS = (
    "planning/**/*.vue",
    "org/**/*.vue",
    "orders/**/*.vue",
)


def iter_targets() -> list[Path]:
    out: list[Path] = []
    if VIEWS.exists():
        out.extend(sorted(VIEWS.rglob("*.vue")))
    for g in COMPONENT_GLOBS:
        out.extend(sorted(COMPONENTS.glob(g)))
    # unique
    seen: set[Path] = set()
    uniq: list[Path] = []
    for p in out:
        rp = p.resolve()
        if rp in seen:
            continue
        seen.add(rp)
        uniq.append(p)
    return uniq


def rel_of(p: Path) -> str:
    try:
        return str(p.relative_to(FRONTEND_SRC)).replace("\\", "/")
    except ValueError:
        return str(p)


def main() -> None:
    hard_add: list[str] = []
    no_perm_danger: list[str] = []
    with_perm = 0
    total = 0
    skip_names = {"ProcessStationView.vue"}
    for p in iter_targets():
        if p.name in skip_names:
            continue
        total += 1
        text = p.read_text(encoding="utf-8", errors="ignore")
        rel = rel_of(p)
        has_perm = bool(USE_PERMS.search(text))
        if has_perm:
            with_perm += 1
        if SHOW_ADD_HARD.search(text) and ":show-add" not in text:
            hard_add.append(rel)
        if DANGER_BTN.search(text) and not has_perm:
            no_perm_danger.append(rel)

    # registry presence
    try:
        from page_action_registry import PAGE_ACTION_REGISTRY, registry_hints

        reg_pages = sorted(PAGE_ACTION_REGISTRY.keys())
        print(f"registry_pages={len(reg_pages)}")
        for k in ("plan-pmc-pool", "plan-pmc-schedule"):
            hints = registry_hints(k)
            print("registry_hint[%s]=%s" % (k, ";".join(hints)))
    except Exception as e:
        print(f"registry_error={e}")

    print(f"files={total} with_usePerms_or_can={with_perm}")
    print(f"hardcoded_show-add={len(hard_add)}")
    for x in hard_add:
        print("ADD", x)
    print(f"danger_btn_without_perm_helper={len(no_perm_danger)}")
    for x in no_perm_danger:
        print("BTN", x)


if __name__ == "__main__":
    main()
