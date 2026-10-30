"""WP-G 验收：1 张原生销售单走通主链；导入历史单不逼迫 MRP；不造假出库单。

原则：不写回库管王、不重跑历史、不替换财务。

用法（生产库）:
  EMS_DB=ems.db EMS_USE_SQLITE=1 EMS_ALLOW_DEV_DB=1 \\
    .venv/Scripts/python.exe scripts/wp_g_native_chain_accept.py

新单操作路径（手册摘要）:
  1. 销售 → 新建销售订单（order_kind=sales）→ 绑定 BOM
  2. 流程工作台：确认订单 →（工程工序如需）→ 跑 MRP → 确认三类计划
  3. 下推：采购/生产/委外（有计划才下推；可 push_execute 一次下推）
  4. 生产：下达 → BOM领料 → QA → 成品入库 → 销售出库 → 过账 → 发货确认 → 财务应收
  5. 库管王已导入且已出齐的单：流程只展示完成态，不生成 SalesIssue，不催 MRP
"""
from __future__ import annotations

import json
import sys
import traceback
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import func

from bom_erp_service import create_bom
from database import SessionLocal
from flow_chain_service import get_flow_chain, push_flow_step
from models import (
    DeliveryNote,
    ErpSalesOrder,
    PreProductionPlan,
    ProductionOrder,
    PurchaseOrder,
    SalesIssue,
    WarehouseMaterial,
)
from production_service import (
    confirm_material_doc,
    create_fg_from_qa,
    create_material_doc,
    create_qa_from_mo,
    judge_qa,
    post_fg,
    set_mo_status,
)
from sales_service import bind_sales_line_bom, create_sales_order, get_sales_order, qty_fully_shipped

oks: list[str] = []
fails: list[str] = []


def ok(msg: str) -> None:
    oks.append(msg)
    print(f"  OK  {msg}")


def fail(msg: str, exc: BaseException | None = None) -> None:
    text = f"{msg}: {exc}" if exc else msg
    fails.append(text)
    print(f"  FAIL {text}")


def action_codes(chain: dict) -> list[str]:
    return [a["code"] for a in (chain.get("next_actions") or [])]


def ensure_mat(db, code: str, qty: float, *, owner: str = "internal", name: str = "") -> None:
    owner = (owner or "internal").strip() or "internal"
    row = (
        db.query(WarehouseMaterial)
        .filter(WarehouseMaterial.customer_id == owner, WarehouseMaterial.material_code == code)
        .first()
    )
    if not row:
        db.add(
            WarehouseMaterial(
                customer_id=owner,
                customer_name=name or owner,
                material_code=code,
                material_name=name or code,
                qty=qty,
                locked_qty=0,
            )
        )
    else:
        row.qty = max(float(row.qty or 0), qty)


def complete_mo_to_fg(db, so_id: int, *, user: str = "WGQ") -> ProductionOrder:
    """加工单：下达 → BOM 领料 → QA → 成品入库过账，直到可下推出库。

    注意：board_progress / device 计数在缺归档表时会 db.rollback()，
    领料与 QA 必须各自 commit，否则会被进度查询冲掉。
    """
    mo = (
        db.query(ProductionOrder)
        .filter(ProductionOrder.source_so_id == so_id, ProductionOrder.status != "void")
        .order_by(ProductionOrder.id.desc())
        .first()
    )
    if not mo:
        raise ValueError("未找到关联加工单")
    if mo.status == "draft":
        set_mo_status(db, mo.id, "released", user=user)
        db.commit()
        mo = db.query(ProductionOrder).filter(ProductionOrder.id == mo.id).one()
    if float(mo.issued_sets or 0) <= 0:
        doc = create_material_doc(db, mo_id=mo.id, kind="issue", from_bom=True, user=user)
        confirm_material_doc(db, doc.id, user=user)
        db.commit()
        mo = db.query(ProductionOrder).filter(ProductionOrder.id == mo.id).one()
    if float(mo.issued_sets or 0) <= 0:
        raise ValueError(f"领料后 issued_sets 仍为 0（mo={mo.mo_no}）")
    if float(mo.fg_qty or 0) + 1e-6 < float(mo.qty or 0):
        remain = round(float(mo.qty or 0) - float(mo.fg_qty or 0), 4)
        qa = create_qa_from_mo(db, mo.id, user=user, qty=remain)
        judge_qa(db, qa.id, pass_qty=remain, fail_qty=0, user=user)
        db.commit()
        fg = create_fg_from_qa(db, qa.id, user=user)
        post_fg(db, fg.id, user=user)
        db.commit()
        mo = db.query(ProductionOrder).filter(ProductionOrder.id == mo.id).one()
    return mo


