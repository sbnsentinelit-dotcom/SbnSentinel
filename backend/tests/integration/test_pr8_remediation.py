"""
PR #8 MS-001 remediation audit (commit c48511b6): one test per "Accept when" line.

A1  one encounter scope for list, revenue, export and summary (2 organizations x 2 clinics)
A2  reading never extends a session; only recorded user activity does
A3  logout ends both live sockets; a token without a server session is refused
A4  a password reset in the same second as the next sign-in leaves the new session working
A5  pending, inactive and Unicode credentials; required confirmation fields
A6  "Sync Live Data" only runs a verified connection and records every run
A7  verified / failed / unavailable / stale come from server-side provider checks
A8  a hand-typed encounter is not an import
A9  clinic ownership is reconciled from evidence (r2 upgrade on a populated fixture)
A10 historical audit scope is never taken from today's membership
plus: one settings row per scope under concurrent first opens, atomic one-time links, and no
inbox for a removed role.
"""
import importlib.util
import os
import re
import threading
import time
import uuid
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from starlette.websockets import WebSocketDisconnect

import app.api.v1.endpoints.auth as auth_endpoints
import app.api.v1.endpoints.reality_connectors as reality
from app.core.config import settings as app_settings
from app.core.security import create_access_token, get_password_hash
from app.db.database import SessionLocal
from app.main import app
from app.models.audit import AuditLogModel
from app.models.connector import ConnectorModel
from app.models.encounter import EncounterModel
from app.models.identity import UserSessionModel
from app.models.integration_evidence import ConnectorProbeModel, ConnectorSyncRunModel, DataImportModel
from app.models.otp import OTPModel
from app.models.settings import SettingsModel
from app.models.user import User, UserRole

client = TestClient(app)
API = "/api/v1"
PW = "Sentinel2026pass"
OUTBOX = []
ORIGIN = app_settings.ALLOWED_WS_ORIGINS[0]


@pytest.fixture(autouse=True)
def mailbox(monkeypatch):
    OUTBOX.clear()

    def fake_send(to_email, subject, body, is_html=False):
        OUTBOX.append({"to": to_email, "subject": subject, "body": body})
        return True
    import app.core.email as email_mod
    import app.api.v1.endpoints.settings as settings_mod
    monkeypatch.setattr(email_mod, "send_email", fake_send)
    monkeypatch.setattr(settings_mod, "send_email", fake_send)
    yield


def _tag():
    return uuid.uuid4().hex[:8]


def _db_user(email, role, org_id=None, clinic_id=None, active=True, password=PW):
    db = SessionLocal()
    try:
        u = User(email=email, full_name=email.split("@")[0], role=role, org_id=org_id, clinic_id=clinic_id,
                 is_active=active, hashed_password=get_password_hash(password) if password else "")
        db.add(u)
        db.commit()
        return u.id
    finally:
        db.close()


def _login(email, password=PW):
    auth_endpoints._ip_rate_limits.clear()
    return client.post(f"{API}/auth/login", json={"email": email, "password": password})


def _token(email, password=PW):
    r = _login(email, password)
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def _h(email, password=PW):
    return {"Authorization": f"Bearer {_token(email, password)}"}


def _audit(action, **where):
    db = SessionLocal()
    try:
        q = db.query(AuditLogModel).filter(AuditLogModel.action == action)
        for k, v in where.items():
            q = q.filter(getattr(AuditLogModel, k) == v)
        return q.all()
    finally:
        db.close()


def _current_session(h):
    sessions = client.get(f"{API}/auth/sessions", headers=h).json()
    return next(s for s in sessions["sessions"] if s["current"])["id"], sessions["idle_timeout_minutes"]


def _session_row(sid):
    db = SessionLocal()
    try:
        return db.query(UserSessionModel).filter(UserSessionModel.id == sid).first()
    finally:
        db.close()


def _age_session(sid, minutes):
    db = SessionLocal()
    try:
        row = db.query(UserSessionModel).filter(UserSessionModel.id == sid).first()
        row.last_seen_at = datetime.utcnow() - timedelta(minutes=minutes)
        db.commit()
        return row.last_seen_at
    finally:
        db.close()


@pytest.fixture
def platform():
    email = f"platform-{_tag()}@sentinel-test.com"
    _db_user(email, UserRole.SYSTEM_ADMINISTRATOR.value)
    return _h(email)


@pytest.fixture
def two_orgs(platform):
    out = {}
    for key in ("A", "B"):
        t = _tag()
        org = client.post(f"{API}/organizations", headers=platform, json={"name": f"PR8 Org {key} {t}"})
        assert org.status_code == 201, org.text
        org_id = org.json()["id"]
        admin = f"pr8admin{key.lower()}-{t}@sentinel-test.com"
        _db_user(admin, UserRole.ORGANIZATION_ADMINISTRATOR.value, org_id=org_id)
        h = _h(admin)
        clinics = []
        for n in (1, 2):
            c = client.post(f"{API}/clinics/", headers=h, json={"name": f"PR8 Clinic {key}{n} {t}", "address": f"Street {n}"})
            assert c.status_code == 201, c.text
            clinics.append(c.json()["id"])
        out[key] = {"org": org_id, "admin": admin, "h": h, "clinics": clinics}
    return out


# ---------------------------------------------------------------- A1 encounter scope

def _add_encounters(clinic_amounts):
    """{clinic_id: [amount, ...]} as paid encounters dated today."""
    from app.services.revenue_overview import clinic_today
    today = clinic_today().isoformat()
    db = SessionLocal()
    try:
        for clinic_id, amounts in clinic_amounts.items():
            for amount in amounts:
                db.add(EncounterModel(id=f"PR8-{_tag()}", patient_id=f"P-{_tag()}", provider_id="DR-PR8",
                                      clinic_id=clinic_id, date=today, type="Consultation", status="Completed",
                                      billing_status="Paid", billing_amount=amount))
        db.commit()
    finally:
        db.close()


def _totals(h, clinic_id=None):
    params = {"period": "week"}
    if clinic_id:
        params["clinic_id"] = clinic_id
    lst = client.get(f"{API}/encounters", headers=h, params={**params, "page": 1, "page_size": 5})
    rev = client.get(f"{API}/encounters/revenue-overview", headers=h, params=params)
    exp = client.get(f"{API}/encounters/export", headers=h, params=params)
    summ = client.get(f"{API}/encounters/summary-stats", headers=h, params={"clinic_id": clinic_id} if clinic_id else {})
    for r in (lst, rev, exp, summ):
        assert r.status_code == 200, r.text
    export_rows = [line for line in exp.text.splitlines()[1:] if line.strip()]
    return {"list": int(lst.headers["X-Total-Count"]), "revenue_claims": rev.json()["total_claims"],
            "revenue_charges": rev.json()["cards"]["charges"]["value"], "export": len(export_rows),
            "summary": summ.json()["total_encounters"]}


