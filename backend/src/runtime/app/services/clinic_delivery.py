"""Scoped patient and staff notifications. A provider submission is not a delivery receipt."""
import re
from datetime import datetime, timedelta

import httpx
from fastapi import HTTPException
from sqlalchemy import or_, update

from app.core.config import settings
from app.core.email import send_email
from app.models.clinic import ClinicDelivery, ClinicModel
from app.models.organization import OrganizationModel
from app.models.identity import UserNotificationPreferences
from app.models.patient_flow import PatientFlowActionModel
from app.models.settings import SettingsModel
from app.models.user import User, UserRole
from app.services.clinic_lifecycle import require_active_clinic

E164 = re.compile(r"\+[1-9][0-9]{1,14}")
SID = re.compile(r"SM[a-fA-F0-9]{32}")
PATIENT_MESSAGE = "Your appointment is running late. Please contact your clinic if you need assistance."
STAFF_MESSAGE = "A clinic alert needs your attention. Sign in to SBN Sentinel to review it."
PENDING = {"accepted", "queued", "scheduled", "sending", "sent"}


def channel_enabled(db, clinic, channel, *, lock=False):
    scoped = db.query(SettingsModel).filter_by(org_id=clinic.org_id)
    if lock:
        scoped = scoped.with_for_update()
    prefs = scoped.filter_by(clinic_id=clinic.id).first() or scoped.filter_by(clinic_id=None).first()
    return bool(getattr(prefs, "notify_" + channel)) if prefs else channel in {"sms", "desktop"}


def queue_staff_alert(db, clinic, signal_id):
    users = db.query(User, UserNotificationPreferences).join(
        UserNotificationPreferences, UserNotificationPreferences.user_id == User.id
    ).filter(User.org_id == clinic.org_id, User.clinic_id == clinic.id, User.is_active.is_(True),
             User.role == UserRole.CLINIC_ADMINISTRATOR.value)
    for channel in ("sms", "email", "desktop"):
        if not channel_enabled(db, clinic, channel):
            continue
        for user, pref in users.filter(getattr(UserNotificationPreferences, "notify_" + channel).is_(True)):
            db.add(ClinicDelivery(clinic_id=clinic.id, source_id=signal_id, user_id=user.id, channel=channel,
                                  status="AVAILABLE" if channel == "desktop" else "QUEUED"))


def _staff_destination(db, clinic, row):
    user = db.query(User).filter_by(id=row.user_id, org_id=clinic.org_id, clinic_id=clinic.id,
                                    role=UserRole.CLINIC_ADMINISTRATOR.value, is_active=True).with_for_update().one_or_none()
    pref = db.get(UserNotificationPreferences, row.user_id, with_for_update=True)
    if not user or not pref or not getattr(pref, "notify_" + row.channel):
        return None
    return user.email if row.channel == "email" else user.phone


def _twilio(method, sid=None, **kwargs):
    account = settings.TWILIO_ACCOUNT_SID
    if not (re.fullmatch(r"AC[a-fA-F0-9]{32}", account) and settings.TWILIO_AUTH_TOKEN
            and E164.fullmatch(settings.TWILIO_PHONE_NUMBER)):
        raise ValueError("SMS provider is not configured")
    if sid is not None and not SID.fullmatch(sid):
        raise ValueError("Invalid SMS receipt")
    url = f"https://api.twilio.com/2010-04-01/Accounts/{account}/Messages"
    url += f"/{sid}.json" if sid else ".json"
    response = httpx.request(method, url, auth=(account, settings.TWILIO_AUTH_TOKEN), timeout=5, **kwargs)
    response.raise_for_status()
    data = response.json()
    if (not SID.fullmatch(str(data.get("sid", ""))) or data.get("account_sid") != account
            or (sid and data["sid"] != sid)):
        raise RuntimeError("Unverifiable provider acknowledgement")
    return data


def _status(provider_status):
    if provider_status in ("delivered", "read"):
        return "DELIVERED"
    if provider_status in ("failed", "undelivered", "canceled"):
        return "FAILED"
    return "SUBMITTED" if provider_status in PENDING else "UNKNOWN"


def _record(row, action, status, note=None, receipt=None):
    row.status, row.detail = status, note
    if receipt:
        row.provider_id = receipt
    row.next_check_at = datetime.utcnow() + timedelta(minutes=1)
    if action:
        action.status, action.detail, action.receipt_ref = status, note, row.provider_id


