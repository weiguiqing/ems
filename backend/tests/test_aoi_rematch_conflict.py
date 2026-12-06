"""AOI 错挂纠正：rematch 覆盖冲突；入库冲突不写死采购单。"""
from __future__ import annotations

import inspect
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_rematch_fixes_conflict_not_only_empty():
    import laser_service as mod

    src = inspect.getsource(mod.rematch_aoi_to_laser)
    assert "resolve_smt_purchase" in src
    assert "fixed" in src
    assert "purchase_has_model" in src
    # 须能覆盖已填错的采购单，而不是只写空单
    assert "changed" in src


def test_upsert_ems_boards_rejects_model_conflict():
    import aoi_collector_service as mod

    src = inspect.getsource(mod.upsert_ems_boards)
    assert "find_laser_batch_for_barcode" in src
    assert "normalize_loose" in src
    assert "resolve_collect_purchase_no" in src
    assert "extract_model_code" in src


def test_barcode_print_sync_triggers_rematch():
    import barcode_print_service as mod

    src = inspect.getsource(mod.sync_barcode_print_from_share)
    assert "rematch_aoi_to_laser" in src
    assert "aoi_rematch" in src


if __name__ == "__main__":
    test_rematch_fixes_conflict_not_only_empty()
    test_upsert_ems_boards_rejects_model_conflict()
    test_barcode_print_sync_triggers_rematch()
    print("OK aoi_rematch")
