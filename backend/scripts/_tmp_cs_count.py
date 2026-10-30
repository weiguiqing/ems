import os

os.environ["EMS_USE_SQLITE"] = "1"
os.environ["EMS_DB"] = "ems.db"

from sqlalchemy import text

from database import SessionLocal, engine

db = SessionLocal()
print("url", engine.url)
tables = [
    r[0]
    for r in db.execute(
        text("select name from sqlite_master where type='table' order by 1")
    ).fetchall()
]
print("supply tables", [t for t in tables if "supply" in t.lower() or t.lower().startswith("cs_")])
for t in tables:
    if "supply" in t.lower():
        n = db.execute(text(f"select count(*) from [{t}]")).scalar()
        print(t, n)
if "customer_supply_orders" in tables:
    rows = db.execute(
        text(
            "select id, cs_no, so_id, so_no, status, customer_name from customer_supply_orders "
            "order by id desc limit 20"
        )
    ).fetchall()
    for r in rows:
        print(r)
print("sales orders", db.execute(text("select count(*) from erp_sales_orders")).scalar())
