"""景立创贴装口径：工序优先，品名/规格描述兜底，禁用整机纯插件强改。"""
from types import SimpleNamespace

from mount_classification import classify_line_mount
from mount_type import classify_mount_type


def test_chip_resistor_by_description_is_smt():
    assert classify_mount_type(process="", material_name="片状固定电阻器", spec="") == "SMT"
    assert classify_mount_type(process=None, material_name="片式电容", spec="0603") == "SMT"


def test_process_column_wins_over_description():
    assert classify_mount_type(process="DIP", material_name="片状固定电阻器", spec="") == "DIP"
    assert classify_mount_type(process="SMT", material_name="镀锡端子", spec="") == "SMT"


def test_pcb_is_na():
    assert classify_mount_type(process="", material_name="印制板", spec="") == "N/A"


def test_dip_only_profile_does_not_force_empty_process_chip():
    line = SimpleNamespace(
        process="",
        material_name="片状固定电阻器",
        spec="",
        position="R1 R2",
        material_code="07.09.0119",
    )
    m = classify_line_mount(line, placement_index={}, assembly_profile="dip_only")
    assert m["mount_type"] == "SMT"
    assert "纯插件" not in (m.get("mount_reason") or "")


def test_unknown_description_becomes_na_not_dip_only():
    line = SimpleNamespace(
        process="",
        material_name="未知物料XYZ",
        spec="",
        position="X1",
        material_code="99.99.9999",
    )
    m = classify_line_mount(line, placement_index={}, assembly_profile="dip_only")
    assert m["mount_type"] == "N/A"
    assert "纯插件" not in (m.get("mount_reason") or "")