def test_a1_every_encounter_view_uses_one_scope(two_orgs, platform):
    a, b = two_orgs["A"], two_orgs["B"]
    _add_encounters({a["clinics"][0]: [100.0, 50.0], a["clinics"][1]: [25.0],
                     b["clinics"][0]: [999.0, 999.0, 999.0], b["clinics"][1]: [1.0]})
    whole = _totals(a["h"])
    assert whole == {"list": 3, "revenue_claims": 3, "revenue_charges": 175.0, "export": 3, "summary": 3}
    one = _totals(a["h"], a["clinics"][1])
    assert one == {"list": 1, "revenue_claims": 1, "revenue_charges": 25.0, "export": 1, "summary": 1}
    # a clinic of another organization is not found, in every view
    for path in ("encounters", "encounters/revenue-overview", "encounters/export", "encounters/summary-stats"):
        assert client.get(f"{API}/{path}", headers=a["h"], params={"clinic_id": b["clinics"][0]}).status_code == 404
    # MS-002 restricts financial reads to an explicitly selected tenant and exports to tenant admins.
    assert client.get(f"{API}/encounters/revenue-overview", headers=platform).status_code == 400
    selected = client.get(f"{API}/encounters/revenue-overview", headers=platform, params={"org_id": a["org"]})
    assert selected.json()["total_claims"] == 3
    assert client.get(f"{API}/encounters/export", headers=platform, params={"org_id": a["org"]}).status_code == 403
    assert client.get(f"{API}/encounters/summary-stats", headers=platform).status_code == 400
    assert client.get(f"{API}/encounters/summary-stats", headers=platform,
                      params={"clinic_id": a["clinics"][0]}).json()["total_encounters"] == 2
    assert _totals(b["h"]) == {"list": 4, "revenue_claims": 4, "revenue_charges": 2998.0, "export": 4, "summary": 4}
    for role in (UserRole.CLINIC_ADMINISTRATOR, UserRole.STAFF_USER, UserRole.OPERATIONS_MANAGER,
                 UserRole.PRACTICE_MANAGER, UserRole.READ_ONLY_AUDITOR):
        email = f"pr8role-{_tag()}@sentinel-test.com"
        _db_user(email, role.value, org_id=a["org"], clinic_id=a["clinics"][0])
        headers = _h(email)
        if role in (UserRole.CLINIC_ADMINISTRATOR, UserRole.PRACTICE_MANAGER):
            # MS-002 grant matrix (2026-12-02): the Practice Manager reads and exports its own clinic's revenue.
            assert _totals(headers) == {"list": 2, "revenue_claims": 2, "revenue_charges": 150.0, "export": 2, "summary": 2}
        elif role == UserRole.READ_ONLY_AUDITOR:
            # Organization-wide read, no export.
            assert client.get(f"{API}/encounters/revenue-overview", headers=headers).json()["total_claims"] == 3
            assert client.get(f"{API}/encounters/export", headers=headers).status_code == 403
        else:
            for path in ("encounters/revenue-overview", "encounters/export"):
                assert client.get(f"{API}/{path}", headers=headers).status_code == 403
        if role != UserRole.CLINIC_ADMINISTRATOR:
            expected = 3 if role == UserRole.READ_ONLY_AUDITOR else 2
            assert client.get(f"{API}/encounters/summary-stats", headers=headers).json()["total_encounters"] == expected
            rows = client.get(f"{API}/encounters", headers=headers, params={"page": 1})
            if role == UserRole.READ_ONLY_AUDITOR:
                assert rows.status_code == 403
            else:
                assert int(rows.headers["X-Total-Count"]) == expected
        if role != UserRole.READ_ONLY_AUDITOR:
            assert client.get(f"{API}/encounters/summary-stats", headers=headers,
                              params={"clinic_id": a["clinics"][1]}).status_code == 404
    empty = client.post(f"{API}/organizations", headers=platform, json={"name": "Empty " + _tag()}).json()["id"]
    email = f"pr8empty-{_tag()}@sentinel-test.com"
    _db_user(email, UserRole.ORGANIZATION_ADMINISTRATOR.value, org_id=empty)
    assert set(_totals(_h(email)).values()) == {0}


def test_a1_create_update_and_journey_stay_in_scope(two_orgs):
    a, b = two_orgs["A"], two_orgs["B"]
    body = {"id": f"PR8-{_tag()}", "patient_name": "Test Patient", "provider_name": "Dr Test",
            "clinic_id": b["clinics"][0], "date": datetime.utcnow().date().isoformat(), "type": "Consultation"}
    assert client.post(f"{API}/encounters", headers=a["h"], json=body).status_code == 404
    _add_encounters({b["clinics"][0]: [10.0]})
    db = SessionLocal()
    try:
        enc_id = db.query(EncounterModel.id).filter(EncounterModel.clinic_id == b["clinics"][0]).first()[0]
    finally:
        db.close()
    assert client.get(f"{API}/encounters/{enc_id}/journey", headers=a["h"]).status_code == 404
    assert client.put(f"{API}/encounters/{enc_id}", headers=a["h"], json={"diagnosis": "Changed"}).status_code == 404
    assert client.delete(f"{API}/encounters/{enc_id}", headers=a["h"]).status_code == 403
    assert client.get(f"{API}/encounters/{enc_id}/journey", headers=b["h"]).status_code == 200


# ---------------------------------------------------------------- A2 activity, not polling

def test_a2_polling_never_extends_a_session_and_activity_does(two_orgs):
    h = two_orgs["A"]["h"]
    sid, idle = _current_session(h)
    aged = _age_session(sid, 2)
    for path in ("auth/me", "notifications", "encounters/summary-stats", "auth/sessions"):
        assert client.get(f"{API}/{path}", headers=h).status_code == 200
    assert _session_row(sid).last_seen_at == aged          # reads left the timestamp where it was
    r = client.post(f"{API}/auth/activity", headers=h)
    assert r.status_code == 200 and r.json()["recorded"] is True and r.json()["idle_timeout_minutes"] == idle
    moved = _session_row(sid).last_seen_at
    assert moved > aged + timedelta(minutes=1)
    # a second report within a minute writes nothing
    again = client.post(f"{API}/auth/activity", headers=h).json()
    assert again["recorded"] is False and _session_row(sid).last_seen_at == moved


def test_a2_an_unattended_screen_that_keeps_polling_still_times_out(two_orgs):
    a = two_orgs["A"]
    sid, idle = _current_session(a["h"])
    _age_session(sid, idle - 1)
    assert client.get(f"{API}/notifications", headers=a["h"]).status_code == 200   # a poll inside the limit
    _age_session(sid, idle + 1)
    r = client.get(f"{API}/notifications", headers=a["h"])
    assert r.status_code == 401 and "idle_timeout" in r.json()["detail"]
    row = _session_row(sid)
    assert row.ended_at is not None and row.end_reason == "idle_timeout"
    assert client.post(f"{API}/auth/activity", headers=a["h"]).status_code == 401   # too late to revive
    assert _audit("SECURITY:SESSION_IDLE_TIMEOUT", user_system=a["admin"])


# ---------------------------------------------------------------- A3 sockets and legacy tokens

def test_a3_logout_closes_the_signal_stream(two_orgs, monkeypatch):
    import app.api.v1.endpoints.signals as signals
    monkeypatch.setattr(signals, "STREAM_RECHECK_SECONDS", 0.2)
    token = _token(two_orgs["A"]["admin"])
    with client.websocket_connect(f"{API}/signals/ws?token={token}", headers={"origin": ORIGIN}) as ws:
        assert client.post(f"{API}/auth/logout", headers={"Authorization": f"Bearer {token}"}).status_code == 200
        with pytest.raises(WebSocketDisconnect) as closed:
            while True:
                ws.receive_text()
        assert closed.value.code == 1008


def test_a3_an_ended_session_cannot_join_or_stay_in_chat(two_orgs):
    a = two_orgs["A"]
    token = _token(a["admin"])
    room = f"clinic_{a['clinics'][0]}"
    with client.websocket_connect(f"{API}/pasme/chat/ws/{room}?token={token}", headers={"origin": ORIGIN}) as ws:
        sent = client.post(f"{API}/pasme/chat/announcements", headers=a["h"], params={"clinic_id": a["clinics"][0]},
                           json={"text": "hello", "request_id": str(uuid.uuid4())})
        assert sent.status_code == 200
        assert ws.receive_json()["event"] == "messages_changed"
        assert client.post(f"{API}/auth/logout", headers={"Authorization": f"Bearer {token}"}).status_code == 200
        time.sleep(1.1)                                    # past the chat's one-message-a-second limit
        ws.send_json({"text": "after logout"})
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
        assert closed.value.code == 1008
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"{API}/pasme/chat/ws/{room}?token={token}", headers={"origin": ORIGIN}) as ws:
            ws.receive_json()


def test_a3_a_token_without_a_server_session_is_refused_everywhere(two_orgs):
    a = two_orgs["A"]
    db = SessionLocal()
    try:
        uid = db.query(User.id).filter(User.email == a["admin"]).first()[0]
    finally:
        db.close()
    legacy = create_access_token({"sub": a["admin"], "uid": uid})
    r = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {legacy}"})
    assert r.status_code == 401 and "reauthenticate" in r.json()["detail"]
    for url in (f"{API}/signals/ws?token={legacy}", f"{API}/pasme/chat/ws/clinic_{a['clinics'][0]}?token={legacy}"):
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(url, headers={"origin": ORIGIN}) as ws:
                ws.receive_text()


# ---------------------------------------------------------------- A4 same-second reset

def _reset_link(email):
    auth_endpoints._ip_rate_limits.clear()
    assert client.post(f"{API}/auth/forgot-password", json={"email": email}).status_code == 200
    for mail in reversed(OUTBOX):
        m = re.search(r"reset_token=([A-Za-z0-9_\-]+)", mail["body"])
        if m:
            return m.group(1)
    raise AssertionError("no reset link")


def test_a4_a_sign_in_in_the_same_second_as_the_reset_keeps_working(two_orgs, monkeypatch):
    from app.core import passwords, security
    from app.services import session_service
    frozen = datetime.utcnow().replace(microsecond=500000)

    class FrozenClock(datetime):
        @classmethod
        def utcnow(cls):
            return frozen

    for module in (auth_endpoints, passwords, security, session_service):
        monkeypatch.setattr(module, "datetime", FrozenClock)
    a = two_orgs["A"]
    email = f"pr8reset-{_tag()}@sentinel-test.com"
    _db_user(email, UserRole.STAFF_USER.value, org_id=a["org"], clinic_id=a["clinics"][0])
    old = _h(email)
    token = _reset_link(email)
    auth_endpoints._ip_rate_limits.clear()
    reset = {"token": token, "new_password": "Changed2026x", "confirm_password": "Changed2026x"}
    assert client.post(f"{API}/auth/reset-password", json=reset).status_code == 200
    fresh = _h(email, "Changed2026x")                      # same second as the reset
    assert client.get(f"{API}/auth/me", headers=fresh).status_code == 200
    assert client.get(f"{API}/auth/me", headers=old).status_code == 401
    assert client.get(f"{API}/auth/me", headers=fresh).status_code == 200


