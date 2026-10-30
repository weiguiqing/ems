"""工序6：生产计划验收（由预生产下推）"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

from database import SessionLocal
from models import PreProductionPlan, ProductionPlan
from planning_service import (
    create_production_from_pre,
    get_production_plan,
    list_production_plans,
    production_plan_to_dict,
    set_production_plan_status,
)
from pre_production_service import create_from_so, get_plan as get_pre, list_plans as list_pre, set_plan_status as set_pre_status

SO_NO = "SO202609120001"
PRE_NO = "YSC202609120001"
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


def _ensure_confirmed_pre(db) -> PreProductionPlan:
    rows = list_pre(db, so_no=SO_NO, limit=50)
    active = [r for r in rows if r.status in ("draft", "confirmed", "released")]
    # 作废已下推/旧计划，重新走 confirmed
    for r in active:
        if r.status == "released":
            r.status = "void"
        elif r.status == "draft":
            set_pre_status(db, r.id, "confirmed")
    db.flush()

    confirmed = [r for r in list_pre(db, so_no=SO_NO, limit=50) if r.status == "confirmed"]
    if confirmed:
        return confirmed[0]

    # 无 confirmed：新建
    plan = create_from_so(db, so_no=SO_NO, user="JL001", remark="工序6前置重建")
    db.flush()
    set_pre_status(db, plan.id, "confirmed")
    db.flush()
    plan, _ = get_pre(db, plan.id)
    return plan


def main() -> None:
    db = SessionLocal()
    try:
        # 作废旧生产计划（同 SO）以便可重复跑
        for old in list_production_plans(db, so_no=SO_NO, limit=50):
            if old.status in ("draft", "confirmed", "released"):
                old.status = "void"
        db.flush()

        pre = _ensure_confirmed_pre(db)
        db.commit()

        prod = create_production_from_pre(db, pre.id, user="JL001", remark="工序6虚拟验收")
        db.commit()
        prod, lines = get_production_plan(db, prod.id)
        assert prod.status == "draft"
        assert len(lines) >= 1
        assert any(ln.source_no == SO_NO for ln in lines)

        set_production_plan_status(db, prod.id, "confirmed")
        db.commit()
        prod, lines = get_production_plan(db, prod.id)
        assert prod.status == "confirmed"

        pre2, _ = get_pre(db, pre.id)
        assert pre2.status == "released", pre2.status

        plan_no = prod.plan_no
        pre_no = pre.plan_no
        pdata = production_plan_to_dict(prod, lines)
        line_count = pdata["line_count"]
        total_qty = pdata["total_qty"]
    finally:
        db.close()

    login = _http_json("POST", "/api/auth/login", body={"username": "JL001", "password": "888888"})
    token = login["token"]
    listed = _http_json("GET", f"/api/planning/production-plans?so_no={SO_NO}", token=token)
    assert any(x["plan_no"] == plan_no and x["status"] == "confirmed" for x in listed["items"]), listed

    report = [
        f"[OK] 预生产 {pre_no} status=confirmed → 下推",
        f"[OK] 生产计划 {plan_no} 行数={line_count} 数量合计={total_qty}",
        f"[OK] 确认生产计划 status=confirmed",
        f"[OK] 预生产已释放 status=released",
        f"[OK] HTTP /api/planning/production-plans 含 {plan_no}",
    ]
    print("==== STEP6 PASS ====")
    for r in report:
        print(r)

    out = Path(__file__).resolve().parents[1] / "_docs" / "virtual_tests" / "step06_production_plan.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    lines_md = [
        "# 工序6验收：生产计划",
        "",
        "- 结果: **PASS**",
        "- 页面: 计划 → 生产计划",
        "- API: POST /api/planning/production-plans/from-pre",
        f"- 销售订单: {SO_NO}",
        f"- 预生产: {pre_no}",
        f"- 生产计划: {plan_no}",
        "",
        "## 结果",
    ]
    lines_md.extend(f"- {x}" for x in report)
    lines_md.extend(
        [
            "",
            "## 定义",
            "- 前置：预生产计划 status=confirmed",
            "- 下推生成生产计划（前缀 SCJ），明细继承预生产/销售订单行",
            "- 预生产 → released；生产计划 draft → confirmed（闸门通过）",
            "",
            "## 闸门",
            "工序6已通过。确认后进入工序7：生产派工。",
        ]
    )
    out.write_text("\n".join(lines_md) + "\n", encoding="utf-8")
    mirror = Path(__file__).resolve().parents[2] / "_docs" / "virtual_tests" / "step06_production_plan.md"
    mirror.parent.mkdir(parents=True, exist_ok=True)
    mirror.write_text(out.read_text(encoding="utf-8"), encoding="utf-8")
    print("REPORT", mirror)


if __name__ == "__main__":
    main()
