"""工序10：销售不良退货回流验收（内部不良→返工 / 来料不良→IQC）"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

from database import SessionLocal
from aftersales_service import (
    branch_iqc,
    branch_rework,
    confirm_return,
    create_return_from_issue,
    get_return,
    set_return_defect_kind,
)
from models import OutsourceInspect, ProductionOrder, SalesIssue, SalesIssueLine
from migrate import migrate

SO_NO = "SO202609120001"
ISSUE_NO = "XSCK202609120001"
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
    db = SessionLocal()
    try:
        issue = db.query(SalesIssue).filter(SalesIssue.issue_no == ISSUE_NO).first()
        assert issue and issue.status in ("posted", "delivered"), issue
        ilines = db.query(SalesIssueLine).filter(SalesIssueLine.issue_id == issue.id).order_by(SalesIssueLine.id).all()
        assert ilines, "出库无明细"
        line_a = ilines[0]
        line_b = ilines[1] if len(ilines) > 1 else ilines[0]

        # —— 路径A：内部不良 → 返工生产单 ——
        ret1 = create_return_from_issue(
            db,
            issue.id,
            user="JL001",
            qtys=[{"issue_line_id": line_a.id, "qty": 5}],
        )
        confirm_return(db, ret1.id, user="JL001")
        set_return_defect_kind(db, ret1.id, "internal")
        branch_rework(db, ret1.id, user="JL001")
        db.commit()
        ret1, _ = get_return(db, ret1.id)
        assert ret1.branch == "rework"
        assert ret1.defect_kind == "internal"
        mo = db.query(ProductionOrder).filter(ProductionOrder.id == ret1.flow_doc_id).first()
        assert mo and mo.status == "released" and "返工" in (mo.remark or "")
        rework_no = mo.mo_no
        ret1_no = ret1.return_no

        # —— 路径B：来料不良 → IQC 送检 ——
        ret2 = create_return_from_issue(
            db,
            issue.id,
            user="JL001",
            qtys=[{"issue_line_id": line_b.id, "qty": 5}],
        )
        confirm_return(db, ret2.id, user="JL001")
        set_return_defect_kind(db, ret2.id, "incoming")
        branch_iqc(db, ret2.id, user="JL001")
        db.commit()
        ret2, _ = get_return(db, ret2.id)
        assert ret2.branch == "iqc"
        assert ret2.defect_kind == "incoming"
        insp = db.query(OutsourceInspect).filter(OutsourceInspect.id == ret2.flow_doc_id).first()
        assert insp and insp.inspect_no == ret2.flow_doc_no
        iqc_no = insp.inspect_no
        ret2_no = ret2.return_no
    finally:
        db.close()

    login = _http_json("POST", "/api/auth/login", body={"username": "JL001", "password": "888888"})
    token = login["token"]
    listed = _http_json("GET", "/api/aftersales/returns", token=token)
    items = listed["items"]
    assert any(x["return_no"] == ret1_no and x["branch"] == "rework" for x in items), listed
    assert any(x["return_no"] == ret2_no and x["branch"] == "iqc" for x in items), listed

    report = [
        f"[OK] 内部不良退货 {ret1_no} → 回流返工生产单 {rework_no}",
        f"[OK] 来料不良退货 {ret2_no} → 回流 IQC {iqc_no}",
        f"[OK] 关联出库 {ISSUE_NO} / 销售订单 {SO_NO}",
        "[OK] HTTP /api/aftersales/returns 含 rework + iqc 分支",
    ]
    print("==== STEP10 PASS ====")
    for r in report:
        print(r)

    out = Path(__file__).resolve().parents[1] / "_docs" / "virtual_tests" / "step10_sales_return_flowback.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    lines_md = [
        "# 工序10验收：销售不良退货回流",
        "",
        "- 结果: **PASS**",
        "- 页面: 售后 → 销售退货 / 不良回流",
        "- API: /api/aftersales/returns/*",
        f"- 销售订单: {SO_NO}",
        f"- 内部不良: {ret1_no} → {rework_no}",
        f"- 来料不良: {ret2_no} → {iqc_no}",
        "",
        "## 结果",
    ]
    lines_md.extend(f"- {x}" for x in report)
    lines_md.extend(
        [
            "",
            "## 定义",
            "- 从已出库/发货单下推退货 → 确认回库",
            "- 判定 defect_kind=internal → 回流返工生产单（released）",
            "- 判定 defect_kind=incoming → 回流 IQC 送检单",
            "",
            "## 闸门",
            "工序10已通过。确认后进入工序11：财务核算对账。",
        ]
    )
    out.write_text("\n".join(lines_md) + "\n", encoding="utf-8")
    mirror = Path(__file__).resolve().parents[2] / "_docs" / "virtual_tests" / "step10_sales_return_flowback.md"
    mirror.parent.mkdir(parents=True, exist_ok=True)
    mirror.write_text(out.read_text(encoding="utf-8"), encoding="utf-8")
    print("REPORT", mirror)


if __name__ == "__main__":
    main()
