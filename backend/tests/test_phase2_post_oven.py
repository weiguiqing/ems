"""二期：炉后AOI 与后焊拆开。"""
from __future__ import annotations

import inspect
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_upsert_writes_post_oven_station():
    src = inspect.getsource(__import__("aoi_collector_service", fromlist=["*"]).upsert_post_oven_scans)
    assert "STATION_POST_OVEN" in src
    assert "store_station = STATION_POST_OVEN" in src


def test_collector_maps_to_post_oven():
    import aoi_collector_service as mod

    src = inspect.getsource(mod)
    assert 'map_to": "post_oven"' in src or 'map_to": "post_oven"' in src.replace("'", '"')
    # 旧函数名仍可引用
    assert hasattr(mod, "upsert_post_solder_scans")
    assert mod.upsert_post_solder_scans is mod.upsert_post_oven_scans
    assert "upsert_post_oven_scans" in src


def test_check_post_oven_pass_empty():
    from board_gate import check_post_oven_pass

    class FakeQ:
        def filter(self, *a, **k):
            return self

        def order_by(self, *a, **k):
            return self

        def first(self):
            return None

    class FakeDB:
        def query(self, *a, **k):
            return FakeQ()

    out = check_post_oven_pass(FakeDB(), "")  # type: ignore
    assert out.get("ok") is False


def test_route_gate_uses_check_post_oven():
    import process_scan_service as pss

    src = inspect.getsource(pss._route_step_gate)
    assert "check_post_oven_pass" in src


def test_device_maps_include_post_oven():
    import board_progress as bp

    src = inspect.getsource(bp.load_device_count_maps)
    assert "post_oven" in src
    src2 = inspect.getsource(bp.counts_for_line)
    assert '"post_oven"' in src2 or "'post_oven'" in src2


def test_schema_has_post_oven_qty():
    from schemas import SrmOrderOut

    assert "post_oven_aoi_qty" in SrmOrderOut.model_fields


if __name__ == "__main__":
    test_upsert_writes_post_oven_station()
    test_collector_maps_to_post_oven()
    test_check_post_oven_pass_empty()
    test_route_gate_uses_check_post_oven()
    test_device_maps_include_post_oven()
    test_schema_has_post_oven_qty()
    print("OK phase2")
