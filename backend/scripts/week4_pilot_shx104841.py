#!/usr/bin/env python3
"""第 4 周：第 2 张试点单 SHX104841 主链 + 分批入库异常。

用法（在 backend 目录，权威库）:
  .venv\\Scripts\\python.exe scripts/week4_pilot_shx104841.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from database import SessionLocal  # noqa: E402
from flow_chain_service import get_flow_chain, push_flow_step  # noqa: E402
from models import ErpSalesOrder, FgReceipt, ProductionOrder  # noqa: E402
from production_service import (  # noqa: E402
    confirm_material_doc,
    create_fg_from_qa,
    create_material_doc,
    create_qa_from_mo,
    judge_qa,
    list_mos,
    post_fg,
    set_mo_status,
)
from shipping_service import (  # noqa: E402
    confirm_delivery,
    create_delivery_from_issue,
    create_issue_from_so,
    post_issue,
)
from so_finance_recon_service import close_so_recon, settle_so_ar  # noqa: E402

SO_NO = "SHX104841"
USER = "JL001"
BATCH1 = 20.0
BATCH2 = 20.0


def _codes(chain: dict) -> list[str]:
    return [a["code"] for a in chain.get("next_actions") or []]


def _push(db, so_id: int, step: str, **kw) -> None:
    r = push_flow_step(db, so_id, step, user=USER, **kw)
    print(f"  push {step}: {r.get('message') or r.get('ok') or 'ok'}")


def main() -> int:
    db = SessionLocal()
    try:
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == SO_NO).first()
        if not so:
            print(f"✗ 找不到 {SO_NO}")
            return 1
        print(f"=== 第4周试点 {SO_NO} id={so.id} status={so.status} ===")

        # 1) 流程：确认→MRP→计划→下推MO
        chain = get_flow_chain(db, so.id)
        codes = _codes(chain)
        print("next:", codes)
        for step in ("confirm_so", "mrp", "confirm_plans", "push_production"):
            chain = get_flow_chain(db, so.id)
            if step in _codes(chain):
                kw = {}
                if step == "push_production":
                    act = next(a for a in chain["next_actions"] if a["code"] == step)
                    if act.get("plan_id"):
                        kw["plan_id"] = act["plan_id"]
                _push(db, so.id, step, **kw)
                db.commit()

        mos = [m for m in list_mos(db, so_id=so.id)[0] if m.status != "void"]
        if not mos:
            mos = (
                db.query(ProductionOrder)
                .filter(ProductionOrder.source_so_id == so.id, ProductionOrder.status != "void")
                .all()
            )
        if not mos:
            print("✗ 无加工单")
            return 1
        mo = mos[0]
        print(f"MO {mo.mo_no} status={mo.status} qty={mo.qty} stock_owner={mo.stock_owner}")

        if mo.status == "draft":
            set_mo_status(db, mo.id, "released", user=USER)
            db.commit()
            print("  released")

        # 2) 领料（全量一次，异常在入库侧）
        mo = db.query(ProductionOrder).filter(ProductionOrder.id == mo.id).one()
        if float(mo.issued_sets or 0) <= 0:
            doc = create_material_doc(db, mo_id=mo.id, kind="issue", from_bom=True, user=USER)
            confirm_material_doc(db, doc.id, user=USER)
            db.commit()
            print(f"  领料确认 {doc.doc_no}")
        else:
            print(f"  已发料套数 {mo.issued_sets}")

        # 3) 分批入库：20 + 20
        mo = db.query(ProductionOrder).filter(ProductionOrder.id == mo.id).one()
        if float(mo.fg_qty or 0) + 1e-6 < float(mo.qty or 0):
            for i, batch in enumerate((BATCH1, BATCH2), start=1):
                mo = db.query(ProductionOrder).filter(ProductionOrder.id == mo.id).one()
                remain = round(float(mo.qty or 0) - float(mo.fg_qty or 0), 4)
                if remain <= 0:
                    break
                q = min(batch, remain)
                qa = create_qa_from_mo(db, mo.id, user=USER, qty=q)
                judge_qa(db, qa.id, pass_qty=q, fail_qty=0, user=USER)
                fg = create_fg_from_qa(db, qa.id, user=USER)
                post_fg(db, fg.id, user=USER)
                db.commit()
                mo = db.query(ProductionOrder).filter(ProductionOrder.id == mo.id).one()
                print(
                    f"  分批{i}: QA {qa.qa_no} qty={q} → FG {fg.receipt_no} "
                    f"累计入库 {mo.fg_qty}/{mo.qty} status={mo.status}"
                )
                # 防重自检
                try:
                    create_fg_from_qa(db, qa.id, user=USER)
                    print("  ✗ 防重失败：同 QA 可重复生成 FG")
                    db.rollback()
                    return 1
                except ValueError as e:
                    db.rollback()
                    print(f"  防重OK: {e}")

        fgs = db.query(FgReceipt).filter(FgReceipt.mo_id == mo.id).order_by(FgReceipt.id).all()
        print(f"  FG 单据数={len(fgs)} nos={[f.receipt_no for f in fgs]}")

        # 4) 出库发货
        chain = get_flow_chain(db, so.id)
        codes = _codes(chain)
        print("ship next:", codes)
        if "issue_from_so" in codes or not any(
            a.get("code", "").startswith("post_issue") or a.get("code") == "delivery_from_issue" for a in chain.get("next_actions") or []
        ):
            # 直接服务层，避免流程动作名差异
            pass
        issue = create_issue_from_so(db, so.id, user=USER)
        post_issue(db, issue.id, user=USER)
        deli = create_delivery_from_issue(db, issue.id, user=USER)
        confirm_delivery(db, deli.id, user=USER)
        db.commit()
        print(f"  出库 {issue.issue_no} 发货 {deli.delivery_no}")

        # 5) 财务关账
        settle_so_ar(db, so_no=SO_NO, user=USER)
        recon = close_so_recon(db, so_no=SO_NO, user=USER)
        db.commit()
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == SO_NO).one()
        print(f"  对账 {recon.recon_no} status={recon.status} SO→{so.status}")
        print("=== PASS ===")
        return 0
    except Exception as e:
        db.rollback()
        print(f"✗ FAIL: {e}")
        import traceback

        traceback.print_exc()
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
