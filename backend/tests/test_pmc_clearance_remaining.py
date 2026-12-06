"""清尾差额：Universe − Passed(下一站)。"""
from __future__ import annotations

from types import SimpleNamespace

from barcode_print_service import expand_bind_range_codes
from pmc_clearance_service import handoff_pairs


def test_handoff_pairs_ordered():
    pairs = handoff_pairs({"packing", "smt", "plugin", "post_solder"})
    assert pairs == [("smt", "plugin"), ("plugin", "post_solder"), ("post_solder", "packing")]


def test_expand_bind_range_like_500():
    ranges = [
        SimpleNamespace(
            pcba_code="B14140405",
            model_code="SEVV",
            barcode_prefix="B14140405 2611110",
            seq_from=1,
            seq_to=500,
            seq_width=3,
            seq_suffix="-J",
        )
    ]
    codes = expand_bind_range_codes(ranges, model_code="B14140405", limit=2000)
    assert len(codes) == 500
    assert codes[0] == "B14140405 2611110001-J"
    assert codes[127] == "B14140405 2611110128-J"
    assert codes[-1] == "B14140405 2611110500-J"


def test_remaining_set_diff_1900_of_2000():
    universe = [f"B14140405 2611110{i:03d}-J" for i in range(1, 2001)]
    # 用 4 位流水模拟 2000 片全集
    universe = [f"CODE{i:04d}" for i in range(1, 2001)]
    passed = set(universe[:1900])
    remain = [c for c in universe if c not in passed]
    assert len(remain) == 100
    assert remain[0] == "CODE1901"
