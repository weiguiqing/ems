"""工程工序：SMT AOI 面别子选项（闸门仍 smt，摘要带 T/B）。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_normalize_and_label():
    from so_eng_process_service import format_smt_process_label, normalize_smt_faces

    assert normalize_smt_faces(["B", "T", "T"]) == ["B", "T"] or normalize_smt_faces(["T", "B"]) == ["T", "B"]
    assert set(normalize_smt_faces("T+B")) == {"T", "B"}
    assert format_smt_process_label(["T", "B"]) == "SMT AOI（T+B）"
    assert format_smt_process_label(["T"]) == "SMT AOI-T"
    assert format_smt_process_label(["B"]) == "SMT AOI-B"


def test_extract_faces_from_steps():
    from so_eng_process_service import extract_smt_faces_from_steps

    assert extract_smt_faces_from_steps({"smt": True}) is None
    assert extract_smt_faces_from_steps({"smt": True, "smt_face_t": True, "smt_face_b": False}) == ["T"]
    assert extract_smt_faces_from_steps({"smt_face_t": False, "smt_face_b": False}) == []
    assert set(extract_smt_faces_from_steps({"smt_faces": ["T", "B"]}) or []) == {"T", "B"}


def test_attach_and_enabled_map():
    from so_eng_process_service import (
        attach_smt_faces,
        enabled_map_from_mrs,
        mrs_from_enabled_map,
        smt_faces_from_mrs,
    )

    mrs = mrs_from_enabled_map({"prep": True, "smt": True, "smt_face_t": True}, source="test")
    assert all(s.get("route_no") != "smt_face_t" for s in mrs.get("steps") or [])
    mrs = attach_smt_faces(mrs, ["T"], require_when_smt=True)
    assert mrs.get("smt_faces") == ["T"]
    faces = smt_faces_from_mrs(mrs)
    assert faces == ["T"]
    step_map = enabled_map_from_mrs(mrs)
    assert step_map.get("smt") is True
    assert step_map.get("smt_face_t") is True
    assert step_map.get("smt_face_b") is False

    # 允许只选 B
    mrs_b = mrs_from_enabled_map({"smt": True}, source="test")
    mrs_b = attach_smt_faces(mrs_b, ["B"], require_when_smt=True)
    assert mrs_b.get("smt_faces") == ["B"]

    # 旧单无 smt_faces：默认双面
    legacy = mrs_from_enabled_map({"smt": True}, source="test")
    assert "smt_faces" not in legacy
    assert set(smt_faces_from_mrs(legacy)) == {"T", "B"}


def test_coerce_keeps_plugin_and_faces():
    from so_eng_process_service import _coerce_input_to_mrs, attach_smt_faces, extract_smt_faces_from_steps

    raw = {
        "prep": True,
        "smt": True,
        "plugin": True,
        "smt_face_t": True,
        "smt_face_b": True,
        "packing": True,
    }
    mrs = _coerce_input_to_mrs(raw)
    nos = {s.get("route_no") for s in mrs.get("steps") or []}
    assert "smt" in nos
    assert "plugin" in nos
    assert "smt_face_t" not in nos
    faces = extract_smt_faces_from_steps(raw)
    mrs = attach_smt_faces(mrs, faces)
    assert set(mrs.get("smt_faces") or []) == {"T", "B"}


def test_defs_mark_has_faces():
    from so_eng_process_service import process_step_defs

    smt = next(d for d in process_step_defs() if d["key"] == "smt")
    assert smt.get("has_faces") is True


if __name__ == "__main__":
    test_normalize_and_label()
    test_extract_faces_from_steps()
    test_attach_and_enabled_map()
    test_coerce_keeps_plugin_and_faces()
    test_defs_mark_has_faces()
    print("OK smt_faces_eng_process")