def dispatch(db, delivery_id):
    """Claim once before external I/O. A disrupted POST cannot safely be repeated."""
    claimed = db.execute(update(ClinicDelivery).where(
        ClinicDelivery.id == delivery_id, ClinicDelivery.status == "QUEUED"
    ).values(status="DISPATCHING", next_check_at=datetime.utcnow() + timedelta(minutes=5))).rowcount
    db.commit()
    if not claimed:
        return
    row = db.get(ClinicDelivery, delivery_id)
    action = None if row.user_id is not None else db.query(PatientFlowActionModel).filter_by(
        clinic_id=row.clinic_id, action_id=row.source_id, action_type="NOTIFY_PATIENT_DELAY").one()
    try:
        clinic = require_active_clinic(db, row.clinic_id, lock=True)
        if row.user_id is None:
            from app.services.patient_sms_evidence import patient_destination
            from app.services.patient_flow_policy import clinic_policy
            from app.services.patient_flow_service import current_suggestion
            suggestion, patient_ref = current_suggestion(
                db, clinic.id, action.suggestion_id, datetime.utcnow(), clinic_policy(db, clinic.id))
            valid_target = (action.org_id == clinic.org_id and suggestion and
                            suggestion["visit_id"] == action.visit_id and patient_ref == row.patient_ref)
            destination = patient_destination(db, clinic, action.visit_id, patient_ref) if valid_target else None
            message = PATIENT_MESSAGE
        else:
            destination = _staff_destination(db, clinic, row)
            message = STAFF_MESSAGE
        if not channel_enabled(db, clinic, row.channel, lock=True) or not destination:
            _record(row, action, "BLOCKED", "Channel, recipient or verified consent unavailable.")
        elif row.channel == "email":
            configured = settings.BREVO_API_KEY or (settings.SMTP_SERVER and settings.SMTP_USER and settings.SMTP_PASSWORD)
            if not configured:
                _record(row, action, "BLOCKED", "Email provider is not configured.")
            elif send_email(destination, "Clinic operational alert", message, timeout=5):
                _record(row, action, "SUBMITTED")
            else:
                _record(row, action, "UNKNOWN", "Email provider did not confirm acceptance.")
        elif not E164.fullmatch(destination):
            _record(row, action, "BLOCKED", "Verified international mobile unavailable.")
        else:
            data = _twilio("POST", data={"To": destination, "From": settings.TWILIO_PHONE_NUMBER, "Body": message})
            _record(row, action, _status(data.get("status")), receipt=data["sid"])
    except HTTPException:
        _record(row, action, "BLOCKED", "Clinic or organization is unavailable.")
    except ValueError as exc:
        _record(row, action, "BLOCKED" if str(exc) == "SMS provider is not configured" else "UNKNOWN",
                "SMS provider configuration or acknowledgement is unavailable.")
    except httpx.HTTPStatusError as exc:
        status = "FAILED" if 400 <= exc.response.status_code < 500 else "UNKNOWN"
        _record(row, action, status, "The provider did not confirm acceptance.")
    except (RuntimeError, httpx.RequestError):
        _record(row, action, "UNKNOWN", "Delivery outcome unconfirmed. Review before any new send.")
    db.commit()


def process_pending(db, limit=50):
    now = datetime.utcnow()
    query = db.query(ClinicDelivery).join(ClinicModel, ClinicDelivery.clinic_id == ClinicModel.id).join(
        OrganizationModel, OrganizationModel.id == ClinicModel.org_id).filter(OrganizationModel.status != "Archived", or_(
            ClinicDelivery.status == "QUEUED",
            (ClinicDelivery.next_check_at <= now) & (ClinicDelivery.status == "DISPATCHING"),
            (ClinicDelivery.next_check_at <= now) & (ClinicDelivery.status == "SUBMITTED") &
            (ClinicDelivery.channel == "sms")))
    ids = [item for item, in query.with_entities(ClinicDelivery.id).order_by(
        ClinicDelivery.next_check_at, ClinicDelivery.id).limit(limit)]
    db.commit()
    for delivery_id in ids:
        dispatch(db, delivery_id)
        row = db.query(ClinicDelivery).filter_by(id=delivery_id).populate_existing().with_for_update().one()
        if row.next_check_at > now:
            db.commit()
            continue
        action = None if row.user_id is not None else db.query(PatientFlowActionModel).filter_by(
            action_id=row.source_id, clinic_id=row.clinic_id).one_or_none()
        if row.status == "DISPATCHING":
            _record(row, action, "UNKNOWN", "Dispatch was interrupted. Reconcile with the provider.")
        elif row.status == "SUBMITTED" and row.channel == "sms":
            try:
                data = _twilio("GET", sid=row.provider_id)
                _record(row, action, _status(data.get("status")))
            except (httpx.HTTPError, ValueError, RuntimeError):
                row.next_check_at = now + timedelta(minutes=5)
        db.commit()


async def run_worker(stop):
    import asyncio
    import logging
    from app.db.database import SessionLocal

    def tick():
        with SessionLocal() as db:
            process_pending(db)
    while not stop.is_set():
        try:
            await asyncio.to_thread(tick)
        except Exception:
            logging.getLogger(__name__).error("Clinic delivery processing failed. Pending work is retained.")
        try:
            await asyncio.wait_for(stop.wait(), timeout=15)
        except asyncio.TimeoutError:
            pass
