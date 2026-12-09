import hashlib
import hmac
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from fastapi import Depends, Header, HTTPException, Query
from sqlalchemy.orm import Session

from config import load_config
from database import SessionLocal
from user_service import get_user_by_username, verify_password

TOKEN_TTL_SECONDS = 12 * 3600
_TOKEN_SALT = "ems-system-v2"
# 鉴权结果短缓存：避免中间件 + Depends 每请求各开一次库连接
_AUTH_CACHE_TTL = 45.0
_auth_cache_lock = threading.Lock()
_auth_cache: Dict[str, Tuple[float, "AuthPrincipal", bool]] = {}

# 数据看板（出货对照）仅开放给这些账号
DASHBOARD_VIEWER_USERNAMES = frozenset({"dx001", "dx002", "dx003", "wgq"})


@dataclass
class AuthPrincipal:
    user_id: int
    username: str
    role: str
    department: Optional[str] = None
    display_name: str = ""
    pages: List[str] = field(default_factory=list)
    pages_mode: str = "role"
    actions: dict = field(default_factory=dict)

    @property
    def is_admin(self) -> bool:
        return self.role == "admin" or self.user_id == 0

    def has_page(self, *keys: str) -> bool:
        if self.is_admin:
            return True
        have = set(self.pages or [])
        return any((k or "") in have for k in keys)

    def has_action(self, page: str, *actions: str) -> bool:
        """MRS：某界面是否具备查看/新增/修改/删除/审核/反审核/导出。"""
        if self.is_admin:
            return True
        page = (page or "").strip()
        if not page:
            return False
        matrix = self.actions or {}
        have = set(matrix.get(page) or [])
        if not actions:
            return "view" in have or self.has_page(page)
        if not matrix:
            return self.has_page(page)
        return any((a or "") in have for a in actions)

    @property
    def is_floor(self) -> bool:
        return self.role == "floor"

    @property
    def hide_customer_name(self) -> bool:
        """生产班长等角色：界面/接口只露客户代码，不露客户名称。"""
        return self.role in ("smtlineleader",)

    @property
    def is_packing(self) -> bool:
        """仅包装入库扫码（无工序扫码）"""
        return self.role == "packing"

    @property
    def can_ship(self) -> bool:
        return self.role in ("admin", "planner", "warehouse")

    @property
    def is_warehouse(self) -> bool:
        return self.role in ("admin", "warehouse", "pmc", "eng_auditor")

    @property
    def can_approve_inbound(self) -> bool:
        """入库审核：仓管可录入，管理员 / PMC 审核后才加库存。"""
        return self.role in ("admin", "pmc")

    @property
    def is_planner(self) -> bool:
        return self.role in ("admin", "planner")

    @property
    def is_engineering(self) -> bool:
        return self.role == "engineering"

    @property
    def is_eng_auditor(self) -> bool:
        return self.role == "eng_auditor"

    @property
    def can_eng_import(self) -> bool:
        """导入 BOM / 坐标 / Gerber / 位号图"""
        return self.role in ("admin", "planner", "engineering")

    @property
    def can_eng_audit(self) -> bool:
        """审核机型资料、确认贴装主数据"""
        return self.role in ("admin", "planner", "eng_auditor")

    @property
    def can_eng_view(self) -> bool:
        return self.role in ("admin", "planner", "engineering", "eng_auditor")

    @property
    def can_eng_confirm_order(self) -> bool:
        """工程订单核对：角色闸 + 页面闸（admin/pmc 仅角色即可）。"""
        name = (self.username or "").strip().lower()
        if self.is_admin or is_global_admin_username(name):
            return True
        if self.role not in (
            "pmc",
            "planner",
            "engineering",
            "eng_importer",
            "eng_auditor",
        ):
            return False
        if self.role == "pmc":
            return True
        return self.has_page("eng-order-confirm")

    @property
    def is_dept(self) -> bool:
        return self.role == "dept"

    @property
    def is_hr(self) -> bool:
        """是否具备任一人事页（兼容旧入口）。具体接口须按 hr-staff / hr-attendance 分权。"""
        return self.role in ("admin", "hr", "pmc") or self.has_page("hr-staff", "hr-attendance")

    # —— 流程图泳道角色（阶段 0 起）——
    @property
    def is_sales(self) -> bool:
        return self.role in ("admin", "sales", "pmc")

    @property
    def is_purchasing(self) -> bool:
        return self.role in ("admin", "purchasing", "pmc", "planner")

    @property
    def is_production(self) -> bool:
        return self.role in ("admin", "production", "planner", "pmc", "floor")

    @property
    def is_quality(self) -> bool:
        return self.role in ("admin", "quality", "pmc", "eng_auditor")

    @property
    def is_finance(self) -> bool:
        return self.role in ("admin", "finance")

    @property
    def can_view_dashboard(self) -> bool:
        return (self.username or "").strip().lower() in DASHBOARD_VIEWER_USERNAMES


