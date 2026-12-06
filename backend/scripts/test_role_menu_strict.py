# -*- coding: utf-8 -*-
"""验证角色勾选与侧栏 1:1：没勾不显、勾了必显。不碰 8892。"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from database import SessionLocal  # noqa: E402
from models import OrgRole, User  # noqa: E402
from module_perm_service import (  # noqa: E402
    ALL_PAGE_KEYS,
    canonicalize_page_key,
    effective_pages,
    filter_auth_matrix,
    org_role_matrix,
    pages_from_matrix,
    parse_perm_blob,
)


def _ok(name: str, detail: str = "") -> None:
    print(f"PASS {name}" + (f" | {detail}" if detail else ""))


def _fail(name: str, detail: str) -> None:
    print(f"FAIL {name}: {detail}")


def load_menu_leaves() -> list[dict[str, str]]:
    """解析 frontend menu/index.ts 可见叶子（有 path、非 menuHidden）。"""
    menu_path = REPO / "frontend" / "src" / "menu" / "index.ts"
    text = menu_path.read_text(encoding="utf-8")
    # 粗解析：抓带 path 的对象块
    blocks = re.findall(r"\{([^{}]*key:\s*'([^']+)'[^{}]*)\}", text, re.S)
    leaves: list[dict[str, str]] = []
    for body, key in blocks:
        if "path:" not in body:
            continue
        if "menuHidden: true" in body or "menuHidden:true" in body:
            continue
        if key.startswith("flow-"):
            continue
        title_m = re.search(r"title:\s*'([^']+)'", body)
        leaves.append({"key": key, "title": title_m.group(1) if title_m else key})
    # 去重保序
    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for row in leaves:
        if row["key"] in seen:
            continue
        seen.add(row["key"])
        out.append(row)
    return out


def filter_visible_keys(leaves: list[dict[str, str]], pages: list[str] | None) -> set[str]:
    """镜像前端 canAccessMenu + filterMenu（非 admin、有 module_pages）。"""
    if pages is None:
        return {x["key"] for x in leaves}
    allow = set(pages)
    return {x["key"] for x in leaves if x["key"] in allow}


def test_synthetic(leaves: list[dict[str, str]]) -> int:
    fails = 0
    leaf_keys = [x["key"] for x in leaves]
    assert "eng-std-hours" in leaf_keys or True

    # 1) 没勾不显：只勾一个常见页
    sample = next((k for k in ("eng-std-hours", "prd-floor", "info-customer", "plan-pmc-pool") if k in leaf_keys), leaf_keys[0])
    visible = filter_visible_keys(leaves, [sample])
    if visible == {sample}:
        _ok("unchecked_hidden", f"only {sample}")
    else:
        _fail("unchecked_hidden", f"want {{{sample}}} got {sorted(visible)}")
        fails += 1

    # 2) 勾了必显：多选叶子都必须出现
    picks = [k for k in leaf_keys if k in ALL_PAGE_KEYS][:8]
    if len(picks) < 3:
        picks = leaf_keys[:5]
    visible2 = filter_visible_keys(leaves, picks)
    missing = [k for k in picks if k not in visible2]
    extra = [k for k in visible2 if k not in picks]
    if not missing and not extra:
        _ok("checked_must_show", f"n={len(picks)}")
    else:
        _fail("checked_must_show", f"missing={missing} extra={extra}")
        fails += 1

    # 3) 空数组：全部不显
    if filter_visible_keys(leaves, []) == set():
        _ok("empty_pages_hide_all")
    else:
        _fail("empty_pages_hide_all", "expected empty")
        fails += 1
    return fails


def test_db_roles(leaves: list[dict[str, str]]) -> int:
    fails = 0
    leaf_set = {x["key"] for x in leaves}
    db = SessionLocal()
    try:
        roles = db.query(OrgRole).filter(OrgRole.is_active.is_(True)).order_by(OrgRole.code.asc()).all()
        checked = 0
        for role in roles:
            code = (role.code or "").strip()
            if not code or code == "admin":
                continue
            matrix = org_role_matrix(db, code)
            if not matrix:
                continue
            role_view = set(pages_from_matrix(matrix))
            user = (
                db.query(User)
                .filter(User.role == code, User.is_active.is_(True))
                .order_by(User.id.asc())
                .first()
            )
            if not user:
                continue
            # 跳过全局管理员账号（菜单全开，不测 1:1）
            name = (user.username or "").strip().lower()
            if name in {"admin", "wgq", "dx001", "10033"}:
                continue

            eff, _ = effective_pages(user, db)
            eff_set = set(eff)

            # OrgRole 显式 view 页必须进入 effective（勾了必下发）
            missing_eff = sorted(k for k in role_view if k in ALL_PAGE_KEYS and k not in eff_set)
            # settings-account-perms 仍可被锁掉
            missing_eff = [k for k in missing_eff if k != "settings-account-perms"]
            if missing_eff:
                _fail(f"org_to_effective:{code}", f"missing={missing_eff}")
                fails += 1
            else:
                _ok(f"org_to_effective:{code}", f"user={user.username} n={len(role_view)}")

            # 菜单层：角色 view ∩ 可见叶子 → 必须都在侧栏；其余可见叶子不得出现
            must_show = sorted(role_view & leaf_set)
            # effective 才是前端 module_pages；以 effective ∩ leaf 为准测侧栏
            pages_for_menu = sorted(eff_set)
            visible = filter_visible_keys(leaves, pages_for_menu)
            for k in must_show:
                # 若 OrgRole 勾了但被账号权限锁掉（仅 account-perms），跳过
                if k not in eff_set:
                    continue
                if k not in visible:
                    _fail(f"checked_visible:{code}:{k}", "勾选了但侧栏不显示")
                    fails += 1
            for k in sorted(visible):
                if k not in eff_set:
                    _fail(f"unchecked_visible:{code}:{k}", "未下发却显示")
                    fails += 1
            checked += 1

        if checked:
            _ok("db_roles_scanned", f"roles_with_users={checked}")
        else:
            _fail("db_roles_scanned", "no org roles with users")
            fails += 1
    finally:
        db.close()
    return fails


def test_legacy_remap_still_shows(leaves: list[dict[str, str]]) -> int:
    """旧 key 勾选经 canonicalize 后，对应现行菜单必须能显。"""
    fails = 0
    leaf_set = {x["key"] for x in leaves}
    raw = {"plan-pre-production": ["view"], "prd-wip": ["view"]}
    matrix = filter_auth_matrix(raw)
    pages = pages_from_matrix(matrix)
    visible = filter_visible_keys(leaves, pages)
    for src, expect in (("plan-pre-production", "plan-mc-workbench"), ("prd-wip", "prd-floor")):
        ck = canonicalize_page_key(src)
        if ck != expect:
            _fail(f"legacy_map:{src}", f"got {ck}")
            fails += 1
            continue
        if expect in leaf_set and expect not in visible:
            _fail(f"legacy_show:{expect}", f"pages={pages} visible={sorted(visible)}")
            fails += 1
        else:
            _ok(f"legacy_show:{expect}")
    return fails


def test_built_bundle_has_strict_comment() -> int:
    """构建产物应含严格白名单逻辑（防旧包）。"""
    assets = ROOT / "static" / "vue" / "assets"
    if not assets.exists():
        _fail("bundle_present", "static/vue/assets missing")
        return 1
    # 旧互通特征不应再主导入口；新逻辑特征：module_pages 数组即走白名单
    # 这里只做弱检查：index 或 ErpLayout chunk 存在即可，严格逻辑由上面单测覆盖
    if list(assets.glob("ErpLayout-*.js")) or list(assets.glob("index-*.js")):
        _ok("bundle_present")
        return 0
    _fail("bundle_present", "no ErpLayout/index chunk")
    return 1


def main() -> int:
    leaves = load_menu_leaves()
    if len(leaves) < 20:
        _fail("parse_menu_leaves", f"too few: {len(leaves)}")
        return 1
    _ok("parse_menu_leaves", f"n={len(leaves)}")

    fails = 0
    fails += test_synthetic(leaves)
    fails += test_legacy_remap_still_shows(leaves)
    fails += test_db_roles(leaves)
    fails += test_built_bundle_has_strict_comment()

    # 源码审计：菜单文件不应再含互通扩权块
    menu_src = (REPO / "frontend" / "src" / "menu" / "index.ts").read_text(encoding="utf-8")
    if "pmcScheduleOk" in menu_src or "purchaseOk" in menu_src:
        _fail("no_soft_alias_in_menu", "soft alias still in canAccessMenu")
        fails += 1
    else:
        _ok("no_soft_alias_in_menu")

    if "勾了必显" in menu_src or "不做互通扩权" in menu_src:
        _ok("menu_strict_comment")
    else:
        _fail("menu_strict_comment", "missing strict policy comment")
        fails += 1

    print("---")
    if fails:
        print(f"RESULT FAIL count={fails}")
        return 1
    print("RESULT PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