# ---------------------------------------------------------------- A5 credentials

def test_a5_pending_and_inactive_accounts_get_the_generic_answer(two_orgs):
    a = two_orgs["A"]
    pending = f"pr8pending-{_tag()}@sentinel-test.com"
    _db_user(pending, UserRole.STAFF_USER.value, org_id=a["org"], clinic_id=a["clinics"][0], password=None)
    inactive = f"pr8inactive-{_tag()}@sentinel-test.com"
    _db_user(inactive, UserRole.STAFF_USER.value, org_id=a["org"], clinic_id=a["clinics"][0], active=False)
    attempts = ((pending, PW), (pending, ""), (inactive, PW), (f"nobody-{_tag()}@sentinel-test.com", PW))
    answers = {_login(e, p).json()["detail"] for e, p in attempts}
    assert answers == {"Incorrect email or password"}
    assert _audit("SECURITY:FAILED_LOGIN_PENDING_ACTIVATION", user_system=pending)
    assert _audit("SECURITY:FAILED_LOGIN_INACTIVE", user_system=inactive)


def test_a5_unicode_passwords_and_required_confirmation(two_orgs):
    a = two_orgs["A"]
    email = f"pr8uni-{_tag()}@sentinel-test.com"
    _db_user(email, UserRole.STAFF_USER.value, org_id=a["org"], clinic_id=a["clinics"][0])
    token = _reset_link(email)
    auth_endpoints._ip_rate_limits.clear()
    missing = client.post(f"{API}/auth/reset-password", json={"token": token, "new_password": "Pässwört2026"})
    assert missing.status_code == 422                       # confirmation is required, not optional
    mismatch = client.post(f"{API}/auth/reset-password",
                           json={"token": token, "new_password": "Pässwört2026", "confirm_password": "Passwort2026"})
    assert mismatch.status_code == 400                      # a Unicode mismatch is a clean 400, not a 500
    ok = client.post(f"{API}/auth/reset-password",
                     json={"token": token, "new_password": "Pässwört2026", "confirm_password": "Pässwört2026"})
    assert ok.status_code == 200, ok.text
    assert _login(email, "Pässwört2026").status_code == 200
    assert _login(email, "Pässwört2026 ").status_code == 400


def test_a5_signup_does_not_reveal_existing_accounts(two_orgs):
    auth_endpoints._ip_rate_limits.clear()
    existing = client.post(f"{API}/auth/register/initiate", json={"email": two_orgs["A"]["admin"], "password": PW, "full_name": "Someone"})
    auth_endpoints._ip_rate_limits.clear()
    fresh = {"email": f"pr8new-{_tag()}@sentinel-test.com", "password": PW, "full_name": "Someone"}
    new = client.post(f"{API}/auth/register/initiate", json=fresh)
    assert existing.status_code == new.status_code == 200
    assert existing.json() == new.json()


# ---------------------------------------------------------------- A6 / A7 connections and syncs

def _connector(clinic_id, status="Configured"):
    cid = f"{clinic_id}:pr8_{_tag()}"
    db = SessionLocal()
    try:
        db.add(ConnectorModel(id=cid, name="Gateway", type="Clearinghouse", status=status, clinic_id=clinic_id,
                              config={"endpoint": "https://example.org"}))
        db.commit()
    finally:
        db.close()
    return cid


def _probe(cid, outcome, age=timedelta(0)):
    db = SessionLocal()
    try:
        db.add(ConnectorProbeModel(connector_id=cid, outcome=outcome, probed_at=datetime.utcnow() - age,
                                   detail=None if outcome == "verified" else "fixture"))
        db.commit()
    finally:
        db.close()


def test_a7_every_connection_state_comes_from_a_provider_check(two_orgs, monkeypatch):
    a = two_orgs["A"]
    clinic = a["clinics"][0]

    def state(cid):
        return next(c for c in client.get(f"{API}/reality/health", headers=a["h"]).json() if c["id"] == cid)

    draft = _connector(clinic, "Draft")
    assert state(draft)["verification"] == "draft"
    overview = client.get(f"{API}/reality/sync-status", headers=a["h"], params={"clinic_id": clinic}).json()
    assert not overview["configured"]
    assert next(c for c in overview["connections"] if c["id"] == draft)["verification"] == "draft"
    registered = _connector(clinic)
    assert state(registered)["verification"] == "registered_unverified"
    for outcome, expected in (("unavailable", "registered_unverified"), ("failed", "failed"),
                              ("verified", "verified")):
        monkeypatch.setattr(reality, "run_probe", lambda c, o=outcome: (o, None if o == "verified" else "fixture"))
        r = client.post(f"{API}/reality/verify/{registered}", headers=a["h"])
        assert r.status_code == 200, r.text
        assert state(registered)["verification"] == expected
    stale = _connector(clinic)
    _probe(stale, "verified", age=timedelta(hours=25))
    assert state(stale)["verification"] == "stale"
    # the settings list agrees with the Integration Center
    rows = {i["id"]: i for i in client.get(f"{API}/settings/integrations", headers=a["h"]).json()}
    assert rows[registered]["connected"] is True and rows[stale]["connected"] is False
    assert rows[stale]["verification"] == "stale"


def test_a6_sync_live_data_needs_a_verified_connection_and_records_every_run(two_orgs, monkeypatch):
    a = two_orgs["A"]
    empty, clinic = a["clinics"]
    r = client.post(f"{API}/reality/sync-clinic", headers=a["h"], json={"clinic_id": empty})
    assert r.status_code == 409 and "No connection is configured" in r.json()["detail"]
    status = client.get(f"{API}/reality/sync-status", headers=a["h"], params={"clinic_id": empty}).json()
    assert status["configured"] is False and status["last_success"] is None
    cid = _connector(clinic)
    r = client.post(f"{API}/reality/sync-clinic", headers=a["h"], json={"clinic_id": clinic})
    assert r.status_code == 409 and "not verified" in r.json()["detail"]
    _probe(cid, "verified")

    async def ok(_id):
        return {"status": "Success", "processed": 7}

    async def broken(_id):
        return {"status": "Error", "error": "Provider timed out"}
    monkeypatch.setattr(reality.connector_manager, "sync_connector", ok)
    r = client.post(f"{API}/reality/sync-clinic", headers=a["h"], json={"clinic_id": clinic})
    assert r.status_code == 200, r.text
    first = r.json()["last_success"]
    assert first["imported_count"] == 7 and first["status"] == "succeeded"
    monkeypatch.setattr(reality.connector_manager, "sync_connector", broken)
    r = client.post(f"{API}/reality/sync-clinic", headers=a["h"], json={"clinic_id": clinic})
    assert r.status_code == 200
    body = r.json()
    assert body["last_run"]["status"] == "failed" and body["last_run"]["error"] == "Provider timed out"
    assert body["last_success"]["run_id"] == first["run_id"]       # a failure keeps the last success
    db = SessionLocal()
    try:
        runs = db.query(ConnectorSyncRunModel).filter(ConnectorSyncRunModel.clinic_id == clinic).all()
        imports = db.query(DataImportModel).filter(DataImportModel.clinic_id == clinic).all()
        assert sorted(r.status for r in runs) == ["failed", "succeeded"]
        assert len(imports) == 1 and imports[0].accepted_count == 7 and imports[0].run_id == first["run_id"]
    finally:
        db.close()
    assert _audit("CONNECTOR_SYNC_SUCCEEDED", clinic_id=clinic) and _audit("CONNECTOR_SYNC_FAILED", clinic_id=clinic)
    # another organization's clinic is out of reach
    assert client.post(f"{API}/reality/sync-clinic", headers=two_orgs["B"]["h"],
                       json={"clinic_id": clinic}).status_code in (403, 404)


# ---------------------------------------------------------------- A8 imports

def test_a8_a_hand_typed_encounter_is_not_an_import(two_orgs):
    a = two_orgs["A"]
    body = {"id": f"PR8-{_tag()}", "patient_name": "Typed Patient", "provider_name": "Dr Test",
            "clinic_id": a["clinics"][0], "date": datetime.utcnow().date().isoformat(), "type": "Consultation"}
    assert client.post(f"{API}/encounters", headers=a["h"], json=body).status_code == 201
    clinic = client.get(f"{API}/clinics/{a['clinics'][0]}", headers=a["h"]).json()
    workbook = next(s for s in clinic["data_sources"] if s["kind"] == "workbook")
    assert workbook["status"] == "Not configured" and workbook["records_count"] == 0 and workbook["imports"] == 0
    assert clinic["external_connectors"] == []


# ---------------------------------------------------------------- A9 / A10 the r2 upgrade