def get_login_username() -> str:
    return (load_config().get("login_username") or "admin").strip()


def get_login_password() -> str:
    cfg = load_config()
    return (cfg.get("login_password") or cfg.get("dashboard_password") or "").strip()


def _attach_pages(principal: AuthPrincipal, user=None, db=None) -> AuthPrincipal:
    """MRS：未单独开权时，按角色勾选的模块下发页面权限。"""
    try:
        from module_perm_service import effective_actions, role_default_actions

        if principal.user_id == 0:
            acts = role_default_actions("admin", principal.username)
            principal.actions = acts
            principal.pages = sorted(k for k, v in acts.items() if "view" in v)
            principal.pages_mode = "role"
            return principal
        if user is None and db is not None:
            from models import User

            user = db.query(User).filter(User.id == principal.user_id).first()
        if user is not None:
            acts, mode = effective_actions(user, db)
            principal.actions = acts
            principal.pages = sorted(k for k, v in acts.items() if "view" in v)
            principal.pages_mode = mode
    except Exception:
        pass
    return principal


def deny_unless_action(principal: AuthPrincipal, page: str, *actions: str) -> None:
    if principal.has_action(page, *actions):
        return
    raise HTTPException(status_code=403, detail="无此操作权限")


def deny_unless_any_page(principal: AuthPrincipal, pages: list[str] | tuple[str, ...], *actions: str) -> None:
    """pages 中任一页具备指定动作即通过（admin 放行）。"""
    if principal.is_admin:
        return
    for p in pages:
        if principal.has_action(p, *actions):
            return
    raise HTTPException(status_code=403, detail="无此操作权限")


def require_page_action(page: str, *actions: str):
    """FastAPI 依赖：当前账号须对 page 具备指定 MRS 动作之一（admin 放行）。"""

    def _dep(principal: AuthPrincipal = Depends(require_system_auth)) -> AuthPrincipal:
        deny_unless_action(principal, page, *actions)
        return principal

    return _dep


def require_any_page_action(pages: list[str] | tuple[str, ...], *actions: str):
    """FastAPI 依赖：pages 中任一页具备指定动作即通过。"""

    def _dep(principal: AuthPrincipal = Depends(require_system_auth)) -> AuthPrincipal:
        deny_unless_any_page(principal, pages, *actions)
        return principal

    return _dep


def verify_config_admin(username: str, password: str) -> bool:
    expected_user = get_login_username()
    expected_pwd = get_login_password()
    if not expected_user or not expected_pwd:
        return False
    # compare_digest 对 str 仅支持 ASCII；中文账号会直接 TypeError → 登录页「服务暂时不可用」
    try:
        u_ok = secrets.compare_digest(
            (username or "").strip().encode("utf-8"),
            str(expected_user).encode("utf-8"),
        )
        p_ok = secrets.compare_digest(
            (password or "").encode("utf-8"),
            str(expected_pwd).encode("utf-8"),
        )
        return u_ok and p_ok
    except (TypeError, ValueError):
        return False



def authenticate_user(db: Session, username: str, password: str) -> Tuple[Optional[AuthPrincipal], bool]:
    username = username.strip()
    row = get_user_by_username(db, username)
    # 工号登录为主；也允许唯一姓名（display_name）登录，避免填「李涛」却账号是 60541 时直接撞死
    if not row:
        from models import User

        name_hits = (
            db.query(User)
            .filter(User.display_name == username, User.is_active.is_(True))
            .limit(2)
            .all()
        )
        if len(name_hits) == 1:
            row = name_hits[0]
    if row and verify_password(password, row.password_hash):
        return _attach_pages(
            AuthPrincipal(
                user_id=row.id,
                username=row.username,
                role=row.role,
                department=row.department,
                display_name=row.display_name or row.username,
            ),
            user=row,
            db=db,
        ), row.must_change_password
    # 同名员工账号已存在时，禁止用配置管理员密码回退成 admin（避免 WGQ 等被升权）
    from models import User

    if (
        db.query(User).filter(User.username == username).first()
        or db.query(User).filter(User.display_name == username).first()
    ):
        return None, False
    if verify_config_admin(username, password):
        return AuthPrincipal(
            user_id=0,
            username=get_login_username(),
            role="admin",
            department=None,
            display_name=get_login_username(),
        ), False
    return None, False



def _signing_key() -> bytes:
    secret = f"{get_login_username()}:{get_login_password()}"
    return hashlib.sha256(f"{_TOKEN_SALT}:{secret}".encode()).digest()


