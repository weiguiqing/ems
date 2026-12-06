"""SMT AOI-T/B 手工扫：面别写库、闸门归 smt、计数去重、菜单入口。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_plant_label_and_gate_fold():
    from plant_station import is_process_scan_station, plant_label, to_plant_station

    assert plant_label("smt_t") == "SMT AOI-T"
    assert plant_label("smt_b") == "SMT AOI-B"
    assert to_plant_station("smt_t") == "smt"
    assert to_plant_station("smt_b") == "smt"
    assert is_process_scan_station("smt_t")
    assert is_process_scan_station("smt_b")
    assert is_process_scan_station("smt")
    assert not is_process_scan_station("not_a_station")


def test_scan_process_accepts_face_stations():
    """未知工位校验：smt_t/smt_b 不得再被 VALID_STATIONS 拦死。"""
    import inspect

    import process_scan_service as mod

    src = inspect.getsource(mod.scan_process)
    assert "is_process_scan_station" in src
    assert "canonical_store_station" in src
    assert "未知工位" in src


def test_store_and_scan_aliases_keep_face():
    from mrs_route_exec import canonical_store_station, station_scan_aliases

    assert canonical_store_station("smt_t") == "smt_t"
    assert canonical_store_station("smt_b") == "smt_b"
    assert "smt_t" in station_scan_aliases("smt_t")
    assert "smt_b" not in station_scan_aliases("smt_t")
    assert "smt" not in station_scan_aliases("smt_t")


def test_count_station_key_keeps_face():
    from process_scan_service import _count_station_key

    assert _count_station_key("smt_t") == "smt_t"
    assert _count_station_key("smt_b") == "smt_b"
    assert _count_station_key("smt") == "smt"
    assert _count_station_key("W07") == "smt"


def test_menu_has_aoi_face_entries():
    from mrs_route_exec import menu_station_entries

    entries = menu_station_entries()
    by_no = {e["route_no"]: e for e in entries}
    assert "smt_t" in by_no
    assert "smt_b" in by_no
    assert "smt" not in by_no  # 菜单用面别入口替代笼统 SMT
    assert by_no["smt_t"]["path"].endswith("station=smt_t")
    assert by_no["smt_b"]["path"].endswith("station=smt_b")
    assert "T" in by_no["smt_t"]["title"]
    assert "B" in by_no["smt_b"]["title"]


if __name__ == "__main__":
    test_plant_label_and_gate_fold()
    test_scan_process_accepts_face_stations()
    test_store_and_scan_aliases_keep_face()
    test_count_station_key_keeps_face()
    test_menu_has_aoi_face_entries()
    print("OK smt_face_manual_scan")
