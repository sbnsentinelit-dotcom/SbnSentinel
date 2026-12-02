"""MS-002 primary assignments, admin separation, auditable denials and clinic messaging."""
from uuid import uuid4

from app.db.database import SessionLocal
from app.models.audit import AuditLogModel
from app.models.authorization import UserRoleAssignment
from app.models.clinic_message import ClinicMessage
from app.models.user import UserRole
from test_ms001_foundation import API, _db_user, _h, _tag, client, platform, two_orgs  # noqa: F401


def member(org, clinic, role):
    email = f"matrix-{_tag()}@sentinel-test.com"
    uid = _db_user(email, role, org_id=org, clinic_id=clinic)
    return uid, _h(email)


def grants(headers):
    response = client.get(API + "/auth/permissions", headers=headers)
    assert response.status_code == 200
    return set(response.json()["permissions"])


def test_matrix_and_denial_visibility(two_orgs, platform):  # noqa: F811
    a, b = two_orgs["A"], two_orgs["B"]
    clinic = a["clinics"][0]
    uid, staff = member(a["org"], clinic, UserRole.STAFF_USER.value)
    _, clinic_admin = member(a["org"], clinic, UserRole.CLINIC_MANAGER.value)
    _, auditor = member(a["org"], None, UserRole.READ_ONLY_AUDITOR.value)
    _, ops = member(a["org"], clinic, UserRole.OPERATIONS_MANAGER.value)
    create, execute = "actions.create_operational_action", "actions.execute_operational_action"
    assert {create, execute} & grants(a["h"]) == {create}
    assert {create, execute} & grants(clinic_admin) == {execute}
    assert not {create, execute} & grants(ops)
    assert not {create, execute} & grants(platform)
    assert not {create, execute} & (grants(staff) | grants(auditor))
    assert "encounters.delete_encounter" not in set.union(grants(platform), grants(a["h"]), grants(clinic_admin))
    assert "patient_flow.post_room" not in grants(staff)
    assert "patient_flow.post_visit_status" in grants(staff)
    assert "audit.get_audit_logs" in grants(auditor)
    evidence = client.get(API + "/patient-flow/providers", params={"clinic_id": clinic}, headers=auditor)
    assert evidence.status_code == 200 and evidence.json() == {"provider_count": 0}
    assert client.get(API + "/patient-flow/providers", params={"clinic_id": b["clinics"][0]}, headers=auditor).status_code == 404
    assert "insurance.get_patient_insurance_details" not in grants(auditor)
    assert client.get(API + "/audit/", headers=staff).status_code == 403
    assert client.get(API + "/clinics/" + b["clinics"][0], headers=staff).status_code == 404
    rows = client.get(API + "/audit/", params={"action": "PERMISSION_DENIED"}, headers=auditor).json()
    assert any(r["detail"].startswith("audit.get_audit_logs") for r in rows)
    assert any(r["detail"].startswith("clinics.get_clinic") for r in rows)
    assert all(r["org_id"] == a["org"] for r in rows)
    with SessionLocal() as db:
        db.get(UserRoleAssignment, uid).active = False
        db.commit()
    assert not grants(staff)
    assert client.get(API + "/clinics/", headers=staff).status_code == 403


