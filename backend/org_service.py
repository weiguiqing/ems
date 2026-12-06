"""组织架构：部门 / 岗位 / 角色"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from models import OrgDepartment, OrgPosition, OrgRole

DEFAULT_DEPARTMENTS = [
    ("D-SALES", "销售部", None, 10),
    ("D-PMC", "PMC / 计划", None, 20),
    ("D-PUR", "采购部", None, 30),
    ("D-WH", "仓储部", None, 40),
    ("D-PROD", "生产部", None, 50),
    ("D-QA", "品质部", None, 60),
    ("D-FIN", "财务部", None, 70),
    ("D-ADM", "行政 / 系统", None, 80),
]

DEFAULT_POSITIONS = [
    ("P-SALES", "销售专员", "D-SALES", 10),
    ("P-PMC", "计划员", "D-PMC", 20),
    ("P-BUYER", "采购员", "D-PUR", 30),
    ("P-WH", "仓管员", "D-WH", 40),
    ("P-PROD", "生产主管", "D-PROD", 50),
    ("P-QA", "QA / IQC", "D-QA", 60),
    ("P-FIN", "财务", "D-FIN", 70),
    ("P-ADMIN", "系统管理员", "D-ADM", 80),
]

DEFAULT_ROLES = [
    ("admin", "系统管理员", True, 10, "全功能"),
    ("sales", "销售", True, 20, ""),
    ("pmc", "PMC", True, 30, "流程查看为主"),
    ("planner", "计划员", True, 40, ""),
    ("purchasing", "采购", True, 50, ""),
    ("warehouse", "仓储", True, 60, ""),
    ("production", "生产", True, 70, ""),
    ("quality", "品质", True, 80, ""),
    ("finance", "财务", True, 90, ""),
    ("hr", "人事", True, 100, ""),
    ("engineering", "工程", True, 110, ""),
    ("eng_importer", "工程导入", True, 120, ""),
    ("eng_auditor", "工程审核", True, 130, ""),
    ("floor", "产线扫码", True, 140, "现场扫码账号，角色锁定"),
    ("packing", "包装扫码", True, 150, "包装扫码账号，角色锁定"),
]


def _now() -> datetime:
    return datetime.utcnow()


def _parse_pages(raw: Optional[str]) -> list[str]:
    from module_perm_service import pages_from_matrix, parse_perm_blob

    return pages_from_matrix(parse_perm_blob(raw))


def _parse_actions(raw: Optional[str]) -> dict[str, list[str]]:
    from module_perm_service import parse_perm_blob

    return parse_perm_blob(raw)


def _dump_role_perms(page_keys: Optional[list[str]], page_actions: Optional[dict[str, list[str]]]) -> Optional[str]:
    """只持久化显式勾选（含旧 key 1:1 规范化），禁止把 PAGE_ALIASES 展开结果写回。"""
    from module_perm_service import (
        FULL_ACTIONS,
        canonicalize_page_key,
        filter_auth_matrix,
        serialize_perm_matrix,
    )

    if page_actions is not None:
        cleaned = filter_auth_matrix(
            {str(k): list(v or []) for k, v in (page_actions or {}).items()}
        )
        blob = serialize_perm_matrix(cleaned)
        return blob if json.loads(blob).get("actions") else None
    if page_keys is not None:
        keys: list[str] = []
        seen: set[str] = set()
        for x in page_keys:
            ck = canonicalize_page_key(str(x).strip())
            if ck and ck not in seen:
                seen.add(ck)
                keys.append(ck)
        if not keys:
            return None
        return serialize_perm_matrix({k: list(FULL_ACTIONS) for k in keys})
    return None


def dept_to_dict(row: OrgDepartment) -> dict[str, Any]:
    return {
        "id": row.id,
        "code": row.code,
        "name": row.name,
        "parent_id": row.parent_id,
        "manager": row.manager or "",
        "sort_order": row.sort_order or 0,
        "is_active": bool(row.is_active),
        "remark": row.remark or "",
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def pos_to_dict(row: OrgPosition, dept_map: Optional[dict[int, OrgDepartment]] = None) -> dict[str, Any]:
    dept_name = ""
    if row.department_id and dept_map and row.department_id in dept_map:
        dept_name = dept_map[row.department_id].name
    return {
        "id": row.id,
        "code": row.code,
        "name": row.name,
        "department_id": row.department_id,
        "department_name": dept_name,
        "sort_order": row.sort_order or 0,
        "is_active": bool(row.is_active),
        "remark": row.remark or "",
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def role_to_dict(row: OrgRole) -> dict[str, Any]:
    actions = _parse_actions(row.page_keys)
    return {
        "id": row.id,
        "code": row.code,
        "name": row.name,
        "page_keys": _parse_pages(row.page_keys),
        "page_actions": actions,
        "is_system": bool(row.is_system),
        "sort_order": row.sort_order or 0,
        "is_active": bool(row.is_active),
        "remark": row.remark or "",
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def ensure_org_defaults(db: Session) -> None:
    """首次启动写入默认部门/岗位/角色。"""
    existing_depts = {r.code: r for r in db.query(OrgDepartment).all()}
    for code, name, _parent, sort in DEFAULT_DEPARTMENTS:
        if code in existing_depts:
            continue
        db.add(
            OrgDepartment(
                code=code,
                name=name,
                parent_id=None,
                sort_order=sort,
                is_active=True,
                created_at=_now(),
                updated_at=_now(),
            )
        )
    db.flush()
    existing_depts = {r.code: r for r in db.query(OrgDepartment).all()}

    existing_pos = {r.code for r in db.query(OrgPosition.code).all()}
    for code, name, dept_code, sort in DEFAULT_POSITIONS:
        if code in existing_pos:
            continue
        dept = existing_depts.get(dept_code)
        db.add(
            OrgPosition(
                code=code,
                name=name,
                department_id=dept.id if dept else None,
                sort_order=sort,
                is_active=True,
                created_at=_now(),
                updated_at=_now(),
            )
        )

    existing_roles = {r.code for r in db.query(OrgRole.code).all()}
    for code, name, is_sys, sort, remark in DEFAULT_ROLES:
        if code in existing_roles:
            continue
        db.add(
            OrgRole(
                code=code,
                name=name,
                is_system=is_sys,
                sort_order=sort,
                remark=remark,
                is_active=True,
                created_at=_now(),
                updated_at=_now(),
            )
        )
    db.flush()
    _seed_role_menu_pages(db)


def _seed_role_menu_pages(db: Session) -> None:
    """系统角色若还没勾菜单，按默认模块写入（MRS：角色带权限）。"""
    from module_perm_service import role_default_pages

    for row in db.query(OrgRole).all():
        if _parse_pages(row.page_keys):
            continue
        keys = role_default_pages(row.code or "")
        if keys:
            from module_perm_service import FULL_ACTIONS, serialize_perm_matrix

            row.page_keys = serialize_perm_matrix({k: list(FULL_ACTIONS) for k in keys})
            row.updated_at = _now()
    db.flush()


def list_departments(db: Session, q: str = "", active_only: bool = False) -> list[OrgDepartment]:
    query = db.query(OrgDepartment)
    if active_only:
        query = query.filter(OrgDepartment.is_active.is_(True))
    qq = (q or "").strip()
    if qq:
        like = f"%{qq}%"
        query = query.filter(or_(OrgDepartment.code.ilike(like), OrgDepartment.name.ilike(like)))
    return query.order_by(OrgDepartment.sort_order.asc(), OrgDepartment.id.asc()).all()


def get_department(db: Session, dept_id: int) -> OrgDepartment:
    row = db.query(OrgDepartment).filter(OrgDepartment.id == dept_id).first()
    if not row:
        raise ValueError("部门不存在")
    return row


def create_department(
    db: Session,
    *,
    code: str,
    name: str,
    parent_id: Optional[int] = None,
    manager: str = "",
    sort_order: int = 0,
    remark: str = "",
) -> OrgDepartment:
    code = (code or "").strip().upper()
    name = (name or "").strip()
    if not code or not name:
        raise ValueError("部门编码与名称必填")
    if db.query(OrgDepartment).filter(OrgDepartment.code == code).first():
        raise ValueError("部门编码已存在")
    if parent_id:
        get_department(db, parent_id)
    row = OrgDepartment(
        code=code,
        name=name,
        parent_id=parent_id,
        manager=(manager or "").strip(),
        sort_order=int(sort_order or 0),
        remark=(remark or "").strip(),
        is_active=True,
        created_at=_now(),
        updated_at=_now(),
    )
    db.add(row)
    db.flush()
    return row


def update_department(
    db: Session,
    dept_id: int,
    *,
    name: Optional[str] = None,
    parent_id: Optional[int] = None,
    clear_parent: bool = False,
    manager: Optional[str] = None,
    sort_order: Optional[int] = None,
    is_active: Optional[bool] = None,
    remark: Optional[str] = None,
) -> OrgDepartment:
    row = get_department(db, dept_id)
    if name is not None:
        n = name.strip()
        if not n:
            raise ValueError("部门名称不能为空")
        row.name = n
    if clear_parent:
        row.parent_id = None
    elif parent_id is not None:
        if parent_id == row.id:
            raise ValueError("上级部门不能是自己")
        get_department(db, parent_id)
        row.parent_id = parent_id
    if manager is not None:
        row.manager = manager.strip()
    if sort_order is not None:
        row.sort_order = int(sort_order)
    if is_active is not None:
        row.is_active = bool(is_active)
    if remark is not None:
        row.remark = remark.strip()
    row.updated_at = _now()
    db.flush()
    return row


def delete_department(db: Session, dept_id: int) -> None:
    row = get_department(db, dept_id)
    child = db.query(OrgDepartment).filter(OrgDepartment.parent_id == dept_id).first()
    if child:
        raise ValueError("请先删除或调整下级部门")
    pos = db.query(OrgPosition).filter(OrgPosition.department_id == dept_id).first()
    if pos:
        raise ValueError("该部门下仍有岗位，请先调整岗位")
    db.delete(row)
    db.flush()


def list_positions(
    db: Session, q: str = "", department_id: Optional[int] = None, active_only: bool = False
) -> list[OrgPosition]:
    query = db.query(OrgPosition)
    if active_only:
        query = query.filter(OrgPosition.is_active.is_(True))
    if department_id:
        query = query.filter(OrgPosition.department_id == department_id)
    qq = (q or "").strip()
    if qq:
        like = f"%{qq}%"
        query = query.filter(or_(OrgPosition.code.ilike(like), OrgPosition.name.ilike(like)))
    return query.order_by(OrgPosition.sort_order.asc(), OrgPosition.id.asc()).all()


def get_position(db: Session, pos_id: int) -> OrgPosition:
    row = db.query(OrgPosition).filter(OrgPosition.id == pos_id).first()
    if not row:
        raise ValueError("岗位不存在")
    return row


def create_position(
    db: Session,
    *,
    code: str,
    name: str,
    department_id: Optional[int] = None,
    sort_order: int = 0,
    remark: str = "",
) -> OrgPosition:
    code = (code or "").strip().upper()
    name = (name or "").strip()
    if not code or not name:
        raise ValueError("岗位编码与名称必填")
    if db.query(OrgPosition).filter(OrgPosition.code == code).first():
        raise ValueError("岗位编码已存在")
    if department_id:
        get_department(db, department_id)
    row = OrgPosition(
        code=code,
        name=name,
        department_id=department_id,
        sort_order=int(sort_order or 0),
        remark=(remark or "").strip(),
        is_active=True,
        created_at=_now(),
        updated_at=_now(),
    )
    db.add(row)
    db.flush()
    return row


def update_position(
    db: Session,
    pos_id: int,
    *,
    name: Optional[str] = None,
    department_id: Optional[int] = None,
    clear_department: bool = False,
    sort_order: Optional[int] = None,
    is_active: Optional[bool] = None,
    remark: Optional[str] = None,
) -> OrgPosition:
    row = get_position(db, pos_id)
    if name is not None:
        n = name.strip()
        if not n:
            raise ValueError("岗位名称不能为空")
        row.name = n
    if clear_department:
        row.department_id = None
    elif department_id is not None:
        get_department(db, department_id)
        row.department_id = department_id
    if sort_order is not None:
        row.sort_order = int(sort_order)
    if is_active is not None:
        row.is_active = bool(is_active)
    if remark is not None:
        row.remark = remark.strip()
    row.updated_at = _now()
    db.flush()
    return row


def delete_position(db: Session, pos_id: int) -> None:
    row = get_position(db, pos_id)
    db.delete(row)
    db.flush()


def list_roles(db: Session, q: str = "", active_only: bool = False) -> list[OrgRole]:
    query = db.query(OrgRole)
    if active_only:
        query = query.filter(OrgRole.is_active.is_(True))
    qq = (q or "").strip()
    if qq:
        like = f"%{qq}%"
        query = query.filter(or_(OrgRole.code.ilike(like), OrgRole.name.ilike(like)))
    return query.order_by(OrgRole.sort_order.asc(), OrgRole.id.asc()).all()


def get_role(db: Session, role_id: int) -> OrgRole:
    row = db.query(OrgRole).filter(OrgRole.id == role_id).first()
    if not row:
        raise ValueError("角色不存在")
    return row


def create_role(
    db: Session,
    *,
    code: str,
    name: str,
    page_keys: Optional[list[str]] = None,
    page_actions: Optional[dict[str, list[str]]] = None,
    sort_order: int = 0,
    remark: str = "",
) -> OrgRole:
    code = (code or "").strip().lower()
    name = (name or "").strip()
    if not code or not name:
        raise ValueError("角色编码与名称必填")
    if not code.replace("_", "").isalnum():
        raise ValueError("角色编码仅允许字母数字下划线")
    if db.query(OrgRole).filter(OrgRole.code == code).first():
        raise ValueError("角色编码已存在")
    row = OrgRole(
        code=code,
        name=name,
        page_keys=_dump_role_perms(page_keys, page_actions),
        is_system=False,
        sort_order=int(sort_order or 0),
        remark=(remark or "").strip(),
        is_active=True,
        created_at=_now(),
        updated_at=_now(),
    )
    db.add(row)
    db.flush()
    return row


def update_role(
    db: Session,
    role_id: int,
    *,
    name: Optional[str] = None,
    page_keys: Optional[list[str]] = None,
    page_actions: Optional[dict[str, list[str]]] = None,
    sort_order: Optional[int] = None,
    is_active: Optional[bool] = None,
    remark: Optional[str] = None,
) -> OrgRole:
    row = get_role(db, role_id)
    if name is not None:
        n = name.strip()
        if not n:
            raise ValueError("角色名称不能为空")
        row.name = n
    if page_actions is not None or page_keys is not None:
        row.page_keys = _dump_role_perms(page_keys, page_actions)
    if sort_order is not None:
        row.sort_order = int(sort_order)
    if is_active is not None:
        if row.is_system and row.code == "admin" and not is_active:
            raise ValueError("系统管理员角色不可停用")
        row.is_active = bool(is_active)
    if remark is not None:
        row.remark = remark.strip()
    row.updated_at = _now()
    db.flush()
    return row


def calibrate_org_roles_to_defaults(
    db: Session,
    *,
    codes: Optional[list[str]] = None,
    skip_codes: Optional[set[str]] = None,
) -> list[dict[str, Any]]:
    """将过宽 OrgRole 矩阵校准为 ROLE_DEFAULT_PAGES（显式页，不扩别名）。

    默认跳过 admin/pmc（常人工加宽）；其余系统角色按模板重写。
    """
    from module_perm_service import (
        FULL_ACTIONS,
        ROLE_DEFAULT_PAGES,
        serialize_perm_matrix,
        pages_from_matrix,
        parse_perm_blob,
    )

    skip = set(skip_codes or {"admin", "pmc"})
    want = {c.strip().lower() for c in (codes or []) if str(c).strip()} or None
    changed: list[dict[str, Any]] = []
    for row in db.query(OrgRole).filter(OrgRole.is_active.is_(True)).all():
        code = (row.code or "").strip().lower()
        if not code or code in skip:
            continue
        if want is not None and code not in want:
            continue
        defaults = list(ROLE_DEFAULT_PAGES.get(code) or [])
        if not defaults:
            continue
        before = pages_from_matrix(parse_perm_blob(row.page_keys))
        blob = serialize_perm_matrix({k: list(FULL_ACTIONS) for k in defaults})
        after = pages_from_matrix(parse_perm_blob(blob))
        if set(before) == set(after):
            continue
        row.page_keys = blob
        row.updated_at = _now()
        changed.append(
            {
                "code": code,
                "name": row.name or code,
                "before_count": len(before),
                "after_count": len(after),
                "removed": sorted(set(before) - set(after)),
                "added": sorted(set(after) - set(before)),
            }
        )
    if changed:
        db.flush()
    return changed


def delete_role(db: Session, role_id: int) -> None:
    row = get_role(db, role_id)
    if row.is_system:
        raise ValueError("系统预置角色不可删除")
    db.delete(row)
    db.flush()


def dept_map(db: Session) -> dict[int, OrgDepartment]:
    return {r.id: r for r in db.query(OrgDepartment).all()}
