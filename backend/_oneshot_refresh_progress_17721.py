"""一次性：按新匹配规则重刷 100CGDD26091517721 / -3 进度，清掉误挂工单。"""
from __future__ import annotations

from database import SessionLocal
from models import ErpSalesOrder, ErpSalesOrderLine, SrmOrder
from progress_bridge_service import upsert_progress_from_so_line

SO_NOS = ("100CGDD26091517721", "100CGDD26091517721-3")


def main() -> None:
    db = SessionLocal()
    try:
        for so_no in SO_NOS:
            so = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == so_no).first()
            if not so:
                print(f"missing {so_no}")
                continue
            lines = (
                db.query(ErpSalesOrderLine)
                .filter(ErpSalesOrderLine.so_id == so.id)
                .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
                .all()
            )
            for ln in lines:
                upsert_progress_from_so_line(db, so, ln)
            db.flush()
            print(f"upserted {so_no} lines={len(lines)}")
            rows = (
                db.query(SrmOrder)
                .filter(SrmOrder.purchase_no == so_no)
                .order_by(SrmOrder.product_goods_no)
                .all()
            )
            for r in rows:
                print(
                    f"  {r.product_goods_no} qty={r.batch_pur_qty} "
                    f"wo={r.workorder_no or '-'} recv={r.receive_qty}"
                )
        db.commit()
        print("OK")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