def _load_revision(name):
    here = os.path.dirname(__file__)
    path = os.path.abspath(os.path.join(here, f"../../alembic/versions/{name}.py"))
    spec = importlib.util.spec_from_file_location(name + "_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _populated_r1_database(engine):
    """A populated database as r1 left it, with every ownership case the audit names."""
    now = datetime.utcnow()
    with engine.begin() as c:
        for ddl in (
            "CREATE TABLE organizations (id VARCHAR PRIMARY KEY, name VARCHAR, status VARCHAR, time_zone VARCHAR, "
            "created_date DATETIME, updated_at DATETIME)",
            "CREATE TABLE clinics (id VARCHAR PRIMARY KEY, name VARCHAR, address VARCHAR, phone VARCHAR, "
            "status VARCHAR, org_id VARCHAR, created_at DATETIME, updated_at DATETIME)",
            "CREATE TABLE org_clinics (id VARCHAR PRIMARY KEY, organization_id VARCHAR, name VARCHAR, "
            "location VARCHAR, is_active BOOLEAN)",
            "CREATE TABLE users (id INTEGER PRIMARY KEY, email VARCHAR, org_id VARCHAR, clinic_id VARCHAR)",
            "CREATE TABLE signals (id VARCHAR PRIMARY KEY, org_id VARCHAR, clinic_id VARCHAR)",
            "CREATE TABLE audit_logs (id INTEGER PRIMARY KEY, action VARCHAR, user_system VARCHAR, org_id VARCHAR, "
            "clinic_id VARCHAR, target_type VARCHAR, target_id VARCHAR)",
            "CREATE TABLE settings (id INTEGER PRIMARY KEY, org_id VARCHAR, clinic_id VARCHAR, practice_name VARCHAR)",
        ):
            c.execute(text(ddl))
        for oid in ("ORG-1", "ORG-2"):
            c.execute(text("INSERT INTO organizations VALUES (:i, :i, 'Active', 'UTC', :n, :n)"), {"i": oid, "n": now})
        clinics = {
            "C-QUIET": None,         # mapped to ORG-1, no users or signals yet
            "C-STAFFED": None,       # no mapping; its users and signals all belong to ORG-2
            "C-CONFLICT": None,      # mapped to ORG-1, but its users belong to ORG-2
            "C-ORPHAN": None,        # nothing names an owner
            "C-SPLIT": None,         # no mapping; activity names two organizations
            "C-OWNED": "ORG-2",      # already owned, and the mapping agrees
        }
        for cid, owner in clinics.items():
            c.execute(text("INSERT INTO clinics VALUES (:c, :c, '', '', 'Active', :o, :n, :n)"),
                      {"c": cid, "o": owner, "n": now})
        for cid, oid in (("C-QUIET", "ORG-1"), ("C-CONFLICT", "ORG-1"), ("C-OLDONLY", "ORG-1"),
                         ("C-OWNED", "ORG-2"), ("C-NEWORG", "ORG-9")):
            c.execute(text("INSERT INTO org_clinics VALUES (:c, :o, :c, 'Old street', 1)"), {"c": cid, "o": oid})
        for i, (oid, cid) in enumerate((("ORG-2", "C-STAFFED"), ("ORG-2", "C-CONFLICT"), ("ORG-1", "C-SPLIT"),
                                        ("ORG-2", "C-SPLIT"))):
            c.execute(text("INSERT INTO users VALUES (:i, :e, :o, :c)"), {"i": i + 1, "e": f"u{i}@x", "o": oid, "c": cid})
        c.execute(text("INSERT INTO signals VALUES ('S-1', 'ORG-2', 'C-STAFFED')"))
        # audit: an MS-001 row (scope recorded with its subject) and an old row r1 had given today's account
        c.execute(text("INSERT INTO audit_logs VALUES (1, 'CLINIC_CREATED', 'a@x', 'ORG-1', 'C-QUIET', 'clinic', 'C-QUIET')"))
        c.execute(text("INSERT INTO audit_logs VALUES (2, 'LEGACY_EVENT', 'u1@x', 'ORG-2', 'C-CONFLICT', NULL, NULL)"))
        for i, (oid, cid) in enumerate((("ORG-1", None), ("ORG-1", None), ("ORG-1", "C-QUIET"), ("ORG-1", "C-QUIET"),
                                        (None, None))):
            c.execute(text("INSERT INTO settings VALUES (:i, :o, :c, :p)"), {"i": i + 1, "o": oid, "c": cid, "p": f"p{i}"})


def _upgrade_with_r2(engine):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    r2 = _load_revision("r2_ms001_ownership")
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            r2.upgrade()
    return r2


def test_a9_a10_the_upgrade_reconciles_ownership_from_evidence_only():
    engine = create_engine("sqlite:///:memory:")
    _populated_r1_database(engine)
    _upgrade_with_r2(engine)
    with engine.connect() as c:
        owner = dict(c.execute(text("SELECT id, org_id FROM clinics")).fetchall())
        review = {(r[0], r[1]) for r in c.execute(text(
            "SELECT subject_id, kind FROM ownership_review WHERE resolved_at IS NULL AND subject_type = 'clinic'"))}
        settings_review = {r[0] for r in c.execute(text(
            "SELECT subject_id FROM ownership_review WHERE subject_type = 'settings'"))}
        audit = {r[0]: (r[1], r[2], r[3]) for r in c.execute(text(
            "SELECT id, org_id, clinic_id, scope_source FROM audit_logs"))}
        settings_rows = c.execute(text("SELECT id, org_id, clinic_id FROM settings ORDER BY id")).fetchall()
        orgs = {r[0] for r in c.execute(text("SELECT id FROM organizations"))}
    assert owner["C-QUIET"] == "ORG-1"                     # a quiet clinic keeps its mapped owner
    assert owner["C-STAFFED"] == "ORG-2"                   # unambiguous activity
    assert owner["C-OLDONLY"] == "ORG-1"                   # known only to the old table: brought back
    assert owner["C-OWNED"] == "ORG-2"
    assert owner["C-NEWORG"] == "ORG-9" and "ORG-9" in orgs
    for cid in ("C-CONFLICT", "C-ORPHAN", "C-SPLIT"):      # never guessed
        assert owner[cid] is None
    assert review == {("C-CONFLICT", "conflict"), ("C-ORPHAN", "orphan"), ("C-SPLIT", "conflict")}
    assert audit[1] == ("ORG-1", "C-QUIET", "event")
    assert audit[2] == (None, None, "unresolved")          # today's membership is not history
    assert [tuple(r) for r in settings_rows] == [(1, "ORG-1", None), (3, "ORG-1", "C-QUIET"), (5, None, None)]
    assert settings_review == {"5"}                        # the unowned global row is listed, not assigned
    with pytest.raises(IntegrityError):
        with engine.begin() as c:
            c.execute(text("INSERT INTO settings (id, org_id, clinic_id) VALUES (9, 'ORG-1', NULL)"))


def test_a9_running_the_upgrade_twice_changes_nothing():
    engine = create_engine("sqlite:///:memory:")
    _populated_r1_database(engine)
    r2 = _upgrade_with_r2(engine)

    def snapshot():
        with engine.connect() as c:
            return (c.execute(text("SELECT id, org_id FROM clinics ORDER BY id")).fetchall(),
                    c.execute(text("SELECT subject_id, kind FROM ownership_review ORDER BY id")).fetchall(),
                    c.execute(text("SELECT id, org_id, clinic_id, scope_source FROM audit_logs ORDER BY id")).fetchall())
    before = snapshot()
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            r2.upgrade()
    assert snapshot() == before


def test_a10_the_platform_sees_unresolved_owners(platform, two_orgs):
    from app.models.integration_evidence import OwnershipReviewModel
    db = SessionLocal()
    try:
        subject = f"C-REVIEW-{_tag()}"
        db.add(OwnershipReviewModel(subject_type="clinic", subject_id=subject, kind="orphan", detail="fixture"))
        db.commit()
    finally:
        db.close()
    rows = client.get(f"{API}/organizations/ownership-review", headers=platform)
    assert rows.status_code == 200 and subject in {r["subject_id"] for r in rows.json()}
    assert client.get(f"{API}/organizations/ownership-review", headers=two_orgs["A"]["h"]).status_code == 403


def test_a10_new_audit_rows_record_their_scope_at_the_time(two_orgs):
    a = two_orgs["A"]
    rows = _audit("CLINIC_CREATED", org_id=a["org"])
    assert rows and all(r.scope_source == "event" for r in rows)


# ---------------------------------------------------------------- settings, links, inbox

def test_settings_first_open_from_many_requests_makes_one_row(two_orgs):
    a = two_orgs["A"]
    results = []

    def open_settings():
        results.append(client.get(f"{API}/settings", headers=a["h"]).status_code)
    threads = [threading.Thread(target=open_settings) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results == [200] * 6
    db = SessionLocal()
    try:
        rows = db.query(SettingsModel).filter(SettingsModel.org_id == a["org"], SettingsModel.clinic_id.is_(None)).all()
        assert len(rows) == 1
        db.add(SettingsModel(org_id=a["org"], clinic_id=None))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
    finally:
        db.close()


def test_a_one_time_link_is_consumed_once(two_orgs):
    from fastapi import HTTPException
    from app.core import passwords
    a = two_orgs["A"]
    email = f"pr8link-{_tag()}@sentinel-test.com"
    _db_user(email, UserRole.STAFF_USER.value, org_id=a["org"], clinic_id=a["clinics"][0])
    _reset_link(email)
    first, second = SessionLocal(), SessionLocal()
    try:
        row1 = first.query(OTPModel).filter(OTPModel.email == email, OTPModel.is_used == False).first()  # noqa: E712
        row2 = second.query(OTPModel).filter(OTPModel.id == row1.id).first()
        passwords.consume(first, row1)          # both requests read the link as unused ...
        first.commit()
        with pytest.raises(HTTPException) as refused:
            passwords.consume(second, row2)     # ... only one can use it
        assert refused.value.status_code == 400
    finally:
        first.close()
        second.close()


def test_a_removed_role_has_no_inbox_after_a_fresh_sign_in(two_orgs):
    a = two_orgs["A"]
    email = f"pr8unassigned-{_tag()}@sentinel-test.com"
    _db_user(email, UserRole.UNASSIGNED.value, org_id=a["org"])
    r = _login(email)
    if r.status_code == 200:
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        assert client.get(f"{API}/notifications", headers=h).status_code == 403
        assert client.post(f"{API}/notifications/read-all", headers=h).status_code == 403
    else:
        assert r.status_code in (400, 403)


def test_corrective_upgrade_preserves_event_scope_and_settings_values():
    engine = create_engine("sqlite:///:memory:")
    _populated_r1_database(engine)
    with engine.begin() as db:
        db.execute(text("UPDATE clinics SET org_id='ORG-2' WHERE id='C-CONFLICT'"))
        db.execute(text("INSERT INTO audit_logs VALUES (3,'SECURITY:PASSWORD_CHANGE_FAILED','former@x',"
                        "'ORG-1','C-QUIET',NULL,NULL)"))
    _upgrade_with_r2(engine)
    import json
    with engine.connect() as db:
        assert db.execute(text("SELECT org_id FROM clinics WHERE id='C-CONFLICT'")).scalar() is None
        assert tuple(db.execute(text("SELECT org_id, clinic_id, scope_source FROM audit_logs WHERE id=3")).one()) == (
            "ORG-1", "C-QUIET", "event")
        backups = db.execute(text("SELECT retained_id, original_values FROM settings_duplicate_archive "
                                  "ORDER BY original_id")).all()
        assert [(keep, json.loads(raw)["practice_name"]) for keep, raw in backups] == [(1, "p1"), (3, "p3")]


def test_polling_race_ends_and_audits_once(two_orgs):
    import concurrent.futures
    a = two_orgs["A"]
    sid, idle = _current_session(a["h"])
    _age_session(sid, idle + 1)
    barrier = threading.Barrier(4)

    def poll(_):
        barrier.wait(timeout=10)
        return client.get(f"{API}/notifications", headers=a["h"]).status_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(poll, range(4))) == [401] * 4
    assert len(_audit("SECURITY:SESSION_IDLE_TIMEOUT", target_id=sid)) == 1


def test_quiet_chat_closes_after_sign_out(two_orgs, monkeypatch):
    import app.api.v1.endpoints.pasme as chat
    monkeypatch.setattr(chat, "CHAT_RECHECK_SECONDS", 0.1)
    a = two_orgs["A"]
    token = _token(a["admin"])
    with client.websocket_connect(f"{API}/pasme/chat/ws/clinic_{a['clinics'][0]}?token={token}", headers={"origin": ORIGIN}) as ws:
        assert client.post(f"{API}/auth/logout", headers={"Authorization": f"Bearer {token}"}).status_code == 200
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
        assert closed.value.code == 1008


def test_preference_changes_belong_to_signed_in_user(two_orgs):
    a = two_orgs["A"]
    email = f"prefs-{_tag()}@example.org"
    _db_user(email, UserRole.STAFF_USER.value, org_id=a["org"], clinic_id=a["clinics"][0])
    h = _h(email)
    endpoint = f"{API}/notifications/preferences"
    original = client.get(endpoint, headers=a["h"]).json()
    changed = dict(original, notify_email=not original["notify_email"])
    assert client.put(endpoint, headers=h, json=changed).json() == changed
    assert client.get(endpoint, headers=h).json() == changed
    assert client.get(endpoint, headers=a["h"]).json() == original


def test_provider_probe_discovers_auth_and_records_scoped_proof(two_orgs, monkeypatch):
    import httpx
    import respx
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(app_settings, "JWT_PRIVATE_KEY", key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode())
    monkeypatch.setattr(app_settings, "PRACTICE_FUSION_ALLOWED_HOSTS", ["provider.example.org"])
    origin = "https://provider.example.org"
    a = two_orgs["A"]
    body = {"id": "pf-check", "name": "Partner connection", "type": "EHR", "vendor_id": "practice_fusion",
            "clinic_id": a["clinics"][1], "config": {"base_url": origin, "client_id": "approved-fixture"}}
    with respx.mock(assert_all_called=True) as routes:
        routes.get(origin + "/.well-known/smart-configuration").mock(
            return_value=httpx.Response(200, json={"token_endpoint": origin + "/token"}))
        routes.post(origin + "/token").mock(return_value=httpx.Response(200, json={
            "access_token": "fixture", "token_type": "Bearer", "expires_in": 300,
            "scope": "system/Patient.read system/Encounter.read system/Coverage.read"}))
        response = client.post(f"{API}/reality/connect", headers=a["h"], json=body)
        assert response.status_code == 201, response.text
        assert response.json()["verification"] == "verified", response.json()
        routes.get(origin + "/metadata").mock(return_value=httpx.Response(200, json={
            "resourceType": "CapabilityStatement", "rest": [{"mode": "server", "resource": [{
                "type": "Patient", "interaction": [{"code": "search-type"}]}]}]}))
        routes.get(origin + "/Patient").mock(return_value=httpx.Response(200, json={
            "resourceType": "Bundle", "type": "searchset", "entry": [
                {"resource": {"resourceType": "Patient", "id": "fixture-patient", "meta": {"versionId": "1"}}}]}))
        sync = client.post(f"{API}/reality/sync-clinic", headers=a["h"], json={"clinic_id": a["clinics"][1]})
        assert sync.status_code == 200, sync.text
        run = sync.json()["last_run"]
        assert (run["status"], run["imported_count"]) == ("succeeded", 1), run
        with SessionLocal() as db:
            imported = db.query(DataImportModel).filter_by(run_id=run["run_id"]).one()
            assert (imported.accepted_count, imported.clinic_id) == (1, a["clinics"][1])
            assert db.get(ConnectorModel, imported.connector_id).status == "Healthy"
    assert reality._imported_count({"status": "Success", "processed": 7}) == 7
    assert reality._imported_count({"status": "Success"}) is None


def test_two_record_workbook_is_idempotent_and_external_source_is_named(two_orgs):
    from app.services.dubai_seed_service import import_workbook_encounters
    a = two_orgs["A"]
    clinic = a["clinics"][1]
    rows = [{"encounter_id": _tag(), "patient_name": "Synthetic", "patient_ref": _tag(), "provider": "Fixture",
             "specialty": "General", "date": "2026-11-28", "billing_status": "Pending"} for _ in range(2)]
    with SessionLocal() as db:
        import_workbook_encounters(db, clinic, rows)
        import_workbook_encounters(db, clinic, rows)
    cid = _connector(clinic)
    view = client.get(f"{API}/clinics/{clinic}", headers=a["h"]).json()
    workbook = next(item for item in view["data_sources"] if item["kind"] == "workbook")
    assert (workbook["records_count"], workbook["imports"]) == (2, 1)
    assert any(item["id"] == cid and item["name"] == "Gateway" for item in view["external_connectors"])


def test_two_simultaneous_reset_requests_make_one_change(two_orgs):
    from concurrent.futures import ThreadPoolExecutor
    a = two_orgs["A"]
    email = f"reset-race-{_tag()}@example.org"
    _db_user(email, UserRole.STAFF_USER.value, org_id=a["org"], clinic_id=a["clinics"][0])
    token = _reset_link(email)
    barrier = threading.Barrier(2)

    def reset(password):
        barrier.wait(timeout=10)
        body = {"token": token, "new_password": password, "confirm_password": password}
        return client.post(f"{API}/auth/reset-password", json=body).status_code

    passwords = ["FirstChoice123", "SecondChoice123"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(reset, passwords))
    assert sorted(outcomes) == [200, 400]
    assert _login(email, passwords[outcomes.index(200)]).status_code == 200


def test_installed_r2_is_corrected_without_guessing_erased_history():
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    engine = create_engine("sqlite:///:memory:")
    _populated_r1_database(engine)
    _upgrade_with_r2(engine)
    with engine.begin() as db:
        db.execute(text("UPDATE clinics SET org_id='ORG-2' WHERE id='C-CONFLICT'"))
        db.execute(text("INSERT INTO audit_logs (id,action,user_system,scope_source) VALUES "
                        "(42,'SECURITY:PASSWORD_CHANGE_FAILED','former@x','unresolved')"))
        db.execute(text("INSERT INTO data_imports(id,clinic_id,source_kind,source_label,accepted_count,completed_at,recorded_by) "
                        "VALUES ('old','C-QUIET','workbook','Clinic billing workbook',3,:now,:label)"),
                   {"now": datetime.utcnow(), "label": "recorded from the workbook's encounter ids"})
        with Operations.context(MigrationContext.configure(db)):
            _load_revision("r3_ms001_closeout").upgrade()
        assert db.scalar(text("SELECT org_id FROM clinics WHERE id='C-CONFLICT'")) is None
        assert db.scalar(text("SELECT kind FROM ownership_review WHERE subject_type='audit_event' AND subject_id='42'")) == "missing_scope"
        assert db.scalar(text("SELECT org_id FROM audit_logs WHERE id=42")) is None
        assert db.scalar(text("SELECT source_kind FROM data_imports WHERE id='old'")) == "unverified"


# ================================================================ PR #8 re-audit (ad8c6f2)
# A10 the upgrade keeps scope the MS-001 writer recorded; ambiguous rows stay restricted with their value
# A2  activity timing follows the idle limit; an untouched screen learns its deadline
# A6  one "Sync Live Data" action is one operation with one total
# A8  two clinics may import the same local visit ids

def _c48511b_database(engine):
    """A database as c48511b left it: r1 copied the actor's scope onto an older row; afterwards the MS-001
    writer recorded a screen action, an inactive-account sign-in and a sign-in, each with its scope."""
    t0 = datetime(2026, 11, 28, 9, 0, 0)
    with engine.begin() as c:
        for ddl in (
            "CREATE TABLE organizations (id VARCHAR PRIMARY KEY, name VARCHAR, status VARCHAR, time_zone VARCHAR, "
            "created_date DATETIME, updated_at DATETIME, suspended_at DATETIME)",
            "CREATE TABLE clinics (id VARCHAR PRIMARY KEY, name VARCHAR, address VARCHAR, phone VARCHAR, "
            "status VARCHAR, org_id VARCHAR, created_at DATETIME, updated_at DATETIME, deactivated_at DATETIME)",
            "CREATE TABLE users (id INTEGER PRIMARY KEY, email VARCHAR, org_id VARCHAR, clinic_id VARCHAR)",
            "CREATE TABLE user_sessions (id VARCHAR PRIMARY KEY, user_id INTEGER, created_at DATETIME, "
            "last_seen_at DATETIME, expires_at DATETIME, ended_at DATETIME, end_reason VARCHAR)",
            "CREATE TABLE audit_logs (id VARCHAR PRIMARY KEY, timestamp DATETIME, user_system VARCHAR, action VARCHAR, "
            "module VARCHAR, correlation_id VARCHAR, org_id VARCHAR, clinic_id VARCHAR, target_type VARCHAR, "
            "target_id VARCHAR, detail VARCHAR)",
        ):
            c.execute(text(ddl))
        # pre-MS-001 organization (no updated_at); r1 gave the clinic its owner at t0
        c.execute(text("INSERT INTO organizations (id, name, status, time_zone, created_date) "
                       "VALUES ('ORG-QA', 'QA', 'Active', 'UTC', :d)"), {"d": t0 - timedelta(days=30)})
        c.execute(text("INSERT INTO clinics (id, name, status, org_id, updated_at) "
                       "VALUES ('CLINIC-QA', 'QA clinic', 'Active', 'ORG-QA', :t)"), {"t": t0})
        c.execute(text("INSERT INTO users VALUES (1, 'admin@qa', 'ORG-QA', 'CLINIC-QA'), (2, 'inactive@qa', 'ORG-QA', "
                       "'CLINIC-QA')"))
        c.execute(text("INSERT INTO user_sessions (id, user_id, created_at, last_seen_at, expires_at) "
                       "VALUES ('S1', 1, :t, :t, :t)"), {"t": t0 + timedelta(minutes=1)})
        rows = (
            ("legacy", t0 - timedelta(days=1), "admin@qa", "SECURITY:USER_LOGIN", None),   # copied by r1
            ("screen", t0 + timedelta(minutes=2), "admin@qa", "VIEWED_PATIENT_CHART", None),
            ("inactive", t0 + timedelta(minutes=3), "inactive@qa", "SECURITY:FAILED_LOGIN_INACTIVE", None),
            ("login", t0 + timedelta(minutes=1), "admin@qa", "SECURITY:USER_LOGIN", "session"),
        )
        for rid, at, who, action, target in rows:
            c.execute(text("INSERT INTO audit_logs (id, timestamp, user_system, action, module, org_id, clinic_id, "
                           "target_type) VALUES (:i, :t, :w, :a, 'Authentication', 'ORG-QA', 'CLINIC-QA', :tt)"),
                      {"i": rid, "t": at, "w": who, "a": action, "tt": target})


def _scopes(conn):
    return {r[0]: (r[1], r[2], r[3]) for r in conn.execute(text(
        "SELECT id, org_id, clinic_id, scope_source FROM audit_logs"))}


def test_reaudit_a10_the_upgrade_keeps_scope_the_ms001_writer_recorded(tmp_path):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    engine = create_engine(f"sqlite:///{(tmp_path / 'c48511b.db').as_posix()}")
    _c48511b_database(engine)
    r2 = _upgrade_with_r2(engine)
    with engine.connect() as c:
        scopes = _scopes(c)
        archive = c.execute(text("SELECT audit_id, org_id, clinic_id FROM audit_scope_archive")).fetchall()
        review = c.execute(text("SELECT subject_id, kind FROM ownership_review WHERE subject_type = 'audit_event'")).fetchall()
    for kept in ("screen", "inactive", "login"):                 # recorded with the event: kept
        assert scopes[kept] == ("ORG-QA", "CLINIC-QA", "event"), kept
    assert scopes["legacy"] == (None, None, "unresolved")        # copied by r1: withdrawn ...
    assert [tuple(r) for r in archive] == [("legacy", "ORG-QA", "CLINIC-QA")]   # ... but never lost
    assert [tuple(r) for r in review] == [("legacy", "ambiguous_scope")]
    with engine.begin() as conn:                                  # running it again changes nothing
        with Operations.context(MigrationContext.configure(conn)):
            r2.upgrade()
    with engine.connect() as c:
        assert _scopes(c) == scopes
        assert c.execute(text("SELECT COUNT(*) FROM ownership_review WHERE subject_type = 'audit_event'")).scalar() == 1
    with engine.begin() as conn:                                  # downgrade puts the original value back
        with Operations.context(MigrationContext.configure(conn)):
            r2.downgrade()
    with engine.connect() as c:
        assert tuple(c.execute(text("SELECT org_id, clinic_id FROM audit_logs WHERE id = 'legacy'")).one()) == (
            "ORG-QA", "CLINIC-QA")


def test_reaudit_a10_an_already_upgraded_database_is_listed_and_restored_from_its_backup(tmp_path):
    import shutil
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    backup_file, live_file = tmp_path / "pre_upgrade_backup.db", tmp_path / "live.db"
    backup = create_engine(f"sqlite:///{backup_file.as_posix()}")
    _c48511b_database(backup)
    backup.dispose()
    shutil.copy(backup_file, live_file)
    live = create_engine(f"sqlite:///{live_file.as_posix()}")
    # What the earlier r2 (ad8c6f2) did: only a named subject counted as event-time scope.
    with live.begin() as c:
        c.execute(text("ALTER TABLE audit_logs ADD COLUMN scope_source VARCHAR(16)"))
        c.execute(text("UPDATE audit_logs SET scope_source = 'event' WHERE target_type IS NOT NULL"))
        c.execute(text("UPDATE audit_logs SET org_id = NULL, clinic_id = NULL, scope_source = 'unresolved' "
                       "WHERE scope_source IS NULL"))
    _upgrade_with_r2(live)
    with live.begin() as c:
        with Operations.context(MigrationContext.configure(c)):
            _load_revision("r3_ms001_closeout").upgrade()
            _load_revision("r4_ms001_audit_recovery").upgrade()
    with live.connect() as c:
        listed = dict(c.execute(text("SELECT subject_id, kind FROM ownership_review WHERE subject_type = 'audit_event'")).all())
    assert listed == {"screen": "missing_scope", "inactive": "missing_scope"}   # the two real events
    spec = importlib.util.spec_from_file_location(
        "restore_audit_scope", os.path.join(os.path.dirname(__file__), "../../scripts/restore_audit_scope.py"))
    restore = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(restore)
    with backup.connect() as b, live.begin() as c:
        report = restore.plan(c, b)
        assert report["withdrawn_rows"] == 3
        assert report["counts"] == {"restored": 2, "restricted": 1, "unchanged": 0}
        outcome = {r["audit_id"]: r["outcome"] for r in report["rows"]}
        assert outcome == {"screen": "restored", "inactive": "restored", "legacy": "restricted"}
        restore.apply(c, report)
    with live.connect() as c:
        scopes = _scopes(c)
        assert scopes["screen"] == scopes["inactive"] == ("ORG-QA", "CLINIC-QA", "event")
        assert scopes["legacy"] == (None, None, "unresolved")
        assert tuple(c.execute(text("SELECT org_id, clinic_id FROM audit_scope_archive WHERE audit_id = 'legacy'")).one()) == (
            "ORG-QA", "CLINIC-QA")
        open_review = dict(c.execute(text("SELECT subject_id, kind FROM ownership_review WHERE subject_type = "
                                          "'audit_event' AND resolved_at IS NULL")).all())
        assert open_review == {"legacy": "ambiguous_scope"}       # restored rows' reviews are resolved
        assert c.execute(text("SELECT detail FROM audit_logs WHERE action = 'AUDIT_SCOPE_RESTORED'")).scalar() == (
            "restored 2, restricted 1, unchanged 0 of 3 withdrawn rows")
        assert restore.plan(c, backup.connect())["withdrawn_rows"] == 1   # only the ambiguous row is left


def test_reaudit_a2_activity_timing_follows_the_idle_limit(two_orgs, monkeypatch):
    monkeypatch.setattr(app_settings, "SESSION_IDLE_TIMEOUT_MINUTES", 1)
    a = two_orgs["A"]
    h = _h(a["admin"])
    sid, idle = _current_session(h)
    assert idle == 1
    policy = client.get(f"{API}/auth/session", headers=h).json()
    assert (policy["idle_timeout_seconds"], policy["heartbeat_seconds"]) == (60, 15)
    assert policy["idle_deadline_at"] and policy["server_time"]
    before = _session_row(sid).last_seen_at
    client.get(f"{API}/auth/session", headers=h)                    # reading never extends the session
    assert _session_row(sid).last_seen_at == before
    # A person typing: a report every heartbeat (15 s) is always recorded; seven of them cover more than the
    # one-minute limit and the session stays open.
    for _ in range(7):
        _age_session(sid, 16 / 60)
        r = client.post(f"{API}/auth/activity", headers=h)
        assert r.status_code == 200 and r.json()["recorded"] is True, r.text
        assert r.json()["heartbeat_seconds"] == 15
    _age_session(sid, 5 / 60)                                       # an early duplicate is not written
    assert client.post(f"{API}/auth/activity", headers=h).json()["recorded"] is False
    # Nobody touches the screen: past the limit the next request ends it, once, with the reason.
    _age_session(sid, 61 / 60)
    r = client.get(f"{API}/auth/session", headers=h)
    assert r.status_code == 401 and "idle_timeout" in r.json()["detail"]
    assert len(_audit("SECURITY:SESSION_IDLE_TIMEOUT", target_id=sid)) == 1
    monkeypatch.setattr(app_settings, "SESSION_IDLE_TIMEOUT_MINUTES", 2)
    assert client.get(f"{API}/auth/session", headers=_h(a["admin"])).json()["heartbeat_seconds"] == 30


def test_reaudit_a6_one_action_with_two_connectors_has_one_total(two_orgs, monkeypatch):
    from app.models.integration_evidence import ClinicSyncOperationModel
    a = two_orgs["A"]
    clinic = a["clinics"][0]
    first, second = _connector(clinic), _connector(clinic)
    _probe(first, "verified")
    _probe(second, "verified")
    counts = {first: 3, second: 5}

    async def provider(cid):
        if counts[cid] is None:
            return {"status": "Error", "error": "Provider timed out"}
        return {"status": "Success", "processed": counts[cid]}
    monkeypatch.setattr(reality.connector_manager, "sync_connector", provider)
    r = client.post(f"{API}/reality/sync-clinic", headers=a["h"], json={"clinic_id": clinic})
    assert r.status_code == 200, r.text
    op = r.json()["operation"]
    assert (op["status"], op["imported_total"], op["connections"]) == ("succeeded", 8, 2)
    run_ids = sorted(run["run_id"] for run in op["runs"])
    assert len(run_ids) == 2 and all(run["operation_id"] == op["operation_id"] for run in op["runs"])
    after = client.get(f"{API}/reality/sync-status", headers=a["h"], params={"clinic_id": clinic}).json()
    card = after["last_successful_operation"]                       # what the clinic card shows after refresh
    assert (card["operation_id"], card["imported_total"]) == (op["operation_id"], 8)
    assert sorted(run["run_id"] for run in card["runs"]) == run_ids
    # one provider fails: the action is partial, its total is what was imported, and the card says so
    counts[second] = None
    partial = client.post(f"{API}/reality/sync-clinic", headers=a["h"], json={"clinic_id": clinic}).json()["operation"]
    assert (partial["status"], partial["imported_total"], partial["failed"]) == ("partial", 3, 1)
    card = client.get(f"{API}/reality/sync-status", headers=a["h"], params={"clinic_id": clinic}).json()
    assert card["last_successful_operation"]["operation_id"] == partial["operation_id"]
    assert card["last_successful_operation"]["imported_total"] == 3
    # every provider fails: the card keeps the last action that imported records
    counts[first] = None
    failed = client.post(f"{API}/reality/sync-clinic", headers=a["h"], json={"clinic_id": clinic}).json()
    assert failed["operation"]["status"] == "failed" and failed["operation"]["imported_total"] == 0
    assert failed["last_successful_operation"]["operation_id"] == partial["operation_id"]
    assert _audit("CLINIC_SYNC_SUCCEEDED", clinic_id=clinic) and _audit("CLINIC_SYNC_PARTIAL", clinic_id=clinic)
    # overlapping actions: while one runs for the clinic a second is refused; a stalled one stops blocking
    counts[first], counts[second] = 3, 5
    with SessionLocal() as db:
        running = ClinicSyncOperationModel(clinic_id=clinic, status="running", started_at=datetime.utcnow())
        db.add(running)
        db.commit()
        running_id = running.id
        with pytest.raises(IntegrityError):
            db.add(ClinicSyncOperationModel(clinic_id=clinic, status="running", started_at=datetime.utcnow()))
            db.commit()
        db.rollback()
    r = client.post(f"{API}/reality/sync-clinic", headers=a["h"], json={"clinic_id": clinic})
    assert r.status_code == 409 and "already running" in r.json()["detail"]
    with SessionLocal() as db:
        db.get(ClinicSyncOperationModel, running_id).started_at = datetime.utcnow() - timedelta(minutes=20)
        db.commit()
    r = client.post(f"{API}/reality/sync-clinic", headers=a["h"], json={"clinic_id": clinic})
    assert r.status_code == 200 and r.json()["operation"]["imported_total"] == 8
    with SessionLocal() as db:
        assert db.get(ClinicSyncOperationModel, running_id).status == "failed"
        ops = db.query(ClinicSyncOperationModel).filter_by(clinic_id=clinic).all()
        runs = db.query(ConnectorSyncRunModel).filter(ConnectorSyncRunModel.clinic_id == clinic).all()
        # every run belongs to exactly one action, and each action's total is its own runs' sum
        for o in ops:
            mine = [x for x in runs if x.operation_id == o.id]
            assert o.imported_total == sum(x.imported_count or 0 for x in mine if x.status == "succeeded")


def test_reaudit_a8_two_clinics_import_the_same_local_visit_ids(two_orgs):
    from app.models.integration_evidence import OwnershipReviewModel
    from app.services.dubai_seed_service import import_workbook
    a = two_orgs["A"]
    clinic_a, clinic_b = a["clinics"]
    local = [f"V-{_tag()}", f"V-{_tag()}"]

    def rows(amount=120.0):
        return [{"encounter_id": lid, "patient_name": "Synthetic", "patient_ref": f"P-{lid}", "provider": "Fixture",
                 "specialty": "General", "date": "2026-11-28", "billing_status": "Pending",
                 "billed_amount": amount} for lid in local]
    with SessionLocal() as db:
        first_a = import_workbook(db, clinic_a, rows())
        first_b = import_workbook(db, clinic_b, rows())
        assert (first_a["accepted"], first_b["accepted"]) == (2, 2)
        assert first_b["renamed"] == {lid: f"{clinic_b}-{lid}" for lid in local}
        again_a, again_b = import_workbook(db, clinic_a, rows()), import_workbook(db, clinic_b, rows())
        assert (again_a["accepted"], again_a["repeats"], again_b["accepted"], again_b["repeats"]) == (0, 2, 0, 2)
        for clinic in (clinic_a, clinic_b):
            stored = db.query(EncounterModel).filter(EncounterModel.clinic_id == clinic,
                                                     EncounterModel.source_id.in_(local)).all()
            assert sorted(e.source_id for e in stored) == sorted(local) and len(stored) == 2
        # a changed source row is never written over the stored visit; it is listed for review
        changed = import_workbook(db, clinic_b, rows(amount=999.0))
        assert (changed["accepted"], changed["repeats"], sorted(changed["changed"])) == (0, 0, sorted(local))
        stored = db.query(EncounterModel).filter(EncounterModel.clinic_id == clinic_b).all()
        assert {e.billing_amount for e in stored if e.source_id in local} == {120.0}
        review = db.query(OwnershipReviewModel).filter_by(subject_type="encounter_source", kind="changed_row").all()
        assert {r.subject_id for r in review} >= {f"{clinic_b}:{lid}" for lid in local}
        assert import_workbook(db, clinic_b, rows(amount=999.0))["changed"]   # listed once, not twice
        assert db.query(OwnershipReviewModel).filter(OwnershipReviewModel.subject_id.in_(
            [f"{clinic_b}:{lid}" for lid in local])).count() == 2
    for clinic in (clinic_a, clinic_b):
        view = client.get(f"{API}/clinics/{clinic}", headers=a["h"]).json()
        workbook = next(item for item in view["data_sources"] if item["kind"] == "workbook")
        assert (workbook["records_count"], workbook["imports"]) == (2, 1), workbook


def test_reaudit_a8_a_typed_encounter_with_a_workbook_id_is_a_collision_for_review(two_orgs):
    from app.models.integration_evidence import OwnershipReviewModel
    from app.services.dubai_seed_service import import_workbook
    a = two_orgs["A"]
    clinic = a["clinics"][0]
    lid = f"V-{_tag()}"
    body = {"id": lid, "patient_name": "Typed Patient", "provider_name": "Dr Test", "clinic_id": clinic,
            "date": "2026-11-28", "type": "Consultation"}
    assert client.post(f"{API}/encounters", headers=a["h"], json=body).status_code == 201
    row = {"encounter_id": lid, "patient_name": "Synthetic", "patient_ref": "P1", "provider": "Fixture",
           "specialty": "General", "date": "2026-11-28", "billing_status": "Pending"}
    with SessionLocal() as db:
        result = import_workbook(db, clinic, [row])
        assert (result["accepted"], result["repeats"], result["collisions"]) == (0, 0, [lid])
        typed = db.get(EncounterModel, lid)
        assert typed.source_id is None and typed.patient_id == "Typed Patient"     # untouched, never overwritten
        review = db.query(OwnershipReviewModel).filter_by(subject_type="encounter_source",
                                                          subject_id=f"{clinic}:{lid}").one()
        assert review.kind == "collision"
        assert db.query(EncounterModel).filter(EncounterModel.clinic_id == clinic).count() == 1


def test_reaudit_a8_visits_stored_before_source_ids_are_recognised_not_copied(two_orgs):
    """A deployed database (no source ids, no import record): replaying the workbook recognises each stored
    visit by clinic, id and fixed fields, and creates nothing new."""
    from app.services.dubai_seed_service import import_workbook
    a = two_orgs["A"]
    clinic = a["clinics"][1]
    rows = [{"encounter_id": f"V-{_tag()}", "patient_name": "Synthetic", "patient_ref": f"P-{n}", "provider": "Fixture",
             "specialty": "General", "date": "2026-11-28", "billing_status": "Paid", "cpt_code": "99213",
             "billed_amount": 250.0} for n in range(3)]
    with SessionLocal() as db:
        for w in rows:
            db.add(EncounterModel(id=w["encounter_id"], patient_id=w["patient_name"], patient_ref=w["patient_ref"],
                                  provider_id=w["provider"], clinic_id=clinic, date=w["date"], type="General Consultation",
                                  cpt_code=w["cpt_code"], billing_amount=w["billed_amount"], billing_status="Paid"))
        db.commit()
        result = import_workbook(db, clinic, rows)
        assert (result["accepted"], result["repeats"], result["collisions"], result["changed"]) == (0, 3, [], [])
        assert [e["id"] for e in result["encounters_data"]] == [w["encounter_id"] for w in rows]
        stored = db.query(EncounterModel).filter(EncounterModel.clinic_id == clinic).all()
        assert len(stored) == 3 and {e.source_id for e in stored} == {w["encounter_id"] for w in rows}
        assert import_workbook(db, clinic, rows)["repeats"] == 3
        assert db.query(EncounterModel).filter(EncounterModel.clinic_id == clinic).count() == 3


# ---------------------------------------------------------------- remediation review (ad8c6f2) leftovers

def test_review_the_demo_seed_is_platform_only_and_counts_the_demo_clinic(two_orgs, platform, monkeypatch):
    """Review item 3: an organization administrator cannot write the demo dataset into the demo
    organization, and the answer counts the demo clinic only (not every tenant's encounters)."""
    import app.services.dubai_seed_service as seed_service
    from app.services.dubai_seed_service import DEMO_CLINIC_ID, DEMO_ORG_ID

    denied = client.post(f"{API}/encounters/seed-dubai", headers=two_orgs["A"]["h"])
    assert denied.status_code == 403, denied.text

    added = []

    def fake_seed(db):            # the real seed loads the full workbook; only the endpoint is under test
        for _ in range(2):
            added.append(f"DEMO-{_tag()}")
            db.add(EncounterModel(id=added[-1], patient_id=f"P-{_tag()}", provider_id="DR-DEMO",
                                  clinic_id=DEMO_CLINIC_ID, date="2026-11-28", type="Consultation"))
        db.commit()
    monkeypatch.setattr(seed_service, "seed_dubai_data", fake_seed)
    _add_encounters({two_orgs["A"]["clinics"][0]: [100.0, 200.0, 300.0]})

    r = client.post(f"{API}/encounters/seed-dubai", headers=platform)
    db = SessionLocal()
    try:
        demo = db.query(EncounterModel).filter(EncounterModel.clinic_id == DEMO_CLINIC_ID).count()
        everything = db.query(EncounterModel).count()
        # The fixture rows are typed-in encounters in the shared demo clinic: remove them so later tests
        # that count that clinic's imports see only real imports.
        db.query(EncounterModel).filter(EncounterModel.id.in_(added)).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()
    assert r.status_code == 200, r.text
    assert r.json()["encounters_count"] == demo and r.json()["clinic_id"] == DEMO_CLINIC_ID
    assert everything > demo
    rows = _audit("DEMO_DATASET_LOADED", clinic_id=DEMO_CLINIC_ID)
    assert rows and rows[-1].org_id == DEMO_ORG_ID


def test_review_pipeline_events_are_read_by_the_platform_only(two_orgs, platform):
    """Pipeline events carry no organization or clinic, so their list, trace and statistics would show
    every tenant's events: only the Platform Administrator reads them."""
    h = two_orgs["A"]["h"]
    for path in ("/pipeline/stats", "/pipeline/events", "/pipeline/events/any-event/trace"):
        r = client.get(f"{API}{path}", headers=h)
        assert r.status_code == 403, (path, r.text)
    from app.models.event import OperationalEventModel as EventModel
    r = client.get(f"{API}/pipeline/stats", headers=platform)
    assert r.status_code == 200, r.text
    db = SessionLocal()
    try:
        assert r.json()["total_events"] == db.query(EventModel).count()
    finally:
        db.close()
    assert client.get(f"{API}/pipeline/events", headers=platform, params={"clinic_id": two_orgs["A"]["clinics"][0]}).status_code == 200


def test_review_a_denied_role_check_closes_its_database_session(two_orgs, monkeypatch):
    """Review item 4: the permission-denied audit row is written with the request's own session, and
    every session the request opened is closed."""
    import app.db.database as database
    h = two_orgs["A"]["h"]                        # signed in before sessions are counted
    opened, closed = [], set()
    original = database.SessionLocal

    def counting_session():
        s = original()
        opened.append(s)
        real_close = s.close

        def close():
            closed.add(id(s))
            real_close()
        s.close = close
        return s
    monkeypatch.setattr(database, "SessionLocal", counting_session)
    before = len(_audit("PERMISSION_DENIED", user_system=two_orgs["A"]["admin"]))
    r = client.get(f"{API}/pipeline/stats", headers=h)
    assert r.status_code == 403, r.text
    monkeypatch.setattr(database, "SessionLocal", original)
    assert opened and all(id(s) in closed for s in opened), "a session opened by the request was left open"
    assert len(_audit("PERMISSION_DENIED", user_system=two_orgs["A"]["admin"])) == before + 1
