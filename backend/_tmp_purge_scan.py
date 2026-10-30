from database import SessionLocal
from sqlalchemy import text

KEYS = ["SHX109117", "223", "123456789"]
SO_IDS = [1, 2, 3]
db = SessionLocal()
try:
    tables = [r[0] for r in db.execute(text("SELECT name FROM sqlite_master WHERE type='table' ORDER BY 1")).fetchall()]
    print("table_count", len(tables))
    hits = []
    for t in tables:
        cols = [c[1] for c in db.execute(text(f"PRAGMA table_info({t})")).fetchall()]
        # candidate text/id cols
        cand = []
        for c in cols:
            cl = c.lower()
            if any(x in cl for x in ("purchase", "so_no", "external_po", "workorder", "mo_no", "order_no", "source_so", "line_key", "barcode", "prod_no", "doc_no")) or cl in ("so_id", "mo_id", "order_id"):
                cand.append(c)
        if not cand:
            continue
        for key in KEYS:
            conds = []
            params = {"q": f"%{key}%", "exact": key}
            for c in cand:
                if c.lower().endswith("_id") and c.lower() in ("so_id", "source_so_id"):
                    continue
                conds.append(f"CAST({c} AS TEXT) LIKE :q")
            # also exact so_id match for known ids
            sql = f"SELECT count(*) FROM {t} WHERE " + " OR ".join(conds)
            try:
                n = db.execute(text(sql), params).scalar() or 0
            except Exception:
                continue
            if n:
                hits.append((t, key, n, cand[:8]))
        # so_id numeric
        if "so_id" in cols or "source_so_id" in cols:
            idcol = "so_id" if "so_id" in cols else "source_so_id"
            for sid in SO_IDS:
                n = db.execute(text(f"SELECT count(*) FROM {t} WHERE {idcol}=:i"), {"i": sid}).scalar() or 0
                if n:
                    hits.append((t, f"so_id={sid}", n, [idcol]))
    for h in hits:
        print(h)

    print("=== production_orders ===")
    for r in db.execute(text("SELECT id, mo_no, source_so_id, source_so_no, material_code, status FROM production_orders")).mappings():
        print(dict(r))
    print("=== plans ===")
    for name in ("production_plans", "purchase_plans", "outsource_plans", "mrp_runs", "production_master_plans"):
        try:
            cols=[c[1] for c in db.execute(text(f"PRAGMA table_info({name})")).fetchall()]
            print(name, cols[:15])
            for r in db.execute(text(f"SELECT * FROM {name} LIMIT 20")).mappings():
                d=dict(r)
                s=str(d)
                if any(k in s for k in KEYS) or any(str(i) in s for i in SO_IDS):
                    print(name, {k:d[k] for k in list(d)[:12]})
        except Exception as e:
            print(name, e)
finally:
    db.close()
