from database import SessionLocal
from sqlalchemy import text

db = SessionLocal()
try:
    print("=== recent srm_orders ===")
    for r in db.execute(text(
        "SELECT id, purchase_no, product_goods_no, workorder_no, customer_id, customer_name, data_source, is_completed, purchase_date "
        "FROM srm_orders ORDER BY id DESC LIMIT 30"
    )).mappings():
        print(dict(r))

    print("=== recent erp_sales_orders ===")
    cols = [c[1] for c in db.execute(text("PRAGMA table_info(erp_sales_orders)")).fetchall()]
    print("cols", cols[:25])
    sel = ", ".join([c for c in ["id","so_no","external_po_no","customer_code","customer_name","status","order_kind","created_at","remark"] if c in cols])
    for r in db.execute(text(f"SELECT {sel} FROM erp_sales_orders ORDER BY id DESC LIMIT 30")).mappings():
        print(dict(r))

    print("=== aoi purchase_nos ===")
    for r in db.execute(text(
        "SELECT purchase_no, count(*) n FROM aoi_board_results GROUP BY purchase_no ORDER BY n DESC LIMIT 20"
    )).fetchall():
        print(r)

    print("=== process_scan recent purchase ===")
    try:
        for r in db.execute(text(
            "SELECT purchase_no, count(*) n FROM process_scan_records GROUP BY purchase_no ORDER BY id DESC LIMIT 20"
        )).fetchall():
            print(r)
    except Exception as e:
        # try alternate
        cols = [c[1] for c in db.execute(text("PRAGMA table_info(process_scan_records)")).fetchall()]
        print("scan cols", cols)
        for r in db.execute(text(
            "SELECT purchase_no, count(*) n FROM process_scan_records GROUP BY purchase_no ORDER BY count(*) DESC LIMIT 20"
        )).fetchall():
            print(r)
finally:
    db.close()