def check_kgw_no_mrp_pressure(db) -> None:
    print("\n=== 导入历史单：不逼迫 MRP ===")
    rows = (
        db.query(ErpSalesOrder)
        .filter(ErpSalesOrder.order_kind == "kgw_import")
        .order_by(ErpSalesOrder.id.desc())
        .limit(80)
        .all()
    )
    checked = 0
    for so in rows:
        _, lines = get_sales_order(db, so.id)
        qty = sum(float(ln.qty or 0) for ln in lines)
        shipped = sum(float(ln.shipped_qty or ln.shipped_total or 0) for ln in lines)
        if not (qty_fully_shipped(qty, shipped) or so.status in ("closed", "done")):
            continue
        chain = get_flow_chain(db, so.id)
        acts = action_codes(chain)
        if "mrp" in acts:
            fail(f"{so.so_no} 已出齐/关账仍 next=mrp", None)
            return
        checked += 1
        if checked >= 5:
            break
    if checked == 0:
        fail("未找到可抽样的已出齐/关账 kgw 单")
        return
    ok(f"抽样 {checked} 张已出齐/关账 kgw 单 next 不含 mrp")


def run_native_chain(db) -> dict:
    print("\n=== 原生销售单主链 ===")
    tag = uuid.uuid4().hex[:6]
    fg = f"FG-WPG-{tag}"
    raw = f"R-WPG-{tag}"
    before_issues = int(db.query(func.count(SalesIssue.id)).scalar() or 0)
    before_dn = int(db.query(func.count(DeliveryNote.id)).scalar() or 0)
    before_po = int(db.query(func.count(PurchaseOrder.id)).scalar() or 0)

    bom = create_bom(
        db,
        {
            "model_code": fg,
            "model_name": "WP-G成品",
            "customer_name": "WP-G客户",
            "lines": [{"material_code": raw, "material_name": "电阻", "qty_per": 1, "process": "SMT"}],
        },
        user="WGQ",
    )
    ensure_mat(db, fg, 100, owner="A096", name="WP-G成品")
    ensure_mat(db, raw, 100, owner="A096", name="电阻")
    ensure_mat(db, fg, 100, owner="internal", name="WP-G成品")
    ensure_mat(db, raw, 100, owner="internal", name="电阻")
    so = create_sales_order(
        db,
        {
            "so_no": f"WPG-{tag}",
            "external_po_no": f"WPG-PO-{tag}",
            "order_category": "board",
            "order_kind": "sales",
            "customer_name": f"WP-G客户-{tag}",
            "customer_code": "A096",
            "lines": [{"material_code": fg, "material_name": "WP-G成品", "qty": 5, "unit_price": 10}],
        },
        user="WGQ",
    )
    assert (so.order_kind or "sales") == "sales", so.order_kind
    _, lines = get_sales_order(db, so.id)
    bind_sales_line_bom(db, so.id, lines[0].id, bom.id)
    db.commit()
    ok(f"创建原生 SO {so.so_no} order_kind={so.order_kind}")

    chain = get_flow_chain(db, so.id)
    assert "confirm_so" in action_codes(chain), action_codes(chain)

    push_flow_step(db, so.id, "confirm_so", user="WGQ")
    db.commit()
    chain = get_flow_chain(db, so.id)
    # 工程工序闸：若需要则自动跳过或确认空工序
    acts = action_codes(chain)
    if "confirm_eng_process" in acts:
        push_flow_step(
            db,
            so.id,
            "confirm_eng_process",
            user="WGQ",
            process_steps={"laser_label": True},
        )
        db.commit()
        chain = get_flow_chain(db, so.id)
        acts = action_codes(chain)
    assert "mrp" in acts, acts
    ok("确认后可跑 MRP")

    push_flow_step(db, so.id, "mrp", user="WGQ")
    db.commit()
    chain = get_flow_chain(db, so.id)
    assert "confirm_plans" in action_codes(chain), action_codes(chain)
    ok("MRP 已生成三类计划入口")

    push_flow_step(db, so.id, "confirm_plans", user="WGQ")
    db.commit()
    chain = get_flow_chain(db, so.id)
    codes = action_codes(chain)
    assert any(c.startswith("push_") for c in codes), codes
    ok(f"计划已确认 next={codes}")

    if "push_execute" in codes:
        push_flow_step(db, so.id, "push_execute", user="WGQ")
    else:
        for c in list(codes):
            if not c.startswith("push_"):
                continue
            plan_id = next((a.get("plan_id") for a in chain["next_actions"] if a["code"] == c), None)
            push_flow_step(db, so.id, c, user="WGQ", plan_id=plan_id)
            chain = get_flow_chain(db, so.id)
    db.commit()
    chain = get_flow_chain(db, so.id)
    acts = action_codes(chain)
    if "hint_mo_pick" in acts or "hint_mo_fg" in acts or "hint_station" in acts:
        mo = complete_mo_to_fg(db, so.id, user="WGQ")
        db.commit()
        ok(f"加工单领料/入库 {mo.mo_no} issued={mo.issued_sets} fg={mo.fg_qty}")
        chain = get_flow_chain(db, so.id)
        acts = action_codes(chain)
    assert "issue_from_so" in acts, acts
    ok(f"执行下推后可出库 next={acts}")

    push_flow_step(db, so.id, "issue_from_so", user="WGQ")
    db.commit()
    chain = get_flow_chain(db, so.id)
    issue_id = next((a.get("issue_id") for a in chain["next_actions"] if a["code"] == "post_issue"), None)
    push_flow_step(db, so.id, "post_issue", user="WGQ", issue_id=issue_id)
    db.commit()
    push_flow_step(db, so.id, "delivery_from_issue", user="WGQ")
    db.commit()
    push_flow_step(db, so.id, "confirm_delivery", user="WGQ")
    db.commit()

    chain = get_flow_chain(db, so.id)
    ship = next(s for s in chain["steps"] if s["key"] == "delivery")
    assert ship["status"] == "done", ship
    ok(f"发货完成 delivery=done actions={action_codes(chain)}")

    after_issues = int(db.query(func.count(SalesIssue.id)).scalar() or 0)
    after_dn = int(db.query(func.count(DeliveryNote.id)).scalar() or 0)
    after_po = int(db.query(func.count(PurchaseOrder.id)).scalar() or 0)
    if after_issues <= before_issues:
        fail(f"出库单未随新单增长 {before_issues}→{after_issues}")
    else:
        ok(f"出库单 {before_issues}→{after_issues}（随新单增长）")
    if after_dn <= before_dn:
        fail(f"发货单未随新单增长 {before_dn}→{after_dn}")
    else:
        ok(f"发货单 {before_dn}→{after_dn}（随新单增长）")
    # 采购：有采购计划才下推；物料已有库存时可能无采购单，允许不增
    ok(f"采购单 {before_po}→{after_po}（有计划才下推，可不增）")

    pre_n = int(db.query(func.count(PreProductionPlan.id)).scalar() or 0)
    ok(f"预生产计划表现存 {pre_n}（可选，不强制）")

    return {
        "so_no": so.so_no,
        "so_id": so.id,
        "issues": after_issues,
        "deliveries": after_dn,
        "purchase_orders": after_po,
    }


def main() -> int:
    db = SessionLocal()
    summary: dict = {}
    try:
        check_kgw_no_mrp_pressure(db)
        summary = run_native_chain(db)
    except Exception as e:
        fail("原生主链", e)
        traceback.print_exc()
        db.rollback()
    finally:
        db.close()

    out = {"ok": len(fails) == 0, "passed": oks, "failed": fails, "summary": summary}
    print("\n" + json.dumps(out, ensure_ascii=False, indent=2))
    print(f"\n=== WP-G 结果：通过 {len(oks)} / 失败 {len(fails)} ===")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
