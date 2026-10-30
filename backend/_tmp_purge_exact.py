from database import SessionLocal
from sqlalchemy import text

KEYS = ["SHX109117", "223", "123456789"]
SO_IDS = [1, 2, 3]
MO_NOS = ["MO202610060001", "MO202610060002"]
MO_IDS = [1, 2]

db = SessionLocal()
try:
    tables = [r[0] for r in db.execute(text("SELECT name FROM sqlite_master WHERE type='table' ORDER BY 1")).fetchall()]
    report = []
    for t in tables:
        cols = [c[1] for c in db.execute(text(f"PRAGMA table_info({t})")).fetchall()]
        n = 0
        reasons = []
        # exact string keys
        for c in cols:
            cl = c.lower()
            if cl in ("purchase_no","so_no","external_po_no","source_so_no","workorder_no","mo_no","wo_barcode","doc_no","plan_no") or cl.endswith("_no") and "so" in cl:
                for key in KEYS + MO_NOS:
                    try:
                        cnt = db.execute(text(f"SELECT count(*) FROM {t} WHERE {c}=:k"), {"k": key}).scalar() or 0
                    except Exception:
                        cnt = 0
                    if cnt:
                        n += cnt
                        reasons.append(f"{c}={key}:{cnt}")
        for c in ("so_id", "source_so_id"):
            if c in cols:
                for sid in SO_IDS:
                    cnt = db.execute(text(f"SELECT count(*) FROM {t} WHERE {c}=:i"), {"i": sid}).scalar() or 0
                    if cnt:
                        n += cnt
                        reasons.append(f"{c}={sid}:{cnt}")
        for c in ("mo_id",):
            if c in cols:
                for mid in MO_IDS:
                    cnt = db.execute(text(f"SELECT count(*) FROM {t} WHERE {c}=:i"), {"i": mid}).scalar() or 0
                    if cnt:
                        n += cnt
                        reasons.append(f"{c}={mid}:{cnt}")
        # mrp source_so_ids text contains
        if t == "mrp_runs" and "source_so_ids" in cols:
            for sid in SO_IDS:
                cnt = db.execute(text("SELECT count(*) FROM mrp_runs WHERE source_so_ids=:s OR source_so_ids LIKE :p OR source_so_ids LIKE :p2 OR source_so_ids LIKE :p3"),
                    {"s": str(sid), "p": f"{sid},%", "p2": f"%,{sid}", "p3": f"%,{sid},%"}).scalar() or 0
                if cnt:
                    n += cnt
                    reasons.append(f"source_so_ids~{sid}:{cnt}")
        # bom_models only exact purchase_no or ref_so_nos exact-ish
        if t == "bom_models":
            n = 0; reasons=[]
            for key in KEYS:
                cnt = db.execute(text("SELECT count(*) FROM bom_models WHERE purchase_no=:k OR ref_so_nos=:k OR ref_so_nos LIKE :p OR ref_so_nos LIKE :p2"),
                    {"k": key, "p": f"{key},%", "p2": f"%,{key}%"}).scalar() or 0
                if cnt:
                    n += cnt
                    reasons.append(f"bom~{key}:{cnt}")
        if n:
            report.append((t, n, reasons[:12]))
    for r in report:
        print(r)

    # material docs, scans, etc by mo
    print("=== mo children sample ===")
    for t in ["prod_material_docs","prod_material_lines","fg_receipts","fg_receipt_lines","process_scan_records","production_qa","qa_records"]:
        try:
            cols=[c[1] for c in db.execute(text(f"PRAGMA table_info({t})")).fetchall()]
            print(t, cols[:20])
        except Exception as e:
            print(t, e)
finally:
    db.close()
