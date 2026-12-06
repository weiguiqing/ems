"""第2项：齐套结论只认系统 qty，Excel 不参与判定。"""
from substitution_service import evaluate_kitting_line


def test_excel_mismatch_ignored_for_status():
    # 系统库存够：required=100, qty=100；Excel 却显示欠料
    r = evaluate_kitting_line(
        100,
        100,
        [],
        excel_in_qty=10,
        excel_demand_qty=100,
    )
    assert r["status"] == "ready"
    assert float(r["shortage_qty"]) == 0
    # ledger_owe 也不再跟 Excel
    assert float(r["ledger_owe_qty"]) == 0


def test_system_shortage_even_if_excel_full():
    # 系统缺：qty=20；Excel 假装已齐
    r = evaluate_kitting_line(
        100,
        20,
        [],
        excel_in_qty=100,
        excel_demand_qty=100,
    )
    assert r["status"] == "shortage"
    assert float(r["shortage_qty"]) == 80
    assert float(r["main_gap_qty"]) == 80


def test_substitute_covers_by_system_qty():
    r = evaluate_kitting_line(
        100,
        40,
        [{"stock_qty": 60}],
        excel_in_qty=0,
        excel_demand_qty=999,
    )
    assert r["status"] == "ready"
    assert bool(r["substitute_covered"]) is True
