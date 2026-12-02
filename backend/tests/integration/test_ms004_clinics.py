"""MS-004 acceptance at the public API, using disposable organizations and clinics."""
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy import event
from app.db.database import SessionLocal
from app.models.audit import AuditLogModel
from app.models.clinic import ClinicModel
from app.models.user import UserRole
from app.services.patient_flow_policy import clinic_policy, local_midnight_utc
from test_ms001_foundation import API, _audit, _db_user, _h, _tag, client, clinic_profile, org_profile, mailbox, platform, two_orgs  # noqa: F401


def test_registration_fields_duplicates_and_filters(two_orgs):  # noqa: F811
    a, b = two_orgs["A"], two_orgs["B"]
    url = API + "/clinics/"
    profile = clinic_profile(a["org"], "Harbor   North", status="Draft", zip_code="00123")

    def create(data):
        return client.post(url, headers=a["h"], json=data)
    for field in profile:
        assert create({k: v for k, v in profile.items() if k != field}).status_code == 422, field
    for field, values in {"name": ["Ab", "N" * 101], "code": ["A" * 21, "A_B"], "email": ["invalid"],
                          "phone": ["123"], "time_zone": ["Mars/Base"], "status": ["Archived"]}.items():
        for value in values:
            assert create({**profile, field: value}).status_code == 422
    created = create(profile)
    assert created.status_code == 201, created.text
    row = created.json()
    assert row["status"] == "Draft" and row["zip_code"] == "00123"
    assert _audit("CLINIC_CREATED", clinic_id=row["id"])[0].correlation_id == created.headers["X-Correlation-ID"]
    assert create({**profile, "name": "harbor north", "code": "OTHER-" + _tag().upper()}).status_code == 409
    assert create({**profile, "name": "Different name"}).status_code == 409
    other = clinic_profile(b["org"], "Harbor North")
    assert client.post(url, headers=b["h"], json=other).status_code == 201
    for value, expected in ((profile["code"], 1), ("not-this-clinic", 0)):
        result = client.get(url, params={"search": value, "status": "Draft", "city": "Dubai", "limit": 1}, headers=a["h"])
        assert int(result.headers["X-Total-Count"]) == len(result.json()) == expected
    for field in ("org_id", "code"):
        assert client.patch(url + row["id"], headers=a["h"], json={field: other[field]}).status_code == 422
    edited = client.patch(url + row["id"], headers=a["h"], json={"phone": "+971 50 222 3333", "expected_version": 1})
    assert edited.status_code == 200 and edited.json()["version"] == 2
    audit = _audit("CLINIC_UPDATED", clinic_id=row["id"])[0]
    assert audit.correlation_id == edited.headers["X-Correlation-ID"] and "2223333" not in audit.detail
    assert client.patch(url + row["id"], headers=a["h"], json={"city": "QA", "expected_version": 1}).status_code == 409


def test_status_assignment_and_local_calendar(two_orgs, platform):  # noqa: F811
    a = two_orgs["A"]
    payload = clinic_profile(a["org"], "London QA", country="GB", time_zone="Europe/London", status="Draft")
    week = dict.fromkeys(("mon", "tue", "wed", "thu", "fri", "sat", "sun"))
    week["fri"] = {"start": "22:00", "end": "02:00"}
    payload["settings"] = {"hours": week, "cleaning_minutes": 17}
    url = API + "/clinics/"
    row = client.post(url, headers=a["h"], json=payload).json()
    cid = row["id"]
    auditor = "auditor-" + _tag() + "@example.org"
    _db_user(auditor, UserRole.READ_ONLY_AUDITOR.value, org_id=a["org"])
    assert client.get(url + cid, headers=_h(auditor)).status_code == 404

    def status(target, headers):
        return client.post(url + cid + "/status", headers=headers, json={"status": target})
    assert status("Active", a["h"]).status_code == 200
    email = "clinic-admin-" + _tag() + "@example.org"
    uid = _db_user(email, UserRole.STAFF_USER.value, org_id=a["org"], clinic_id=cid)
    assign = url + cid + "/administrators/" + str(uid)
    assert client.put(assign, headers=a["h"]).status_code == client.put(assign, headers=a["h"]).status_code == 200
    assert len(_audit("CLINIC_ADMINISTRATOR_ASSIGNED", clinic_id=cid)) == 1
    assert client.get(url + cid, headers=a["h"]).json()["administrators"][0]["id"] == uid
    flow = client.get(API + "/patient-flow", headers=a["h"], params={"clinic_id": cid}).json()
    assert flow["timezone"] == "Europe/London" and flow["policy"]["cleaning_minutes"] == 17
    with SessionLocal() as db:
        policy = clinic_policy(db, cid)
        assert policy.open_state(datetime(2026, 7, 3, 23, 30)) == "Open"
        assert policy.open_state(datetime(2026, 7, 4, 2)) == "Closed"
        spring = datetime(2026, 3, 29).date()
        assert (local_midnight_utc(spring.replace(day=30), policy) - local_midnight_utc(spring, policy)).total_seconds() == 23 * 3600
    assert status("Suspended", a["h"]).status_code == 403
    assert status("Suspended", platform).status_code == 200
    assert status("Active", platform).status_code == 409
    assert client.put(assign, headers=a["h"]).status_code == 409
    assert client.get(API + "/patient-flow", headers=a["h"], params={"clinic_id": cid}).status_code == 409
    assert status("Inactive", platform).status_code == 200
    assert status("Active", a["h"]).status_code == 200


