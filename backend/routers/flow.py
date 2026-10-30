"""订单流程模块：一单进度列表（不挂在销售单按钮上）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from database import get_db
from flow_chain_service import batch_flow_board_summaries
from sales_service import list_sales_orders_page
from system_auth import AuthPrincipal, require_system_auth

router = APIRouter(prefix="/api/flow", tags=["flow"], dependencies=[Depends(require_system_auth)])

FLOW_ROLES = frozenset(
    {
        "admin",
        "sales",
        "pmc",
        "planner",
        "warehouse",
        "engineering",
        "eng_importer",
        "eng_auditor",
        "purchasing",
        "production",
        "quality",
        "finance",
    }
)


def require_flow(principal: AuthPrincipal = Depends(require_system_auth)) -> AuthPrincipal:
    name = (principal.username or "").strip().lower()
    if principal.role in FLOW_ROLES or name in {"wgq", "dx001"}:
        return principal
    raise HTTPException(status_code=403, detail="无流程模块权限")


@router.get("/orders")
def api_flow_orders(
    q: str = Query(""),
    status: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_flow),
):
    offset = (page - 1) * page_size
    items, total = list_sales_orders_page(
        db, q=q, status=status, order_category="", limit=page_size, offset=offset
    )
    summaries = batch_flow_board_summaries(db, [int(x["id"]) for x in items if x.get("id")])
    rows = []
    for d in items:
        sid = int(d["id"])
        s = summaries.get(sid) or {}
        st = (d.get("status") or "").strip()
        rows.append(
            {
                "id": sid,
                "so_no": d.get("so_no") or "",
                "customer_name": d.get("customer_name") or "",
                "order_category_name": d.get("order_category_name") or "",
                "status": st,
                "status_name": d.get("status_name") or st,
                "delivery_date": d.get("delivery_date") or "",
                "next_step_label": s.get("next_step_label") or "—",
                "pmc_hint": s.get("pmc_hint") or "",
            }
        )
    return {"items": rows, "total": total, "page": page, "page_size": page_size}
