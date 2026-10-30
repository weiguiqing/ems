"""Reproduce waiting boards / ensure_mo_route for W10."""
from database import SessionLocal
from mrs_route_exec import ensure_mo_route_steps, enabled_steps
from models import ProductionOrder
from process_scan_service import list_waiting_boards

db = SessionLocal()
try:
    mo = db.query(ProductionOrder).filter(ProductionOrder.id == 10).first()
    print("mo", mo.mo_no if mo else None)
    if mo:
        r = ensure_mo_route_steps(mo, db)
        print("route", [s.get("route_no") for s in enabled_steps(r)])
        db.commit()
    items = list_waiting_boards(db, "W10", limit=20)
    print("waiting", len(items.get("items") if isinstance(items, dict) else items))
except Exception as e:
    import traceback
    traceback.print_exc()
    print("ERR", type(e), e)
finally:
    db.close()
