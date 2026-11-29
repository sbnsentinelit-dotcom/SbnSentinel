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
    create, execute = "actions.create_operational_action", "actions.execute_operational_action"
    assert {create, execute} & grants(a["h"]) == {create}
    assert {create, execute} & grants(clinic_admin) == {execute}
    assert not {create, execute} & grants(platform)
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
    assert client.post(route, json=payload, headers=a["h"]).status_code == 403
    assert client.post(route, json=payload, headers=other).status_code == 404
    assert executed == []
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
    _db_user(email, UserRole.ORGANIZATION_ADMINISTRATOR.value)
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
