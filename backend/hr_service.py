"""人事业务：员工档案维护、请假登记。"""
from __future__ import annotations

from datetime import date, datetime
from io import BytesIO
from pathlib import Path
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from models import HrEmployee, HrLeaveRecord, User

HIRE_GRADES = ("A", "B", "C", "D")
LEAVE_TYPES = ("事假", "病假", "年假", "婚假", "产假", "丧假", "调休", "其他")
LEAVE_REASONS_PRESET = (
    "个人发展",
    "家庭原因",
    "薪资待遇",
    "工作环境",
    "合同到期",
    "试用不合格",
    "违纪辞退",
    "其他",
)


def _today() -> str:
    return date.today().isoformat()


def _norm_emp_no(value: str) -> str:
    return (value or "").strip().upper()


def _calc_days(start: str, end: str) -> float:
    try:
        s = date.fromisoformat(start[:10])
        e = date.fromisoformat(end[:10])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="日期格式应为 YYYY-MM-DD") from exc
    if e < s:
        raise HTTPException(status_code=400, detail="结束日期不能早于开始日期")
    return float((e - s).days + 1)


def get_employee(db: Session, employee_id: int) -> HrEmployee:
    row = db.query(HrEmployee).filter(HrEmployee.id == employee_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="员工不存在")
    return row


