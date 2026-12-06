from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from models import User
from schemas import AuthStatus, LoginResponse, PasswordChangeIn, SystemLogin
from system_auth import (
    AuthPrincipal,
    _attach_pages,
    authenticate_user,
    create_token,
    invalidate_auth_cache,
    parse_token,
    require_system_auth,
    token_must_change_password,
    user_must_change_password,
)
from ui_pref_service import get_ui_pref, put_ui_pref
from user_service import hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


class UiPrefOut(BaseModel):
    pref_key: str
    payload: dict[str, Any] = Field(default_factory=dict)


class UiPrefIn(BaseModel):
    payload: dict[str, Any] = Field(default_factory=dict)


def _auth_status(principal, must_change_password: bool = False) -> AuthStatus:
    return AuthStatus(
        authenticated=True,
        username=principal.username,
        role=principal.role,
        department=principal.department,
        display_name=principal.display_name,
        must_change_password=must_change_password,
        module_pages=list(getattr(principal, "pages", None) or []),
        module_pages_mode=getattr(principal, "pages_mode", None) or "role",
        module_actions=dict(getattr(principal, "actions", None) or {}),
    )


@router.get("/status", response_model=AuthStatus)
def auth_status(x_auth_token: Optional[str] = Header(None, alias="X-Auth-Token")):
    token = x_auth_token or ""
    principal = parse_token(token)
    if not principal:
        return AuthStatus(authenticated=False)
    return _auth_status(principal, token_must_change_password(token))


@router.post("/login", response_model=LoginResponse)
def login(payload: SystemLogin, db: Session = Depends(get_db)):
    principal, must_change = authenticate_user(db, payload.username, payload.password)
    if not principal:
        raise HTTPException(status_code=401, detail="账号或密码错误")
    message = "登录成功，请先修改初始密码" if must_change else "登录成功"
    return LoginResponse(
        token=create_token(principal),
        message=message,
        username=principal.username,
        role=principal.role,
        department=principal.department,
        display_name=principal.display_name,
        must_change_password=must_change,
        module_pages=list(getattr(principal, "pages", None) or []),
        module_pages_mode=getattr(principal, "pages_mode", None) or "role",
        module_actions=dict(getattr(principal, "actions", None) or {}),
    )


@router.get("/me", response_model=AuthStatus)
def me(principal=Depends(require_system_auth)):
    return _auth_status(principal, user_must_change_password(principal.user_id))


@router.get("/ui-prefs/{pref_key}", response_model=UiPrefOut)
def read_ui_pref(
    pref_key: str,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    if principal.user_id <= 0:
        return UiPrefOut(pref_key=pref_key, payload={})
    return UiPrefOut(pref_key=pref_key, payload=get_ui_pref(db, principal.user_id, pref_key))


@router.put("/ui-prefs/{pref_key}", response_model=UiPrefOut)
def write_ui_pref(
    pref_key: str,
    body: UiPrefIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    if principal.user_id <= 0:
        raise HTTPException(status_code=400, detail="当前账号不支持保存界面偏好")
    try:
        payload = put_ui_pref(db, principal.user_id, pref_key, body.payload or {})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return UiPrefOut(pref_key=pref_key, payload=payload)


@router.post("/change-password", response_model=LoginResponse)
def change_password(
    body: PasswordChangeIn,
    db: Session = Depends(get_db),
    principal=Depends(require_system_auth),
):
    if principal.user_id == 0:
        raise HTTPException(status_code=400, detail="配置管理员账号请在系统配置中修改密码")
    row = db.query(User).filter(User.id == principal.user_id, User.is_active.is_(True)).first()
    if not row:
        raise HTTPException(status_code=404, detail="用户不存在")
    if not verify_password(body.old_password, row.password_hash):
        raise HTTPException(status_code=400, detail="原密码错误")
    if body.old_password == body.new_password:
        raise HTTPException(status_code=400, detail="新密码不能与原密码相同")
    row.password_hash = hash_password(body.new_password)
    row.must_change_password = False
    db.commit()
    invalidate_auth_cache(user_id=principal.user_id)
    principal.display_name = row.display_name or row.username
    principal = _attach_pages(principal, user=row, db=db)
    return LoginResponse(
        token=create_token(principal),
        message="密码已修改",
        username=principal.username,
        role=principal.role,
        department=principal.department,
        display_name=principal.display_name,
        must_change_password=False,
        module_pages=list(getattr(principal, "pages", None) or []),
        module_pages_mode=getattr(principal, "pages_mode", None) or "role",
        module_actions=dict(getattr(principal, "actions", None) or {}),
    )
