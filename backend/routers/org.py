"""组织架构 API：部门 / 岗位 / 角色"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from org_service import (
    create_department,
    create_position,
    create_role,
    delete_department,
    delete_position,
    delete_role,
    dept_map,
    dept_to_dict,
    ensure_org_defaults,
    list_departments,
    list_positions,
    list_roles,
    pos_to_dict,
    role_to_dict,
    update_department,
    update_position,
    update_role,
)
from system_auth import AuthPrincipal, require_system_auth

router = APIRouter(
    prefix="/api/org",
    tags=["org"],
    dependencies=[Depends(require_system_auth)],
)

WRITE_ROLES = frozenset({"admin", "pmc"})


def _require_write(principal: AuthPrincipal, page: str = "org-roles", *actions: str) -> None:
    """组织写：矩阵动作优先；无矩阵时 admin/pmc 角色回退。无独立 org-departments/positions 页键。"""
    acts = actions or ("add", "edit", "delete")
    if principal.is_admin or principal.has_action(page, *acts):
        return
    if principal.role in WRITE_ROLES and not (principal.actions or {}):
        return
    if principal.role in WRITE_ROLES and page not in (principal.actions or {}):
        return
    raise HTTPException(status_code=403, detail="无组织架构维护权限")


class DeptIn(BaseModel):
    code: str
    name: str
    parent_id: Optional[int] = None
    manager: str = ""
    sort_order: int = 0
    remark: str = ""


class DeptPatch(BaseModel):
    name: Optional[str] = None
    parent_id: Optional[int] = None
    clear_parent: bool = False
    manager: Optional[str] = None
    sort_order: Optional[int] = None
    is_active: Optional[bool] = None
    remark: Optional[str] = None


class PosIn(BaseModel):
    code: str
    name: str
    department_id: Optional[int] = None
    sort_order: int = 0
    remark: str = ""


class PosPatch(BaseModel):
    name: Optional[str] = None
    department_id: Optional[int] = None
    clear_department: bool = False
    sort_order: Optional[int] = None
    is_active: Optional[bool] = None
    remark: Optional[str] = None


class RoleIn(BaseModel):
    code: str
    name: str
    page_keys: list[str] = Field(default_factory=list)
    page_actions: Optional[dict[str, list[str]]] = None
    sort_order: int = 0
    remark: str = ""


class RolePatch(BaseModel):
    name: Optional[str] = None
    page_keys: Optional[list[str]] = None
    page_actions: Optional[dict[str, list[str]]] = None
    sort_order: Optional[int] = None
    is_active: Optional[bool] = None
    remark: Optional[str] = None


class AccountActionsIn(BaseModel):
    actions: dict[str, list[str]] = Field(default_factory=dict)


@router.get("/departments")
def api_list_depts(
    q: str = "",
    active_only: bool = False,
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    ensure_org_defaults(db)
    db.commit()
    rows = list_departments(db, q=q, active_only=active_only)
    return {"items": [dept_to_dict(r) for r in rows]}


@router.post("/departments")
def api_create_dept(
    body: DeptIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, "org-roles", "add")
    try:
        row = create_department(
            db,
            code=body.code,
            name=body.name,
            parent_id=body.parent_id,
            manager=body.manager,
            sort_order=body.sort_order,
            remark=body.remark,
        )
        db.commit()
        return dept_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.patch("/departments/{dept_id}")
def api_patch_dept(
    dept_id: int,
    body: DeptPatch,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, "org-roles", "edit")
    try:
        row = update_department(
            db,
            dept_id,
            name=body.name,
            parent_id=body.parent_id,
            clear_parent=body.clear_parent,
            manager=body.manager,
            sort_order=body.sort_order,
            is_active=body.is_active,
            remark=body.remark,
        )
        db.commit()
        return dept_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.delete("/departments/{dept_id}")
def api_del_dept(
    dept_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, "org-roles", "delete")
    try:
        delete_department(db, dept_id)
        db.commit()
        return {"ok": True}
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/positions")
def api_list_pos(
    q: str = "",
    department_id: Optional[int] = Query(None),
    active_only: bool = False,
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    ensure_org_defaults(db)
    db.commit()
    dmap = dept_map(db)
    rows = list_positions(db, q=q, department_id=department_id, active_only=active_only)
    return {"items": [pos_to_dict(r, dmap) for r in rows]}


@router.post("/positions")
def api_create_pos(
    body: PosIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, "org-roles", "add")
    try:
        row = create_position(
            db,
            code=body.code,
            name=body.name,
            department_id=body.department_id,
            sort_order=body.sort_order,
            remark=body.remark,
        )
        db.commit()
        return pos_to_dict(row, dept_map(db))
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.patch("/positions/{pos_id}")
def api_patch_pos(
    pos_id: int,
    body: PosPatch,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, "org-roles", "edit")
    try:
        row = update_position(
            db,
            pos_id,
            name=body.name,
            department_id=body.department_id,
            clear_department=body.clear_department,
            sort_order=body.sort_order,
            is_active=body.is_active,
            remark=body.remark,
        )
        db.commit()
        return pos_to_dict(row, dept_map(db))
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.delete("/positions/{pos_id}")
def api_del_pos(
    pos_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, "org-roles", "delete")
    try:
        delete_position(db, pos_id)
        db.commit()
        return {"ok": True}
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/roles")
def api_list_roles(
    q: str = "",
    active_only: bool = False,
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    ensure_org_defaults(db)
    db.commit()
    rows = list_roles(db, q=q, active_only=active_only)
    return {"items": [role_to_dict(r) for r in rows]}


@router.post("/roles")
def api_create_role(
    body: RoleIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, "org-roles", "add")
    try:
        row = create_role(
            db,
            code=body.code,
            name=body.name,
            page_keys=body.page_keys,
            page_actions=body.page_actions,
            sort_order=body.sort_order,
            remark=body.remark,
        )
        db.commit()
        from system_auth import invalidate_auth_cache

        invalidate_auth_cache()
        return role_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.patch("/roles/{role_id}")
def api_patch_role(
    role_id: int,
    body: RolePatch,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, "org-roles", "edit")
    try:
        row = update_role(
            db,
            role_id,
            name=body.name,
            page_keys=body.page_keys,
            page_actions=body.page_actions,
            sort_order=body.sort_order,
            is_active=body.is_active,
            remark=body.remark,
        )
        db.commit()
        from system_auth import invalidate_auth_cache

        invalidate_auth_cache()
        return role_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.delete("/roles/{role_id}")
def api_del_role(
    role_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, "org-roles", "delete")
    try:
        delete_role(db, role_id)
        db.commit()
        return {"ok": True}
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/page-action-registry")
def api_page_action_registry(principal: AuthPrincipal = Depends(require_system_auth)):
    """角色管理：各页按钮→MRS 动作说明（只读）。"""
    if not (
        principal.has_page("org-roles", "settings-account-perms")
        or principal.role in WRITE_ROLES
        or principal.is_admin
    ):
        raise HTTPException(status_code=403, detail="无角色权限")
    from page_action_registry import serialize_registry

    return serialize_registry()


@router.get("/account-perms")
def api_account_perms(
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    if not (
        principal.has_page("settings-account-perms", "org-roles")
        or principal.role in WRITE_ROLES
    ):
        raise HTTPException(status_code=403, detail="无账号权限")
    from module_perm_service import list_account_perm_matrix

    return list_account_perm_matrix(db)


@router.patch("/account-perms/{user_id}")
def api_patch_account_perms(
    user_id: int,
    body: AccountActionsIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, "settings-account-perms")
    from models import User
    from module_perm_service import set_user_actions

    row = db.query(User).filter(User.id == user_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="账号不存在")
    try:
        out = set_user_actions(db, row, body.actions or {})
        db.commit()
        return out
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/account-perms/{user_id}/reset")
def api_reset_account_perms(
    user_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal, "settings-account-perms")
    from models import User
    from module_perm_service import reset_user_actions

    row = db.query(User).filter(User.id == user_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="账号不存在")
    out = reset_user_actions(db, row)
    db.commit()
    return out