def create_employee(db: Session, data: dict) -> HrEmployee:
    emp_no = _norm_emp_no(data.get("employee_no") or "")
    name = (data.get("name") or "").strip()
    if not emp_no or not name:
        raise HTTPException(status_code=400, detail="工号和姓名必填")
    exists = db.query(HrEmployee).filter(HrEmployee.employee_no == emp_no).first()
    if exists:
        raise HTTPException(status_code=400, detail=f"工号已存在: {emp_no}")

    hire_grade = (data.get("hire_grade") or "").strip().upper() or None
    if hire_grade and hire_grade not in HIRE_GRADES:
        raise HTTPException(status_code=400, detail=f"入职评审等级应为 {', '.join(HIRE_GRADES)}")

    now = datetime.utcnow()
    lives = bool(data.get("lives_in_dorm"))
    row = HrEmployee(
        employee_no=emp_no,
        name=name,
        gender=(data.get("gender") or None),
        id_card=(data.get("id_card") or None),
        phone=(data.get("phone") or None),
        address=(data.get("address") or None),
        hire_date=(data.get("hire_date") or _today()),
        department=(data.get("department") or None),
        position=(data.get("position") or None),
        work_team=(data.get("work_team") or None),
        work_line=(data.get("work_line") or None),
        education=(data.get("education") or None),
        remark=(data.get("remark") or None),
        hire_grade=hire_grade,
        lives_in_dorm=lives,
        dorm_room=(data.get("dorm_room") or None) if lives else None,
        source="manual",
        status_locked=True,
        is_active=True,
        leave_date=None,
        leave_reason=None,
        synced_at=now,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def update_employee(db: Session, employee_id: int, data: dict) -> HrEmployee:
    row = get_employee(db, employee_id)
    now = datetime.utcnow()

    if "employee_no" in data and data["employee_no"] is not None:
        new_no = _norm_emp_no(str(data["employee_no"]))
        if new_no and new_no != row.employee_no:
            clash = (
                db.query(HrEmployee)
                .filter(HrEmployee.employee_no == new_no, HrEmployee.id != row.id)
                .first()
            )
            if clash:
                raise HTTPException(status_code=400, detail=f"工号已存在: {new_no}")
            row.employee_no = new_no

    text_fields = (
        "name",
        "gender",
        "id_card",
        "phone",
        "address",
        "hire_date",
        "department",
        "position",
        "work_team",
        "work_line",
        "education",
        "remark",
        "dorm_room",
    )
    for key in text_fields:
        if key in data:
            val = data[key]
            if isinstance(val, str):
                val = val.strip() or None
            setattr(row, key, val)

    if "hire_grade" in data:
        grade = (data.get("hire_grade") or "").strip().upper() or None
        if grade and grade not in HIRE_GRADES:
            raise HTTPException(status_code=400, detail=f"入职评审等级应为 {', '.join(HIRE_GRADES)}")
        row.hire_grade = grade

    if "lives_in_dorm" in data:
        row.lives_in_dorm = bool(data.get("lives_in_dorm"))
        if not row.lives_in_dorm:
            row.dorm_room = None

    if row.lives_in_dorm and not (row.dorm_room or "").strip():
        # 允许暂空宿舍号，但前端会提示
        pass

    row.updated_at = now
    db.commit()
    db.refresh(row)
    return row


def resign_employee(
    db: Session,
    employee_id: int,
    *,
    leave_date: Optional[str],
    leave_reason: str,
) -> HrEmployee:
    row = get_employee(db, employee_id)
    reason = (leave_reason or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="请填写离职原因")
    row.is_active = False
    row.leave_date = (leave_date or "").strip() or _today()
    row.leave_reason = reason
    row.status_locked = True
    row.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(row)
    return row


def rehire_employee(
    db: Session,
    employee_id: int,
    *,
    hire_date: Optional[str] = None,
    hire_grade: Optional[str] = None,
    clear_leave: bool = True,
) -> HrEmployee:
    row = get_employee(db, employee_id)
    row.is_active = True
    row.status_locked = True
    if hire_date:
        row.hire_date = hire_date.strip()
    if hire_grade is not None:
        grade = (hire_grade or "").strip().upper() or None
        if grade and grade not in HIRE_GRADES:
            raise HTTPException(status_code=400, detail=f"入职评审等级应为 {', '.join(HIRE_GRADES)}")
        row.hire_grade = grade
    if clear_leave:
        row.leave_date = None
        row.leave_reason = None
    row.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(row)
    return row


def list_leaves(
    db: Session,
    *,
    keyword: str = "",
    leave_type: str = "",
    status: str = "all",
    date_from: str = "",
    date_to: str = "",
    page: int = 1,
    page_size: int = 50,
) -> tuple[int, list[HrLeaveRecord]]:
    q = db.query(HrLeaveRecord)
    kw = (keyword or "").strip()
    if kw:
        like = f"%{kw}%"
        q = q.filter(
            or_(
                HrLeaveRecord.employee_no.ilike(like),
                HrLeaveRecord.employee_name.ilike(like),
                HrLeaveRecord.reason.ilike(like),
            )
        )
    lt = (leave_type or "").strip()
    if lt:
        q = q.filter(HrLeaveRecord.leave_type == lt)
    st = (status or "all").strip()
    if st in ("approved", "cancelled"):
        q = q.filter(HrLeaveRecord.status == st)
    df = (date_from or "").strip()
    if df:
        q = q.filter(HrLeaveRecord.end_date >= df)
    dt = (date_to or "").strip()
    if dt:
        q = q.filter(HrLeaveRecord.start_date <= dt)

    total = q.count()
    rows = (
        q.order_by(HrLeaveRecord.start_date.desc(), HrLeaveRecord.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return total, rows


def create_leave(db: Session, data: dict, *, created_by: str = "") -> HrLeaveRecord:
    employee_id = int(data.get("employee_id") or 0)
    emp = get_employee(db, employee_id)
    leave_type = (data.get("leave_type") or "事假").strip()
    if leave_type not in LEAVE_TYPES:
        raise HTTPException(status_code=400, detail=f"请假类型无效，可选: {', '.join(LEAVE_TYPES)}")
    start_date = (data.get("start_date") or "").strip()
    end_date = (data.get("end_date") or "").strip() or start_date
    if not start_date:
        raise HTTPException(status_code=400, detail="请选择请假开始日期")
    days = data.get("days")
    if days is None or days == "":
        days = _calc_days(start_date, end_date)
    else:
        days = float(days)
        if days <= 0:
            raise HTTPException(status_code=400, detail="请假天数须大于 0")
    reason = (data.get("reason") or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="请填写请假原因")

    now = datetime.utcnow()
    row = HrLeaveRecord(
        employee_id=emp.id,
        employee_no=emp.employee_no,
        employee_name=emp.name,
        leave_type=leave_type,
        start_date=start_date[:10],
        end_date=end_date[:10],
        days=days,
        reason=reason,
        status="approved",
        created_by=created_by or None,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def cancel_leave(db: Session, leave_id: int) -> HrLeaveRecord:
    row = db.query(HrLeaveRecord).filter(HrLeaveRecord.id == leave_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="请假记录不存在")
    row.status = "cancelled"
    row.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(row)
    return row


def delete_leave(db: Session, leave_id: int) -> None:
    row = db.query(HrLeaveRecord).filter(HrLeaveRecord.id == leave_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="请假记录不存在")
    db.delete(row)
    db.commit()


FALLBACK_ACCOUNT_ROLES = (
    ("admin", "系统管理员"),
    ("sales", "销售"),
    ("pmc", "PMC"),
    ("planner", "计划员"),
    ("purchasing", "采购"),
    ("warehouse", "仓储"),
    ("production", "生产"),
    ("quality", "品质"),
    ("finance", "财务"),
    ("hr", "人事"),
    ("engineering", "工程"),
    ("eng_importer", "工程导入"),
    ("eng_auditor", "工程审核"),
    ("floor", "产线扫码"),
    ("packing", "包装扫码"),
    ("dept", "部门账号"),
)
SCAN_LOCKED_ROLES = frozenset({"floor", "packing"})


def account_role_catalog(db: Session) -> list[dict]:
    from org_service import ensure_org_defaults, list_roles

    ensure_org_defaults(db)
    rows = list_roles(db, active_only=True)
    out = [{"code": r.code, "name": r.name or r.code} for r in rows]
    have = {x["code"] for x in out}
    for code, name in FALLBACK_ACCOUNT_ROLES:
        if code not in have:
            out.append({"code": code, "name": name})
    return out


def account_role_name(db: Session, code: Optional[str]) -> str:
    key = (code or "").strip()
    if not key:
        return ""
    for item in account_role_catalog(db):
        if item["code"] == key:
            return item["name"]
    return key


def is_global_admin_account(user: User) -> bool:
    """WGQ 等全局管理员账号：人事里角色/密码一律不可改。"""
    from system_auth import is_global_admin_username

    return is_global_admin_username(user.username or "")


def is_scan_role_locked(user: User) -> bool:
    """产线扫码 / 包装扫码专户：普通人事不可改，管理员可改。"""
    return (user.role or "").strip() in SCAN_LOCKED_ROLES


def can_manage_scan_accounts(*, actor_role: str, actor_username: str) -> bool:
    from system_auth import is_global_admin_username

    if is_global_admin_username(actor_username):
        return True
    return (actor_role or "").strip() == "admin"


def is_sys_account_locked(user: User) -> bool:
    """人事列表灰掉角色：仅全局管理员账号。扫码专户用 account_scan_locked。"""
    return is_global_admin_account(user)


def index_sys_users(db: Session) -> tuple[dict[str, User], dict[str, list[User]]]:
    by_username: dict[str, User] = {}
    by_display: dict[str, list[User]] = {}
    for row in db.query(User).all():
        uname = (row.username or "").strip().lower()
        if uname:
            by_username[uname] = row
        dname = (row.display_name or "").strip()
        if dname:
            by_display.setdefault(dname, []).append(row)
    return by_username, by_display


def match_sys_user(
    emp: HrEmployee,
    by_username: dict[str, User],
    by_display: dict[str, list[User]],
) -> Optional[User]:
    from user_service import is_foreign_company_account

    no = (emp.employee_no or "").strip().lower()
    if no and no in by_username:
        user = by_username[no]
        if is_foreign_company_account(user.username or ""):
            return None
        return user
    return None


def set_sys_account_role(db: Session, user: User, role: str, *, actor_role: str, actor_username: str) -> User:
    new_role = (role or "").strip()
    allowed = {x["code"] for x in account_role_catalog(db)}
    if not new_role or new_role not in allowed:
        raise HTTPException(status_code=400, detail="未知系统角色")
    if is_global_admin_account(user):
        raise HTTPException(status_code=403, detail="全局管理员角色不可改")
    if is_scan_role_locked(user) and not can_manage_scan_accounts(
        actor_role=actor_role, actor_username=actor_username
    ):
        raise HTTPException(status_code=403, detail="该账号角色已锁定（扫码专户，仅管理员可改）")
    if new_role == "admin" and (actor_role or "") != "admin":
        raise HTTPException(status_code=403, detail="仅管理员可授予系统管理员角色")
    if new_role in SCAN_LOCKED_ROLES and not can_manage_scan_accounts(
        actor_role=actor_role, actor_username=actor_username
    ):
        raise HTTPException(status_code=403, detail="扫码专户角色仅管理员可指定")
    user.role = new_role
    user.module_perms = None
    db.commit()
    db.refresh(user)
    return user


HR_ACCOUNT_INITIAL_PASSWORD = "888888"


def ensure_employee_sys_account(
    db: Session,
    emp: HrEmployee,
    *,
    role: str,
    username: Optional[str] = None,
    actor_role: str,
    actor_username: str,
) -> tuple[User, bool]:
    """为人事档案开通或更新系统账号。返回 (user, created)。"""
    from user_service import hash_password, is_foreign_company_account

    new_role = (role or "").strip()
    allowed = {x["code"] for x in account_role_catalog(db)}
    if not new_role or new_role not in allowed:
        raise HTTPException(status_code=400, detail="未知系统角色")
    if new_role == "admin" and (actor_role or "") != "admin":
        raise HTTPException(status_code=403, detail="仅管理员可授予系统管理员角色")
    if new_role in SCAN_LOCKED_ROLES and not can_manage_scan_accounts(
        actor_role=actor_role, actor_username=actor_username
    ):
        raise HTTPException(status_code=403, detail="扫码专户角色仅管理员可指定")

    uname = (username or emp.employee_no or "").strip()
    if not uname:
        raise HTTPException(status_code=400, detail="请填写系统账号（默认用工号）")
    if is_foreign_company_account(uname):
        raise HTTPException(status_code=400, detail="该账号属于其他公司种子账号，不能用于景立创人事开户")

    by_username, by_display = index_sys_users(db)
    existing = match_sys_user(emp, by_username, by_display)
    if not existing:
        existing = db.query(User).filter(User.username == uname).first()
    if not existing:
        existing = db.query(User).filter(User.username.ilike(uname)).first()

    if existing:
        if is_global_admin_account(existing):
            raise HTTPException(status_code=403, detail="全局管理员角色不可改")
        if is_scan_role_locked(existing) and not can_manage_scan_accounts(
            actor_role=actor_role, actor_username=actor_username
        ):
            raise HTTPException(status_code=403, detail="该账号角色已锁定（扫码专户，仅管理员可改）")
        existing.display_name = (emp.name or "").strip() or existing.display_name
        existing.department = ((emp.department or "").strip() or existing.department or "")[:16] or None
        existing.role = new_role
        existing.module_perms = None
        existing.is_active = True
        db.commit()
        db.refresh(existing)
        return existing, False

    row = User(
        username=uname,
        display_name=(emp.name or "").strip() or uname,
        password_hash=hash_password(HR_ACCOUNT_INITIAL_PASSWORD),
        role=new_role,
        department=((emp.department or "").strip()[:16] or None),
        is_active=True,
        must_change_password=True,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row, True


def reset_sys_account_password(
    db: Session,
    user: User,
    *,
    actor_username: str,
    actor_role: str = "",
) -> User:
    """人事重置登录密码为初始密码，下次登录须改密。"""
    from user_service import hash_password, is_foreign_company_account

    if is_global_admin_account(user):
        raise HTTPException(status_code=403, detail="全局管理员密码不可在此重置")
    if is_foreign_company_account(user.username or ""):
        raise HTTPException(status_code=403, detail="其他公司种子账号不能重置")
    if is_scan_role_locked(user) and not can_manage_scan_accounts(
        actor_role=actor_role, actor_username=actor_username
    ):
        raise HTTPException(status_code=403, detail="扫码专户仅管理员可重置密码")
    user.password_hash = hash_password(HR_ACCOUNT_INITIAL_PASSWORD)
    user.must_change_password = True
    user.is_active = True
    db.commit()
    db.refresh(user)
    return user


HR_PHOTO_DIR = Path(__file__).resolve().parent / "static" / "uploads" / "hr"
HR_PHOTO_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
HR_PHOTO_MAX_BYTES = 8 * 1024 * 1024
HR_PHOTO_SIZE = (295, 413)


def employee_photo_abs_path(emp: HrEmployee) -> Optional[Path]:
    rel = (getattr(emp, "photo_path", None) or "").strip()
    if not rel or ".." in rel:
        return None
    path = Path(__file__).resolve().parent / "static" / rel
    return path if path.is_file() else None


def save_employee_photo(db: Session, employee_id: int, data: bytes, filename: str) -> HrEmployee:
    emp = get_employee(db, employee_id)
    ext = Path(filename or "").suffix.lower()
    if ext not in HR_PHOTO_EXTS:
        raise HTTPException(status_code=400, detail="仅支持 jpg / png / webp 图片")
    if not data:
        raise HTTPException(status_code=400, detail="照片文件为空")
    if len(data) > HR_PHOTO_MAX_BYTES:
        raise HTTPException(status_code=400, detail="照片不能超过 8MB")
    try:
        from PIL import Image

        img = Image.open(BytesIO(data))
        img = img.convert("RGB")
        tw, th = HR_PHOTO_SIZE
        sw, sh = img.size
        if sw <= 0 or sh <= 0:
            raise ValueError("invalid")
        scale = max(tw / sw, th / sh)
        nw, nh = max(1, int(sw * scale)), max(1, int(sh * scale))
        img = img.resize((nw, nh), Image.Resampling.LANCZOS)
        left = max(0, (nw - tw) // 2)
        top = max(0, (nh - th) // 2)
        img = img.crop((left, top, left + tw, top + th))
        buf = BytesIO()
        img.save(buf, format="JPEG", quality=90)
        payload = buf.getvalue()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail="无法读取该图片") from exc

    HR_PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    rel = f"uploads/hr/{emp.id}.jpg"
    dest = Path(__file__).resolve().parent / "static" / rel
    dest.write_bytes(payload)
    emp.photo_path = rel
    emp.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(emp)
    return emp