def test_direct_messages_and_announcements(two_orgs, platform):  # noqa: F811
    a, b = two_orgs["A"], two_orgs["B"]
    first, second = a["clinics"]
    sender, staff = member(a["org"], first, UserRole.STAFF_USER.value)
    peer, peer_headers = member(a["org"], first, UserRole.PRACTICE_MANAGER.value)
    _, observer = member(a["org"], first, UserRole.OPERATIONS_MANAGER.value)
    _, admin = member(a["org"], first, UserRole.CLINIC_MANAGER.value)
    _, other = member(a["org"], second, UserRole.CLINIC_MANAGER.value)
    root = API + "/pasme/chat"
    scope = {"clinic_id": first}

    def send(headers, route, text, request_id=None):
        return client.post(root + route, params=scope, headers=headers,
                           json={"text": text, "request_id": request_id or str(uuid4())})

    def visible(headers):
        response = client.get(root + "/messages", headers=headers, params=scope)
        assert response.status_code == 200
        return {r["id"] for r in response.json()}
    key = str(uuid4())
    direct = send(staff, f"/direct/{peer}", "Private fixture", key)
    assert direct.status_code == 200, direct.text
    mid = direct.json()["id"]
    assert send(staff, f"/direct/{peer}", "Private fixture", key).json()["id"] == mid
    assert mid in visible(staff) and mid in visible(peer_headers)
    assert mid not in visible(observer) and mid not in visible(a["h"])
    assert send(staff, "/announcements", "Update").status_code == 403
    assert send(other, "/announcements", "Update").status_code == 404
    assert send(b["h"], "/announcements", "Update").status_code == 404
    assert send(platform, "/announcements", "Update").status_code == 403
    for headers in (admin, a["h"]):
        announcement = send(headers, "/announcements", "Clinic fixture")
        assert announcement.status_code == 200, announcement.text
        assert announcement.json()["id"] in visible(observer)
    with SessionLocal() as db:
        assert db.query(ClinicMessage).filter_by(sender_id=sender, request_id=key).count() == 1
        assert db.query(AuditLogModel).filter_by(action="PERMISSION_DENIED", org_id=a["org"]).count() > 0


def test_execution_checks_saved_clinic_before_executor(two_orgs, monkeypatch):  # noqa: F811
    from app.models.governance_storage import OperationalActionModel
    from app.services.operational_execution_engine import operational_execution_engine

    a = two_orgs["A"]
    target, sibling = a["clinics"]
    _, local = member(a["org"], target, UserRole.CLINIC_MANAGER.value)
    _, other = member(a["org"], sibling, UserRole.CLINIC_MANAGER.value)
    _, local_ops = member(a["org"], target, UserRole.OPERATIONS_MANAGER.value)
    _, other_ops = member(a["org"], sibling, UserRole.OPERATIONS_MANAGER.value)
    _, staff = member(a["org"], target, UserRole.STAFF_USER.value)
    action_id = "ACT-" + _tag()
    with SessionLocal() as db:
        db.add(OperationalActionModel(action_id=action_id, org_id=a["org"], clinic_id=target,
                                      target_reference=target, authorization_reference="fixture", journey_id=action_id))
        db.commit()
    executed = []

    def synthetic_executor(action_id):
        executed.append(action_id)
        return {"status": "SUCCESS"}

    monkeypatch.setattr(operational_execution_engine, "execute_action", synthetic_executor)
    route, payload = API + "/actions/execute", {"action_id": action_id}
    # The saved clinic is checked before the executor runs: another clinic's admin or manager never reaches it.
    assert client.post(route, json=payload, headers=staff).status_code == 403
    assert client.post(route, json=payload, headers=other).status_code == 404
    assert client.post(route, json=payload, headers=other_ops).status_code == 403
    assert executed == []
    for headers in (local_ops, a["h"]):
        assert client.post(route, json=payload, headers=headers).status_code == 403
    assert client.post(route, json=payload, headers=local).status_code == 200
    assert executed == [action_id]


