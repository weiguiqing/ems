from database import SessionLocal
from sqlalchemy import text
db=SessionLocal()
try:
    tables=[r[0] for r in db.execute(text("SELECT name FROM sqlite_master WHERE type='table' ORDER BY 1")).fetchall()]
    for t in tables:
        cols=[c[1] for c in db.execute(text(f"PRAGMA table_info({t})")).fetchall()]
        if any(c in cols for c in ("doc_no","ref_doc_no","source_doc_no","biz_no")):
            for col in ("doc_no","ref_doc_no","source_doc_no","biz_no"):
                if col not in cols: continue
                n=db.execute(text(f"SELECT count(*) FROM {t} WHERE {col} LIKE 'LL20261006%' OR {col} LIKE 'SCJ202610%' OR {col} LIKE 'MRP2026100%'")).scalar()
                if n: print(t, col, n)
    # stock moves
    for t in tables:
        if "stock" in t or "invent" in t or "ledger" in t or "txn" in t or "movement" in t:
            cols=[c[1] for c in db.execute(text(f"PRAGMA table_info({t})")).fetchall()]
            print("STOCKISH", t, cols[:18])
            # sample rows mentioning MO or LL
            for c in cols:
                if c.endswith("_no") or c in ("remark","ref","source"):
                    try:
                        rows=db.execute(text(f"SELECT * FROM {t} WHERE CAST({c} AS TEXT) LIKE '%MO20261006%' OR CAST({c} AS TEXT) LIKE '%LL20261006%' OR CAST({c} AS TEXT) LIKE '%SHX109117%' OR CAST({c} AS TEXT)='223' LIMIT 3")).mappings().all()
                        if rows:
                            print(" ", t, c, len(rows), dict(rows[0]))
                    except: pass
    # eng fields on so
    so=db.execute(text("SELECT id, so_no, status, remark FROM erp_sales_orders")).mappings().all()
    print("SOs", so)
    # mrs route tables
    for t in tables:
        if "route" in t or "eng_process" in t or "process_station" in t:
            cols=[c[1] for c in db.execute(text(f"PRAGMA table_info({t})")).fetchall()]
            if any(x in cols for x in ("so_id","purchase_no","source_so_id")):
                print("ROUTE", t, cols[:15])
finally:
    db.close()
