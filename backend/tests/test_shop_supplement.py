"""车间申补：类别/工段/角色+点名审核配置。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_normalize_category_and_segment():
    from shop_supplement_service import (
        CATEGORY_LOSS,
        CATEGORY_REPAIR_FAIL,
        normalize_category,
        normalize_segment,
        mount_of_segment,
    )

    assert normalize_category("生产超损补料") == CATEGORY_LOSS
    assert normalize_category("repair_fail") == CATEGORY_REPAIR_FAIL
    assert normalize_segment("smt") == "smt_repair"
    assert normalize_segment("工单申补") == "mo_supp"
    assert mount_of_segment("assy_loss") == "ASSY"
    assert mount_of_segment("mo_supp") == "SMT"


def test_approver_cfg_roles_and_named():
    from shop_supplement_service import (
        can_l2_approve,
        get_l2_approver_cfg,
        set_l2_approvers,
    )

    store: dict = {}

    class FakeSetting:
        key = ""
        value_json = "{}"
        updated_by = ""
        updated_at = None

    class Q:
        def filter(self, *a, **k):
            return self

        def first(self):
            return store.get("row")

    class FakeDb:
        def query(self, model):
            return Q()

        def add(self, row):
            store["row"] = row

        def flush(self):
            pass

    db = FakeDb()
    cfg = set_l2_approvers(db, usernames=["10001", "mgr_a"], roles=["pmc"], user="admin")  # type: ignore
    assert cfg["roles"] == ["pmc"]
    assert "10001" in cfg["usernames"]
    loaded = get_l2_approver_cfg(db)  # type: ignore
    assert "pmc" in loaded["roles"]
    assert can_l2_approve(db, username="10001", role="production")  # type: ignore
    assert can_l2_approve(db, username="x", role="pmc")  # type: ignore
    assert not can_l2_approve(db, username="x", role="warehouse")  # type: ignore


def test_parse_legacy_usernames_only():
    from shop_supplement_service import _parse_approver_cfg

    assert _parse_approver_cfg(["a", "b"])["usernames"] == ["a", "b"]
    assert _parse_approver_cfg({"usernames": ["x"]})["roles"] == []


def test_norm_key_and_pick_mo():
    from shop_supplement_service import _norm_key, _pick_best_mo

    assert _norm_key("S-K113510") == "S-K113510"
    assert _norm_key(" S K 113510 ") == "SK113510"

    class M:
        def __init__(self, id, status):
            self.id = id
            self.status = status

    best = _pick_best_mo([M(1, "draft"), M(2, "released"), M(3, "void")])  # type: ignore
    assert best is not None and best.id == 2


if __name__ == "__main__":
    test_normalize_category_and_segment()
    test_approver_cfg_roles_and_named()
    test_parse_legacy_usernames_only()
    test_norm_key_and_pick_mo()
    print("OK shop_supplement")
