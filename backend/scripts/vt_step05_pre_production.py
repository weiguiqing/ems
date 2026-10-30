"""工序5：预生产计划验收"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

from database import SessionLocal
from pre_production_service import (
    check_so_readiness,
    create_from_so,
    get_plan,
    list_plans,
    plan_to_dict,
    set_plan_status,
)

SO_NO = "SO202609120001"
BASE = "http://127.0.0.1:8888"


def _http_json(method: str, path: str, token: str = "", body: dict | None = None) -> dict:
    data = None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Auth-Token"] = token
    if body is not None:
        data = json.dumps(body).encode()
    req = urllib.request.Request(f"{BASE}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        raise AssertionError(f"HTTP {e.code} {path}: {detail}") from e


def main() -> None:
    db = SessionLocal()
    try:
        ready = check_so_readiness(db, SO_NO)
        assert ready["ready"] is True, ready

        # 清理同 SO 未作废计划，保证可重复跑
        for old in list_plans(db, so_no=SO_NO, limit=50):
            if old.status in ("draft", "confirmed", "released"):
                old.status = "void"
        db.commit()

        plan = create_from_so(db, so_no=SO_NO, user="JL001", remark="工序5虚拟验收")
        db.commit()
        plan, lines = get_plan(db, plan.id)
        assert plan.status == "draft", plan.status
        assert len(lines) >= 1, lines
        assert plan.so_no == SO_NO

        set_plan_status(db, plan.id, "confirmed")
        db.commit()
        plan, lines = get_plan(db, plan.id)
        assert plan.status == "confirmed"
        plan_dict = plan_to_dict(plan, lines)
        plan_no = plan.plan_no
        line_count = len(lines)
        total_qty = plan_dict["total_qty"]
    finally:
        db.close()

    # HTTP
    login = _http_json("POST", "/api/auth/login", body={"username": "JL001", "password": "888888"})
    token = login["token"]
    readiness = _http_json("GET", f"/api/pre-production/readiness?so_no={SO_NO}", token=token)
    assert readiness["ready"] is True, readiness

    listed = _http_json("GET", f"/api/pre-production/plans?so_no={SO_NO}", token=token)
    assert any(x["plan_no"] == plan_no and x["status"] == "confirmed" for x in listed["items"]), listed

    report = [
        f"[OK] 汇合就绪 ready={ready['ready']} hub={ready['inbound_hub_status']}",
        f"[OK] 生成预生产计划 {plan_no} 行数={line_count} 数量合计={total_qty}",
        f"[OK] 确认状态 status=confirmed",
        f"[OK] HTTP readiness ready={readiness['ready']}",
        f"[OK] HTTP 列表含 {plan_no}",
    ]
    print("==== STEP5 PASS ====")
    for r in report:
        print(r)

    out = Path(__file__).resolve().parents[1] / "_docs" / "virtual_tests" / "step05_pre_production.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    lines_md = [
        "# 工序5验收：预生产计划",
        "",
        "- 结果: **PASS**",
        "- 页面: 计划 → 预生产计划",
        "- API: /api/pre-production/*",
        f"- 销售订单: {SO_NO}",
        f"- 预生产计划: {plan_no}",
        "",
        "## 结果",
    ]
    lines_md.extend(f"- {x}" for x in report)
    lines_md.extend(
        [
            "",
            "## 定义",
            "- 前置：物料入库汇合 hub_status=ready",
            "- 由销售订单生成预生产计划（前缀 YSC）",
            "- 状态：draft → confirmed（闸门通过）",
            "",
            "## 闸门",
            "工序5已通过。确认后进入工序6：生产计划。",
        ]
    )
    out.write_text("\n".join(lines_md) + "\n", encoding="utf-8")
    mirror = Path(__file__).resolve().parents[2] / "_docs" / "virtual_tests" / "step05_pre_production.md"
    mirror.parent.mkdir(parents=True, exist_ok=True)
    mirror.write_text(out.read_text(encoding="utf-8"), encoding="utf-8")
    print("REPORT", mirror)


if __name__ == "__main__":
    main()
