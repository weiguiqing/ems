"""扫码去点/横线仍能命中打印登记前缀。"""
from __future__ import annotations

from barcode_print_service import _barcode_match_key, extract_seq_from_barcode


def test_barcode_match_key_strips_separators():
    assert _barcode_match_key("315402153.S002489.2611110") == "315402153S0024892611110"
    assert _barcode_match_key("315402153S0024892611110") == "315402153S0024892611110"
    assert _barcode_match_key("315402153-S002489-2611110") == "315402153S0024892611110"


def test_extract_seq_without_dots():
    prefix = "315402153.S002489.2611110"
    assert extract_seq_from_barcode("315402153.S002489.2611110001", prefix, 3) == 1
    assert extract_seq_from_barcode("315402153S0024892611110001", prefix, 3) == 1
    assert extract_seq_from_barcode("315402153S0024892611110250", prefix, 3) == 250
    # 日期位不同不匹配
    assert extract_seq_from_barcode("315402153S0024892511110001", prefix, 3) is None
