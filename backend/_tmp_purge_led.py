from database import SessionLocal
from sqlalchemy import text
db=SessionLocal()
try:
    led=list(db.execute(text(
        "SELECT id, material_id, customer_id, material_code, movement_type, qty_delta, qty_after, ref_no "
        "FROM stock_ledger WHERE ref_no IN ('LL202610060001','LL202610060002','LL202610060003','LL202610060004') "
        "OR ref_no LIKE 'LL20261006%' ORDER BY id"
    )).mappings())
    print("ledger", len(led))
    for r in led: print(dict(r))
    mats=set((r["material_id"], r["material_code"], r["customer_id"]) for r in led)
    print("materials affected", mats)
    for mid, code, cid in mats:
        m=db.execute(text("SELECT id, material_code, customer_id, qty FROM materials WHERE id=:i OR (material_code=:c AND customer_id=:cid)"),
                     {"i": mid, "c": code, "cid": cid}).mappings().first()
        print("mat", dict(m) if m else None)
    # warehouse_movements
    wm=list(db.execute(text(
        "SELECT id, movement_type, material_code, qty_delta, order_no, ref_no FROM warehouse_movements "
        "WHERE order_no IN ('SHX109117','223','123456789','MO202610060001','MO202610060002') "
        "OR ref_no LIKE 'LL20261006%' LIMIT 50"
    )).mappings())
    print("wm", len(wm))
    for r in wm: print(dict(r))
    # customer supply lines
    print("supply lines", db.execute(text("SELECT count(*) FROM customer_supply_lines WHERE supply_id=2")).scalar())
    print("bom exact", list(db.execute(text(
        "SELECT id, model_code, purchase_no, ref_so_nos FROM bom_models WHERE purchase_no IN ('SHX109117','223','123456789') OR ref_so_nos IN ('SHX109117','223','123456789')"
    )).mappings()))
finally:
    db.close()
