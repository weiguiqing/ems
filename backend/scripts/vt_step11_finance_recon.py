"""工序11：财务核算对账验收（终工序）"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

from database import Base, SessionLocal, engine
import models  # noqa: F401
from migrate import migrate
from models import ErpSalesOrder, SoFinanceRecon
from so_finance_recon_service import close_so_recon, get_so_recon, settle_so_ar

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
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        raise AssertionError(f"HTTP {e.code} {path}: {detail}") from e


def main() -> None:
    migrate()
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    try:
        hub0 = get_so_recon(db, so_no=SO_NO)
        assert hub0["summary"]["delivery_count"] >= 1, hub0["summary"]
        assert hub0["summary"]["ar_amount"] > 0, hub0["summary"]

        if hub0["hub_status"] == "closed":
            recon = hub0["recon"]
            assert recon and recon["status"] == "closed"
            receipt_no = (hub0["receipt_nos"] or ["(已关账)"])[0]
            recon_no = recon["recon_no"]
            so_status = hub0["so_status"]
            ar_amount = hub0["summary"]["ar_amount"]
            ar_settled = hub0["summary"]["ar_settled"]
            return_count = hub0["summary"]["return_count"]
        else:
            if hub0["summary"]["ar_open"] > 1e-6:
                settled = settle_so_ar(db, so_no=SO_NO, user="JL001")
                db.commit()
                receipt_no = settled["receipt_no"]
                hub1 = settled["hub"]
            else:
                receipt_no = (hub0["receipt_nos"] or ["(已核销)"])[0]
                hub1 = get_so_recon(db, so_no=SO_NO)

            assert hub1["hub_status"] == "ready", hub1
            assert hub1["summary"]["ar_open"] <= 1e-6

            row = close_so_recon(db, so_no=SO_NO, user="JL001")
            db.commit()
            hub2 = get_so_recon(db, so_no=SO_NO)
            assert hub2["hub_status"] == "closed", hub2
            assert row.status == "closed"
            so = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == SO_NO).first()
            assert so and so.status == "closed"
            recon_no = row.recon_no
            so_status = so.status
            ar_amount = hub2["summary"]["ar_amount"]
            ar_settled = hub2["summary"]["ar_settled"]
            return_count = hub2["summary"]["return_count"]
    finally:
        db.close()

    login = _http_json("POST", "/api/auth/login", body={"username": "JL001", "password": "888888"})
    token = login["token"]
    http_hub = _http_json("GET", f"/api/finance/so-recon?so_no={SO_NO}", token=token)
    assert http_hub["hub_status"] == "closed", http_hub

    report = [
        f"[OK] 订单 {SO_NO} 发货应收金额={ar_amount} 已核销={ar_settled}",
        f"[OK] 收款核销 {receipt_no}",
        f"[OK] 退货勾稽笔数={return_count}",
        f"[OK] 对账关账 {recon_no}，销售订单 status={so_status}",
        f"[OK] HTTP /api/finance/so-recon hub_status=closed",
    ]
    print("==== STEP11 PASS ====")
    for r in report:
        print(r)

    out = Path(__file__).resolve().parents[1] / "_docs" / "virtual_tests" / "step11_finance_recon.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    lines_md = [
        "# 工序11验收：财务核算对账（终工序）",
        "",
        "- 结果: **PASS**",
        "- 页面: 财务 → 财务核算对账",
        "- API: /api/finance/so-recon*",
        f"- 销售订单: {SO_NO}",
        f"- 对账单: {recon_no}",
        f"- 收款单: {receipt_no}",
        "",
        "## 结果",
    ]
    lines_md.extend(f"- {x}" for x in report)
    lines_md.extend(
        [
            "",
            "## 定义",
            "- 按销售订单勾稽发货单、应收 stub、退货回流、收款核销",
            "- 应收全部核销 → hub_status=ready → 对账关账 → SO=closed",
            "",
            "## 闸门",
            "工序11已通过。全流程虚拟验收链结束。",
        ]
    )
    out.write_text("\n".join(lines_md) + "\n", encoding="utf-8")
    mirror = Path(__file__).resolve().parents[2] / "_docs" / "virtual_tests" / "step11_finance_recon.md"
    mirror.parent.mkdir(parents=True, exist_ok=True)
    mirror.write_text(out.read_text(encoding="utf-8"), encoding="utf-8")
    print("REPORT", mirror)


if __name__ == "__main__":
    main()
