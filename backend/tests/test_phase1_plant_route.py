"""一期：本厂站写路径 + 炉后闸门 + 站名单源。"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_major_processes_emit_plant_keys():
    from so_eng_process_service import union_major_processes_to_steps

    steps = union_major_processes_to_steps([["SMT", "DIP", "PACK"]])
    assert steps.get("prep") is True
    assert steps.get("smt") is True
    assert steps.get("plugin") is True
    assert steps.get("pre_oven") is True
    assert steps.get("post_oven") is True
    assert steps.get("post_solder") is True
    assert steps.get("packing") is True
    # 不再吐出大写 Wxx / PREP
    assert not any(str(k).upper().startswith("W") and str(k)[1:].isdigit() for k in steps)
    assert "PREP" not in steps


def test_apply_so_order_process_accepts_plant_keys():
    from so_eng_process_service import apply_so_order_process, union_major_processes_to_steps

    so = SimpleNamespace(
        eng_process_json="",
        eng_process_confirmed=False,
        eng_process_confirmed_by="",
        eng_process_confirmed_at=None,
        status="draft",
    )
    steps = union_major_processes_to_steps([["SMT", "PACK"]])
    apply_so_order_process(so, steps, required=True)
    assert "prep" in so.eng_process_json
    assert "smt" in so.eng_process_json
    assert "packing" in so.eng_process_json


def test_apply_so_order_process_rejects_empty():
    from so_eng_process_service import apply_so_order_process

    so = SimpleNamespace(
        eng_process_json="",
        eng_process_confirmed=False,
        eng_process_confirmed_by="",
        eng_process_confirmed_at=None,
        status="draft",
    )
    try:
        apply_so_order_process(so, {"foo": True}, required=True)
        assert False, "expected ValueError"
    except ValueError as e:
        assert "至少勾选" in str(e)


def test_route_step_gate_post_oven_blocks_without_scan(monkeypatch=None):
    from process_scan_service import _route_step_gate
    import process_scan_service as pss

    calls = {"ok": False}

    def fake_po(db, barcode):
        if calls["ok"]:
            return {"ok": True, "message": ""}
        return {"ok": False, "message": "未测炉后AOI"}

    pss.check_post_oven_pass = fake_po  # type: ignore
    blocked = _route_step_gate(None, "BC001", "post_oven")  # type: ignore
    assert blocked.get("ok") is False
    assert "炉后" in (blocked.get("message") or "")

    calls["ok"] = True
    ok = _route_step_gate(None, "BC001", "post_oven")  # type: ignore
    assert ok.get("ok") is True


def test_route_step_gate_unknown_not_passthrough():
    from process_scan_service import _route_step_gate

    out = _route_step_gate(None, "BC001", "not_a_real_station")  # type: ignore
    assert out.get("ok") is False


def test_station_labels_single_source():
    from board_gate import STATION_LABELS
    from plant_station import PLANT_STATION_LABELS

    assert STATION_LABELS["smt"] == PLANT_STATION_LABELS["smt"] == "SMT AOI"
    assert STATION_LABELS["pre_oven"] == PLANT_STATION_LABELS["pre_oven"] == "插件AOI"
    assert STATION_LABELS["post_oven"] == PLANT_STATION_LABELS["post_oven"] == "炉后AOI"


def test_legacy_bool_from_mrs_includes_post_oven():
    from so_eng_process_service import legacy_bool_from_mrs, mrs_from_enabled_map

    mrs = mrs_from_enabled_map({"plugin": True, "pre_oven": True, "post_oven": True, "post_solder": True})
    leg = legacy_bool_from_mrs(mrs)
    assert leg.get("insert") is True
    assert leg.get("pre_oven_aoi") is True
    assert leg.get("post_oven") is True
    assert leg.get("post_solder") is True


def test_previous_route_key_post_solder_sees_post_oven():
    from process_scan_service import _previous_route_key

    steps = {
        "insert": True,
        "pre_oven_aoi": True,
        "post_oven": True,
        "post_solder": True,
    }
    prev = _previous_route_key(steps, "post_solder")
    assert prev == "post_oven"


if __name__ == "__main__":
    test_major_processes_emit_plant_keys()
    test_apply_so_order_process_accepts_plant_keys()
    test_apply_so_order_process_rejects_empty()
    test_route_step_gate_post_oven_blocks_without_scan()
    test_route_step_gate_unknown_not_passthrough()
    test_station_labels_single_source()
    test_legacy_bool_from_mrs_includes_post_oven()
    test_previous_route_key_post_solder_sees_post_oven()
    print("OK phase1")
