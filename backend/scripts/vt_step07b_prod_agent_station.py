"""验收：已领料加工单在生产智能体上指向卡点工位（含 so_id）。"""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path

from database import SessionLocal
from production_agent_service import list_production_board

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
        board = list_production_board(db, limit=40)
        station_items = [
            x for x in board["items"] if (x.get("primary_action") or {}).get("code") == "go_station"
        ]
        assert station_items, f"无卡点工位项 counts={board['counts']} items={len(board['items'])}"
        hit = station_items[0]
        nav = (hit["primary_action"] or {}).get("navigate") or ""
        assert "/production/stations" in nav or "/production/floor" in nav, nav
        assert "so_id=" in nav or hit.get("so_id"), nav
        report.append(
            f"[OK] {hit['mo_no']} so={hit.get('so_no')} → {hit['primary_action']['label']} nav={nav}"
        )
        report.append(f"[OK] counts.urge_station={board['counts'].get('urge_station')}")
    finally:
        db.close()

    login = _http_json("POST", "/api/auth/login", body={"username": "JL001", "password": "888888"})
    token = login["token"]
    http = _http_json("GET", "/api/shop-agents/production/board?limit=40", token=token)
    codes = [(x.get("mo_no"), (x.get("primary_action") or {}).get("code")) for x in http.get("items") or []]
    assert any(c == "go_station" for _, c in codes), codes
    report.append(f"[OK] HTTP board has go_station among {codes[:6]}")

    print("==== STEP7b PROD AGENT STATION PASS ====")
    for r in report:
        print(r)
    out = Path(__file__).resolve().parents[1] / "_docs" / "virtual_tests" / "step07b_prod_agent_station.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        "# 生产智能体 · 卡点工位\n\n- 结果: **PASS**\n\n"
        + "\n".join(f"- {x}" for x in report)
        + "\n",
        encoding="utf-8",
    )
    print("REPORT", out)


if __name__ == "__main__":
    main()
