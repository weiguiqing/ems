"""SMT AOI 维修闭环：关单不假 PASS；待修池跳过已放出复测。"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_clear_aoi_repair_closed_keeps_fail():
    from mrs_shopfloor_service import clear_aoi_fail_after_release

    class FakeRow:
        result = "FAIL"
        ori_result = ""
        aoi_remark = ""

    row = FakeRow()

    class Q:
        def filter(self, *a, **k):
            return self

        def order_by(self, *a, **k):
            return self

        def first(self):
            return row

    class FakeDb:
        def query(self, *a, **k):
            return Q()

        def flush(self):
            pass

    assert clear_aoi_fail_after_release(FakeDb(), "BC1", reason="repair_closed") is True
    assert row.result == "FAIL"
    assert "REPAIR_CLEARED" in row.aoi_remark


def test_clear_aoi_smt_pass_sets_pass():
    from mrs_shopfloor_service import clear_aoi_fail_after_release

    class FakeRow:
        result = "FAIL"
        manual_result = "FAIL"
        ori_result = ""
        aoi_remark = "[REPAIR_CLEARED:repair_closed]"

    row = FakeRow()

    class Q:
        def filter(self, *a, **k):
            return self

        def order_by(self, *a, **k):
            return self

        def first(self):
            return row

    class FakeDb:
        def query(self, *a, **k):
            return Q()

        def flush(self):
            pass

    assert clear_aoi_fail_after_release(FakeDb(), "BC1", reason="smt_pass") is True
    assert row.result == "PASS"
    assert row.manual_result == "PASS"


def test_check_aoi_pass_retest_required():
    from board_gate import check_aoi_pass
    import board_gate as bg

    aoi = SimpleNamespace(result="FAIL", aoi_remark="[REPAIR_CLEARED:repair_closed]")

    def fake_has(*a, **k):
        return False

    def fake_aoi(*a, **k):
        return aoi

    bg.has_station = fake_has  # type: ignore
    bg.aoi_for = fake_aoi  # type: ignore
    out = check_aoi_pass(None, "BC1")  # type: ignore
    assert out["ok"] is False
    assert out["reason"] == "aoi_retest_required"


def test_touch_repair_qa_uses_plant():
    from mrs_shopfloor_service import station_is_repair

    assert station_is_repair("repair")
    assert station_is_repair("repair_qa")


def test_remark_helper():
    from mrs_shopfloor_service import _remark_released_for_retest

    assert _remark_released_for_retest("x [REPAIR_CLEARED:repair_closed]")
    assert not _remark_released_for_retest("plain fail")


def test_aoi_final_fail_only():
    """SMT：有判定人 + FAIL = 人工判定不良；三同 FAIL 也认；无判定人不认；PASS 不认。"""
    from mrs_shopfloor_service import (
        aoi_is_manual_fail,
        aoi_manual_judgment,
        aoi_manual_looks_auto_copied,
    )

    # 现场确认不良：三字段全 FAIL + 有判定人 → 认
    row_confirmed = SimpleNamespace(
        result="FAIL", manual_result="FAIL", ori_result="FAIL", operator_no="10018", operator_name="杨发燕"
    )
    assert aoi_manual_looks_auto_copied(row_confirmed)
    assert aoi_is_manual_fail(row_confirmed)

    # 人工改判 FAIL（与 result 不同）→ 认
    row_true = SimpleNamespace(
        result="PASS", manual_result="FAIL", ori_result="FAIL", operator_no="10018", operator_name="测"
    )
    assert aoi_is_manual_fail(row_true)

    # 无显式人工栏、有判定人 + result FAIL → 认（人站判定）
    row_result_only = SimpleNamespace(
        result="FAIL", manual_result="", ori_result="FAIL", operator_no="10018", operator_name="杨发燕"
    )
    assert aoi_is_manual_fail(row_result_only)

    # 无判定人 → 不认
    row_no_op = SimpleNamespace(
        result="FAIL", manual_result="FAIL", ori_result="FAIL", operator_no="", operator_name=""
    )
    assert not aoi_is_manual_fail(row_no_op)

    # 人工 PASS → 不认
    row_pass = SimpleNamespace(
        result="FAIL", manual_result="PASS", ori_result="FAIL", operator_no="10018", operator_name="测"
    )
    assert not aoi_is_manual_fail(row_pass)

    # Fall 写法
    assert aoi_manual_judgment(SimpleNamespace(manual_result="Fall")) == "FAIL"
    row_fall = SimpleNamespace(
        result="PASS", manual_result="Fall", ori_result="FAIL", operator_no="1", operator_name="a"
    )
    assert aoi_is_manual_fail(row_fall)


if __name__ == "__main__":
    test_clear_aoi_repair_closed_keeps_fail()
    test_clear_aoi_smt_pass_sets_pass()
    test_check_aoi_pass_retest_required()
    test_touch_repair_qa_uses_plant()
    test_remark_helper()
    test_aoi_final_fail_only()
    print("OK repair_retest_loop")