def test_database_grant_revocation_and_missing_org_audit(two_orgs):  # noqa: F811
    from app.models.authorization import RolePermission
    role = UserRole.STAFF_USER.value
    a = two_orgs["A"]
    _, staff = member(a["org"], a["clinics"][0], role)
    code = "clinics.get_clinics"
    with SessionLocal() as db:
        grant = db.get(RolePermission, (role, code))
        assert grant is not None
        db.delete(grant)
        db.commit()
    try:
        assert code not in grants(staff)
        assert client.get(API + "/clinics/", headers=staff).status_code == 403
    finally:
        with SessionLocal() as db:
            db.add(RolePermission(role=role, permission=code))
            db.commit()
    email = f"missing-{_tag()}@sentinel-test.com"
    # Before r13, an already-unscoped member must receive a logged refusal. On a fully
    # migrated database the earlier boundary rejects creation of that invalid membership.
    from sqlalchemy.exc import IntegrityError
    try:
        _db_user(email, UserRole.ORGANIZATION_ADMINISTRATOR.value)
    except IntegrityError as error:
        assert "Tenant organization is required" in str(error.orig)
        from app.models.user import User
        with SessionLocal() as db:
            assert db.query(User).filter_by(email=email).first() is None
        return
    headers = _h(email)
    assert client.get(API + "/clinics/", headers=headers).status_code == 403
    with SessionLocal() as db:
        row = db.query(AuditLogModel).filter_by(user_system=email, action="PERMISSION_DENIED").one()
        assert row.org_id is None and "missing organization" in row.detail


def test_suspended_org_session_and_peer_admin_refusals(two_orgs):  # noqa: F811
    from app.models.organization import OrganizationModel
    a = two_orgs["A"]
    clinic = a["clinics"][0]
    _, admin = member(a["org"], clinic, UserRole.CLINIC_ADMINISTRATOR.value)
    peer_id, _ = member(a["org"], clinic, UserRole.CLINIC_ADMINISTRATOR.value)
    assert client.delete(API + f"/settings/team/{peer_id}", headers=admin).status_code == 403
    with SessionLocal() as db:
        db.get(OrganizationModel, a["org"]).status = "Suspended"
        db.commit()
    try:
        assert client.get(API + "/clinics/", headers=admin).status_code == 403
        with SessionLocal() as db:
            denial = db.query(AuditLogModel).filter_by(org_id=a["org"], action="PERMISSION_DENIED",
                                                       target_type="organization", target_id=a["org"]).one()
            assert "suspended organization" in denial.detail
    finally:
        with SessionLocal() as db:
            db.get(OrganizationModel, a["org"]).status = "Active"
            db.commit()


def test_empty_history_and_scoped_denial_counts(two_orgs):  # noqa: F811
    from app.models.encounter import EncounterModel
    own, other = two_orgs["A"], two_orgs["B"]
    clinic = own["clinics"][0]
    visit = "visit-" + _tag()
    with SessionLocal() as db:
        db.add(EncounterModel(
            id=visit, patient_id="synthetic", clinic_id=clinic, provider_id="test-doctor",
            date="2026-11-10", type="Consultation"))
        db.commit()

    def denials():
        with SessionLocal() as db:
            return db.query(AuditLogModel).filter_by(action="PERMISSION_DENIED", org_id=own["org"]).count()

    before = denials()
    empty = client.get(API + "/history/journeys/" + visit, headers=own["h"])
    assert empty.status_code == 404 and denials() == before
    denied = client.get(API + "/patient-flow", params={"clinic_id": other["clinics"][0]}, headers=own["h"])
    assert denied.status_code == 404 and denied.json() == empty.json() and denials() == before + 1


def test_retry_identifiers_are_independent_per_clinic(two_orgs):  # noqa: F811
    from app.models.encounter import EncounterModel
    from app.services.patient_flow_service import call_patient
    with SessionLocal() as db:
        receipts = []
        for entry in [two_orgs["A"], two_orgs["B"]]:
            for clinic in entry["clinics"]:
                visit = "visit-" + _tag()
                db.add(EncounterModel(
                    id=visit, patient_id="synthetic", clinic_id=clinic, provider_id="test-doctor",
                    date="2026-11-10", type="Consultation"))
                db.commit()
                first = call_patient(db, clinic, visit, "synthetic", "shared-within-fixture")
                assert call_patient(db, clinic, visit, "synthetic", "shared-within-fixture") == first
                receipts.append(first["action_id"])
        assert len(set(receipts)) == 4


