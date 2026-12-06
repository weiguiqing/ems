"""系统内待办推送 API（顶栏角标）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from database import get_db
from system_auth import AuthPrincipal, require_system_auth

router = APIRouter(prefix="/api/todos", tags=["todos"])


@router.get("/count")
def api_todo_count(
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    from sys_todo_service import unread_count

    return {"count": unread_count(db, username=principal.username or "")}


@router.get("/mine")
def api_my_todos(
    status: str = Query("unread"),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    from sys_todo_service import list_my_todos

    return {
        "items": list_my_todos(
            db,
            username=principal.username or "",
            status=status,
            limit=limit,
        )
    }


@router.post("/{todo_id}/ack")
def api_ack_todo(
    todo_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    from sys_todo_service import ack_todo

    try:
        data = ack_todo(db, todo_id, username=principal.username or "")
        db.commit()
        return data
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e
