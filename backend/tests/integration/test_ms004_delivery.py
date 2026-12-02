"""Clinic delivery paths use synthetic source evidence and an intercepted provider transport."""
from datetime import datetime, timedelta
import uuid

import httpx
from app.core.config import settings
from app.db.database import SessionLocal
from app.models.clinic import ClinicDelivery, ClinicModel
from app.models.connector import ConnectorModel
from app.models.identity import UserNotificationPreferences
from app.models.integration_evidence import ConnectorProbeModel
from app.models.settings import SettingsModel
from app.models.user import User, UserRole
from app.services import clinic_delivery
from app.services.ingress_service import canonical_ingress
from app.services.patient_sms_evidence import patient_destination
from test_ms001_foundation import _db_user, _tag, platform, two_orgs  # noqa: F401
from test_patient_flow_integration import ARRIVED, CONSULT_START, _add, _login, client, clinic  # noqa: F401


def provider(monkeypatch):
    account, sid = "AC" + "a" * 32, "SM" + "b" * 32
    monkeypatch.setattr(settings, "TWILIO_ACCOUNT_SID", account)
    monkeypatch.setattr(settings, "TWILIO_AUTH_TOKEN", "synthetic-test-only")
    monkeypatch.setattr(settings, "TWILIO_PHONE_NUMBER", "+12025550101")
    calls = []

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs.get("data")))
        assert url.startswith(f"https://api.twilio.com/2010-04-01/Accounts/{account}/Messages")
        status = "queued" if method == "POST" else "delivered"
        return httpx.Response(201 if method == "POST" else 200, request=httpx.Request(method, url),
                              json={"account_sid": account, "sid": sid, "status": status})

    monkeypatch.setattr(httpx, "request", request)
    return calls, sid


def test_verified_delay_through_public_api_and_real_receipt_shape(clinic, monkeypatch):  # noqa: F811
    calls, sid = provider(monkeypatch)
    for field, url in (("VERIFIED", "verified"), ("DELAY_OPT_IN", "delay"), ("VALID_UNTIL", "expiry")):
        monkeypatch.setattr(settings, f"EHR_SMS_{field}_EXTENSION", "https://qa.example.org/" + url)
    connector = "ehr-" + uuid.uuid4().hex
    now = datetime.utcnow()
    source_time = now - timedelta(minutes=10)
    patient_ref = "PAT20260001"
    with SessionLocal.begin() as db:
        db.add(ConnectorModel(id=connector, clinic_id=clinic, name="Practice Fusion", type="EHR",
                              vendor_id="practice_fusion", state="AUTHORIZED_READY", status="Healthy",
                              last_sync=now, permitted_resources=["Encounter", "Patient"]))
        db.add(ConnectorProbeModel(connector_id=connector, clinic_id=clinic, outcome="verified", probed_at=now))
        _add(db, clinic, "C1", ARRIVED, 60, ref="PAT20260003")
        _add(db, clinic, "C1", CONSULT_START, 35, room="Room 1", ref="PAT20260003")
        _add(db, clinic, "N1", ARRIVED, 20, ref=patient_ref)

    def observation(version, consent=True, stamp=None, until=None):
        return {"context_type": "Patient", "detail": {"id": patient_ref, "active": True,
                "meta": {"versionId": str(version), "lastUpdated": (stamp or source_time).isoformat() + "Z"},
                "telecom": [{"system": "phone", "use": "mobile", "value": "+12025550123", "extension": [
                    {"url": "https://qa.example.org/verified", "valueBoolean": True},
                    {"url": "https://qa.example.org/delay", "valueBoolean": consent},
                    {"url": "https://qa.example.org/expiry",
                     "valueDateTime": (until or now + timedelta(hours=1)).isoformat() + "Z"}]}]}}

    encounter = {"context_type": "Encounter", "detail": {"id": "N1", "subject": {"reference": "Patient/" + patient_ref},
                 "meta": {"versionId": "1", "lastUpdated": source_time.isoformat() + "Z"}}}
    assert canonical_ingress.submit_batch(connector, [encounter, observation(1)], clinic)["processed"] == 2
    _login(clinic)
    snap = client.get("/api/v1/patient-flow").json()
    suggestion = next(s for s in snap["suggestions"] if s["type"] == "PROVIDER_RUNNING_LATE")
    path = "/api/v1/patient-flow/suggestions/" + suggestion["id"] + "/approve"
    first = client.post(path, json={}).json()
    assert first["status"] == "SUBMITTED" and first["receipt_ref"] == sid
    assert client.post(path, json={}).json()["action_id"] == first["action_id"]
    assert len(calls) == 1 and calls[0][2]["Body"] == clinic_delivery.PATIENT_MESSAGE
    with SessionLocal() as db:
        row = db.query(ClinicDelivery).filter_by(source_id=first["action_id"]).one()
        row.next_check_at = now - timedelta(seconds=1)
        db.commit()
        clinic_delivery.process_pending(db)
        assert row.status == "DELIVERED" and calls[-1][0] == "GET"
        assert client.post(path, json={}).json()["status"] == "DELIVERED"

    def eligible():
        with SessionLocal() as db:
            return patient_destination(db, db.get(ClinicModel, clinic), "N1", patient_ref)

    assert eligible()
    canonical_ingress.submit_batch(connector, [observation(3, False, now - timedelta(minutes=3))], clinic)
    canonical_ingress.submit_batch(connector, [observation(2, True, now - timedelta(minutes=5))], clinic)
    assert eligible() is None
    canonical_ingress.submit_batch(connector, [observation(4, True, now, now - timedelta(seconds=1))], clinic)
    assert eligible() is None