def test_chat_cursor_resumes_authorized_pages_with_gaps(two_orgs):  # noqa: F811
    owner = two_orgs["A"]
    clinic = owner["clinics"][0]
    reader, headers = member(owner["org"], clinic, UserRole.STAFF_USER.value)
    writer, _ = member(owner["org"], clinic, UserRole.PRACTICE_MANAGER.value)
    other, _ = member(owner["org"], clinic, UserRole.OPERATIONS_MANAGER.value)
    url = API + "/pasme/chat/messages"
    params = {"clinic_id": clinic, "paged": True, "limit": 3}

    def read(**cursor):
        response = client.get(url, headers=headers, params={**params, **cursor})
        assert response.status_code == 200
        return response.json()

    def seed(start, stop):
        with SessionLocal() as db:
            for n in range(start, stop):
                for recipient in (other, reader):
                    db.add(ClinicMessage(org_id=owner["org"], clinic_id=clinic, sender_id=writer,
                                         recipient_id=recipient, request_id=str(uuid4()), body=str(n)))
            db.commit()

    seed(0, 5)
    initial = read()
    assert [r["text"] for r in initial["messages"]] == ["2", "3", "4"] and initial["has_more"]
    seed(5, 13)
    cursor = initial["next_after"]
    seen = initial["messages"].copy()
    while True:
        page = read(after=cursor)
        seen.extend(page["messages"])
        cursor = page["next_after"]
        if not page["has_more"]:
            break
    assert read(after=cursor)["messages"] == []
    older = read(before=initial["next_before"])
    rows = older["messages"] + seen
    assert [r["text"] for r in rows] == list(map(str, range(13)))
    assert [r["id"] for r in rows] == sorted({r["id"] for r in rows})
    assert not older["has_more"]


def test_flow_projection_survives_individual_grant_change(two_orgs):  # noqa: F811
    from app.models.authorization import RolePermission
    tenant = two_orgs["A"]
    clinic = tenant["clinics"][0]
    role = UserRole.STAFF_USER.value
    _, staff = member(tenant["org"], clinic, role)
    _, auditor = member(tenant["org"], None, UserRole.READ_ONLY_AUDITOR.value)
    path = API + "/patient-flow"

    def snapshot(headers):
        response = client.get(path, headers=headers, params={"clinic_id": clinic})
        assert response.status_code == 200
        return response.json()

    summary = snapshot(auditor)
    assert summary["projection"] == "audit_summary"
    assert set(summary) == {"projection", "clinic_id", "period", "as_of", "today", "total", "actions"}
    assert snapshot(staff)["projection"] == "queue"
    edit = "patient_flow.post_visit_status"
    assert edit in grants(staff)
    with SessionLocal() as db:
        db.delete(db.get(RolePermission, (role, edit)))
        db.commit()
    try:
        assert edit not in grants(staff)
        queue = snapshot(staff)
        assert queue["projection"] == "queue" and isinstance(queue["queue"], list)
    finally:
        with SessionLocal() as db:
            db.add(RolePermission(role=role, permission=edit))
            db.commit()


