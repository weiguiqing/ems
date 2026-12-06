"""组装绑料：主码=打印登记板码；副码按关键字符（不卡打印登记）。"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_assy_rejects_non_print_as_main():
    from process_scan_service import check_bind_main_barcode

    db = SimpleNamespace()
    with patch("process_scan_service._print_bind_for_barcode", return_value=None), patch(
        "process_scan_service._existing_scan_compat", return_value=None
    ):
        res = check_bind_main_barcode(
            db, station="assy", barcode="0000040004940026"
        )
    assert res["status"] == "blocked"
    assert "打印登记" in res["message"]


def test_assy_accepts_print_board_as_main():
    from process_scan_service import check_bind_main_barcode

    db = SimpleNamespace()
    br = SimpleNamespace(purchase_no="100CGDD26101019562-2", order_no="100CGDD26101019562-2")
    with patch("process_scan_service._print_bind_for_barcode", return_value=br), patch(
        "process_scan_service._existing_scan_compat", return_value=None
    ):
        res = check_bind_main_barcode(
            db,
            station="assy",
            barcode="JAZ0300015422611200339",
            purchase_no="100CGDD26101019562-2",
        )
    assert res["status"] == "ok"


def test_assy_rejects_main_from_other_order():
    from process_scan_service import check_bind_main_barcode

    db = SimpleNamespace()
    br = SimpleNamespace(purchase_no="OTHER-PO-1", order_no="OTHER-PO-1")
    with patch("process_scan_service._print_bind_for_barcode", return_value=br), patch(
        "process_scan_service._existing_scan_compat", return_value=None
    ):
        res = check_bind_main_barcode(
            db,
            station="assy",
            barcode="JAZ0300015422611200339",
            purchase_no="100CGDD26101019562-2",
        )
    assert res["status"] == "blocked"
    assert "不属于本单" in res["message"]


def test_assy_sub_only_needs_keyword_not_print():
    """副码不在打印登记也可过（关键字符在有 rule 时另卡）。"""
    from process_scan_service import check_bind_sub_barcode

    db = SimpleNamespace()
    res = check_bind_sub_barcode(
        db,
        station="assy",
        barcode="0000040004940026",
        main_barcode="JAZ0300015422611200339",
        rule="",
    )
    assert res["status"] == "ok"


def test_assy_sub_keyword_mismatch():
    from process_scan_service import check_bind_sub_barcode

    db = SimpleNamespace()
    res = check_bind_sub_barcode(
        db,
        station="assy",
        barcode="0000040004940026",
        main_barcode="JAZ0300015422611200339",
        rule="ABC",
    )
    assert res["status"] == "blocked"
    assert res["message"] == "不一致"


def test_plugin_allows_any_main_without_assy_gate():
    from process_scan_service import check_bind_main_barcode

    db = SimpleNamespace()
    with patch("process_scan_service._print_bind_for_barcode", return_value=None), patch(
        "process_scan_service._existing_scan_compat", return_value=None
    ):
        res = check_bind_main_barcode(
            db, station="plugin", barcode="0000040004940026"
        )
    assert res["status"] == "ok"


if __name__ == "__main__":
    test_assy_rejects_non_print_as_main()
    test_assy_accepts_print_board_as_main()
    test_assy_rejects_main_from_other_order()
    test_assy_sub_only_needs_keyword_not_print()
    test_assy_sub_keyword_mismatch()
    test_plugin_allows_any_main_without_assy_gate()
    print("ALL OK")
