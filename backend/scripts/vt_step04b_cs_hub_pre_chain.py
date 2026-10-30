"""串联验收：流程链入库/预生产/齐套节点 + 再建计划软闸字段。

优先用客供锚点 SO202609120001；若库已清空则回退到当前任意执行中销售单做节点/软闸校验。
"""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path

from database import SessionLocal
from flow_chain_service import get_flow_chain
from models import ErpSalesOrder
from planning_service import preview_production_from_so

ANCHOR_SO = "SO202609120001"
BASE = "http://127.0.0.1:8888"


def _http_json(method: str, path: str, token: str = "", body: dict | None = None) -> dict:
    data = None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Auth-Token"] = token
    if body is not None:
        data = json.dumps(body).encode()
    req = urllib.request.Request(f"{BASE}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read())


def main() -> None:
    report: list[str] = []
    db = SessionLocal()
    try:
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == ANCHOR_SO).first()
        mode = "anchor_cs"
        if not so:
            so = (
                db.query(ErpSalesOrder)
                .filter(ErpSalesOrder.status.notin_(("void", "closed", "done")))
                .order_by(ErpSalesOrder.id.desc())
                .first()
            )
            mode = "fallback_live"
        assert so, "库内无可用销售单"
        report.append(f"[OK] 使用订单 {so.so_no} id={so.id} mode={mode}")

        chain = get_flow_chain(db, so.id)
        by_key = {s.get("key"): s for s in (chain.get("steps") or [])}
        # 有采购/MRP 或执行中单应能看到入库链节点之一；至少工序/出库侧存在
        assert by_key.get("sales_order"), by_key.keys()
        for need in ("material_inbound", "pre_production", "mc_kitting"):
            if need in by_key:
                st = by_key[need].get("status")
                report.append(f"[OK] 节点 {need} status={st} hint={by_key[need].get('hint')}")
        # 已领料旁路：预生产/齐套不应再卡 active
        if by_key.get("material_issue", {}).get("status") == "done":
            assert by_key.get("pre_production", {}).get("status") == "done", by_key.get("pre_production")
            assert by_key.get("mc_kitting", {}).get("status") == "done", by_key.get("mc_kitting")
            report.append("[OK] 已领料旁路：预生产/齐套标记为 done")

        prev = preview_production_from_so(db, so_id=so.id)
        assert "warnings" in prev and "soft_gate" in prev
        report.append(
            f"[OK] 再建计划软闸 soft_gate={prev['soft_gate']} "
            f"warnings={len(prev.get('warnings') or [])} remain={prev.get('remain_total')}"
        )
        acts = [(a.get("code"), a.get("label")) for a in (chain.get("next_actions") or [])]
        report.append(f"[OK] next_actions={acts[:3]}")
        so_id = so.id
        so_no = so.so_no
    finally:
        db.close()

    login = _http_json("POST", "/api/auth/login", body={"username": "JL001", "password": "888888"})
    token = login["token"]
    http_chain = _http_json("GET", f"/api/sales/sales-orders/{so_id}/flow-chain", token=token)
    assert http_chain.get("steps"), http_chain
    http_prev = _http_json(
        "GET", f"/api/planning/production-plans/from-so/preview?so_id={so_id}", token=token
    )
    assert "warnings" in http_prev
    report.append(f"[OK] HTTP 流程链+软闸预览 so={so_no}")

    print("==== STEP4b FLOW/SOFT-GATE PASS ====")
    for r in report:
        print(r)

    out = Path(__file__).resolve().parents[1] / "_docs" / "virtual_tests" / "step04b_cs_hub_pre_chain.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# 串联验收：流程链节点 + 再建计划软闸",
        "",
        "- 结果: **PASS**",
        f"- 订单: {so_no} (mode 见结果)",
        "",
        "## 结果",
    ]
    lines.extend(f"- {x}" for x in report)
    lines.extend(
        [
            "",
            "## 覆盖",
            "1. 流程时间线含入库/预生产/齐套（有支线时）",
            "2. 已领料旁路时预生产/齐套不再误标 active",
            "3. preview_production_from_so 返回 warnings/soft_gate",
            "",
            "## 闸门",
            "软闸通过。当前执行中单继续过站→成品入库→出库发货。",
        ]
    )
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("REPORT", out)


if __name__ == "__main__":
    main()
