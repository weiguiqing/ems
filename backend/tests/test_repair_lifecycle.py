# -*- coding: utf-8 -*-
"""品质维修管理生命周期判定。"""
from types import SimpleNamespace


def test_lifecycle_phases():
    from mrs_shopfloor_service import repair_lifecycle_of

    class FakeDb:
        pass

    db = FakeDb()
    open_t = SimpleNamespace(
        id=1,
        status="open",
        barcode="BC1",
        fail_station="smt",
        defect_symptom="",
        repair_refdes="",
        repair_action="",
    )
    assert repair_lifecycle_of(db, open_t)["lifecycle"] == "open"

    repairing = SimpleNamespace(
        id=2,
        status="repairing",
        barcode="BC2",
        fail_station="smt",
        defect_symptom="",
        repair_refdes="",
        repair_action="",
    )
    assert repair_lifecycle_of(db, repairing)["lifecycle"] == "repairing"

    wait_qa = SimpleNamespace(
        id=3,
        status="repairing",
        barcode="BC3",
        fail_station="smt",
        defect_symptom="虚焊",
        repair_refdes="U1",
        repair_action="补焊",
    )
    assert repair_lifecycle_of(db, wait_qa)["lifecycle"] == "wait_qa"

    aoi_fail = SimpleNamespace(
        result="FAIL",
        manual_result="",
        aoi_remark="x [REPAIR_CLEARED:repair_closed]",
    )
    closed = SimpleNamespace(
        id=4,
        status="closed",
        barcode="BC4",
        fail_station="smt",
        defect_symptom="虚焊",
        repair_refdes="U1",
        repair_action="补焊",
    )
    life = repair_lifecycle_of(db, closed, aoi_row=aoi_fail)
    assert life["lifecycle"] == "wait_retest"

    aoi_pass = SimpleNamespace(result="PASS", manual_result="PASS", aoi_remark="")
    life2 = repair_lifecycle_of(db, closed, aoi_row=aoi_pass)
    assert life2["lifecycle"] == "closed_ok"

    aoi_src = SimpleNamespace(id=0, status="open", barcode="AUTO1", fail_station="smt")
    assert repair_lifecycle_of(db, aoi_src, source="aoi")["lifecycle"] == "open"
    print("OK repair_lifecycle")


if __name__ == "__main__":
    test_lifecycle_phases()
