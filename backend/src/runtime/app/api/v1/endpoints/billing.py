import hashlib
import hmac
import io
import json
import os
import uuid
from typing import Literal, Optional

from app.api.permissions import PermissionRouter
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.finance_access import (
    billing_org, billing_reader, billing_writer, refuse,
)
from app.core.access import record, is_platform
from app.db.database import get_db
from app.models.billing import Invoice, Subscription
from app.models.organization import OrganizationModel
from app.models.user import User

router = PermissionRouter()
provider_router = APIRouter()
Plan = Literal["starter", "professional", "enterprise"]
# Subscription checkout is denominated in USD cents.
PLANS = {"starter": ("Sentinel Starter", 0), "professional": ("Sentinel Pro", 19900),
         "enterprise": ("Sentinel Enterprise", 49900)}


@router.get("/access")
def finance_access(actor: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.api.permissions import effective_permissions
    grants = effective_permissions(db, actor)
    return {"report_view": "financial_reports.get_owner_summary" in grants,
            "report_export": "financial_reports.download_snapshot_csv" in grants,
            "billing_view": "billing.get_subscription" in grants,
            "billing_manage": "billing.select_plan" in grants, "select_tenant": is_platform(actor)}


def provider():
    import razorpay
    key, secret = os.getenv("RAZORPAY_KEY_ID"), os.getenv("RAZORPAY_KEY_SECRET")
    if not key or not secret or "mock" in key or "mock" in secret:
        raise HTTPException(503, "Payment service is not configured")
    return key, razorpay.Client(auth=(key, secret))


class OrderCreateRequest(BaseModel):
    plan_id: Plan
    amount: Optional[int] = None
    currency: str = "USD"


class VerifyPaymentRequest(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


def activate(db, org_id, plan, user_id):
    # Serialize the first subscription insert and later plan changes for this organization.
    db.query(OrganizationModel).filter_by(id=org_id).update({OrganizationModel.id: OrganizationModel.id})
    sub = db.query(Subscription).filter_by(org_id=org_id).first()
    if sub is None:
        sub = Subscription(id=f"SUB-{uuid.uuid4().hex}", org_id=org_id, user_id=user_id)
        db.add(sub)
    sub.plan_id, sub.status = plan, "Active"


def pending_order(data, org_id, actor, db):
    amount = PLANS[data.plan_id][1]
    if not amount or data.currency != "USD" or data.amount not in (None, amount):
        raise HTTPException(422, "Invalid order for the selected plan")
    key, gateway = provider()
    invoice_id = f"INV-{uuid.uuid4().hex}"
    try:
        order = gateway.order.create(data={"amount": amount, "currency": "USD", "receipt": invoice_id})
    except Exception:
        raise HTTPException(502, "Payment service could not create the order")
    db.add(Invoice(id=invoice_id, org_id=org_id, user_id=actor.id, plan_id=data.plan_id,
                   amount=amount / 100, currency="USD", status="Pending", razorpay_order_id=order["id"]))
    db.commit()
    return {"order_id": order["id"], "amount": amount, "currency": "USD", "key_id": key,
            "invoice_id": invoice_id, "status": "Pending"}


@router.post("/create-order")
def create_order(data: OrderCreateRequest, actor: User = Depends(billing_writer), org: str = Depends(billing_org),
                 db: Session = Depends(get_db)):
    return pending_order(data, org, actor, db)


@router.post("/select-plan")
def select_plan(data: OrderCreateRequest, actor: User = Depends(billing_writer), org: str = Depends(billing_org),
                db: Session = Depends(get_db)):
    if data.plan_id != "starter":
        return pending_order(data, org, actor, db)
    activate(db, org, data.plan_id, actor.id)
    record(db, actor, "BILLING_PLAN_CHANGED", "Billing", org_id=org, target_type="plan", target_id=data.plan_id)
    db.commit()
    return {"status": "Active", "active_plan": data.plan_id}


def captured(db, invoice, payment):
    if (not payment.get("id") or payment.get("order_id") != invoice.razorpay_order_id
            or payment.get("amount") != round(invoice.amount * 100) or payment.get("currency") != invoice.currency):
        raise HTTPException(409, "Payment does not match this invoice")
    if payment.get("status") != "captured":
        return {"status": "Pending"}
    changed = db.query(Invoice).filter_by(id=invoice.id, org_id=invoice.org_id, status="Pending").update(
        {Invoice.status: "Paid", Invoice.razorpay_payment_id: payment["id"]}, synchronize_session=False)
    if changed:
        activate(db, invoice.org_id, invoice.plan_id, invoice.user_id)
        record(db, "Payment provider", "BILLING_PAYMENT_CAPTURED", "Billing", org_id=invoice.org_id,
               target_type="invoice", target_id=invoice.id)
        db.commit()
    else:
        db.refresh(invoice)
        if invoice.status != "Paid" or invoice.razorpay_payment_id != payment["id"]:
            raise HTTPException(409, "Invoice cannot accept this payment")
    return {"status": "Paid"}


@router.post("/verify-payment")
def verify_payment(data: VerifyPaymentRequest, request: Request, actor: User = Depends(billing_writer),
                   org: str = Depends(billing_org), db: Session = Depends(get_db)):
    invoice = db.query(Invoice).filter_by(org_id=org, razorpay_order_id=data.razorpay_order_id).first()
    if invoice is None:
        if not db.query(Invoice.razorpay_order_id).filter(Invoice.razorpay_order_id == data.razorpay_order_id).first():
            raise HTTPException(404, "Not found")
        refuse(request, db, actor, 404, "payment_order", data.razorpay_order_id)
    _, gateway = provider()
    from razorpay.errors import SignatureVerificationError
    try:
        gateway.utility.verify_payment_signature(data.model_dump())
    except SignatureVerificationError:
        raise HTTPException(400, "Payment verification failed")
    try:
        payment = gateway.payment.fetch(data.razorpay_payment_id)
    except Exception:
        raise HTTPException(502, "Payment service could not confirm capture")
    if payment.get("id") != data.razorpay_payment_id:
        raise HTTPException(409, "Payment does not match this invoice")
    return captured(db, invoice, payment)


@provider_router.post("/webhook")
async def razorpay_webhook(request: Request, db: Session = Depends(get_db)):
    secret = os.getenv("RAZORPAY_WEBHOOK_SECRET")
    if not secret or "mock" in secret:
        raise HTTPException(503, "Payment notifications are not configured")
    body = await request.body()
    signature = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, request.headers.get("x-razorpay-signature", "")):
        raise HTTPException(400, "Invalid payment notification")
    try:
        data = json.loads(body)
        if data["event"] == "payment.captured":
            payment = data["payload"]["payment"]["entity"]
            invoice = db.query(Invoice).filter(Invoice.razorpay_order_id == payment["order_id"],
                                               Invoice.org_id.isnot(None)).first()
            if invoice is not None:
                captured(db, invoice, payment)
    except (TypeError, ValueError, KeyError):
        raise HTTPException(400, "Invalid payment notification")
    return {"status": "ok"}


@router.get("/subscription")
def get_subscription(org: str = Depends(billing_org), db: Session = Depends(get_db)):
    sub = db.query(Subscription).filter_by(org_id=org).first()
    last4 = db.get(OrganizationModel, org).billing_card_last4
    descriptions = {"starter": "Basic patient logs tracking.",
                    "professional": "Complete revenue logs, outbound dialer.",
                    "enterprise": "Unlimited attending staff, multi-tenant EHR sync."}
    plans = [{"id": key, "name": name, "price": f"${cents // 100}/mo" if cents else "$0",
              "desc": descriptions[key]} for key, (name, cents) in PLANS.items()]
    current = next((plan for plan in plans if sub and plan["id"] == sub.plan_id), {})
    return {"price": current.get("price"), "desc": current.get("desc"), "plans": plans, "id": sub.id if sub else None, "plan_id": sub.plan_id if sub else None,
            "plan_name": PLANS[sub.plan_id][0] if sub and sub.plan_id in PLANS else None,
            "status": sub.status if sub else None, "renewal_date": None,
            "payment_card": f"Card ending in {last4}" if last4 else None}


@router.get("/invoices")
def get_invoices(org: str = Depends(billing_org), db: Session = Depends(get_db)):
    invoices = db.query(Invoice).filter_by(org_id=org).order_by(Invoice.created_at.desc(), Invoice.id).all()
    return [{"id": inv.id, "date": inv.created_at.strftime("%b %d, %Y") if inv.created_at else None,
             "amount": inv.amount, "currency": inv.currency, "status": inv.status} for inv in invoices]


@router.get("/invoices/{invoice_id}/download")
def download_invoice(invoice_id: str, request: Request, org: str = Depends(billing_org),
                     actor: User = Depends(billing_reader), db: Session = Depends(get_db)):
    from reportlab.pdfgen.canvas import Canvas
    inv = db.query(Invoice).filter_by(id=invoice_id, org_id=org).first()
    if inv is None:
        if not db.query(Invoice.id).filter(Invoice.id == invoice_id).first():
            raise HTTPException(404, "Not found")
        refuse(request, db, actor, 404, "invoice", invoice_id)
    out = io.BytesIO()
    pdf = Canvas(out)
    pdf.setTitle("Invoice " + inv.id)
    lines = [f"Invoice {inv.id}", f"Organization: {db.get(OrganizationModel, org).name}",
             f"Date: {inv.created_at.date() if inv.created_at else 'Unavailable'}",
             f"Amount: {inv.currency} {inv.amount:.2f}", f"Status: {inv.status}"]
    for i, line in enumerate(lines):
        pdf.drawString(50, 780 - 25 * i, line)
    pdf.save()
    return Response(out.getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="invoice.pdf"'})


class CardUpdateRequest(BaseModel):
    card_number: str


@router.post("/update-card")
def update_card(data: CardUpdateRequest, actor: User = Depends(billing_writer), org: str = Depends(billing_org),
                db: Session = Depends(get_db)):
    digits = data.card_number.replace(" ", "")
    if not digits.isascii() or not digits.isdigit() or not (len(digits) == 4 or 12 <= len(digits) <= 19):
        raise HTTPException(422, "Enter the last four digits of the card")
    last4 = digits[-4:]
    db.get(OrganizationModel, org).billing_card_last4 = last4
    record(db, actor, "BILLING_CARD_UPDATED", "Billing", org_id=org, target_type="organization", target_id=org)
    db.commit()
    return {"status": "success", "payment_card": f"Card ending in {last4}"}
