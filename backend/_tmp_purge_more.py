from database import SessionLocal
from sqlalchemy import text

db=SessionLocal()
SO_IDS=[1,2,3]
MO_IDS=[1,2]
KEYS=["SHX109117","223","123456789"]
try:
    for t in sorted([r[0] for r in db.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()]):
        cols=[c[1] for c in db.execute(text(f"PRAGMA table_info({t})")).fetchall()]
        hits=[]
        if "mo_id" in cols:
            n=db.execute(text(f"SELECT count(*) FROM {t} WHERE mo_id IN (1,2)")).scalar()
            if n: hits.append(f"mo_id:{n}")
        if "source_so_id" in cols:
            n=db.execute(text(f"SELECT count(*) FROM {t} WHERE source_so_id IN (1,2,3)")).scalar()
            if n: hits.append(f"source_so_id:{n}")
        if "so_id" in cols:
            n=db.execute(text(f"SELECT count(*) FROM {t} WHERE so_id IN (1,2,3)")).scalar()
            if n: hits.append(f"so_id:{n}")
        if "purchase_no" in cols:
            n=db.execute(text(f"SELECT count(*) FROM {t} WHERE purchase_no IN ('SHX109117','223','123456789')")).scalar()
            if n: hits.append(f"purchase_no:{n}")
        if "mo_no" in cols:
            n=db.execute(text(f"SELECT count(*) FROM {t} WHERE mo_no IN ('MO202610060001','MO202610060002')")).scalar()
            if n: hits.append(f"mo_no:{n}")
        if hits:
            print(t, hits)
    # plan line ids / plan ids
    print("plan_lines", list(db.execute(text("SELECT id, plan_id, source_so_id, source_no FROM production_plan_lines WHERE source_so_id IN (1,2,3)")).mappings()))
    print("cust_supply", list(db.execute(text("SELECT id, so_id, so_no FROM customer_supply_orders WHERE so_id IN (1,2,3)")).mappings()))
    # supply lines
    for t in ["customer_supply_lines","customer_supply_order_lines"]:
        try:
            print(t, [c[1] for c in db.execute(text(f"PRAGMA table_info({t})")).fetchall()][:15])
        except: pass
    # eng process
    for t in ["so_eng_process","so_eng_routes","sales_order_routes","erp_sales_order_routes"]:
        try:
            cols=[c[1] for c in db.execute(text(f"PRAGMA table_info({t})")).fetchall()]
            print(t, cols[:12])
            if "so_id" in cols:
                print(" ", db.execute(text(f"SELECT count(*) FROM {t} WHERE so_id IN (1,2,3)")).scalar())
        except: pass
    # material doc ids
    docs=list(db.execute(text("SELECT id, doc_no, kind, mo_id, status FROM prod_material_docs WHERE mo_id IN (1,2)")).mappings())
    print("mat_docs", docs)
    if docs:
        ids=",".join(str(d["id"]) for d in docs)
        print("mat_lines", db.execute(text(f"SELECT count(*) FROM prod_material_lines WHERE doc_id IN ({ids})")).scalar())
    # inventory txs
    for t in ["inventory_transactions","stock_transactions","warehouse_transactions","kgw_stock_logs"]:
        try:
            cols=[c[1] for c in db.execute(text(f"PRAGMA table_info({t})")).fetchall()]
            print(t, cols[:15])
        except: pass
finally:
    db.close()
