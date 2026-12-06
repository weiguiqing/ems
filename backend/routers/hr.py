"""人事管理：员工档案 + 请假"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from database import get_db
from hr_roster_sync import (
    get_roster_path,
    list_departments,
    list_work_lines,
    list_work_teams,
    mask_id_card,
    roster_accessible,
    sync_hr_roster,
)
from hr_service import (
    HIRE_GRADES,
    HR_ACCOUNT_INITIAL_PASSWORD,
    LEAVE_REASONS_PRESET,
    LEAVE_TYPES,
    account_role_catalog,
    cancel_leave,
    create_employee,
    create_leave,
    delete_leave,
    ensure_employee_sys_account,
    index_sys_users,
    is_scan_role_locked,
    is_sys_account_locked,
    list_leaves,
    match_sys_user,
    rehire_employee,
    resign_employee,
    reset_sys_account_password,
    save_employee_photo,
    employee_photo_abs_path,
    set_sys_account_role,
    update_employee,
)
from models import HrEmployee, HrLeaveRecord, User
from system_auth import (
    AuthPrincipal,
    deny_unless_action,
    require_hr_attendance,
    require_hr_staff,
    require_system_auth,
)
from user_service import is_foreign_company_account, is_local_unmatched_account

router = APIRouter(
    prefix="/api/hr",
    tags=["hr"],
    dependencies=[Depends(require_system_auth)],
)


class HrEmployeeOut(BaseModel):
    id: int
    employee_no: str
    name: str
    gender: Optional[str] = None
    id_card: Optional[str] = None
    id_card_masked: Optional[str] = None
    age: Optional[float] = None
    age_band: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    hire_date: Optional[str] = None
    tenure_years: Optional[float] = None
    tenure_band: Optional[str] = None
    department: Optional[str] = None
    position: Optional[str] = None
    work_team: Optional[str] = None
    work_line: Optional[str] = None
    education: Optional[str] = None
    remark: Optional[str] = None
    hire_grade: Optional[str] = None
    leave_date: Optional[str] = None
    leave_reason: Optional[str] = None
    lives_in_dorm: bool = False
    dorm_room: Optional[str] = None
    source: str = "roster"
    status_locked: bool = False
    is_active: bool = True
    synced_at: Optional[datetime] = None
    account_id: Optional[int] = None
    account_username: Optional[str] = None
    account_role: Optional[str] = None
    account_role_name: Optional[str] = None
    account_locked: bool = False
    account_scan_locked: bool = False
    account_only: bool = False
    account_created: bool = False
    account_initial_password: Optional[str] = None
    has_photo: bool = False

    class Config:
        from_attributes = True


class HrEmployeesPage(BaseModel):
    total: int
    items: list[HrEmployeeOut]


class HrEmployeePickOut(BaseModel):
    """请假选人：仅工号/姓名/部门，不含档案敏感字段。"""

    id: int
    employee_no: str
    name: str
    department: Optional[str] = None


class HrEmployeePickPage(BaseModel):
    total: int
    items: list[HrEmployeePickOut]


class HrLeaveMetaOut(BaseModel):
    leave_types: list[str] = list(LEAVE_TYPES)
    leave_reason_presets: list[str] = list(LEAVE_REASONS_PRESET)


class HrAccountRoleOpt(BaseModel):
    code: str
    name: str


class HrMetaOut(BaseModel):
    roster_path: str
    accessible: bool
    active_count: int = 0
    total_count: int = 0
    dorm_count: int = 0
    last_synced_at: Optional[datetime] = None
    departments: list[str] = []
    positions: list[str] = []
    work_teams: list[str] = []
    work_lines: list[str] = []
    hire_grades: list[str] = list(HIRE_GRADES)
    leave_types: list[str] = list(LEAVE_TYPES)
    leave_reason_presets: list[str] = list(LEAVE_REASONS_PRESET)
    account_roles: list[HrAccountRoleOpt] = []


class HrSyncResult(BaseModel):
    path: str
    parsed: int
    created: int
    updated: int
    inactivated: int
    active_count: int
    dorm_count: int = 0
    dorm_matched: int = 0
    dorm_total: int = 0
    dorm_cleared: int = 0
    dorm_unmatched: list[str] = []
    synced_at: str


class HrEmployeeCreate(BaseModel):
    employee_no: str
    name: str
    gender: Optional[str] = None
    id_card: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    hire_date: Optional[str] = None
    department: Optional[str] = None
    position: Optional[str] = None
    work_team: Optional[str] = None
    work_line: Optional[str] = None
    education: Optional[str] = None
    remark: Optional[str] = None
    hire_grade: Optional[str] = None
    lives_in_dorm: bool = False
    dorm_room: Optional[str] = None


class HrEmployeeUpdate(BaseModel):
    employee_no: Optional[str] = None
    name: Optional[str] = None
    gender: Optional[str] = None
    id_card: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    hire_date: Optional[str] = None
    department: Optional[str] = None
    position: Optional[str] = None
    work_team: Optional[str] = None
    work_line: Optional[str] = None
    education: Optional[str] = None
    remark: Optional[str] = None
    hire_grade: Optional[str] = None
    lives_in_dorm: Optional[bool] = None
    dorm_room: Optional[str] = None


class HrAccountRoleBody(BaseModel):
    role: str = Field(..., min_length=1)
    user_id: Optional[int] = None
    employee_id: Optional[int] = None
    username: Optional[str] = None


class HrAccountResetBody(BaseModel):
    user_id: Optional[int] = None
    employee_id: Optional[int] = None


class HrResignBody(BaseModel):
    leave_date: Optional[str] = None
    leave_reason: str = Field(..., min_length=1)


class HrRehireBody(BaseModel):
    hire_date: Optional[str] = None
    hire_grade: Optional[str] = None
    clear_leave: bool = True


class HrLeaveOut(BaseModel):
    id: int
    employee_id: int
    employee_no: str
    employee_name: str
    leave_type: str
    start_date: str
    end_date: str
    days: float
    reason: Optional[str] = None
    status: str
    created_by: Optional[str] = None
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class HrLeavesPage(BaseModel):
    total: int
    items: list[HrLeaveOut]


class HrLeaveCreate(BaseModel):
    employee_id: int
    leave_type: str = "事假"
    start_date: str
    end_date: Optional[str] = None
    days: Optional[float] = None
    reason: str = Field(..., min_length=1)


def _account_fields(user: Optional[User], labels: dict[str, str]) -> dict:
    if not user:
        return {
            "account_id": None,
            "account_username": None,
            "account_role": None,
            "account_role_name": None,
            "account_locked": False,
            "account_scan_locked": False,
            "account_only": False,
        }
    code = (user.role or "").strip() or None
    return {
        "account_id": user.id,
        "account_username": user.username,
        "account_role": code,
        "account_role_name": labels.get(code or "", code),
        "account_locked": is_sys_account_locked(user),
        "account_scan_locked": is_scan_role_locked(user),
        "account_only": False,
    }


def _to_out(
    row: HrEmployee,
    user: Optional[User] = None,
    labels: Optional[dict[str, str]] = None,
) -> HrEmployeeOut:
    labels = labels or {}
    return HrEmployeeOut(
        id=row.id,
        employee_no=row.employee_no,
        name=row.name,
        gender=row.gender,
        id_card=row.id_card,
        id_card_masked=mask_id_card(row.id_card),
        age=row.age,
        age_band=row.age_band,
        phone=row.phone,
        address=row.address,
        hire_date=row.hire_date,
        tenure_years=row.tenure_years,
        tenure_band=row.tenure_band,
        department=row.department,
        position=row.position,
        work_team=getattr(row, "work_team", None),
        work_line=getattr(row, "work_line", None),
        education=row.education,
        remark=row.remark,
        hire_grade=getattr(row, "hire_grade", None),
        leave_date=getattr(row, "leave_date", None),
        leave_reason=getattr(row, "leave_reason", None),
        lives_in_dorm=bool(getattr(row, "lives_in_dorm", False)),
        dorm_room=getattr(row, "dorm_room", None),
        source=getattr(row, "source", None) or "roster",
        status_locked=bool(getattr(row, "status_locked", False)),
        is_active=bool(row.is_active),
        synced_at=row.synced_at,
        has_photo=bool((getattr(row, "photo_path", None) or "").strip() and employee_photo_abs_path(row)),
        **_account_fields(user, labels),
    )


def _account_only_out(user: User, labels: dict[str, str]) -> HrEmployeeOut:
    code = (user.role or "").strip() or None
    return HrEmployeeOut(
        id=0,
        employee_no=user.username,
        name=user.display_name or user.username,
        department=user.department,
        source="account",
        is_active=bool(user.is_active),
        account_id=user.id,
        account_username=user.username,
        account_role=code,
        account_role_name=labels.get(code or "", code),
        account_locked=is_sys_account_locked(user),
        account_scan_locked=is_scan_role_locked(user),
        account_only=True,
    )


def _leave_out(row: HrLeaveRecord) -> HrLeaveOut:
    return HrLeaveOut(
        id=row.id,
        employee_id=row.employee_id,
        employee_no=row.employee_no,
        employee_name=row.employee_name,
        leave_type=row.leave_type,
        start_date=row.start_date,
        end_date=row.end_date,
        days=row.days,
        reason=row.reason,
        status=row.status,
        created_by=row.created_by,
        created_at=row.created_at,
    )


@router.get("/employees/meta", response_model=HrMetaOut)
def employees_meta(
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_hr_staff),
):
    path = get_roster_path()
    last = (
        db.query(HrEmployee.synced_at)
        .order_by(HrEmployee.synced_at.desc())
        .limit(1)
        .scalar()
    )
    catalog = account_role_catalog(db)
    db.commit()
    return HrMetaOut(
        roster_path=str(path),
        accessible=roster_accessible(path),
        active_count=db.query(HrEmployee).filter(HrEmployee.is_active.is_(True)).count(),
        total_count=db.query(HrEmployee).count(),
        dorm_count=db.query(HrEmployee).filter(HrEmployee.lives_in_dorm.is_(True)).count(),
        last_synced_at=last,
        departments=_merged_departments(db),
        positions=_merged_positions(db),
        work_teams=_merged_work_teams(db),
        work_lines=_merged_work_lines(db),
        account_roles=catalog,
    )


@router.get("/employees/pick", response_model=HrEmployeePickPage)
def pick_employees(
    keyword: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """考勤请假选人：仅返回在职 id/工号/姓名/部门（有考勤或档案查看权即可）。"""
    if not (
        principal.has_action("hr-attendance", "view")
        or principal.has_action("hr-staff", "view")
    ):
        raise HTTPException(status_code=403, detail="无此操作权限")
    q = db.query(HrEmployee).filter(HrEmployee.is_active.is_(True))
    kw = (keyword or "").strip()
    if kw:
        like = f"%{kw}%"
        q = q.filter(
            or_(
                HrEmployee.employee_no.ilike(like),
                HrEmployee.name.ilike(like),
                HrEmployee.department.ilike(like),
            )
        )
    total = q.count()
    rows = (
        q.order_by(HrEmployee.employee_no.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return HrEmployeePickPage(
        total=total,
        items=[
            HrEmployeePickOut(
                id=r.id,
                employee_no=r.employee_no or "",
                name=r.name or "",
                department=r.department or "",
            )
            for r in rows
        ],
    )


def _uniq_labels(*groups: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for group in groups:
        for raw in group:
            name = (raw or "").strip()
            if name and name not in seen:
                seen.add(name)
                out.append(name)
    return out


def _merged_departments(db: Session) -> list[str]:
    org_names: list[str] = []
    try:
        from org_service import list_departments as org_list_departments

        org_names = [d.name for d in org_list_departments(db, active_only=True)]
    except Exception:
        pass
    return _uniq_labels(org_names, list_departments(db))


def _merged_positions(db: Session) -> list[str]:
    org_names: list[str] = []
    try:
        from org_service import list_positions as org_list_positions

        org_names = [p.name for p in org_list_positions(db, active_only=True)]
    except Exception:
        pass
    emp_names = [
        r[0]
        for r in db.query(HrEmployee.position).filter(HrEmployee.position.isnot(None)).distinct().all()
        if r[0]
    ]
    return _uniq_labels(org_names, emp_names)


def _merged_work_teams(db: Session) -> list[str]:
    return _uniq_labels(["甲班", "乙班", "丙班"], list_work_teams(db))


def _merged_work_lines(db: Session) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    try:
        from mrs_master_service import list_prod_lines

        for row in list_prod_lines():
            label = (row.get("line_no") or "").strip()
            if label and label not in seen:
                seen.add(label)
                out.append(label)
    except Exception:
        pass
    for name in list_work_lines(db):
        if name not in seen:
            seen.add(name)
            out.append(name)
    return out


@router.get("/employees", response_model=HrEmployeesPage)
def list_employees(
    keyword: str = "",
    department: str = "",
    work_team: str = "",
    work_line: str = "",
    account_role: str = "",
    active: str = Query("all", pattern="^(all|active|inactive)$"),
    dorm: str = Query("all", pattern="^(all|yes|no)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=5000),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_hr_staff),
):
    q = db.query(HrEmployee)
    kw = (keyword or "").strip()
    if kw:
        like = f"%{kw}%"
        q = q.filter(
            or_(
                HrEmployee.employee_no.ilike(like),
                HrEmployee.name.ilike(like),
                HrEmployee.phone.ilike(like),
                HrEmployee.id_card.ilike(like),
                HrEmployee.dorm_room.ilike(like),
                HrEmployee.work_team.ilike(like),
                HrEmployee.work_line.ilike(like),
                HrEmployee.position.ilike(like),
            )
        )
    dept = (department or "").strip()
    if dept:
        q = q.filter(HrEmployee.department == dept)
    team = (work_team or "").strip()
    if team:
        q = q.filter(HrEmployee.work_team == team)
    line = (work_line or "").strip()
    if line:
        q = q.filter(HrEmployee.work_line == line)
    if active == "active":
        q = q.filter(HrEmployee.is_active.is_(True))
    elif active == "inactive":
        q = q.filter(HrEmployee.is_active.is_(False))
    if dorm == "yes":
        q = q.filter(HrEmployee.lives_in_dorm.is_(True))
    elif dorm == "no":
        q = q.filter(HrEmployee.lives_in_dorm.is_(False))

    emp_rows = q.order_by(HrEmployee.is_active.desc(), HrEmployee.employee_no.asc()).all()
    labels = {x["code"]: x["name"] for x in account_role_catalog(db)}
    by_username, by_display = index_sys_users(db)
    matched_ids: set[int] = set()
    items: list[HrEmployeeOut] = []
    role_filter = (account_role or "").strip()
    for row in emp_rows:
        user = match_sys_user(row, by_username, by_display)
        if user:
            matched_ids.add(user.id)
        out = _to_out(row, user, labels)
        if role_filter and (out.account_role or "") != role_filter:
            continue
        items.append(out)

    hr_only = bool(dept or team or line or (dorm in ("yes", "no")))
    if not hr_only:
        kw_l = kw.lower()
        for user in by_username.values():
            if user.id in matched_ids:
                continue
            if is_foreign_company_account(user.username or ""):
                continue
            if not is_local_unmatched_account(user.username or ""):
                continue
            if active == "active" and not user.is_active:
                continue
            if active == "inactive" and user.is_active:
                continue
            if kw_l:
                blob = f"{user.username} {user.display_name or ''}".lower()
                if kw_l not in blob:
                    continue
            code = (user.role or "").strip()
            if role_filter and code != role_filter:
                continue
            items.append(_account_only_out(user, labels))

    total = len(items)
    start = (page - 1) * page_size
    return HrEmployeesPage(total=total, items=items[start : start + page_size])


@router.post("/account-role", response_model=HrEmployeeOut)
def api_set_account_role(
    body: HrAccountRoleBody,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, "hr-staff", "edit")
    labels = {x["code"]: x["name"] for x in account_role_catalog(db)}
    created = False
    user = None
    emp = None
    if body.employee_id:
        emp = db.query(HrEmployee).filter(HrEmployee.id == body.employee_id).first()
        if not emp:
            raise HTTPException(status_code=404, detail="员工不存在")
        user, created = ensure_employee_sys_account(
            db,
            emp,
            role=body.role,
            username=body.username,
            actor_role=principal.role,
            actor_username=principal.username,
        )
    elif body.user_id:
        user = db.query(User).filter(User.id == body.user_id).first()
        if not user:
            raise HTTPException(status_code=404, detail="系统账号不存在")
        user = set_sys_account_role(
            db,
            user,
            body.role,
            actor_role=principal.role,
            actor_username=principal.username,
        )
        emp = (
            db.query(HrEmployee)
            .filter(HrEmployee.employee_no.ilike(user.username))
            .first()
        )
    else:
        raise HTTPException(status_code=400, detail="请指定员工或系统账号")

    if emp:
        out = _to_out(emp, user, labels)
    else:
        out = _account_only_out(user, labels)
    if created:
        out.account_created = True
        out.account_initial_password = HR_ACCOUNT_INITIAL_PASSWORD
    return out


@router.post("/account-reset-password", response_model=HrEmployeeOut)
def api_reset_account_password(
    body: HrAccountResetBody,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, "hr-staff", "edit")
    labels = {x["code"]: x["name"] for x in account_role_catalog(db)}
    user = None
    emp = None
    if body.employee_id:
        emp = db.query(HrEmployee).filter(HrEmployee.id == body.employee_id).first()
        if not emp:
            raise HTTPException(status_code=404, detail="员工不存在")
        by_username, by_display = index_sys_users(db)
        user = match_sys_user(emp, by_username, by_display)
        if not user:
            user = db.query(User).filter(User.username.ilike(emp.employee_no)).first()
    elif body.user_id:
        user = db.query(User).filter(User.id == body.user_id).first()
        if user:
            emp = (
                db.query(HrEmployee)
                .filter(HrEmployee.employee_no.ilike(user.username))
                .first()
            )
    else:
        raise HTTPException(status_code=400, detail="请指定员工或系统账号")
    if not user:
        raise HTTPException(status_code=404, detail="该人员尚未开通系统账号")
    user = reset_sys_account_password(
        db,
        user,
        actor_username=principal.username,
        actor_role=principal.role or "",
    )
    if emp:
        out = _to_out(emp, user, labels)
    else:
        out = _account_only_out(user, labels)
    out.account_created = False
    out.account_initial_password = HR_ACCOUNT_INITIAL_PASSWORD
    return out


@router.post("/employees/sync", response_model=HrSyncResult)
def sync_employees(
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, "hr-staff", "edit")
    try:
        result = sync_hr_roster(db)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"同步失败: {exc}") from exc
    return HrSyncResult(**result)


@router.get("/employees/{employee_id}", response_model=HrEmployeeOut)
def get_employee_detail(
    employee_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_hr_staff),
):
    row = db.query(HrEmployee).filter(HrEmployee.id == employee_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="员工不存在")
    return _to_out(row)


@router.post("/employees", response_model=HrEmployeeOut)
def api_create_employee(
    body: HrEmployeeCreate,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, "hr-staff", "add")
    row = create_employee(db, body.model_dump())
    return _to_out(row)


@router.patch("/employees/{employee_id}", response_model=HrEmployeeOut)
def api_update_employee(
    employee_id: int,
    body: HrEmployeeUpdate,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, "hr-staff", "edit")
    row = update_employee(db, employee_id, body.model_dump(exclude_unset=True))
    return _to_out(row)


@router.post("/employees/{employee_id}/resign", response_model=HrEmployeeOut)
def api_resign(
    employee_id: int,
    body: HrResignBody,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, "hr-staff", "edit")
    row = resign_employee(
        db,
        employee_id,
        leave_date=body.leave_date,
        leave_reason=body.leave_reason,
    )
    return _to_out(row)


@router.post("/employees/{employee_id}/rehire", response_model=HrEmployeeOut)
def api_rehire(
    employee_id: int,
    body: HrRehireBody = HrRehireBody(),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, "hr-staff", "edit")
    row = rehire_employee(
        db,
        employee_id,
        hire_date=body.hire_date,
        hire_grade=body.hire_grade,
        clear_leave=body.clear_leave,
    )
    return _to_out(row)


@router.post("/employees/{employee_id}/photo", response_model=HrEmployeeOut)
async def api_upload_employee_photo(
    employee_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, "hr-staff", "edit")
    raw = await file.read()
    row = save_employee_photo(db, employee_id, raw, file.filename or "photo.jpg")
    return _to_out(row)


@router.get("/employees/{employee_id}/photo")
def api_get_employee_photo(
    employee_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_hr_staff),
):
    row = db.query(HrEmployee).filter(HrEmployee.id == employee_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="员工不存在")
    path = employee_photo_abs_path(row)
    if not path:
        raise HTTPException(status_code=404, detail="尚未导入照片")
    return FileResponse(path, media_type="image/jpeg", filename=f"{row.employee_no}.jpg")


@router.get("/leaves/meta", response_model=HrLeaveMetaOut)
def leaves_meta(principal: AuthPrincipal = Depends(require_hr_attendance)):
    return HrLeaveMetaOut()


@router.get("/leaves", response_model=HrLeavesPage)
def api_list_leaves(
    keyword: str = "",
    leave_type: str = "",
    status: str = Query("all", pattern="^(all|approved|cancelled)$"),
    date_from: str = "",
    date_to: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=5000),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_hr_attendance),
):
    total, rows = list_leaves(
        db,
        keyword=keyword,
        leave_type=leave_type,
        status=status,
        date_from=date_from,
        date_to=date_to,
        page=page,
        page_size=page_size,
    )
    return HrLeavesPage(total=total, items=[_leave_out(r) for r in rows])


@router.post("/leaves", response_model=HrLeaveOut)
def api_create_leave(
    body: HrLeaveCreate,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, "hr-attendance", "add")
    row = create_leave(
        db,
        body.model_dump(),
        created_by=principal.display_name or principal.username,
    )
    return _leave_out(row)


@router.post("/leaves/{leave_id}/cancel", response_model=HrLeaveOut)
def api_cancel_leave(
    leave_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, "hr-attendance", "edit")
    return _leave_out(cancel_leave(db, leave_id))


@router.delete("/leaves/{leave_id}")
def api_delete_leave(
    leave_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, "hr-attendance", "delete")
    delete_leave(db, leave_id)
    return {"ok": True}