def create_token(principal: AuthPrincipal) -> str:
    ts = int(time.time())
    # X-Auth-Token 走 HTTP 头，只能是 latin-1。部门等中文不进 token（parse 时从库重载）。
    # 旧版曾把 department 明文写入，含中文时浏览器 fetch 会直接 Failed to fetch。
    payload = f"{ts}.{principal.user_id}.{principal.role}."
    sig = hmac.new(_signing_key(), payload.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def _verify_legacy_token(token: str) -> Optional[AuthPrincipal]:
    if "." not in token:
        return None
    parts = token.split(".")
    if len(parts) != 2:
        return None
    ts_str, sig = parts
    try:
        ts = int(ts_str)
    except ValueError:
        return None
    if time.time() - ts > TOKEN_TTL_SECONDS:
        return None
    expected = hmac.new(_signing_key(), ts_str.encode(), hashlib.sha256).hexdigest()
    if not secrets.compare_digest(sig, expected):
        return None
    return AuthPrincipal(
        user_id=0,
        username=get_login_username(),
        role="admin",
        department=None,
        display_name=get_login_username(),
    )


def invalidate_auth_cache(token: Optional[str] = None, user_id: Optional[int] = None) -> None:
    """改密/停用后清缓存，避免沿用旧权限。"""
    with _auth_cache_lock:
        if token:
            _auth_cache.pop(token, None)
        if user_id is not None:
            dead = [k for k, v in _auth_cache.items() if v[1].user_id == user_id]
            for k in dead:
                _auth_cache.pop(k, None)
        if token is None and user_id is None:
            _auth_cache.clear()


def _cache_get(token: str) -> Optional[Tuple[AuthPrincipal, bool]]:
    now = time.time()
    with _auth_cache_lock:
        hit = _auth_cache.get(token)
        if not hit:
            return None
        ts, principal, must = hit
        if now - ts > _AUTH_CACHE_TTL:
            _auth_cache.pop(token, None)
            return None
        return principal, must


def _cache_put(token: str, principal: AuthPrincipal, must_change: bool) -> None:
    with _auth_cache_lock:
        if len(_auth_cache) > 512:
            # 简单淘汰：清一半最旧
            for k, _ in sorted(_auth_cache.items(), key=lambda kv: kv[1][0])[:256]:
                _auth_cache.pop(k, None)
        _auth_cache[token] = (time.time(), principal, must_change)


def parse_token(token: str) -> Optional[AuthPrincipal]:
    if not token or "." not in token:
        return None
    cached = _cache_get(token)
    if cached:
        return cached[0]

    parts = token.split(".")
    if len(parts) == 2:
        principal = _verify_legacy_token(token)
        if principal:
            _cache_put(token, principal, False)
        return principal
    if len(parts) != 5:
        return None
    ts_str, uid_str, role, dept, sig = parts
    try:
        ts = int(ts_str)
        user_id = int(uid_str)
    except ValueError:
        return None
    if time.time() - ts > TOKEN_TTL_SECONDS:
        return None
    payload = f"{ts_str}.{uid_str}.{role}.{dept}"
    expected = hmac.new(_signing_key(), payload.encode(), hashlib.sha256).hexdigest()
    if not secrets.compare_digest(sig, expected):
        return None

    if user_id == 0:
        principal = AuthPrincipal(
            user_id=0,
            username=get_login_username(),
            role="admin",
            department=None,
            display_name="系统管理员",
        )
        _cache_put(token, principal, False)
        return principal

    db = SessionLocal()
    try:
        from models import User

        row = db.query(User).filter(User.id == user_id, User.is_active.is_(True)).first()
        if not row:
            return None
        principal = _attach_pages(
            AuthPrincipal(
                user_id=row.id,
                username=row.username,
                role=row.role,
                department=row.department,
                display_name=row.display_name or row.username,
            ),
            user=row,
            db=db,
        )
        _cache_put(token, principal, bool(row.must_change_password))
        return principal
    finally:
        try:
            db.rollback()
        except Exception:
            pass
        db.close()


def verify_token(token: str) -> bool:
    return parse_token(token) is not None


def token_must_change_password(token: str) -> bool:
    """供中间件使用：与 parse_token 共用缓存，不再单独开库。"""
    if not token:
        return False
    cached = _cache_get(token)
    if cached:
        return cached[1]
    principal = parse_token(token)
    if not principal:
        return False
    cached = _cache_get(token)
    return bool(cached[1]) if cached else False


def user_must_change_password(user_id: int) -> bool:
    if user_id == 0:
        return False
    # 先看缓存里是否已有该用户
    with _auth_cache_lock:
        for _ts, principal, must in _auth_cache.values():
            if principal.user_id == user_id:
                return must
    db = SessionLocal()
    try:
        from models import User

        row = db.query(User).filter(User.id == user_id, User.is_active.is_(True)).first()
        return bool(row and row.must_change_password)
    finally:
        try:
            db.rollback()
        except Exception:
            pass
        db.close()


def require_system_auth(
    x_auth_token: Optional[str] = Header(None, alias="X-Auth-Token"),
    access_token: Optional[str] = Query(None, alias="access_token"),
) -> AuthPrincipal:
    principal = parse_token(x_auth_token or access_token or "")
    if not principal:
        raise HTTPException(status_code=401, detail="请先登录系统")
    return principal


def require_admin(principal: AuthPrincipal = Depends(require_system_auth)) -> AuthPrincipal:
    if not principal.is_admin:
        raise HTTPException(status_code=403, detail="仅管理员可操作")
    return principal


def require_hr(principal: AuthPrincipal = Depends(require_system_auth)) -> AuthPrincipal:
    """兼容旧「人事任一门」入口；新接口请用 deny_unless_action(hr-staff|hr-attendance)。"""
    if not principal.is_hr:
        raise HTTPException(status_code=403, detail="无人事管理权限")
    return principal


def require_hr_staff(
    principal: AuthPrincipal = Depends(require_system_auth),
) -> AuthPrincipal:
    deny_unless_action(principal, "hr-staff", "view")
    return principal


def require_hr_attendance(
    principal: AuthPrincipal = Depends(require_system_auth),
) -> AuthPrincipal:
    deny_unless_action(principal, "hr-attendance", "view")
    return principal


def require_admin_or_planner(principal: AuthPrincipal = Depends(require_system_auth)) -> AuthPrincipal:
    if principal.role not in ("admin", "planner"):
        raise HTTPException(status_code=403, detail="无操作权限")
    return principal


def require_dashboard_viewer(principal: AuthPrincipal = Depends(require_system_auth)) -> AuthPrincipal:
    if not principal.can_view_dashboard:
        raise HTTPException(status_code=403, detail="无数据看板权限")
    return principal


def require_eng_import(principal: AuthPrincipal = Depends(require_system_auth)) -> AuthPrincipal:
    if not principal.can_eng_import:
        raise HTTPException(status_code=403, detail="无工程资料导入权限")
    return principal


def is_global_admin_username(username: str = "") -> bool:
    name = (username or "").strip().lower()
    return name in {"admin", "wgq", "dx001", "10033"}


def is_ship_approver_username(username: str = "") -> bool:
    """发货确认/审核：白名单账号、*approve 后缀，或系统角色为 admin。

    说明：历史上只认用户名白名单，导致「角色=管理员」但账号不在名单里时无法审核。
    """
    raw = (username or "").strip()
    name = raw.lower()
    if not name:
        return False
    if name in {"admin", "wgq", "dx001", "dx002", "10033"} or name.endswith("approve"):
        return True
    if is_global_admin_username(name):
        return True
    db = SessionLocal()
    try:
        row = get_user_by_username(db, raw) or get_user_by_username(db, name)
        role = (getattr(row, "role", None) or "").strip().lower() if row else ""
        return role == "admin"
    except Exception:
        return False
    finally:
        db.close()


def is_ship_operator_username(username: str = "") -> bool:
    name = (username or "").strip().lower()
    return bool(name)


def require_manual_order(principal: AuthPrincipal = Depends(require_system_auth)) -> AuthPrincipal:
    if principal.role not in ("admin", "planner", "pmc", "warehouse"):
        raise HTTPException(status_code=403, detail="无手工建单权限")
    return principal


def require_order_delete(principal: AuthPrincipal = Depends(require_system_auth)) -> AuthPrincipal:
    if principal.role not in ("admin", "planner"):
        raise HTTPException(status_code=403, detail="无订单删除权限")
    return principal


# 品质：兼容旧角色名 + MRS 页面闸（角色管理开了 qc-* 即可调 /api/quality）
QUALITY_ROLES = frozenset({"admin", "planner", "quality", "eng_auditor"})
QUALITY_PAGES = (
    "qc-aoi-repair",
    "qc-process-defects",
    "qc-complaints",
    "qc-barcode-trace",
    "qc-dip-first-article",
    "qc-smt-ipqc",
    "qc-dashboard",
    "qc-monthly-sync",
    "qc-lot-inspect",
    "qc-repair",
    "qc-process-qc",
    "qc-events",
    "qc-type5",
    "qc-type9",
)


def require_quality(principal: AuthPrincipal = Depends(require_system_auth)) -> AuthPrincipal:
    if principal.role in QUALITY_ROLES or principal.has_page(*QUALITY_PAGES):
        return principal
    raise HTTPException(status_code=403, detail="无品质模块权限")


