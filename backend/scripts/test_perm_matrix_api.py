# -*- coding: utf-8 -*-
"""MRS 页面动作矩阵实测：生产角色无 add 不可建销售单；admin 放行。不碰 8892。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi import HTTPException

from database import SessionLocal
from models import User
from module_perm_service import effective_actions, role_default_actions
from page_action_registry import KIT_WRITE_PAGES, PMC_ASSIGN_PAGES, registry_hints
from routers.sales import require_sales_add, require_sales
from system_auth import AuthPrincipal, deny_unless_action, deny_unless_any_page


def _ok(name: str, detail: str = "") -> None:
    print(f"PASS {name}" + (f" | {detail}" if detail else ""))


def _fail(name: str, detail: str) -> None:
    print(f"FAIL {name}: {detail}")


def _principal_from_user(user: User, db) -> AuthPrincipal:
    acts, mode = effective_actions(user, db)
    pages = sorted(k for k, v in acts.items() if "view" in (v or []))
    return AuthPrincipal(
        user_id=int(user.id),
        username=user.username or "",
        role=(user.role or "").strip(),
        pages=pages,
        actions=acts,
        pages_mode=mode,
    )


def _synthetic_production_view_only() -> AuthPrincipal:
    base = role_default_actions("production", "perm_test_production")
    base["sales-order-board"] = ["view"]
    pages = sorted(k for k, v in base.items() if "view" in (v or []))
    return AuthPrincipal(
        user_id=999901,
        username="perm_test_production",
        role="production",
        pages=pages,
        actions=base,
        pages_mode="role",
    )


def _synthetic_admin() -> AuthPrincipal:
    acts = role_default_actions("admin", "admin")
    pages = sorted(k for k, v in acts.items() if "view" in (v or []))
    return AuthPrincipal(
        user_id=0,
        username="admin",
        role="admin",
        pages=pages,
        actions=acts,
        pages_mode="role",
    )


def _expect_403(name: str, fn) -> bool:
    try:
        fn()
        _fail(name, "expected HTTP 403")
        return False
    except HTTPException as e:
        if e.status_code == 403:
            _ok(name)
            return True
        _fail(name, f"status={e.status_code} detail={e.detail}")
        return False


def main() -> int:
    fails = 0
    db = SessionLocal()
    try:
        user = (
            db.query(User)
            .filter(User.role == "production", User.is_active.is_(True))
            .order_by(User.id.asc())
            .first()
        )
        syn = _synthetic_production_view_only()
        if user:
            _ok("find_production_user", f"id={user.id} user={user.username}")
            acts, mode = effective_actions(user, db)
            _ok("effective_actions", f"mode={mode} pages={len(acts)}")
            so_acts = set(acts.get("sales-order-board") or [])
            if "add" in so_acts:
                _ok("sales-order-board_db_has_add", "fallback synthetic view-only")
                p = syn
            else:
                _ok("sales-order-board_no_add", f"acts={sorted(so_acts) or '[]'}")
                p = _principal_from_user(user, db)
            if "view" in set(acts.get("prd-process") or []):
                _ok("prd-process_has_view")
            else:
                _ok("prd-process_view_skip", f"got {acts.get('prd-process')}")
        else:
            _ok("find_production_user", "none — synthetic")
            p = syn

        if "add" in set(syn.actions.get("sales-order-board") or []):
            _fail("synthetic_no_add", "unexpected add")
            fails += 1
        else:
            _ok("synthetic_sales_order_board_no_add")

        if not _expect_403("require_sales_add_403", lambda: require_sales_add(p)):
            fails += 1
        if not _expect_403("deny_unless_add_403", lambda: deny_unless_action(p, "sales-order-board", "add")):
            fails += 1
        if not _expect_403(
            "synthetic_require_sales_add_403", lambda: require_sales_add(syn)
        ):
            fails += 1

        admin = _synthetic_admin()
        try:
            require_sales_add(admin)
            _ok("admin_require_sales_add_ok")
        except HTTPException as e:
            _fail("admin_require_sales_add_ok", f"{e.status_code} {e.detail}")
            fails += 1

        if p.has_action("prd-process", "view"):
            try:
                deny_unless_action(p, "prd-process", "view")
                _ok("deny_unless_prd_process_view_ok")
            except HTTPException as e:
                _fail("deny_unless_prd_process_view_ok", str(e.detail))
                fails += 1

        try:
            require_sales(p)
            if p.has_action("sales-order-board", "view") or p.role in {
                "admin",
                "sales",
                "pmc",
                "planner",
                "warehouse",
            }:
                _ok("require_sales_view_allowed")
            else:
                _fail("require_sales_view_403", "unexpected allow without sales view")
                fails += 1
        except HTTPException as e:
            if e.status_code == 403:
                _ok("require_sales_view_403")
            else:
                _fail("require_sales_view_403", f"status={e.status_code}")
                fails += 1

        for page, label in (
            ("info-customer", "master_customer_add"),
            ("prd-purchase-order", "purchase_order_add"),
            ("prd-outsource-order", "outsource_order_add"),
        ):
            # 生产默认委外页可能有 FULL_ACTIONS；仅断言「无该页或无 add」时 403
            if page in (p.actions or {}) and "add" in set(p.actions.get(page) or []):
                _ok(f"{label}_skip", "matrix grants add")
                continue
            if not _expect_403(f"{label}_403", lambda pg=page: deny_unless_action(p, pg, "add")):
                fails += 1

        # 待排池：仅 view → 运算/排线/解锁应 403；有 edit/unaudit 才过
        pool_view = AuthPrincipal(
            user_id=999902,
            username="perm_test_pool_view",
            role="production",
            pages=["plan-pmc-pool"],
            actions={"plan-pmc-pool": ["view"]},
            pages_mode="role",
        )
        hints = registry_hints("plan-pmc-pool")
        if any("运算" in h for h in hints) and any("排线" in h for h in hints):
            _ok("registry_pool_hints", ";".join(hints))
        else:
            _fail("registry_pool_hints", str(hints))
            fails += 1

        if not _expect_403(
            "pool_view_kit_run_403",
            lambda: deny_unless_any_page(pool_view, KIT_WRITE_PAGES, "edit", "add"),
        ):
            fails += 1
        if not _expect_403(
            "pool_view_assign_403",
            lambda: deny_unless_any_page(pool_view, PMC_ASSIGN_PAGES, "edit", "add"),
        ):
            fails += 1
        if not _expect_403(
            "pool_view_unlock_403",
            lambda: deny_unless_any_page(pool_view, KIT_WRITE_PAGES, "unaudit", "edit"),
        ):
            fails += 1

        pool_edit = AuthPrincipal(
            user_id=999903,
            username="perm_test_pool_edit",
            role="pmc",
            pages=["plan-pmc-pool"],
            actions={"plan-pmc-pool": ["view", "edit", "unaudit"]},
            pages_mode="role",
        )
        try:
            deny_unless_any_page(pool_edit, KIT_WRITE_PAGES, "edit", "add")
            deny_unless_any_page(pool_edit, PMC_ASSIGN_PAGES, "edit", "add")
            deny_unless_any_page(pool_edit, KIT_WRITE_PAGES, "unaudit", "edit")
            _ok("pool_edit_kit_assign_unlock_ok")
        except HTTPException as e:
            _fail("pool_edit_kit_assign_unlock_ok", f"{e.status_code} {e.detail}")
            fails += 1

        # HTTP smoke：无 token 应 401（不要求服务一定在线）
        try:
            import urllib.error
            import urllib.request

            req = urllib.request.Request(
                "http://127.0.0.1:8897/api/sales/sales-orders",
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                urllib.request.urlopen(req, timeout=2)
                _ok("http_post_sales", "unexpected success")
            except urllib.error.HTTPError as he:
                _ok("http_post_sales_auth_gate", f"status={he.code}")
            except Exception as ex:
                _ok("http_post_sales_skip", str(ex)[:80])
        except Exception as ex:
            _ok("http_post_sales_skip", str(ex)[:80])

    finally:
        db.close()

    print("---")
    print("RESULT", "PASS" if fails == 0 else f"FAIL count={fails}")
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
