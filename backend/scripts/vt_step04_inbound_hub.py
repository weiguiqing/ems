"""工序4：物料入库汇合验收"""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path

from database import SessionLocal
from material_inbound_service import list_material_inbounds


def main() -> None:
    db = SessionLocal()
    # 全量汇合（含采购+客供）
    all_hub = list_material_inbounds(db)
    # 按 SO 看客供侧
    so_hub = list_material_inbounds(db, so_no="SO202609120001")
    db.close()

    assert all_hub["summary"]["purchase_lines"] >= 1, all_hub["summary"]
    assert all_hub["summary"]["customer_supply_lines"] >= 1, all_hub["summary"]
    assert all_hub["hub_status"] == "ready", all_hub
    assert so_hub["summary"]["customer_supply_lines"] >= 1, so_hub["summary"]

    # HTTP
    req = urllib.request.Request(
        "http://127.0.0.1:8888/api/auth/login",
        data=json.dumps({"username": "JL001", "password": "888888"}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    token = json.loads(urllib.request.urlopen(req, timeout=10).read())["token"]
    req2 = urllib.request.Request(
        "http://127.0.0.1:8888/api/warehouse/material-inbounds?so_no=SO202609120001",
        headers={"X-Auth-Token": token},
    )
    http_hub = json.loads(urllib.request.urlopen(req2, timeout=10).read())
    assert http_hub["summary"]["customer_supply_lines"] >= 1

    req3 = urllib.request.Request(
        "http://127.0.0.1:8888/api/warehouse/material-inbounds",
        headers={"X-Auth-Token": token},
    )
    http_all = json.loads(urllib.request.urlopen(req3, timeout=10).read())
    assert http_all["hub_status"] == "ready"

    report = [
        f"[OK] 全量汇合 status={all_hub['hub_status_label']} purchase={all_hub['summary']['purchase_lines']} supply={all_hub['summary']['customer_supply_lines']}",
        f"[OK] 采购入库数量合计={all_hub['summary']['purchase_qty']}",
        f"[OK] 订单物料核实数量合计={all_hub['summary']['customer_supply_qty']}",
        f"[OK] SO202609120001 客供入库笔数={so_hub['summary']['customer_supply_lines']}",
        f"[OK] HTTP /api/warehouse/material-inbounds hub_status={http_all['hub_status']}",
    ]
    print("==== STEP4 PASS ====")
    for r in report:
        print(r)

    out = Path(__file__).resolve().parents[1] / "_docs" / "virtual_tests" / "step04_material_inbound_hub.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# 工序4验收：物料入库（汇合）",
        "",
        "- 结果: **PASS**",
        "- 页面: 仓储 → 物料入库",
        "- API: GET /api/warehouse/material-inbounds",
        "",
        "## 结果",
    ]
    lines.extend(f"- {x}" for x in report)
    lines.extend(
        [
            "",
            "## 汇合定义",
            "- 采购合格过账（source=purchase）",
            "- 订单物料核实合格过账（source=customer_supply）",
            "- 两侧都有记录 → hub_status=ready（汇合完成）",
            "",
            "## 闸门",
            "工序4已通过。确认后进入工序5：预生产计划。",
        ]
    )
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    # mirror
    mirror = Path(__file__).resolve().parents[2] / "_docs" / "virtual_tests" / "step04_material_inbound_hub.md"
    mirror.parent.mkdir(parents=True, exist_ok=True)
    mirror.write_text(out.read_text(encoding="utf-8"), encoding="utf-8")
    print("REPORT", mirror)


if __name__ == "__main__":
    main()