def test_duplicate_create_and_audit_rollback(two_orgs):  # noqa: F811
    a = two_orgs["A"]
    url = API + "/clinics/"
    payload = clinic_profile(a["org"], "Concurrent " + _tag())

    def create():
        return client.post(url, headers=a["h"], json=payload)
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda _: create(), range(2)))
    assert sorted(r.status_code for r in responses) == [201, 409]
    cid = next(r.json()["id"] for r in responses if r.status_code == 201)
    assert len(_audit("CLINIC_CREATED", clinic_id=cid)) == 1

    def fail_audit(mapper, conn, row):
        if row.action == "CLINIC_CREATED":
            raise RuntimeError("synthetic audit failure")
    import pytest
    payload = clinic_profile(a["org"], "Rollback " + _tag())
    event.listen(AuditLogModel, "before_insert", fail_audit)
    try:
        with pytest.raises(RuntimeError, match="synthetic audit failure"):
            create()
    finally:
        event.remove(AuditLogModel, "before_insert", fail_audit)
    with SessionLocal() as db:
        assert db.query(ClinicModel).filter_by(code=payload["code"]).count() == 0


def test_registration_boundaries_and_pending_invitation(two_orgs, platform, mailbox):  # noqa: F811
    from test_ms001_foundation import _link_token
    from app.models.user import User
    a = two_orgs["A"]
    base = API + "/clinics/"
    for length, code_length in ((3, 20), (100, 12)):
        name = _tag()[:3] if length == 3 else "Q" * 92 + _tag()[:8].ljust(8, "X")
        payload = clinic_profile(a["org"], name, code=("Q" + _tag().upper()).ljust(code_length, "Z"))
        created = client.post(base, headers=a["h"], json=payload)
        assert created.status_code == 201, created.text
    missing_org = clinic_profile("missing-" + _tag(), "Missing organization")
    assert client.post(base, headers=platform, json=missing_org).status_code == 404
    cid = a["clinics"][0]
    invited = _tag() + "@example.org"
    assert client.post(API + "/settings/team/invite", headers=a["h"], json={
        "name": "QA Invite", "email": invited, "role": "Clinic Administrator", "clinic_id": cid
    }).status_code == 200
    token = _link_token("invite_token")
    assert client.post(base + cid + "/status", headers=a["h"], json={"status": "Inactive"}).status_code == 200
    response = client.post(API + "/auth/accept-invite", json={
        "token": token, "new_password": "QAWelcome2026", "confirm_password": "QAWelcome2026", "accept_terms": True})
    assert response.status_code == 409, response.text
    with SessionLocal() as db:
        assert db.query(User).filter_by(email=invited, is_active=True).count() == 0


def test_assignment_racing_deactivation_is_serialized(two_orgs):  # noqa: F811
    from threading import Barrier
    a = two_orgs["A"]
    cid = a["clinics"][0]
    uid = _db_user(_tag() + "@example.org", UserRole.STAFF_USER.value, org_id=a["org"], clinic_id=cid)
    base = API + "/clinics/" + cid
    barrier = Barrier(2)

    def assign():
        barrier.wait(10)
        return client.put(base + "/administrators/" + str(uid), headers=a["h"])

    def deactivate():
        barrier.wait(10)
        return client.post(base + "/status", headers=a["h"], json={"status": "Inactive"})

    with ThreadPoolExecutor(2) as pool:
        assignment, transition = pool.submit(assign), pool.submit(deactivate)
        assert transition.result().status_code == 200
        status = assignment.result().status_code
    assert status in (200, 409)
    assert client.put(base + "/administrators/" + str(uid), headers=a["h"]).status_code == 409
    events = _audit("CLINIC_ADMINISTRATOR_ASSIGNED", clinic_id=cid)
    assert len(events) == int(status == 200)
    if events:
        last = _audit("CLINIC_DEACTIVATED", clinic_id=cid)[0]
        assert events[0].timestamp <= last.timestamp
