# -*- coding: utf-8 -*-
from order_barcode_lookup import _looks_like_order_no, _barcode_variants
from barcode_print_service import extract_seq_from_barcode


def test_looks_like_order_no():
    assert _looks_like_order_no("WW202611040012")
    assert _looks_like_order_no("ZHNY023612")
    assert _looks_like_order_no("SHX117195")
    assert _looks_like_order_no("PO80-261029001")
    assert _looks_like_order_no("JW325")
    # 板码不当单号
    assert not _looks_like_order_no("B14062445 2611110333-J")
    assert not _looks_like_order_no("20261117043504_3")
    print("OK looks_like_order_no")


def test_glued_barcode_seq_extract():
    """连扫粘连：找单可抽首码；过站默认拒绝粘连。"""
    pref = "03.03.0332.261100"
    glued = "03.03.0332.26110003703.03.0332.261100012"
    assert extract_seq_from_barcode(glued, pref, 3, "", allow_glued=True) == 37
    assert extract_seq_from_barcode(glued, pref, 3, "") is None
    assert extract_seq_from_barcode("03.03.0332.261100037", pref, 3, "") == 37
    # 多扫一位纯数字
    assert extract_seq_from_barcode("03.03.0332.2611000371", pref, 3, "") is None
    print("OK glued_barcode_seq_extract")


def test_barcode_variants():
    vs = _barcode_variants("ABC_1")
    assert any(x.upper() == "ABC" for x in vs)
    print("OK barcode_variants")


if __name__ == "__main__":
    test_looks_like_order_no()
    test_glued_barcode_seq_extract()
    test_barcode_variants()
    print("OK order_barcode_lookup")
