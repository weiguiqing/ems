"""维修位号带料：解析、BOM 匹配、替代料映射。"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_extract_refdes_from_aoi_pairs():
    from mrs_shopfloor_service import extract_refdes_list

    assert extract_refdes_list("U105 反向; U103 连锡; U101 虚焊; Q129 缺件") == [
        "U105",
        "U103",
        "U101",
        "Q129",
    ]
    assert extract_refdes_list("R12,C5,U3") == ["R12", "C5", "U3"]


def test_split_position_tokens():
    from mrs_shopfloor_service import split_position_tokens

    assert split_position_tokens("U105,U103 / R1") == {"U105", "U103", "R1"}


def test_lookup_refdes_with_substitute(monkeypatch=None):
    from mrs_shopfloor_service import lookup_refdes_materials
    import mrs_shopfloor_service as svc

    bom_line = SimpleNamespace(
        material_code="OLD-IC",
        material_name="旧芯片",
        spec="规格A",
        unit="PCS",
        position="U105,U999",
        sort_order=1,
        id=1,
    )
    bom = SimpleNamespace(id=9)

    class LineQ:
        def filter(self, *a, **k):
            return self

        def order_by(self, *a, **k):
            return self

        def all(self):
            return [bom_line]

    class FakeDb:
        def query(self, model):
            return LineQ()

    def fake_bom(*a, **k):
        return bom

    def fake_sub(*a, **k):
        return {
            "OLD-IC": {
                "material_code": "NEW-IC",
                "material_name": "新芯片",
                "spec": "",
                "unit": "PCS",
            }
        }

    def fake_enrich(db, *, material_code, bom_id):
        return {"material_name": "新芯片", "spec": "规格B", "unit": "PCS"}

    svc._resolve_repair_bom = fake_bom  # type: ignore
    svc._confirmed_substitute_map = fake_sub  # type: ignore
    svc._enrich_material_meta = fake_enrich  # type: ignore

    items = lookup_refdes_materials(
        FakeDb(),  # type: ignore
        model_code="M1",
        purchase_no="SO1",
        refdes_list=["U105", "ZZ9"],
    )
    assert items[0]["refdes"] == "U105"
    assert items[0]["material_code"] == "NEW-IC"
    assert items[0]["substituted_from"] == "OLD-IC"
    assert items[0]["source"] == "substitute"
    assert items[0]["qty"] == 1
    assert items[1]["refdes"] == "ZZ9"
    assert items[1]["material_code"] == ""


def test_resolve_repairer_label_format():
    from mrs_shopfloor_service import resolve_repairer_by_badge

    emp = SimpleNamespace(employee_no="10018", name="张三", is_active=True)

    class Q:
        def filter(self, *a, **k):
            return self

        def first(self):
            return emp

    class FakeDb:
        def query(self, *a, **k):
            return Q()

    out = resolve_repairer_by_badge(FakeDb(), "10018")  # type: ignore
    assert out["label"] == "10018 张三"
    assert out["employee_no"] == "10018"


if __name__ == "__main__":
    test_extract_refdes_from_aoi_pairs()
    test_split_position_tokens()
    test_lookup_refdes_with_substitute()
    test_resolve_repairer_label_format()
    print("OK repair_refdes_materials")
