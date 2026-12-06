# -*- coding: utf-8 -*-
import json
from types import SimpleNamespace

from sales_service import build_eng_confirm_snapshot, eng_confirmed_line_id_set


def test_partial_snapshot_filter():
    so = SimpleNamespace(
        id=1,
        so_no="T1",
        order_category="board",
        material_source="采购",
        stencil_source="",
        wave_fixture_source="",
        test_fixture_source="",
        eng_process_json="",
        eng_bom_check_json="",
        eng_bom_checked_by="",
        so_confirmed_by="",
        eng_process_confirmed_by="",
        eng_bom_checked_at=None,
        so_confirmed_at=None,
        eng_process_confirmed_at=None,
        eng_confirm_snapshot_json="",
    )
    lines = [
        SimpleNamespace(
            id=10,
            material_code="A",
            material_name="a",
            spec="",
            qty=1,
            unit="PCS",
            bom_model_id=1,
            bom_no="B1",
        ),
        SimpleNamespace(
            id=11,
            material_code="B",
            material_name="b",
            spec="",
            qty=2,
            unit="PCS",
            bom_model_id=None,
            bom_no="",
        ),
    ]
    snap = build_eng_confirm_snapshot(
        so,
        lines,
        user="u",
        confirmed_line_ids=[10],
        pending_line_ids=[11],
        confirm_mode="partial",
    )
    assert snap["confirm_mode"] == "partial"
    assert snap["confirmed_line_ids"] == [10]
    assert snap["pending_line_ids"] == [11]
    so.eng_confirm_snapshot_json = json.dumps(snap, ensure_ascii=False)
    assert eng_confirmed_line_id_set(so) == {10}
    print("OK eng_partial_confirm")


if __name__ == "__main__":
    test_partial_snapshot_filter()
