"""工序9：销售出货验收（出库过账 → 打包条码 → 发货确认）"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from database import SessionLocal
from models import ArReceivableStub, ErpSalesOrder, WarehouseMaterial
from sales_service import get_sales_order
from shipping_service import (
    confirm_delivery,
    create_delivery_from_issue,
    create_issue_from_so,
    get_delivery,
    get_issue,
    list_deliveries,
    list_issues,
    post_issue,
    register_pack_barcode,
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
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        raise AssertionError(f"HTTP {e.code} {path}: {detail}") from e


def _ensure_stock(db, code: str, need: float, name: str = "") -> None:
    row = (
        db.query(WarehouseMaterial)
        .filter(WarehouseMaterial.customer_id == "internal", WarehouseMaterial.material_code == code)
        .first()
    )
    if not row:
        db.add(
            WarehouseMaterial(
                customer_id="internal",
                customer_name="内部库存",
                material_code=code,
                material_name=name or code,
                qty=need,
                locked_qty=0,
                remark="工序9虚拟成品库存",
            )
        )
    else:
        avail = float(row.qty or 0) - float(row.locked_qty or 0)
        if avail < need:
            row.qty = float(row.qty or 0) + (need - avail)


def main() -> None:
    db = SessionLocal()
    try:
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == SO_NO).first()
        assert so, f"缺少销售订单 {SO_NO}"
        so, lines = get_sales_order(db, so.id)
        assert lines, "销售订单无明细"

        # 若已全部出货：直接复用最近发货单
        all_shipped = all(float(ln.shipped_qty or 0) + 1e-6 >= float(ln.qty or 0) for ln in lines)
        if all_shipped and so.status in ("done", "closed"):
            issues = [i for i in list_issues(db, q=SO_NO) if i.status in ("posted", "delivered")]
            assert issues, "SO 已完成但无出库单"
            issue = issues[0]
            dels = [d for d in list_deliveries(db) if d.so_no == SO_NO and d.status == "confirmed"]
            assert dels, "SO 已完成但无发货单"
            deli = dels[0]
            ar = db.query(ArReceivableStub).filter(ArReceivableStub.source_no == deli.delivery_no).first()
            issue_no = issue.issue_no
            delivery_no = deli.delivery_no
            so_status = so.status
            ar_amount = float(ar.amount or 0) if ar else 0
            pack_bc = "(已存在)"
        else:
            # 补齐各行成品库存（VT-MAT-001 已有成品入库；VT-MAT-002 补虚拟库存）
            for ln in lines:
                pending = max(0.0, float(ln.qty or 0) - float(ln.shipped_qty or 0))
                if pending > 0:
                    _ensure_stock(db, ln.material_code, pending, ln.material_name or "")
            db.commit()

            # 作废同 SO 草稿出库，避免冲突
            for old in list_issues(db, q=SO_NO, status="draft"):
                old.status = "void"
            db.commit()

            issue = create_issue_from_so(db, so.id, user="JL001")
            db.commit()
            issue, ilines = get_issue(db, issue.id)
            assert issue.status == "draft"
            assert len(ilines) >= 1

            before = {}
            for ln in ilines:
                mat = (
                    db.query(WarehouseMaterial)
                    .filter(
                        WarehouseMaterial.customer_id == "internal",
                        WarehouseMaterial.material_code == ln.material_code,
                    )
                    .first()
                )
                before[ln.material_code] = float(mat.qty or 0) if mat else 0.0

            post_issue(db, issue.id, user="JL001")
            db.commit()
            issue, ilines = get_issue(db, issue.id)
            assert issue.status == "posted"

            for ln in ilines:
                mat = (
                    db.query(WarehouseMaterial)
                    .filter(
                        WarehouseMaterial.customer_id == "internal",
                        WarehouseMaterial.material_code == ln.material_code,
                    )
                    .first()
                )
                after = float(mat.qty or 0) if mat else 0.0
                assert after == before[ln.material_code] - float(ln.qty or 0), (
                    ln.material_code,
                    before[ln.material_code],
                    after,
                    ln.qty,
                )

            pack_bc = f"PACK-VT-{uuid.uuid4().hex[:8]}"
            register_pack_barcode(
                db,
                {
                    "issue_id": issue.id,
                    "barcode": pack_bc,
                    "material_code": ilines[0].material_code,
                    "qty": float(ilines[0].qty or 0),
                    "box_no": "BOX-VT-01",
                },
                user="JL001",
            )
            db.commit()

            deli = create_delivery_from_issue(
                db,
                issue.id,
                user="JL001",
                carrier="虚拟承运",
                tracking_no="VT-SF-09001",
            )
            confirm_delivery(db, deli.id, user="JL001")
            db.commit()

            deli, _ = get_delivery(db, deli.id)
            issue, _ = get_issue(db, issue.id)
            so2, so_lines = get_sales_order(db, so.id)
            ar = db.query(ArReceivableStub).filter(ArReceivableStub.source_no == deli.delivery_no).first()

            assert deli.status == "confirmed"
            assert issue.status == "delivered"
            assert all(float(ln.shipped_qty or 0) + 1e-6 >= float(ln.qty or 0) for ln in so_lines)
            assert so2.status == "done", so2.status
            assert ar is not None

            issue_no = issue.issue_no
            delivery_no = deli.delivery_no
            so_status = so2.status
            ar_amount = float(ar.amount or 0)
    finally:
        db.close()

    login = _http_json("POST", "/api/auth/login", body={"username": "JL001", "password": "888888"})
    token = login["token"]
    issues_http = _http_json("GET", f"/api/shipping/issues?q={SO_NO}", token=token)
    assert any(x["issue_no"] == issue_no for x in issues_http["items"]), issues_http
    dels_http = _http_json("GET", "/api/shipping/deliveries", token=token)
    assert any(x["delivery_no"] == delivery_no for x in dels_http["items"]), dels_http

    report = [
        f"[OK] 销售出库过账 {issue_no}（SO={SO_NO}）",
        f"[OK] 打包条码 {pack_bc}",
        f"[OK] 发货确认 {delivery_no} 应收stub={ar_amount}",
        f"[OK] 销售订单状态 → {so_status}（全部出货）",
        f"[OK] HTTP /api/shipping/issues + deliveries 校验通过",
    ]
    print("==== STEP9 PASS ====")
    for r in report:
        print(r)

    out = Path(__file__).resolve().parents[1] / "_docs" / "virtual_tests" / "step09_sales_shipping.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    lines_md = [
        "# 工序9验收：销售出货",
        "",
        "- 结果: **PASS**",
        "- 页面: 出货 → 销售出库单 / 发货单",
        "- API: /api/shipping/*",
        f"- 销售订单: {SO_NO}",
        f"- 出库单: {issue_no}",
        f"- 发货单: {delivery_no}",
        "",
        "## 结果",
    ]
    lines_md.extend(f"- {x}" for x in report)
    lines_md.extend(
        [
            "",
            "## 定义",
            "- 由销售订单下推出库单 → 过账扣 GOOD 库存 → 登记打包条码 → 发货确认",
            "- 全部出货后 SO → done，并生成应收 stub",
            "",
            "## 闸门",
            "工序9已通过。确认后进入工序10：销售不良退货回流。",
        ]
    )
    out.write_text("\n".join(lines_md) + "\n", encoding="utf-8")
    mirror = Path(__file__).resolve().parents[2] / "_docs" / "virtual_tests" / "step09_sales_shipping.md"
    mirror.parent.mkdir(parents=True, exist_ok=True)
    mirror.write_text(out.read_text(encoding="utf-8"), encoding="utf-8")
    print("REPORT", mirror)


if __name__ == "__main__":
    main()
