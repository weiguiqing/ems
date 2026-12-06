"""本厂站码为工序主数据真相源；旧 W 只读兼容。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_list_process_routes_is_plant_only():
    from mrs_master_service import list_process_routes

    rows = list_process_routes()
    assert rows
    assert any(r["route_no"] == "smt" for r in rows)
    assert any(r["route_no"] == "post_solder" for r in rows)
    assert any(r["route_no"] == "repair" for r in rows)
    assert not any(
        str(r.get("route_no") or "").upper().startswith("W")
        and str(r.get("route_no") or "")[1:].isdigit()
        for r in rows
    )


def test_find_route_maps_w_to_plant():
    from mrs_master_service import find_route

    hit = find_route("W14")
    assert hit is not None
    assert hit["route_no"] == "post_solder"
    assert hit["route_name"] == "后焊"
    assert hit.get("station_scheme") == "plant"

    aoi = find_route("W07")
    assert aoi is not None
    assert aoi["route_no"] == "smt"
    assert "AOI" in (aoi["route_name"] or "")


def test_find_route_plant_direct():
    from mrs_master_service import find_route

    hit = find_route("plugin")
    assert hit is not None
    assert hit["route_no"] == "plugin"
    assert hit["route_name"] == "插件"


def test_station_options_plant():
    from process_station_service import station_options

    opts = station_options()
    codes = {o["code"] for o in opts}
    assert "smt" in codes
    assert "post_solder" in codes
    assert "W14" not in codes


def test_default_route_plant():
    from scan_service import DEFAULT_ROUTE, _route_for_mo

    assert "W14" not in DEFAULT_ROUTE
    assert "smt" in DEFAULT_ROUTE
    assert _route_for_mo(None) == list(DEFAULT_ROUTE)


def test_legacy_mrs_still_readable():
    from mrs_master_service import list_legacy_mrs_routes

    legacy = list_legacy_mrs_routes()
    assert legacy
    assert any(str(r.get("route_no") or "").upper() == "W14" for r in legacy)


def test_canonical_store_not_w():
    from mrs_route_exec import canonical_store_station

    assert canonical_store_station("W14") == "post_solder"
    assert canonical_store_station("W40") == "repair"
    assert canonical_store_station("smt_t") == "smt_t"


if __name__ == "__main__":
    test_list_process_routes_is_plant_only()
    test_find_route_maps_w_to_plant()
    test_find_route_plant_direct()
    test_station_options_plant()
    test_default_route_plant()
    test_legacy_mrs_still_readable()
    test_canonical_store_not_w()
    print("OK plant_route_source")
