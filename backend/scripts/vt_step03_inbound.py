"""工序3虚拟验收：采购合格/不合格 + 订单物料核实合格/不合格"""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path

from database import SessionLocal
from models import WarehouseMaterial
from purchase_service import (
    confirm_return,
    create_inspect_from_po,
    create_purchase_order,
    create_receipt_from_inspect,
    create_return_from_inspect,
    get_inspect,
    judge_inspect,
    post_receipt,
    set_purchase_order_status,
)
from customer_supply_service import (
    confirm_supply_return,
    create_supply,
    get_supply,
    judge_supply,
    post_supply_pass,
    set_supply_status,
)


def stock(db, owner: str, code: str) -> float:
    row = (
        db.query(WarehouseMaterial)
        .filter(WarehouseMaterial.customer_id == owner, WarehouseMaterial.material_code == code)
        .first()
    )
    return float(row.qty) if row else 0.0


def main() -> None:
    db = SessionLocal()
    report: list[str] = []

    before = stock(db, "internal", "VT-PUR-PASS-001")
    po = create_purchase_order(
        db,
        {
            "supplier_name": "虚拟供应商采购A",
            "stock_owner": "internal",
            "remark": "工序3采购合格",
            "lines": [
                {"material_code": "VT-PUR-PASS-001", "material_name": "采购合格料", "qty": 50, "unit_price": 1.2}
            ],
        },
        user="JL001",
    )
    set_purchase_order_status(db, po.id, "confirmed", user="JL001")
    db.commit()
    insp = create_inspect_from_po(db, po.id, user="JL001")
    db.flush()
    insp, ilines = get_inspect(db, insp.id)
    judge_inspect(db, insp.id, [{"line_id": ilines[0].id, "pass_qty": 50, "fail_qty": 0}], user="JL001")
    db.commit()
    rec = create_receipt_from_inspect(db, insp.id, user="JL001")
    post_receipt(db, rec.id, user="JL001")
    db.commit()
    after = stock(db, "internal", "VT-PUR-PASS-001")
    assert after == before + 50, (before, after)
    report.append(f"[OK] 采购合格入库 {po.po_no} -> {rec.receipt_no} stock {before}->{after}")

    before_b = stock(db, "internal", "VT-PUR-FAIL-001")
    po2 = create_purchase_order(
        db,
        {
            "supplier_name": "虚拟供应商采购B",
            "lines": [{"material_code": "VT-PUR-FAIL-001", "material_name": "采购不良料", "qty": 20, "unit_price": 1}],
        },
        user="JL001",
    )
    set_purchase_order_status(db, po2.id, "confirmed", user="JL001")
    db.commit()
    insp2 = create_inspect_from_po(db, po2.id, user="JL001")
    db.flush()
    insp2, ilines2 = get_inspect(db, insp2.id)
    judge_inspect(db, insp2.id, [{"line_id": ilines2[0].id, "pass_qty": 0, "fail_qty": 20}], user="JL001")
    db.commit()
    ret = create_return_from_inspect(db, insp2.id, user="JL001")
    confirm_return(db, ret.id, user="JL001")
    db.commit()
    after_b = stock(db, "internal", "VT-PUR-FAIL-001")
    assert after_b == before_b, (before_b, after_b)
    report.append(f"[OK] 采购不合格退供应商 {po2.po_no} return={ret.return_no} GOOD未增加({after_b})")

    before_c = stock(db, "VT-CUST-001", "VT-CS-PASS-001")
    cs = create_supply(
        db,
        {
            "so_id": 1,
            "so_no": "SO202609120001",
            "customer_code": "VT-CUST-001",
            "customer_name": "虚拟测试客户A",
            "remark": "工序3订单物料核实合格",
            "lines": [{"material_code": "VT-CS-PASS-001", "material_name": "客供合格料", "qty": 80}],
        },
        user="JL001",
    )
    set_supply_status(db, cs.id, "confirmed")
    db.commit()
    cs, cs_lines = get_supply(db, cs.id)
    judge_supply(db, cs.id, [{"line_id": cs_lines[0].id, "pass_qty": 80, "fail_qty": 0}], user="JL001")
    db.commit()
    post_supply_pass(db, cs.id, user="JL001")
    db.commit()
    after_c = stock(db, "VT-CUST-001", "VT-CS-PASS-001")
    assert after_c == before_c + 80, (before_c, after_c)
    report.append(f"[OK] 订单物料核实合格入库 {cs.cs_no} stock {before_c}->{after_c}")

    before_d = stock(db, "VT-CUST-001", "VT-CS-FAIL-001")
    cs2 = create_supply(
        db,
        {
            "so_id": 1,
            "so_no": "SO202609120001",
            "customer_code": "VT-CUST-001",
            "customer_name": "虚拟测试客户A",
            "remark": "工序3订单物料核实不合格",
            "lines": [{"material_code": "VT-CS-FAIL-001", "material_name": "客供不良料", "qty": 15}],
        },
        user="JL001",
    )
    set_supply_status(db, cs2.id, "confirmed")
    db.commit()
    cs2, cs_lines2 = get_supply(db, cs2.id)
    judge_supply(db, cs2.id, [{"line_id": cs_lines2[0].id, "pass_qty": 0, "fail_qty": 15}], user="JL001")
    db.commit()
    ret2 = confirm_supply_return(db, cs2.id, user="JL001")
    db.commit()
    after_d = stock(db, "VT-CUST-001", "VT-CS-FAIL-001")
    assert after_d == before_d, (before_d, after_d)
    report.append(f"[OK] 订单物料核实不合格退客户 {cs2.cs_no} return={ret2.return_no} GOOD未增加({after_d})")

    req = urllib.request.Request(
        "http://127.0.0.1:8888/api/auth/login",
        data=json.dumps({"username": "JL001", "password": "888888"}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    token = json.loads(urllib.request.urlopen(req, timeout=10).read())["token"]
    req2 = urllib.request.Request(
        "http://127.0.0.1:8888/api/customer-supply/orders?q=SO202609120001",
        headers={"X-Auth-Token": token},
    )
    items = json.loads(urllib.request.urlopen(req2, timeout=10).read())["items"]
    assert len(items) >= 2
    report.append(f"[OK] API列表可查到订单物料核实 {len(items)} 单")

    db.close()
    print("==== STEP3 PASS ====")
    for r in report:
        print(r)

    out = Path(__file__).resolve().parents[1] / "_docs" / "virtual_tests" / "step03_inbound_branches.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    body = [
        "# 工序3验收：订单物料核实 / 采购入库",
        "",
        "- 结果: **PASS**",
        "- 销售订单锚点: SO202609120001",
        "",
        "## 分支结果",
    ]
    body.extend(f"- {x}" for x in report)
    body.extend(
        [
            "",
            "## 覆盖",
            "1. 采购合格 → 入库过账 → GOOD库存增加",
            "2. 采购不合格 → 退供应商 → GOOD库存不增加",
            "3. 订单物料核实合格 → 客户仓入库",
            "4. 订单物料核实不合格 → 退客户 → 库存不增加",
            "",
            "## 新增能力",
            "- API: `/api/customer-supply/*`",
            "- 单据: 订单物料核实单(KF) / 退客户单(KFTH)",
            "",
            "## 闸门",
            "工序3已通过。确认后进入工序4：物料入库（汇合点确认）。",
        ]
    )
    out.write_text("\n".join(body) + "\n", encoding="utf-8")
    print("REPORT", out)


if __name__ == "__main__":
    main()
