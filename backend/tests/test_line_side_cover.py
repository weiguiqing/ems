"""线边欠料覆盖：裸仓不抵单，实发与分仓结存不重复相加。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_bare_bin_does_not_cover_sales_order():
    from production_service import _line_side_owner_covers

    assert not _line_side_owner_covers("LS-SMT", "LS-SMT", cust="A001", so_no="PO1")
    assert not _line_side_owner_covers("LS-DIP", "LS-DIP", cust="A001", so_no="PO1")
    assert not _line_side_owner_covers("LS-ASSY", "LS-ASSY", cust="A001", so_no="PO1")
    assert not _line_side_owner_covers("ls-smt", "LS-SMT", cust="A001", so_no="PO1")
    assert not _line_side_owner_covers("LS-SMT|", "LS-SMT", cust="A001", so_no="PO1")
    assert not _line_side_owner_covers("LS-SMT||", "LS-SMT", cust="A001", so_no="PO1")
    assert _line_side_owner_covers("LS-SMT|A001|PO1", "LS-SMT", cust="a001", so_no="PO1")
    assert not _line_side_owner_covers("LS-SMT|A001|PO2", "LS-SMT", cust="A001", so_no="PO1")
    assert not _line_side_owner_covers("LS-SMT|A002|PO1", "LS-SMT", cust="A001", so_no="PO1")
    # 已知道订单号时，只挂客户、没挂订单的仓不算本单
    assert not _line_side_owner_covers("LS-SMT|A001", "LS-SMT", cust="A001", so_no="PO1")
    assert not _line_side_owner_covers("LS-DIP|A001|PO1", "LS-SMT", cust="A001", so_no="PO1")


def test_issued_and_line_side_are_not_added():
    from production_service import _shortage_covered_qty

    # 实发 60 仍在分仓：不能加总成 120
    assert _shortage_covered_qty(60, 60) == 60
    # 分仓多于实发时，多出来的部分才额外覆盖
    assert _shortage_covered_qty(60, 100) == 100
    # 已领出后结存变少，仍以实发为准
    assert _shortage_covered_qty(60, 20) == 60
    assert _shortage_covered_qty(0, 40) == 40
    assert _shortage_covered_qty(0, 0) == 0


def test_kitting_owners_skip_bare_line_side():
    from planning_service import kitting_stock_owners

    owners = kitting_stock_owners("A001", so_no="PO1")
    assert "LS-SMT" not in owners
    assert "LS-DIP" not in owners
    assert "LS-ASSY" not in owners
    assert any(o.upper().startswith("LS-SMT|") and o.endswith("|PO1") for o in owners)
