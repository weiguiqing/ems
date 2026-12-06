"""系统内待办推送。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class _MemDb:
    def __init__(self):
        self.rows = []
        self._id = 0

    def query(self, model):
        return _Q(self)

    def add(self, row):
        self._id += 1
        row.id = self._id
        self.rows.append(row)

    def flush(self):
        pass


class _Q:
    def __init__(self, db: _MemDb):
        self.db = db
        self._preds = []

    def filter(self, *args, **kwargs):
        # SQLAlchemy BinaryExpression 无法在假库里求值；按最近写入集合做简化过滤
        self._preds.append(args)
        return self

    def order_by(self, *a):
        return self

    def limit(self, n):
        self._limit = n
        return self

    def first(self):
        return None  # push_todos 去重：假库视为无重复

    def count(self):
        return len([r for r in self.db.rows if getattr(r, "status", "") == "unread"])

    def all(self):
        return [r for r in self.db.rows if getattr(r, "status", "") == "unread"]


def test_push_and_complete():
    from sys_todo_service import BIZ_SHOP_L1, complete_biz_todos, push_todos, todo_to_dict

    db = _MemDb()
    created = push_todos(
        db,  # type: ignore
        biz_type=BIZ_SHOP_L1,
        biz_id=12,
        to_users=["l1a", "l1b", "l1a"],
        title="待一级",
        summary="SS-1",
        path="/production/shop-supplements?doc_id=12",
        from_user="op1",
    )
    # 审核类自动抄送 WGQ
    assert len(created) == 3
    assert {r.to_user for r in created} == {"l1a", "l1b", "wgq"}
    assert todo_to_dict(created[0])["title"] == "待一级"
    n = complete_biz_todos(db, biz_types=(BIZ_SHOP_L1,), biz_id=12)  # type: ignore
    assert n == 3
    assert all(r.status == "done" for r in db.rows)


def test_audit_cc_only_on_audit_biz():
    from sys_todo_service import BIZ_SHOP_ARRIVED, BIZ_SHOP_L2, merge_audit_cc

    assert merge_audit_cc(BIZ_SHOP_L2, ["pmc1"]) == ["pmc1", "WGQ"]
    assert merge_audit_cc(BIZ_SHOP_ARRIVED, ["op1"]) == ["op1"]
    assert merge_audit_cc(BIZ_SHOP_L2, ["WGQ", "pmc1"]) == ["WGQ", "pmc1"]


def test_l1_named_recipients():
    from shop_supplement_service import resolve_recipients_from_cfg, set_l1_approvers

    store: dict = {}

    class Q:
        def filter(self, *a, **k):
            return self

        def first(self):
            return store.get("row")

        def limit(self, n):
            return self

        def all(self):
            return []

    class FakeDb:
        def query(self, model):
            return Q()

        def add(self, row):
            store["row"] = row

        def flush(self):
            pass

    db = FakeDb()
    set_l1_approvers(db, usernames=["dept01"], roles=[], user="admin")  # type: ignore
    assert resolve_recipients_from_cfg(db, {"roles": [], "usernames": ["dept01"]}) == ["dept01"]  # type: ignore


if __name__ == "__main__":
    test_push_and_complete()
    test_audit_cc_only_on_audit_biz()
    test_l1_named_recipients()
    print("OK sys_todo")