def test_clinic_inbox_tracks_only_seen_incoming_messages_after_rollout(two_orgs):  # noqa: F811
    from app.models.clinic_message import ClinicMessageRead

    a = two_orgs["A"]
    clinic, sibling = a["clinics"]
    sender, sender_headers = member(a["org"], clinic, UserRole.STAFF_USER.value)
    reader, headers = member(a["org"], clinic, UserRole.PRACTICE_MANAGER.value)
    _, observer = member(a["org"], clinic, UserRole.OPERATIONS_MANAGER.value)
    root = API + "/pasme/chat"
    scope = {"clinic_id": clinic}

    def send(actor, route):
        result = client.post(root + route, params=scope, headers=actor,
                             json={"text": "Synthetic clinic note", "request_id": str(uuid4())})
        assert result.status_code == 200
        return result.json()["id"]

    def inbox(actor):
        result = client.get(root + "/inbox", params=scope, headers=actor)
        assert result.status_code == 200
        return result.json()

    def mark(ids, peer):
        return client.post(root + "/read", params=scope, headers=headers, json={"message_ids": ids, "peer_id": peer})

    legacy = send(sender_headers, f"/direct/{reader}")
    with SessionLocal() as db:
        db.get(ClinicMessage, legacy).track_reads = False
        db.commit()
    one = send(sender_headers, f"/direct/{reader}")
    two = send(sender_headers, f"/direct/{reader}")
    announcement = send(a["h"], "/announcements")
    outgoing = send(headers, f"/direct/{sender}")
    for _ in range(2):
        preview = inbox(headers)
        assert preview["unread_count"] == 3
        assert {r["id"] for r in preview["items"]} == {one, two, legacy, announcement}
    assert {r["id"] for r in inbox(observer)["items"]} == {announcement}
    page = client.get(root + "/messages", params={**scope, "peer_id": sender, "paged": True}, headers=headers).json()
    assert {row["id"] for row in page["messages"] if row["unread"]} == {one, two}
    assert outgoing in {row["id"] for row in page["messages"]}
    assert mark([one, announcement], sender).status_code == 404
    assert inbox(headers)["unread_count"] == 3
    for _ in range(2):
        assert mark([one, legacy], sender).status_code == 200
    assert inbox(headers)["unread_count"] == 2
    assert mark([announcement], None).status_code == 200
    assert inbox(headers)["unread_count"] == 1
    assert inbox(observer)["unread_count"] == 1
    assert client.get(root + "/inbox", params={"clinic_id": sibling}, headers=headers).status_code == 404
    with SessionLocal() as db:
        assert db.query(ClinicMessageRead).filter_by(user_id=reader).count() == 2
        before = db.query(AuditLogModel).filter_by(org_id=a["org"], action="PERMISSION_DENIED").count()
    assert mark([999999991], sender).status_code == 404
    with SessionLocal() as db:
        assert db.query(AuditLogModel).filter_by(org_id=a["org"], action="PERMISSION_DENIED").count() == before


def test_approved_grant_matrix_signals_and_organization_profile(two_orgs, platform):  # noqa: F811
    """The workbook restricts signals; MS-003 allows daily profile edits in the owner's organization."""
    from datetime import datetime
    from app.models.signal import SignalModel
    a, b = two_orgs["A"], two_orgs["B"]
    own, sibling = a["clinics"]
    _, ops = member(a["org"], own, UserRole.OPERATIONS_MANAGER.value)
    _, auditor = member(a["org"], None, UserRole.READ_ONLY_AUDITOR.value)
    ids = {}
    with SessionLocal() as db:
        for clinic in (own, sibling):
            ids[clinic] = "SIG-MATRIX-" + _tag()
            db.add(SignalModel(id=ids[clinic], org_id=a["org"], clinic_id=clinic, source="Test", type="Claim",
                               message="Matrix fixture", timestamp=datetime.utcnow(), risk_level="High"))
        db.commit()
    for headers in (ops, auditor):
        assert not {"signals.get_historical_signals", "signals.get_signal_summary", "signals.websocket_endpoint",
                    "signals.acknowledge_signal", "signals.dismiss_signal"} & grants(headers)
        assert client.get(API + "/signals", headers=headers).status_code == 403
        assert client.get(API + "/signals/summary", headers=headers).status_code == 403
        for action in ("acknowledge", "dismiss"):
            assert client.post(f"{API}/signals/{ids[own]}/{action}", headers=headers).status_code == 403
    assert "severity.get_checks" not in grants(ops)
    assert "severity.get_checks" in grants(auditor)
    route = API + "/organizations/"
    renamed = client.patch(route + a["org"], headers=a["h"], json={"name": "Matrix Org " + _tag(), "time_zone": "Asia/Dubai"})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["time_zone"] == "Asia/Dubai"
    assert client.patch(route + b["org"], headers=a["h"], json={"name": "Not mine " + _tag()}).status_code == 404
    assert client.post(route + a["org"] + "/suspend", headers=a["h"], json={"reason": "fixture"}).status_code == 403
    assert client.patch(route + a["org"], headers=auditor, json={"name": "Auditor " + _tag()}).status_code == 403
