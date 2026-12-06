"""订单分类：成品板不得因货品类别「成品类」进成品订单。"""
from __future__ import annotations

from sales_service import infer_so_category, map_goods_category_to_so


def test_成品板_overrides_成品类_catalog():
    assert (
        infer_so_category(
            goods_categories=["成品类"],
            material_names=["成品板（DIP-三防）"],
        )
        == "board"
    )


def test_半成品_smt_is_board():
    assert (
        infer_so_category(
            goods_categories=["成品类"],
            material_names=["半成品（SMT-DIP-测试-三防）"],
        )
        == "board"
    )


def test_整机组装_stays_finished():
    assert (
        infer_so_category(
            goods_categories=["成品类"],
            material_names=["整机组装（DIP-组装-包装）"],
        )
        == "finished"
    )


def test_pcba_catalog_is_board():
    assert map_goods_category_to_so("PCBA") == "board"
    assert (
        infer_so_category(
            goods_categories=["PCBA"],
            material_names=["成品板"],
        )
        == "board"
    )


def test_mixed_board_and_finished_prefers_board_when_not_strictly_more_finished():
    # 两行成品板 + 一行整机 → board（finished 未严格更多）
    assert (
        infer_so_category(
            goods_categories=["成品类", "成品类", "成品类"],
            material_names=["成品板A", "成品板B", "整机组装"],
        )
        == "board"
    )


def test_more_finished_lines_keep_finished():
    assert (
        infer_so_category(
            goods_categories=["成品类", "成品类", "PCBA"],
            material_names=["整机组装", "成品包装", "成品板"],
        )
        == "finished"
    )


def test_电容板_with_dip_is_board():
    assert (
        infer_so_category(
            goods_categories=["成品类"],
            material_names=["电容板（SMT-DIP双面附线-三防）"],
        )
        == "board"
    )


if __name__ == "__main__":
    test_成品板_overrides_成品类_catalog()
    test_半成品_smt_is_board()
    test_整机组装_stays_finished()
    test_pcba_catalog_is_board()
    test_mixed_board_and_finished_prefers_board_when_not_strictly_more_finished()
    test_more_finished_lines_keep_finished()
    test_电容板_with_dip_is_board()
    print("ok")
