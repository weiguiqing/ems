"""财务 API：应付/应收、付款申请审批、收款、出纳、发票票据"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from finance_service import (
    account_to_dict,
    ap_summary_by_supplier,
    ap_to_dict,
    approve_payment_request,
    ar_summary_by_customer,
    ar_to_dict,
    bill_to_dict,
    create_bill,
    create_invoice,
    create_other_expense,
    create_other_income,
    create_payment_from_request,
    create_payment_request,
    create_receipt,
    ensure_default_accounts,
    get_payment_request,
    get_receipt,
    invoice_to_dict,
    ledger_to_dict,
    list_accounts,
    list_ap,
    list_ar,
    list_bills,
    list_invoices,
    list_ledgers,
    list_payment_requests,
    list_payments,
    list_receipts,
    manual_entry,
    payment_request_to_dict,
    payment_to_dict,
    post_payment,
    post_receipt,
    receipt_to_dict,
    reimbursement,
    reverse_cash_ledger,
    reverse_payment,
    reverse_payment_request,
    reverse_receipt,
    transfer_accounts,
    void_ap_stub,
    void_ar_stub,
)
from system_auth import AuthPrincipal, require_system_auth

router = APIRouter(
    prefix="/api/finance",
    tags=["finance"],
    dependencies=[Depends(require_system_auth)],
)

FIN_ROLES = frozenset({"admin", "finance", "pmc"})
# 与角色管理「财务」页勾选对齐（含旧 key fin-order-approve）
FIN_PAGES = ("fin-order-confirm", "ship-so-recon", "fin-order-approve")


def _fin_role_ok(principal: AuthPrincipal) -> bool:
    name = (principal.username or "").strip().lower()
    return principal.role in FIN_ROLES or name in {"wgq", "dx001"}


def _fin_page_ok(principal: AuthPrincipal, *actions: str) -> bool:
    """页面闸：任一财务页具备指定动作（或仅有页面权）即通过。"""
    if not actions:
        return principal.has_page(*FIN_PAGES)
    if principal.has_page(*FIN_PAGES):
        return True
    return any(principal.has_action(p, *actions) for p in FIN_PAGES)


def _fin_has(principal: AuthPrincipal, *actions: str) -> bool:
    """双闸：财务角色 + 财务页。admin/全局账号仅角色即可。"""
    name = (principal.username or "").strip().lower()
    if principal.is_admin or name in {"wgq", "dx001"}:
        return True
    if not _fin_role_ok(principal):
        return False
    if principal.role in {"admin", "pmc"}:
        return True
    return _fin_page_ok(principal, *actions) if actions else _fin_page_ok(principal)


def require_fin(principal: AuthPrincipal = Depends(require_system_auth)) -> AuthPrincipal:
    # 双闸：财务角色白名单 + 财务页（admin/pmc 仅角色）
    if _fin_has(principal) or _fin_has(principal, "view"):
        return principal
    raise HTTPException(status_code=403, detail="无财务模块权限")


def require_fin_write(principal: AuthPrincipal = Depends(require_system_auth)) -> AuthPrincipal:
    """确认/驳回/作废等写操作：双闸（角色 + 页面/写动作）。"""
    if _fin_has(principal):
        return principal
    if _fin_role_ok(principal) and any(
        principal.has_action(p, "add", "edit", "delete", "approve") for p in FIN_PAGES
    ):
        return principal
    raise HTTPException(status_code=403, detail="无财务模块编辑权限")


class IdsIn(BaseModel):
    ap_ids: list[int] = Field(default_factory=list)
    supplier_name: str = ""
    remark: str = ""


class ApproveIn(BaseModel):
    approve: bool = True


class PayFromReqIn(BaseModel):
    account_id: int


class ReceiptIn(BaseModel):
    account_id: int
    ar_ids: list[int] = Field(default_factory=list)
    customer_name: str = ""
    remark: str = ""


class OtherIn(BaseModel):
    amount: float
    supplier_name: str = ""
    customer_name: str = ""
    counterparty: str = ""
    remark: str = ""


class ManualIn(BaseModel):
    account_id: int
    amount: float
    counterparty: str = ""
    remark: str = ""


class ReimburseIn(BaseModel):
    account_id: int
    amount: float
    payee: str = ""
    remark: str = ""


class TransferIn(BaseModel):
    from_account_id: int
    to_account_id: int
    amount: float
    remark: str = ""


class InvoiceIn(BaseModel):
    invoice_no: str = ""
    direction: str = "in"
    counterparty: str = ""
    amount: float = 0
    tax_amount: float = 0
    related_doc_no: str = ""
    remark: str = ""


class BillIn(BaseModel):
    bill_no: str = ""
    bill_kind: str = "receivable"
    counterparty: str = ""
    amount: float = 0
    due_date: str = ""
    remark: str = ""


def _dump(m: BaseModel) -> dict[str, Any]:
    return m.model_dump() if hasattr(m, "model_dump") else m.dict()  # type: ignore[attr-defined]


@router.get("/ap")
def api_ap(status: str = Query(""), db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_fin)):
    return {"items": [ap_to_dict(r) for r in list_ap(db, status=status)], "summary": ap_summary_by_supplier(db)}


@router.get("/ar")
def api_ar(status: str = Query(""), db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_fin)):
    return {"items": [ar_to_dict(r) for r in list_ar(db, status=status)], "summary": ar_summary_by_customer(db)}


@router.post("/ap/other-expense")
def api_oe(body: OtherIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_fin)):
    try:
        row = create_other_expense(db, _dump(body), user=principal.username)
        db.commit()
        return ap_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/ap/{ap_id}/void")
def api_void_ap(ap_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_fin)):
    try:
        row = void_ap_stub(db, ap_id, user=principal.username)
        db.commit()
        return ap_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/ar/other-income")
def api_oi(body: OtherIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_fin)):
    try:
        row = create_other_income(db, _dump(body), user=principal.username)
        db.commit()
        return ar_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/ar/{ar_id}/void")
def api_void_ar(ar_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_fin)):
    try:
        row = void_ar_stub(db, ar_id, user=principal.username)
        db.commit()
        return ar_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/payment-requests")
def api_list_pr(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_fin)):
    items = []
    for r in list_payment_requests(db):
        _, lines = get_payment_request(db, r.id)
        items.append(payment_request_to_dict(r, lines))
    return {"items": items}


@router.post("/payment-requests")
def api_create_pr(body: IdsIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_fin)):
    try:
        row = create_payment_request(db, _dump(body), user=principal.username)
        db.commit()
        row, lines = get_payment_request(db, row.id)
        return payment_request_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/payment-requests/{rid}/approve")
def api_approve(rid: int, body: ApproveIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_fin)):
    try:
        row = approve_payment_request(db, rid, user=principal.username, approve=body.approve)
        db.commit()
        row, lines = get_payment_request(db, rid)
        return payment_request_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/payment-requests/{rid}/reverse")
def api_reverse_pr(rid: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_fin)):
    try:
        reverse_payment_request(db, rid, user=principal.username)
        db.commit()
        row, lines = get_payment_request(db, rid)
        return payment_request_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/payments/from-request/{request_id}")
def api_pay_from(request_id: int, body: PayFromReqIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_fin)):
    try:
        doc = create_payment_from_request(db, request_id, account_id=body.account_id, user=principal.username)
        db.commit()
        return payment_to_dict(doc)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/payments")
def api_list_pay(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_fin)):
    return {"items": [payment_to_dict(r) for r in list_payments(db)]}


@router.post("/payments/{pid}/post")
def api_post_pay(pid: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_fin)):
    try:
        doc = post_payment(db, pid, user=principal.username)
        db.commit()
        return payment_to_dict(doc)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/payments/{pid}/reverse")
def api_reverse_pay(pid: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_fin)):
    try:
        doc = reverse_payment(db, pid, user=principal.username)
        db.commit()
        return payment_to_dict(doc)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/receipts")
def api_list_rc(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_fin)):
    items = []
    for r in list_receipts(db):
        _, lines = get_receipt(db, r.id)
        items.append(receipt_to_dict(r, lines))
    return {"items": items}


@router.post("/receipts")
def api_create_rc(body: ReceiptIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_fin)):
    try:
        row = create_receipt(db, _dump(body), user=principal.username)
        db.commit()
        row, lines = get_receipt(db, row.id)
        return receipt_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/receipts/{rid}/post")
def api_post_rc(rid: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_fin)):
    try:
        row = post_receipt(db, rid, user=principal.username)
        db.commit()
        row, lines = get_receipt(db, rid)
        return receipt_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/receipts/{rid}/reverse")
def api_reverse_rc(rid: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_fin)):
    try:
        row = reverse_receipt(db, rid, user=principal.username)
        db.commit()
        row, lines = get_receipt(db, rid)
        return receipt_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/accounts")
def api_acc(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_fin)):
    ensure_default_accounts(db)
    db.commit()
    return {"items": [account_to_dict(r) for r in list_accounts(db)]}


@router.get("/ledgers")
def api_led(account_id: Optional[int] = None, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_fin)):
    return {"items": [ledger_to_dict(r) for r in list_ledgers(db, account_id=account_id)]}


@router.post("/cashier/manual")
def api_manual(body: ManualIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_fin)):
    try:
        led = manual_entry(db, _dump(body), user=principal.username)
        db.commit()
        return ledger_to_dict(led)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/cashier/reimbursement")
def api_reimb(body: ReimburseIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_fin)):
    try:
        led = reimbursement(db, _dump(body), user=principal.username)
        db.commit()
        return ledger_to_dict(led)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/cashier/transfer")
def api_xfer(body: TransferIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_fin)):
    try:
        out_led, in_led = transfer_accounts(db, _dump(body), user=principal.username)
        db.commit()
        return {"out": ledger_to_dict(out_led), "in": ledger_to_dict(in_led)}
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/ledgers/{ledger_id}/reverse")
def api_reverse_ledger(ledger_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_fin)):
    try:
        rows = reverse_cash_ledger(db, ledger_id, user=principal.username)
        db.commit()
        return {"items": [ledger_to_dict(r) for r in rows], "message": f"已反审 {len(rows)} 笔"}
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/invoices")
def api_inv(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_fin)):
    return {"items": [invoice_to_dict(r) for r in list_invoices(db)]}


@router.post("/invoices")
def api_create_inv(body: InvoiceIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_fin)):
    try:
        row = create_invoice(db, _dump(body), user=principal.username)
        db.commit()
        return invoice_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/bills")
def api_bills(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_fin)):
    return {"items": [bill_to_dict(r) for r in list_bills(db)]}


@router.post("/bills")
def api_create_bill(body: BillIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_fin)):
    try:
        row = create_bill(db, _dump(body), user=principal.username)
        db.commit()
        return bill_to_dict(row)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


# —— 订单财务审核（录单后） ——


class FinanceRejectIn(BaseModel):
    remark: str = ""


@router.get("/sales-orders/pending")
def api_finance_pending_sos(
    q: str = Query(""),
    scope: str = Query("pending", description="pending=待确认；retained=已确认留存"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_fin),
):
    from sales_service import list_sales_orders_page

    sc = (scope or "pending").strip().lower()
    if sc not in ("pending", "retained"):
        sc = "pending"
    offset = (page - 1) * page_size
    items, total = list_sales_orders_page(
        db, q=q, finance_scope=sc, order_category="", limit=page_size, offset=offset
    )
    return {"items": items, "total": total, "page": page, "page_size": page_size, "scope": sc}


@router.get("/sales-orders/{so_id}")
def api_finance_get_so(
    so_id: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_fin)
):
    """财务审单明细：待确认，或已确认留存快照的订单。"""
    from sales_service import get_sales_order, sales_order_to_dict

    try:
        so, lines = get_sales_order(db, so_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    st = (so.status or "").strip()
    has_snap = bool((getattr(so, "finance_confirm_snapshot_json", "") or "").strip())
    has_fin = bool(getattr(so, "finance_approved_at", None))
    if st != "pending_finance" and not has_snap and not has_fin:
        raise HTTPException(status_code=400, detail="仅待财务审核或已确认留存的订单可在此查看")
    return sales_order_to_dict(so, lines, db=db)


@router.post("/sales-orders/{so_id}/approve")
def api_finance_approve_so(
    so_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_fin_write)
):
    from sales_service import finance_approve_so, get_sales_order, sales_order_to_dict

    try:
        finance_approve_so(db, so_id, user=principal.username)
        db.commit()
        so, lines = get_sales_order(db, so_id)
        return sales_order_to_dict(so, lines, db=db)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/sales-orders/{so_id}/reject")
def api_finance_reject_so(
    so_id: int,
    body: FinanceRejectIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_fin_write),
):
    from sales_service import finance_reject_so, get_sales_order, sales_order_to_dict

    try:
        finance_reject_so(db, so_id, user=principal.username, remark=body.remark or "")
        db.commit()
        so, lines = get_sales_order(db, so_id)
        return sales_order_to_dict(so, lines, db=db)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/sales-orders/{so_id}/rollback")
def api_finance_rollback_so(
    so_id: int,
    body: FinanceRejectIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_fin_write),
):
    """财务已确认后回退草稿，便于改数量等再重新提审。"""
    from sales_service import finance_rollback_so, get_sales_order, sales_order_to_dict

    try:
        finance_rollback_so(db, so_id, user=principal.username, remark=body.remark or "")
        db.commit()
        so, lines = get_sales_order(db, so_id)
        return sales_order_to_dict(so, lines, db=db)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/sales-orders/{so_id}/void")
def api_finance_void_so(
    so_id: int,
    body: FinanceRejectIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_fin_write),
):
    """财务已确认后取消（作废）订单。"""
    from sales_service import finance_void_so, get_sales_order, sales_order_to_dict

    try:
        finance_void_so(db, so_id, user=principal.username, remark=body.remark or "")
        db.commit()
        so, lines = get_sales_order(db, so_id)
        return sales_order_to_dict(so, lines, db=db)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


# —— 订单财务对账 ——


class SoReconIn(BaseModel):
    so_no: str = ""
    account_id: Optional[int] = None


@router.get("/so-recon/ready")
def api_so_recon_ready(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_fin)):
    from so_finance_recon_service import list_recon_ready

    return {"items": list_recon_ready(db)}


@router.get("/so-recon")
def api_so_recon(
    so_no: str = Query(""),
    so_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_fin),
):
    from so_finance_recon_service import get_so_recon

    if not (so_no or "").strip() and not so_id:
        raise HTTPException(status_code=400, detail="请提供 so_no 或 so_id")
    try:
        return get_so_recon(db, so_no=so_no, so_id=so_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/so-recon/settle")
def api_so_settle(body: SoReconIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_fin_write)):
    from so_finance_recon_service import settle_so_ar

    try:
        result = settle_so_ar(db, so_no=body.so_no, user=principal.username, account_id=body.account_id)
        db.commit()
        return result
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/so-recon/close")
def api_so_close(body: SoReconIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_fin_write)):
    from so_finance_recon_service import close_so_recon, get_so_recon, recon_to_dict

    try:
        row = close_so_recon(db, so_no=body.so_no, user=principal.username)
        db.commit()
        hub = get_so_recon(db, so_no=body.so_no)
        return {"recon": recon_to_dict(row), "hub": hub}
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e
