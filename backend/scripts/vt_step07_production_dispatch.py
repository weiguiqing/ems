"""工序7：生产派工验收"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

from database import SessionLocal
from dispatch_service import (
    confirm_dispatch,
    create_dispatch_from_plan,
    get_dispatch,
    list_dispatches,
)
from models import ProductionOrder, ProductionPlan
from production_service import list_mos

SO_NO = "SO202609120001"
PLAN_NO = "SCJ202609120001"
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
        plan = db.query(ProductionPlan).filter(ProductionPlan.plan_no == PLAN_NO).first()
        assert plan, f"缺少生产计划 {PLAN_NO}"
        # 确保计划可派工
        if plan.status == "released":
            # 若已有确认派工，闸门复跑：作废旧派工与其 MO 关联后重建需计划 confirmed
            for d in list_dispatches(db, plan_no=PLAN_NO, limit=50):
                if d.status in ("draft", "confirmed"):
                    d.status = "void"
            for mo in list_mos(db, q=SO_NO, limit=50)[0]:
                if mo.source_plan_no == PLAN_NO and mo.status != "void":
                    mo.status = "void"
            plan.status = "confirmed"
            db.flush()
        elif plan.status == "draft":
            plan.status = "confirmed"
            db.flush()
        assert plan.status == "confirmed", plan.status
        db.commit()

        # 清理 draft 派工
        for d in list_dispatches(db, plan_no=PLAN_NO, limit=50):
            if d.status == "draft":
                d.status = "void"
        db.commit()

        disp = create_dispatch_from_plan(
            db,
            plan.id,
            work_line="SMT-01",
            work_team="甲班",
            user="JL001",
            remark="工序7虚拟验收",
        )
        db.commit()
        disp, lines = get_dispatch(db, disp.id)
        assert disp.status == "draft"
        assert len(lines) >= 1
        assert disp.work_line == "SMT-01"
        assert disp.work_team == "甲班"

        confirm_dispatch(db, disp.id, user="JL001")
        db.commit()
        disp, lines = get_dispatch(db, disp.id)
        assert disp.status == "confirmed"
        assert all(ln.mo_no for ln in lines), lines
        mo_nos = [ln.mo_no for ln in lines]

        for mno in mo_nos:
            mo = db.query(ProductionOrder).filter(ProductionOrder.mo_no == mno).first()
            assert mo, mno
            assert mo.status == "released"
            assert "SMT-01" in (mo.remark or "")
            assert "甲班" in (mo.remark or "")

        plan2 = db.query(ProductionPlan).filter(ProductionPlan.id == plan.id).first()
        assert plan2.status == "released"

        dispatch_no = disp.dispatch_no
        line_count = len(lines)
        mo_count = len(mo_nos)
    finally:
        db.close()

    login = _http_json("POST", "/api/auth/login", body={"username": "JL001", "password": "888888"})
    token = login["token"]
    listed = _http_json("GET", f"/api/production/dispatches?so_no={SO_NO}", token=token)
    assert any(x["dispatch_no"] == dispatch_no and x["status"] == "confirmed" for x in listed["items"]), listed
    mos = _http_json("GET", f"/api/production/orders?q={SO_NO}", token=token)
    assert len([m for m in mos["items"] if m.get("source_plan_no") == PLAN_NO]) >= mo_count

    report = [
        f"[OK] 生产计划 {PLAN_NO} → 派工单 {dispatch_no}",
        f"[OK] 线体=SMT-01 班组=甲班 行数={line_count}",
        f"[OK] 确认派工 status=confirmed 生产单数={mo_count}",
        f"[OK] 生产单已下达 released: {', '.join(mo_nos)}",
        f"[OK] 生产计划已释放 status=released",
        f"[OK] HTTP /api/production/dispatches 含 {dispatch_no}",
    ]
    print("==== STEP7 PASS ====")
    for r in report:
        print(r)

    out = Path(__file__).resolve().parents[1] / "_docs" / "virtual_tests" / "step07_production_dispatch.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    lines_md = [
        "# 工序7验收：生产派工",
        "",
        "- 结果: **PASS**",
        "- 页面: 生产 → 生产派工",
        "- API: /api/production/dispatches/*",
        f"- 生产计划: {PLAN_NO}",
        f"- 派工单: {dispatch_no}",
        f"- 生产单: {', '.join(mo_nos)}",
        "",
        "## 结果",
    ]
    lines_md.extend(f"- {x}" for x in report)
    lines_md.extend(
        [
            "",
            "## 定义",
            "- 前置：生产计划 status=confirmed",
            "- 派工指定线体/班组/数量（前缀 PG）",
            "- 确认后生成生产单（released），生产计划 → released",
            "",
            "## 闸门",
            "工序7已通过。确认后进入工序8：内部生产/委外执行。",
        ]
    )
    out.write_text("\n".join(lines_md) + "\n", encoding="utf-8")
    mirror = Path(__file__).resolve().parents[2] / "_docs" / "virtual_tests" / "step07_production_dispatch.md"
    mirror.parent.mkdir(parents=True, exist_ok=True)
    mirror.write_text(out.read_text(encoding="utf-8"), encoding="utf-8")
    print("REPORT", mirror)


if __name__ == "__main__":
    main()
