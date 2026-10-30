"""工序8：内部生产(领料→QA→成品入库) + 委外(送检→委托入库) 双路径验收"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

from database import SessionLocal
from models import BomLine, FgReceipt, OutsourceOrder, ProductionOrder, WarehouseMaterial
from outsource_service import (
    create_inspect_from_ww,
    create_receipt_from_inspect,
    create_ww,
    get_inspect,
    get_ww,
    judge_inspect,
    post_receipt,
    set_ww_status,
)
from production_service import (
    confirm_material_doc,
    create_fg_from_qa,
    create_material_doc,
    create_qa_from_mo,
    get_fg,
    get_mo,
    get_qa,
    judge_qa,
    post_fg,
)

SO_NO = "SO202609120001"
MO_NO = "MO202609120001"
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


def _ensure_internal_stock(db, code: str, need: float, name: str = "") -> None:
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
                remark="工序8虚拟库存",
            )
        )
    else:
        avail = float(row.qty or 0) - float(row.locked_qty or 0)
        if avail < need:
            row.qty = float(row.qty or 0) + (need - avail)


def _run_internal(db) -> dict:
    mo = db.query(ProductionOrder).filter(ProductionOrder.mo_no == MO_NO).first()
    assert mo, f"缺少生产单 {MO_NO}"
    assert mo.status in ("released", "issuing", "in_process", "qa", "fg_done"), mo.status

    # 若已走完则直接返回
    if mo.status == "fg_done":
        fg = db.query(FgReceipt).filter(FgReceipt.mo_id == mo.id, FgReceipt.status == "posted").first()
        assert fg, "MO 已 fg_done 但无过账入库单"
        return {"mo_no": mo.mo_no, "fg_no": fg.receipt_no, "qty": float(fg.qty or 0), "reused": True}

    # 补 BOM 元件到 internal
    assert mo.bom_model_id, "生产单未绑定 BOM"
    bom_lines = (
        db.query(BomLine)
        .filter(BomLine.bom_model_id == mo.bom_model_id, BomLine.is_active.is_(True))
        .all()
    )
    assert bom_lines, "BOM 无明细"
    for bl in bom_lines:
        need = float(bl.qty_per or 0) * float(mo.qty or 0)
        _ensure_internal_stock(db, bl.material_code, need + 10, bl.material_name or "")
    db.commit()

    if mo.status == "released":
        doc = create_material_doc(db, mo_id=mo.id, kind="issue", from_bom=True, user="JL001", remark="工序8内部")
        confirm_material_doc(db, doc.id, user="JL001")
        db.commit()
        issue_no = doc.doc_no
    else:
        issue_no = "(已领料)"

    mo = get_mo(db, mo.id)
    if mo.status in ("issuing", "in_process"):
        qa = create_qa_from_mo(db, mo.id, user="JL001")
        judge_qa(db, qa.id, pass_qty=float(mo.qty or 0), fail_qty=0, user="JL001")
        db.commit()
        qa_no = qa.qa_no
        qa_id = qa.id
    else:
        # already qa or beyond — find judged qa
        from models import ProductionQa

        qa = (
            db.query(ProductionQa)
            .filter(ProductionQa.mo_id == mo.id, ProductionQa.status == "judged")
            .order_by(ProductionQa.id.desc())
            .first()
        )
        assert qa and float(qa.pass_qty or 0) > 0, "无合格 QA"
        qa_no = qa.qa_no
        qa_id = qa.id

    fg_existing = db.query(FgReceipt).filter(FgReceipt.mo_id == mo.id, FgReceipt.status == "posted").first()
    if fg_existing:
        fg_no = fg_existing.receipt_no
        fg_qty = float(fg_existing.qty or 0)
    else:
        fg = create_fg_from_qa(db, qa_id, user="JL001")
        post_fg(db, fg.id, user="JL001")
        db.commit()
        fg = get_fg(db, fg.id)
        fg_no = fg.receipt_no
        fg_qty = float(fg.qty or 0)

    mo = get_mo(db, mo.id)
    assert mo.status == "fg_done", mo.status
    return {
        "mo_no": mo.mo_no,
        "issue_no": issue_no,
        "qa_no": qa_no,
        "fg_no": fg_no,
        "qty": fg_qty,
        "reused": False,
    }


def _run_outsource(db) -> dict:
    # 可重复：作废旧虚拟委外单
    for old in db.query(OutsourceOrder).filter(OutsourceOrder.remark.ilike("%工序8%")).all():
        if old.status != "void":
            old.status = "void"
    db.flush()

    part = "VT-WW-FG-001"
    _ensure_internal_stock(db, part, 200, "工序8委外加工件")
    db.commit()

    ww = create_ww(
        db,
        {
            "supplier_name": "虚拟委外厂VT",
            "process": "贴片/组装",
            "stock_owner": "internal",
            "remark": f"工序8虚拟验收 SO={SO_NO}",
            "lines": [
                {
                    "material_code": part,
                    "material_name": "工序8委外加工件",
                    "qty": 50,
                    "unit_price": 1.5,
                    "process": "贴片/组装",
                }
            ],
        },
        user="JL001",
    )
    set_ww_status(db, ww.id, "confirmed", user="JL001")
    db.commit()

    insp = create_inspect_from_ww(db, ww.id, user="JL001")
    db.flush()
    insp, ilines = get_inspect(db, insp.id)
    assert ilines, "送检无明细"
    judge_inspect(db, insp.id, [{"line_id": ilines[0].id, "pass_qty": 50, "fail_qty": 0}], user="JL001")
    db.commit()

    before = (
        db.query(WarehouseMaterial)
        .filter(WarehouseMaterial.customer_id == "internal", WarehouseMaterial.material_code == part)
        .first()
    )
    before_qty = float(before.qty or 0) if before else 0.0

    rec = create_receipt_from_inspect(db, insp.id, user="JL001")
    post_receipt(db, rec.id, user="JL001")
    db.commit()

    after = (
        db.query(WarehouseMaterial)
        .filter(WarehouseMaterial.customer_id == "internal", WarehouseMaterial.material_code == part)
        .first()
    )
    after_qty = float(after.qty or 0) if after else 0.0
    assert after_qty >= before_qty + 50 - 0.01, (before_qty, after_qty)

    ww2, _ = get_ww(db, ww.id)
    assert ww2.status == "closed", ww2.status

    return {
        "ww_no": ww.ww_no,
        "inspect_no": insp.inspect_no,
        "receipt_no": rec.receipt_no,
        "part": part,
        "qty": 50,
        "ww_status": ww2.status,
    }


def main() -> None:
    db = SessionLocal()
    try:
        internal = _run_internal(db)
        outsource = _run_outsource(db)
    finally:
        db.close()

    login = _http_json("POST", "/api/auth/login", body={"username": "JL001", "password": "888888"})
    token = login["token"]
    mos = _http_json("GET", f"/api/production/orders?q={MO_NO}", token=token)
    assert any(m["mo_no"] == MO_NO and m["status"] == "fg_done" for m in mos["items"]), mos
    fgs = _http_json("GET", "/api/production/fg-receipts", token=token)
    assert any(f.get("receipt_no") == internal["fg_no"] for f in fgs["items"]), fgs
    wws = _http_json("GET", "/api/outsource/orders", token=token)
    assert any(w.get("ww_no") == outsource["ww_no"] for w in wws.get("items", wws if isinstance(wws, list) else [])), wws

    report = [
        f"[OK] 内部路径 生产单={internal['mo_no']} → 成品入库 {internal['fg_no']} qty={internal['qty']} status=fg_done",
        f"[OK] 内部领料/QA {internal.get('issue_no', '—')} / {internal.get('qa_no', '—')}",
        f"[OK] 委外路径 委外单={outsource['ww_no']} → 送检 {outsource['inspect_no']} → 入库 {outsource['receipt_no']}",
        f"[OK] 委外单关闭 status={outsource['ww_status']} 料号={outsource['part']} qty={outsource['qty']}",
        f"[OK] HTTP 校验生产单 fg_done + 委外单列表含 {outsource['ww_no']}",
    ]
    print("==== STEP8 PASS ====")
    for r in report:
        print(r)

    out = Path(__file__).resolve().parents[1] / "_docs" / "virtual_tests" / "step08_internal_outsource.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    lines_md = [
        "# 工序8验收：内部生产 / 委外执行",
        "",
        "- 结果: **PASS**",
        "- 页面: 生产 → 领料/QA/成品入库；委外 → 委外单/送检/委托入库",
        f"- 销售订单: {SO_NO}",
        "",
        "## 结果",
    ]
    lines_md.extend(f"- {x}" for x in report)
    lines_md.extend(
        [
            "",
            "## 定义",
            "- 路径A：生产单 released → BOM领料 → QA合格 → 成品入库过账 → fg_done",
            "- 路径B：委外单 confirmed → IQC送检合格 → 委托入库过账 → closed",
            "",
            "## 闸门",
            "工序8已通过。确认后进入工序9：销售出货。",
        ]
    )
    out.write_text("\n".join(lines_md) + "\n", encoding="utf-8")
    mirror = Path(__file__).resolve().parents[2] / "_docs" / "virtual_tests" / "step08_internal_outsource.md"
    mirror.parent.mkdir(parents=True, exist_ok=True)
    mirror.write_text(out.read_text(encoding="utf-8"), encoding="utf-8")
    print("REPORT", mirror)


if __name__ == "__main__":
    main()
