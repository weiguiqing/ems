"""验收：订单主智能体看板暴露流程链 navigate（客供/过站）。"""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path

from agent_orchestrator_service import list_orchestrator_board
from database import SessionLocal

BASE = "http://127.0.0.1:8888"


def main() -> None:
    report: list[str] = []
    db = SessionLocal()
    try:
        board = list_orchestrator_board(db, limit=40)
        with_nav = [x for x in board["items"] if (x.get("navigate") or "").strip()]
        assert with_nav, f"无 navigate 项 counts={board.get('counts')} n={len(board['items'])}"
        codes = {(x.get("suggested_code"), (x.get("navigate") or "")[:60]) for x in with_nav}
        report.append(f"[OK] navigate 项 {len(with_nav)}：{sorted(codes)[:6]}")
        # 常见卡点至少一种
        assert any(
            c.startswith("hint_") or "/production/" in n or "/warehouse/" in n for c, n in codes
        ), codes
    finally:
        db.close()

    data = json.dumps({"username": "JL001", "password": "888888"}).encode()
    req = urllib.request.Request(
        f"{BASE}/api/auth/login", data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        token = json.loads(resp.read())["token"]
    req2 = urllib.request.Request(
        f"{BASE}/api/orchestrator/board?limit=40",
        headers={"X-Auth-Token": token},
        method="GET",
    )
    with urllib.request.urlopen(req2, timeout=20) as resp:
        http = json.loads(resp.read())
    assert any((x.get("navigate") or "").strip() for x in http.get("items") or []), http.get("items")
    report.append("[OK] HTTP orchestrator board 含 navigate")

    print("==== STEP7c ORCHESTRATOR NAVIGATE PASS ====")
    for r in report:
        print(r)
    out = Path(__file__).resolve().parents[1] / "_docs" / "virtual_tests" / "step07c_orchestrator_navigate.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        "# 订单主智能体 · navigate\n\n- 结果: **PASS**\n\n" + "\n".join(f"- {x}" for x in report) + "\n",
        encoding="utf-8",
    )
    print("REPORT", out)


if __name__ == "__main__":
    main()
