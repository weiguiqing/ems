"""SMT 挂单唯一入口：优先级与同族规则。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_prefer_line_keeps_sibling_authority():
    from aoi_match_service import prefer_line_purchase

    assert prefer_line_purchase("PO80-261029001", "PO80-261029001-2") == "PO80-261029001-2"
    assert prefer_line_purchase("PO80-261029001-2", "PO80-261029001") == "PO80-261029001-2"
    # 兄弟行禁止按长短跳
    assert prefer_line_purchase("PO80-261029001-2", "PO80-261029001-10") == "PO80-261029001-2"
    assert prefer_line_purchase("PO80-A", "PO80-B") == "PO80-A"


def test_resolve_smt_purchase_exists_and_doc():
    import inspect

    from aoi_match_service import resolve_smt_purchase

    src = inspect.getsource(resolve_smt_purchase)
    assert "print" in src
    assert "batch" in src
    assert "score" in src
    assert "refine_purchase_with_model" in src


def test_collect_and_upsert_use_resolve_smt():
    import inspect

    import aoi_order_integrity as oi
    import aoi_sync as sync
    import laser_service as ls

    assert "resolve_smt_purchase" in inspect.getsource(oi.resolve_collect_purchase_no)
    assert "resolve_smt_purchase" in inspect.getsource(sync._upsert_board)
    assert "resolve_smt_purchase" in inspect.getsource(ls.rematch_aoi_to_laser)


if __name__ == "__main__":
    test_prefer_line_keeps_sibling_authority()
    test_resolve_smt_purchase_exists_and_doc()
    test_collect_and_upsert_use_resolve_smt()
    print("OK resolve_smt_purchase")
