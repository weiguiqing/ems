"""
一次性数据修正（不作规则）：
将销售单 100CGDD26091517721 中数量=1560 的 6 行（全链路序号 7–12）
拆到新单号 100CGDD26091517721-3，并对齐加工单/计划/齐套锁/进度/线边仓。

运行：在 backend 目录
  .venv\\Scripts\\python.exe _oneshot_split_so17721_to_3.py
"""
from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import text

from database import SessionLocal
from models import (
    BomModel,
    ErpSalesOrder,
    ErpSalesOrderLine,
    ProductionOrder,
    ProductionPlanLine,
    SrmOrder,
)
from progress_bridge_service import upsert_progress_from_so_line

OLD_NO = "100CGDD26091517721"
NEW_NO = "100CGDD26091517721-3"
OLD_SO_ID = 3
# 1560 套那 6 行（全链路底部序号 7–12）
MOVE_LINE_IDS = (15, 16, 17, 18, 19, 20)


def main() -> None:
    db = SessionLocal()
    try:
        exists = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == NEW_NO).first()
        if exists:
            raise SystemExit(f"已存在 {NEW_NO} id={exists.id}，中止避免重复执行")

        old = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == OLD_SO_ID).first()
        if not old or (old.so_no or "") != OLD_NO:
            raise SystemExit(f"原单不符：id={OLD_SO_ID} so_no={getattr(old, 'so_no', None)}")

        lines = (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.id.in_(MOVE_LINE_IDS), ErpSalesOrderLine.so_id == OLD_SO_ID)
            .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
            .all()
        )
        if len(lines) != 6:
            raise SystemExit(f"期望 6 行，实际 {len(lines)}: {[ln.id for ln in lines]}")
        for ln in lines:
            if abs(float(ln.qty or 0) - 1560.0) > 1e-6:
                raise SystemExit(f"行 {ln.id} 数量不是 1560：{ln.qty}")

        # 1) 新建销售单头（复制关键字段，一次性拆号）
        new_so = ErpSalesOrder(
            so_no=NEW_NO,
            order_kind=old.order_kind or "sales",
            order_category=old.order_category or "board",
            inquiry_id=old.inquiry_id,
            quote_id=old.quote_id,
            sample_order_id=old.sample_order_id,
            customer_id=old.customer_id,
            customer_name=old.customer_name or "",
            customer_code=old.customer_code or "",
            external_po_no=NEW_NO,
            source_srm_line_key="",
            doc_date=old.doc_date or "",
            delivery_date=old.delivery_date or "",
            salesperson=old.salesperson or "",
            tax_method=old.tax_method or "",
            tax_rate=float(old.tax_rate or 0),
            status_name=old.status_name or "",
            total_amount=0.0,
            kgw_id=None,
            require_bom=bool(old.require_bom),
            eng_process_json=old.eng_process_json or "",
            eng_process_confirmed=bool(old.eng_process_confirmed),
            eng_process_confirmed_by=old.eng_process_confirmed_by or "",
            eng_process_confirmed_at=old.eng_process_confirmed_at,
            eng_bom_checked=bool(old.eng_bom_checked),
            eng_bom_checked_by=old.eng_bom_checked_by or "",
            eng_bom_checked_at=old.eng_bom_checked_at,
            eng_bom_check_json=old.eng_bom_check_json or "",
            so_confirmed_by=old.so_confirmed_by or "",
            so_confirmed_at=old.so_confirmed_at,
            finance_approved_by=old.finance_approved_by or "",
            finance_approved_at=old.finance_approved_at,
            finance_confirm_snapshot_json="",
            eng_confirm_snapshot_json="",
            material_source=old.material_source or "",
            stencil_source=old.stencil_source or "",
            wave_fixture_source=old.wave_fixture_source or "",
            test_fixture_source=old.test_fixture_source or "",
            status=old.status or "confirmed",
            remark=f"一次性从 {OLD_NO} 拆出 1560 套六行 [[ONESHOT_SPLIT]]",
            created_by="oneshot",
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        db.add(new_so)
        db.flush()
        new_id = int(new_so.id)
        print(f"created SO id={new_id} {NEW_NO}")

        # 2) 移动销售行
        for i, ln in enumerate(lines):
            ln.so_id = new_id
            ln.sort_order = i
        db.flush()
        print(f"moved lines {MOVE_LINE_IDS} -> so_id={new_id}")

        # 原单剩余行 sort 重整
        remain = (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.so_id == OLD_SO_ID)
            .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
            .all()
        )
        for i, ln in enumerate(remain):
            ln.sort_order = i
        db.flush()
        print(f"remain on {OLD_NO}: {[ln.id for ln in remain]}")

        # 3) 加工单（两张均为 1560）
        mos = (
            db.query(ProductionOrder)
            .filter(ProductionOrder.source_so_id == OLD_SO_ID)
            .all()
        )
        for mo in mos:
            if abs(float(mo.qty or 0) - 1560.0) > 1e-6:
                print(f"skip MO {mo.mo_no} qty={mo.qty}")
                continue
            mo.source_so_id = new_id
            mo.source_so_no = NEW_NO
            print(f"MO {mo.mo_no} -> {NEW_NO}")
        db.flush()

        # 4) 生产计划行
        plines = (
            db.query(ProductionPlanLine)
            .filter(ProductionPlanLine.source_so_id == OLD_SO_ID)
            .all()
        )
        for pl in plines:
            if abs(float(pl.qty or 0) - 1560.0) > 1e-6:
                continue
            pl.source_so_id = new_id
            if (pl.source_no or "") == OLD_NO:
                pl.source_no = NEW_NO
            print(f"plan_line id={pl.id} {pl.material_code} -> {NEW_NO}")
        db.flush()

        # 5) 齐套锁：绑定 1560 行的锁改挂新单；历史整单锁保留原单号
        move_set = set(MOVE_LINE_IDS)
        locks = db.execute(
            text("SELECT id, so_line_ids_json, status FROM so_material_locks WHERE so_id=:sid"),
            {"sid": OLD_SO_ID},
        ).mappings().all()
        for lk in locks:
            raw = lk.get("so_line_ids_json") or ""
            ids: list[int] = []
            if raw.strip():
                try:
                    ids = [int(x) for x in json.loads(raw)]
                except Exception:
                    ids = []
            if ids and set(ids).issubset(move_set):
                db.execute(
                    text(
                        "UPDATE so_material_locks SET so_id=:nid, so_no=:nno WHERE id=:id"
                    ),
                    {"nid": new_id, "nno": NEW_NO, "id": lk["id"]},
                )
                print(f"lock id={lk['id']} lines={ids} -> {NEW_NO}")
        db.flush()

        # 6) 全链路 SrmOrder：改 line_key + purchase_no；清掉 2000 行误挂的已领
        for ln in lines:
            old_key = f"ems_so|{OLD_SO_ID}|{ln.id}"
            new_key = f"ems_so|{new_id}|{ln.id}"
            row = db.query(SrmOrder).filter(SrmOrder.line_key == old_key).first()
            if not row:
                print(f"warn: no srm_order {old_key}")
                continue
            row.line_key = new_key
            row.purchase_no = NEW_NO
            print(f"srm {old_key} -> {new_key}")
        db.flush()

        # 7) 线边仓货主：当前结存均来自 1560 发料，整批改挂 -3
        old_suffix = f"|{OLD_NO}"
        new_suffix = f"|{NEW_NO}"
        n_wh = db.execute(
            text(
                "UPDATE warehouse_materials SET customer_id = "
                "replace(customer_id, :old_s, :new_s) "
                "WHERE customer_id LIKE :pat"
            ),
            {"old_s": old_suffix, "new_s": new_suffix, "pat": f"%{old_suffix}"},
        ).rowcount
        print(f"warehouse_materials renamed: {n_wh}")

        n_led = db.execute(
            text(
                "UPDATE stock_ledger SET customer_id = "
                "replace(customer_id, :old_s, :new_s) "
                "WHERE customer_id LIKE :pat"
            ),
            {"old_s": old_suffix, "new_s": new_suffix, "pat": f"%|{OLD_NO}"},
        ).rowcount
        print(f"stock_ledger renamed: {n_led}")

        # 8) BOM 引用追加新单号（不删旧号）
        for bom in db.query(BomModel).filter(BomModel.ref_so_nos.like(f"%{OLD_NO}%")).all():
            refs = bom.ref_so_nos or ""
            if NEW_NO in refs:
                continue
            if OLD_NO in refs:
                bom.ref_so_nos = refs.replace(OLD_NO, f"{OLD_NO} / {NEW_NO}", 1)
                print(f"bom {bom.id} ref_so_nos updated")
        db.flush()

        # 9) 物料管制单号：保留原单；另写备注不改规则。若 control_orders 仅挂原号，补一条 -3 关联
        #    （简单：把 purchase_no 仍指向原单的不动；进度不依赖它）

        # 10) 重建两边进度行
        for so in (old, new_so):
            so_lines = (
                db.query(ErpSalesOrderLine)
                .filter(ErpSalesOrderLine.so_id == so.id)
                .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
                .all()
            )
            for ln in so_lines:
                upsert_progress_from_so_line(db, so, ln)
            print(f"progress upserted so={so.so_no} lines={len(so_lines)}")

        # 清掉仍挂在原单、同料号 2000 行上误继承的已领（upsert 后按正确 MO 应已是 0）
        db.flush()
        for r in (
            db.query(SrmOrder)
            .filter(SrmOrder.purchase_no == OLD_NO, SrmOrder.batch_pur_qty == 2000)
            .all()
        ):
            # 原单 2000 无对应已发加工单，已领应清零
            if float(r.receive_qty or 0) > 0 or float(r.collected_sets_qty or 0) > 0:
                print(
                    f"clear false issued on {r.line_key} "
                    f"recv={r.receive_qty} collected={r.collected_sets_qty}"
                )
                r.receive_qty = 0.0
                r.collected_sets_qty = 0.0
                r.un_receive_qty = float(r.batch_pur_qty or 0)
                r.workorder_no = ""

        db.commit()
        print("OK committed")

        # 核对
        print("--- verify ---")
        for r in db.execute(
            text(
                "SELECT so_no, id FROM erp_sales_orders WHERE so_no LIKE :p ORDER BY id"
            ),
            {"p": "%17721%"},
        ).mappings():
            print("SO", dict(r))
        for r in db.execute(
            text(
                "SELECT id, so_id, material_code, qty FROM erp_sales_order_lines "
                "WHERE so_id IN (:a,:b) ORDER BY so_id, sort_order"
            ),
            {"a": OLD_SO_ID, "b": new_id},
        ).mappings():
            print("LINE", dict(r))
        for r in db.execute(
            text(
                "SELECT mo_no, qty, issued_sets, source_so_id, source_so_no "
                "FROM production_orders WHERE source_so_no LIKE :p"
            ),
            {"p": "%17721%"},
        ).mappings():
            print("MO", dict(r))
        for r in db.execute(
            text(
                "SELECT purchase_no, product_goods_no, batch_pur_qty, receive_qty, "
                "collected_sets_qty, workorder_no FROM srm_orders "
                "WHERE purchase_no LIKE :p ORDER BY purchase_no, batch_pur_qty, product_goods_no"
            ),
            {"p": "%17721%"},
        ).mappings():
            print("SRM", dict(r))
        n_old_ls = db.execute(
            text("SELECT count(*) FROM warehouse_materials WHERE customer_id LIKE :p"),
            {"p": f"%|{OLD_NO}"},
        ).scalar()
        n_new_ls = db.execute(
            text("SELECT count(*) FROM warehouse_materials WHERE customer_id LIKE :p"),
            {"p": f"%|{NEW_NO}"},
        ).scalar()
        print(f"line-side old={n_old_ls} new={n_new_ls}")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
