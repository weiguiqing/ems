"""验收：客供发料按销售单预填（采购计划客供行）。"""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path

from database import SessionLocal
from customer_supply_service import preview_from_so
from models import ErpSalesOrder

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
        so = (
            db.query(ErpSalesOrder)
            .filter(ErpSalesOrder.material_source.in_(("客供", "customer", "customer_supply")))
            .order_by(ErpSalesOrder.id.desc())
            .first()
        )
        if not so:
            so = db.query(ErpSalesOrder).order_by(ErpSalesOrder.id.desc()).first()
        assert so, "无销售单"
        prev = preview_from_so(db, so_id=so.id)
        assert prev["so_id"] == so.id
        report.append(
            f"[OK] SO {so.so_no} items={len(prev.get('items') or [])} "
            f"existing={prev.get('existing_cs_no') or '-'}"
        )
        if (getattr(so, "material_source", None) or "") in ("客供", "customer", "customer_supply"):
            assert prev["items"], prev
            report.append(f"[OK] 客供单预填行数 {len(prev['items'])} 首行 {prev['items'][0]}")
        so_id = so.id
    finally:
        db.close()

    login = _http_json("POST", "/api/auth/login", body={"username": "JL001", "password": "888888"})
    http = _http_json(
        "GET", f"/api/customer-supply/from-so/preview?so_id={so_id}", token=login["token"]
    )
    assert "items" in http
    report.append(f"[OK] HTTP preview so_id={so_id} items={len(http.get('items') or [])}")

    print("==== STEP4c CS FROM-SO PREVIEW PASS ====")
    for r in report:
        print(r)
    out = Path(__file__).resolve().parents[1] / "_docs" / "virtual_tests" / "step04c_cs_from_so_preview.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        "# 客供发料 · 按销售单预填\n\n- 结果: **PASS**\n\n"
        + "\n".join(f"- {x}" for x in report)
        + "\n",
        encoding="utf-8",
    )
    print("REPORT", out)


if __name__ == "__main__":
    main()
