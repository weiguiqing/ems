# -*- coding: utf-8 -*-
"""列表批量拉明细：消灭 N+1，不改业务 dict 形状。"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, TypeVar

from sqlalchemy.orm import Session

T = TypeVar("T")


def batch_by_fk(
    db: Session,
    model: type[T],
    fk_name: str,
    ids: list[int],
    *,
    order_cols: tuple[Any, ...] | None = None,
) -> dict[int, list[T]]:
    out: dict[int, list[T]] = defaultdict(list)
    if not ids:
        return out
    fk_col = getattr(model, fk_name)
    q = db.query(model).filter(fk_col.in_(list({int(i) for i in ids})))
    if order_cols:
        q = q.order_by(*order_cols)
    else:
        q = q.order_by(getattr(model, "id"))
    for row in q.all():
        out[int(getattr(row, fk_name))].append(row)
    return out
