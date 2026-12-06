"""用户 UI 偏好：表格列序/列宽等，按账号持久化。"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from models import UserUiPref


def get_ui_pref(db: Session, user_id: int, pref_key: str) -> dict[str, Any]:
    key = (pref_key or "").strip()[:128]
    if not user_id or not key:
        return {}
    row = (
        db.query(UserUiPref)
        .filter(UserUiPref.user_id == int(user_id), UserUiPref.pref_key == key)
        .first()
    )
    if not row or not (row.payload_json or "").strip():
        return {}
    try:
        data = json.loads(row.payload_json)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def put_ui_pref(db: Session, user_id: int, pref_key: str, payload: dict[str, Any]) -> dict[str, Any]:
    key = (pref_key or "").strip()[:128]
    if not user_id or not key:
        raise ValueError("pref_key 无效")
    body = payload if isinstance(payload, dict) else {}
    text = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
    if len(text) > 200_000:
        raise ValueError("偏好数据过大")
    row = (
        db.query(UserUiPref)
        .filter(UserUiPref.user_id == int(user_id), UserUiPref.pref_key == key)
        .first()
    )
    now = datetime.utcnow()
    if row:
        row.payload_json = text
        row.updated_at = now
    else:
        row = UserUiPref(
            user_id=int(user_id),
            pref_key=key,
            payload_json=text,
            updated_at=now,
        )
        db.add(row)
    db.commit()
    return body