def test_internal_alerts_resolve_active_assigned_opted_in_admin_again_at_send(two_orgs, monkeypatch):  # noqa: F811
    a, b = two_orgs["A"], two_orgs["B"]
    cid = a["clinics"][0]
    calls, _ = provider(monkeypatch)
    emails = []
    monkeypatch.setattr(settings, "BREVO_API_KEY", "synthetic")
    monkeypatch.setattr(clinic_delivery, "send_email", lambda to, subject, body, **kwargs: emails.append(body) is None)
    users = []
    for org, clinic_id, role, enabled in (
        (a["org"], cid, UserRole.CLINIC_ADMINISTRATOR, True),
        (a["org"], cid, UserRole.CLINIC_ADMINISTRATOR, False),
        (a["org"], cid, UserRole.STAFF_USER, True),
        (a["org"], a["clinics"][1], UserRole.CLINIC_ADMINISTRATOR, True),
        (b["org"], b["clinics"][0], UserRole.CLINIC_ADMINISTRATOR, True)
    ):
        uid = _db_user(_tag() + "@example.org", role.value, org_id=org, clinic_id=clinic_id)
        users.append(uid)
        with SessionLocal.begin() as db:
            db.get(User, uid).phone = "+12025550123"
            db.add(UserNotificationPreferences(user_id=uid, notify_sms=enabled, notify_email=enabled,
                                               notify_desktop=enabled, notify_copay=False, reminder_interval="24h"))
    with SessionLocal() as db:
        db.add(SettingsModel(org_id=a["org"], clinic_id=cid, notify_sms=True, notify_email=True, notify_desktop=True))
        db.flush()
        clinic_delivery.queue_staff_alert(db, db.get(ClinicModel, cid), "QA-alert")
        db.commit()
        rows = db.query(ClinicDelivery).filter_by(clinic_id=cid, source_id="QA-alert").all()
        assert {(r.user_id, r.channel) for r in rows} == {(users[0], c) for c in ("email", "sms", "desktop")}
        email = next(r for r in rows if r.channel == "email")
        clinic_delivery.dispatch(db, email.id)
        clinic_delivery.dispatch(db, email.id)
        assert emails == [clinic_delivery.STAFF_MESSAGE]
        db.get(UserNotificationPreferences, users[0]).notify_sms = False
        db.commit()
        sms = next(r for r in rows if r.channel == "sms")
        clinic_delivery.dispatch(db, sms.id)
        assert sms.status == "BLOCKED" and calls == []
