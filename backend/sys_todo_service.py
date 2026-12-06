"""系统内审核待办推送：按接收账号写未读，顶栏角标拉取。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable, Optional

from sqlalchemy.orm import Session

from models import SysTodo

STATUS_UNREAD = "unread"
STATUS_DONE = "done"

BIZ_SHOP_L1 = "shop_supp_l1"
BIZ_SHOP_L2 = "shop_supp_l2"
BIZ_SHOP_REJECT = "shop_supp_reject"
BIZ_SHOP_ARRIVED = "shop_supp_arrived"

# 所有审核类待办强制抄送（账号大小写不敏感，入库统一小写）
AUDIT_TODO_CC_USERS: tuple[str, ...] = ("WGQ",)
AUDIT_BIZ_TYPES: frozenset[str] = frozenset(
    {
        BIZ_SHOP_L1,
        BIZ_SHOP_L2,
        BIZ_SHOP_REJECT,
    }
)


def _now() -> datetime:
    return datetime.utcnow()


def _norm_user(u: str | None) -> str:
    return (u or "").strip().lower()


def merge_audit_cc(biz_type: str, to_users: Iterable[str]) -> list[str]:
    """审核类 biz 追加抄送账号；非审核原样返回（去重保序）。"""
    out: list[str] = []
    seen: set[str] = set()

    def _add(raw: str) -> None:
        key = _norm_user(raw)
        if not key or key in seen:
            return
        seen.add(key)
        out.append((raw or "").strip() or key)

    for u in to_users or []:
        _add(str(u))
    if (biz_type or "").strip() in AUDIT_BIZ_TYPES:
        for u in AUDIT_TODO_CC_USERS:
            _add(u)
    return out


def push_todos(
    db: Session,
    *,
    biz_type: str,
    biz_id: str | int,
    to_users: Iterable[str],
    title: str,
    summary: str = "",
    path: str = "",
    from_user: str = "",
) -> list[SysTodo]:
    """给多人各写一条未读；同 biz 已有未读则跳过该人，避免重复刷屏。
    审核类 biz（一级/二级/退回等）自动抄送 AUDIT_TODO_CC_USERS。
    """
    bid = str(biz_id)
    bt = (biz_type or "").strip()
    title_s = (title or "").strip()[:128]
    summary_s = (summary or "").strip()[:512]
    path_s = (path or "").strip()[:256]
    from_s = _norm_user(from_user)[:64]
    created: list[SysTodo] = []
    seen: set[str] = set()
    for raw in merge_audit_cc(bt, to_users):
        to = _norm_user(raw)[:64]
        if not to or to in seen:
            continue
        seen.add(to)
        exists = (
            db.query(SysTodo.id)
            .filter(
                SysTodo.biz_type == bt,
                SysTodo.biz_id == bid,
                SysTodo.to_user == to,
                SysTodo.status == STATUS_UNREAD,
            )
            .first()
        )
        if exists:
            continue
        row = SysTodo(
            biz_type=bt,
            biz_id=bid,
            to_user=to,
            from_user=from_s,
            title=title_s,
            summary=summary_s,
            path=path_s,
            status=STATUS_UNREAD,
            created_at=_now(),
        )
        db.add(row)
        created.append(row)
    if created:
        db.flush()
    return created


def complete_biz_todos(
    db: Session,
    *,
    biz_types: Iterable[str],
    biz_id: str | int,
) -> int:
    """办结某业务相关未读（多人同权：一人审完全清）。"""
    bid = str(biz_id)
    types = [t for t in biz_types if t]
    if not types:
        return 0
    rows = (
        db.query(SysTodo)
        .filter(
            SysTodo.biz_type.in_(types),
            SysTodo.biz_id == bid,
            SysTodo.status == STATUS_UNREAD,
        )
        .all()
    )
    now = _now()
    for r in rows:
        r.status = STATUS_DONE
        r.done_at = now
    if rows:
        db.flush()
    return len(rows)


def ack_todo(db: Session, todo_id: int, *, username: str) -> dict[str, Any]:
    user = _norm_user(username)
    row = db.query(SysTodo).filter(SysTodo.id == int(todo_id)).first()
    if not row:
        raise ValueError("待办不存在")
    if _norm_user(row.to_user) != user:
        raise ValueError("无权处理该待办")
    if row.status != STATUS_DONE:
        row.status = STATUS_DONE
        row.done_at = _now()
        db.flush()
    return todo_to_dict(row)


def unread_count(db: Session, *, username: str) -> int:
    user = _norm_user(username)
    if not user:
        return 0
    return (
        db.query(SysTodo)
        .filter(SysTodo.to_user == user, SysTodo.status == STATUS_UNREAD)
        .count()
    )


def list_my_todos(
    db: Session,
    *,
    username: str,
    status: str = STATUS_UNREAD,
    limit: int = 50,
) -> list[dict[str, Any]]:
    user = _norm_user(username)
    if not user:
        return []
    q = db.query(SysTodo).filter(SysTodo.to_user == user)
    st = (status or "").strip().lower()
    if st in (STATUS_UNREAD, STATUS_DONE):
        q = q.filter(SysTodo.status == st)
    rows = q.order_by(SysTodo.id.desc()).limit(max(1, min(int(limit or 50), 200))).all()
    return [todo_to_dict(r) for r in rows]


def todo_to_dict(row: SysTodo) -> dict[str, Any]:
    return {
        "id": row.id,
        "biz_type": row.biz_type or "",
        "biz_id": row.biz_id or "",
        "to_user": row.to_user or "",
        "from_user": row.from_user or "",
        "title": row.title or "",
        "summary": row.summary or "",
        "path": row.path or "",
        "status": row.status or "",
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "done_at": row.done_at.isoformat() if row.done_at else None,
    }


def creator_of_biz(db: Session, *, biz_types: Iterable[str], biz_id: str | int) -> Optional[str]:
    """从历史待办取制单人（from_user）。"""
    bid = str(biz_id)
    types = [t for t in biz_types if t]
    if not types:
        return None
    row = (
        db.query(SysTodo)
        .filter(SysTodo.biz_type.in_(types), SysTodo.biz_id == bid)
        .order_by(SysTodo.id.asc())
        .first()
    )
    if row and (row.from_user or "").strip():
        return _norm_user(row.from_user)
    return None
