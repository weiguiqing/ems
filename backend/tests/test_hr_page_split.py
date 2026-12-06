"""人事子页分权：有考勤不等于有在职档案。"""

from __future__ import annotations

from system_auth import AuthPrincipal, deny_unless_action
from fastapi import HTTPException


def _p(pages: list[str], actions: dict[str, list[str]] | None = None) -> AuthPrincipal:
    acts = actions or {k: ["view", "add", "edit", "delete", "export"] for k in pages}
    return AuthPrincipal(
        user_id=9,
        username="leader",
        role="smtlineleader",
        department="",
        display_name="班长",
        pages=pages,
        actions=acts,
    )


def test_attendance_only_cannot_view_staff():
    p = _p(["hr-attendance"])
    assert p.has_action("hr-attendance", "view")
    assert not p.has_action("hr-staff", "view")
    try:
        deny_unless_action(p, "hr-staff", "view")
        raise AssertionError("expected 403")
    except HTTPException as e:
        assert e.status_code == 403


def test_staff_only_cannot_view_attendance():
    p = _p(["hr-staff"])
    assert p.has_action("hr-staff", "view")
    assert not p.has_action("hr-attendance", "view")
    try:
        deny_unless_action(p, "hr-attendance", "view")
        raise AssertionError("expected 403")
    except HTTPException as e:
        assert e.status_code == 403


def test_both_pages_ok():
    p = _p(["hr-staff", "hr-attendance"])
    deny_unless_action(p, "hr-staff", "view")
    deny_unless_action(p, "hr-attendance", "view")


if __name__ == "__main__":
    test_attendance_only_cannot_view_staff()
    test_staff_only_cannot_view_attendance()
    test_both_pages_ok()
    print("OK hr_page_split")
