"""First MS-003 registration increment, exercised through the mounted API."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from sqlalchemy import event
import pytest

from app.db.database import SessionLocal
from app.models.audit import AuditLogModel
from app.models.organization import OrganizationModel
from app.models.settings import SettingsModel
from app.models.user import User, UserRole
from test_ms001_foundation import API, _db_user, _h, _link_token, _login, _tag, client, mailbox, org_profile, platform  # noqa: F401


def test_duplicate_submissions_create_one_organization_settings_and_event(platform):  # noqa: F811
    name = f"North Harbor {_tag()}"
    ready = Barrier(2)

    def create(display):
        ready.wait(timeout=10)
        return client.post(API + "/organizations", headers=platform,
                           json=org_profile(display))

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(create, [name, "  " + name.upper().replace(" ", "   ") + "  "]))
    assert sorted(r.status_code for r in responses) == [201, 409]
    created = next(r.json() for r in responses if r.status_code == 201)
    with SessionLocal() as db:
        org = db.query(OrganizationModel).filter_by(name_key=name.casefold()).one()
        assert org.id == created["id"] and org.name == created["name"]
        settings = db.query(SettingsModel).filter_by(org_id=org.id, clinic_id=None).one()
        assert (settings.practice_name, settings.timezone, settings.language) == (org.name, "Asia/Dubai", "en")
        audit = db.query(AuditLogModel).filter_by(org_id=org.id, action="ORGANIZATION_CREATED").one()
        assert audit.correlation_id and audit.target_id == org.id


def test_rename_and_create_tenant_respect_existing_names(platform):  # noqa: F811
    url = API + "/organizations"
    name = f"Straße Clinic {_tag()}"
    reserved = client.post(url, headers=platform, json=org_profile(name)).json()["id"]
    assert client.post(f"{url}/{reserved}/suspend", headers=platform, json={}).status_code == 200
    old_name = f"Existing clinic {_tag()}"
    other = client.post(url, headers=platform, json=org_profile(old_name)).json()["id"]
    alias = name.upper().replace(" ", "  ")
    assert client.patch(f"{url}/{other}", headers=platform, json={"name": alias}).status_code == 409
    assert client.get(f"{url}/{other}", headers=platform).json()["name"] == old_name
    email = f"invite-{_tag()}@example.invalid"
    result = client.post(API + "/super-admin/users/invite", headers=platform,
                         json={"clinic_name": alias, "email": email})
    assert result.status_code == 422
    with SessionLocal() as db:
        assert db.query(User).filter_by(email=email).first() is None


def test_registration_name_length_and_display_spelling(platform):  # noqa: F811
    url = API + "/organizations"
    for size in (2, 101):
        assert client.post(url, headers=platform, json=org_profile("A" * size)).status_code == 422
    for name in ("HäK", "N" * 92 + _tag()):
        created = client.post(url, headers=platform, json=org_profile(name))
        assert created.status_code == 201 and created.json()["name"] == name
        edit = client.patch(f"{url}/{created.json()['id']}", headers=platform, json={"name": name.upper()})
        assert edit.status_code == 200 and edit.json()["name"] == name.upper()
        if len(name) == 3:
            release = client.patch(f"{url}/{created.json()['id']}", headers=platform,
                                   json={"name": f"Boundary clinic {_tag()}"})
            assert release.status_code == 200


def test_registration_rolls_back_if_audit_write_fails(platform):  # noqa: F811
    name = f"Audit rollback {_tag()}"

    def refuse_audit(mapper, conn, row):
        if row.action == "ORGANIZATION_CREATED":
            raise RuntimeError("Synthetic audit write failure")

    event.listen(AuditLogModel, "before_insert", refuse_audit)
    try:
        with pytest.raises(RuntimeError, match="Synthetic audit write failure"):
            client.post(API + "/organizations", headers=platform, json=org_profile(name))
    finally:
        event.remove(AuditLogModel, "before_insert", refuse_audit)
    with SessionLocal() as db:
        assert db.query(OrganizationModel).filter_by(name=name).count() == 0
        assert db.query(SettingsModel).filter_by(practice_name=name).count() == 0


def test_only_platform_can_see_draft_organization(platform):  # noqa: F811
    url = API + "/organizations"
    name = f"Draft clinic {_tag()}"
    created = client.post(url, headers=platform, json=org_profile(name, status="Draft"))
    assert created.status_code == 201 and created.json()["status"] == "Draft"
    org_id = created.json()["id"]
    assert org_id in {o["id"] for o in client.get(url, headers=platform, params={"status": "Draft"}).json()}
    owner = f"org-{_tag()}@example.org"
    active_org = client.post(url, headers=platform, json=org_profile(f"Open clinic {_tag()}")).json()["id"]
    _db_user(owner, UserRole.ORGANIZATION_ADMINISTRATOR.value, org_id=active_org)
    member = _h(owner)
    assert client.get(url, headers=member, params={"status": "Draft"}).json() == []
    assert client.get(f"{url}/{org_id}", headers=member).status_code == 404
    assert client.post(url, headers=platform, json=org_profile(name.upper())).status_code == 409
    invite = {"email": f"invite-{_tag()}@example.org", "org_id": org_id,
              "role": UserRole.ORGANIZATION_ADMINISTRATOR.value}
    for path in ("/settings/team/invite", "/super-admin/users/invite"):
        assert client.post(API + path, headers=platform, json=invite).status_code == 409
    assert client.get(f"{url}/{org_id}", headers=platform).json()["name"] == name


def test_draft_denies_member_sessions_and_pending_invitation(platform):  # noqa: F811
    url = API + "/organizations"
    org_id = client.post(url, headers=platform, json=org_profile(f"Membership clinic {_tag()}")).json()["id"]
    member_email = f"owner-{_tag()}@example.org"
    _db_user(member_email, UserRole.ORGANIZATION_ADMINISTRATOR.value, org_id=org_id)
    member = _h(member_email)
    invite = {"email": f"invited-{_tag()}@example.org", "org_id": org_id,
              "role": UserRole.ORGANIZATION_ADMINISTRATOR.value}
    assert client.post(API + "/super-admin/users/invite", headers=platform, json=invite).status_code == 200
    token = _link_token("invite_token")
    # Represent a legacy Draft with a pre-existing member session and invitation.
    with SessionLocal.begin() as db:
        db.get(OrganizationModel, org_id).status = "Draft"
    assert _login(member_email).status_code == 403
    assert client.get(API + "/auth/me", headers=member).status_code == 403
    assert client.get(f"{url}/{org_id}", headers=member).status_code == 403
    assert client.get(API + "/auth/invitation", params={"token": token}).status_code == 400
    accept = {"token": token, "new_password": "Welcome2026", "confirm_password": "Welcome2026", "accept_terms": True}
    assert client.post(API + "/auth/accept-invite", json=accept).status_code == 403
    with SessionLocal() as db:
        assert not db.query(User).filter_by(email=invite["email"]).one().is_active


def test_complete_profile_validation_and_immutable_code(platform):  # noqa: F811
    url = API + "/organizations"
    profile = org_profile("Profile " + _tag())
    for field in profile:
        response = client.post(url, headers=platform, json={k: v for k, v in profile.items() if k != field})
        assert response.status_code == 422, field
    invalid = {"contact_email": "invalid", "contact_phone": "555", "organization_code": "NO SPACES",
               "time_zone": "Europe/London", "country": "FR", "status": "Unknown"}
    for field, value in invalid.items():
        assert client.post(url, headers=platform, json={**profile, field: value}).status_code == 422
    profile["organization_code"] = "X" * 12 + _tag().upper()
    assert client.post(url, headers=platform, json={**profile, "organization_code": profile["organization_code"] + "X"}).status_code == 422
    created = client.post(url, headers=platform, json=profile)
    assert created.status_code == 201, created.text
    org_id = created.json()["id"]
    assert all(created.json()[field] == value for field, value in profile.items())
    assert client.post(url, headers=platform, json={**profile, "name": "Other " + _tag()}).status_code == 409
    assert client.patch(f"{url}/{org_id}", headers=platform, json={"organization_code": "DIFFERENT"}).status_code == 409
    result = client.get(url, headers=platform, params={"search": profile["organization_code"], "country": "AE", "sort": "-created"})
    assert [r["id"] for r in result.json()] == [org_id]
    details = client.get(f"{url}/{org_id}", headers=platform).json()
    assert details["administrators"] == [] and details["users"] == details["clinics"] == 0


def test_owner_edit_scoped_profile_and_refresh(platform):  # noqa: F811
    url = API + "/organizations"
    profile = org_profile("Owner profile " + _tag(), country="US", time_zone="America/New_York")
    org_id = client.post(url, headers=platform, json=profile).json()["id"]
    foreign = client.post(url, headers=platform, json=org_profile("Elsewhere " + _tag())).json()["id"]
    address = "owner-" + _tag() + "@example.org"
    _db_user(address, UserRole.ORGANIZATION_ADMINISTRATOR.value, org_id=org_id)
    owner = _h(address)
    edits = {"name": "New name " + _tag(), "contact_phone": "+12025550129", "time_zone": "America/Chicago",
             "display_name": "Day Surgery", "address": "123 Test Street", "contact_person": "Session two",
             "contact_email": "office@example.org"}
    assert client.patch(f"{url}/{foreign}", headers=owner, json=edits).status_code == 404
    for edit in ({"legal_name": "Other"}, {"country": "GB"}, {"organization_code": "NEW"}):
        assert client.patch(f"{url}/{org_id}", headers=owner, json=edit).status_code == 403
    assert client.patch(f"{url}/{org_id}", headers=owner, json=edits).status_code == 200
    fresh = client.get(f"{url}/{org_id}", headers=_h(address)).json()
    assert all(fresh[k] == v for k, v in edits.items())
    assert fresh["organization_code"] == profile["organization_code"] and fresh["administrators"][0]["email"] == address
    with SessionLocal() as db:
        settings = db.query(SettingsModel).filter_by(org_id=org_id, clinic_id=None).one()
        assert (settings.practice_name, settings.practice_phone, settings.timezone) == (
            edits["name"], edits["contact_phone"], edits["time_zone"])
        log = db.query(AuditLogModel).filter_by(org_id=org_id, action="ORGANIZATION_UPDATED").one()
        assert log.correlation_id and log.user_system == address and "contact_phone" in log.detail
        assert edits["contact_phone"] not in log.detail


def test_restore_requires_platform_reason_and_separate_activation(platform):  # noqa: F811
    url = API + "/organizations"
    org_id = client.post(url, headers=platform, json=org_profile("Restore QA " + _tag())).json()["id"]
    route = f"{url}/{org_id}"
    assert client.post(route + "/archive", headers=platform).status_code == 409
    assert client.post(route + "/suspend", headers=platform, json={}).status_code == 200
    assert client.post(route + "/archive", headers=platform).json()["status"] == "Archived"
    assert client.post(route + "/archive", headers=platform).status_code == 409
    assert client.post(route + "/activate", headers=platform).status_code == 409
    assert client.post(route + "/suspend", headers=platform, json={}).status_code == 409
    assert client.patch(route, headers=platform, json={"display_name": "Changed"}).status_code == 409
    assert client.post(route + "/restore", headers=platform, json={"reason": " "}).status_code == 422
    response = client.post(route + "/restore", headers=platform, json={"reason": "Verified contract renewal"})
    assert response.status_code == 200 and response.json()["status"] == "Suspended"
    assert client.post(route + "/restore", headers=platform, json={"reason": "Repeated click"}).status_code == 409
    with SessionLocal() as db:
        row = db.query(AuditLogModel).filter_by(org_id=org_id, action="ORGANIZATION_RESTORED").one()
        assert row.correlation_id and "Verified contract renewal" in row.detail
    assert client.post(route + "/activate", headers=platform).json()["status"] == "Active"


def test_archive_restricts_members_and_preferences_are_independent(platform):  # noqa: F811
    url = API + "/organizations"
    profile = org_profile("Review " + _tag())
    org = client.post(url, headers=platform, json=profile).json()["id"]
    other = client.post(url, headers=platform, json=org_profile("Other " + _tag())).json()["id"]
    route = f"{url}/{org}"
    users = {}
    for key, role in (("org", UserRole.ORGANIZATION_ADMINISTRATOR.value), ("review", UserRole.READ_ONLY_AUDITOR.value),
                      ("staff", UserRole.STAFF_USER.value)):
        users[key] = key + _tag() + "@example.org"
        _db_user(users[key], role, org_id=org)
    owner = _h(users["org"])
    current = client.get(route, headers=owner).json()["preferences"]
    change = {**current, "date_format": "DD/MM/YYYY", "time_format": "12h", "notify_email": True,
              "preferred_connector_types": ["CRM", "EHR System"]}
    assert client.put(route + "/preferences", headers=owner, json={**change, "previous": current}).json() == change
    assert client.get(route, headers=owner).json()["preferences"] == change
    assert client.get(f"{url}/{other}", headers=platform).json()["preferences"] == current
    assert client.put(f"{url}/{other}/preferences", headers=owner, json=change).status_code == 404
    assert client.put(route + "/preferences", headers=owner, json={**change, "time_format": "bad"}).status_code == 422
    assert client.post(route + "/suspend", headers=platform, json={}).status_code == 200
    assert client.get(route, headers=owner).status_code in (401, 403)
    assert client.post(route + "/archive", headers=platform).status_code == 200
    assert _login(users["staff"]).status_code == 403
    archive_sessions = []
    for role in ("org", "review"):
        h = _h(users[role])
        archive_sessions.append(h)
        permissions = client.get(API + "/auth/permissions", headers=h).json()
        assert permissions["archived_org_id"] == org
        assert set(permissions["permissions"]) == {"organizations.get_organization", "organizations.list_organizations",
                                                   "audit.get_audit_logs"}
        summary = client.get(route, headers=h).json()
        assert summary["status"] == "Archived" and "contact_email" not in summary and "users" not in summary
        assert client.get(url, headers=h).json() == [summary]
        assert client.get(f"{url}/{other}", headers=h).status_code == 404
        assert all(log["org_id"] == org for log in client.get(API + "/audit/", headers=h).json())
        assert client.get(API + "/clinics/", headers=h).status_code == 403
        assert client.patch(route, headers=h, json={"name": "Cannot change"}).status_code == 403
        assert client.put(route + "/preferences", headers=h, json=change).status_code == 403
    assert client.put(route + "/preferences", headers=platform, json=change).status_code == 409
    with SessionLocal() as db:
        for action in ("ORGANIZATION_ARCHIVED", "ORGANIZATION_PREFERENCES_UPDATED"):
            assert db.query(AuditLogModel).filter_by(org_id=org, action=action).one().correlation_id

    assert client.post(route + "/restore", headers=platform, json={"reason": "Review finished"}).status_code == 200
    assert client.post(route + "/activate", headers=platform).status_code == 200
    for archived_session in archive_sessions:
        assert client.get(route, headers=archived_session).status_code == 401


def test_overlapping_preference_edits_merge_or_report_a_conflict(platform):  # noqa: F811
    org = client.post(API + "/organizations", headers=platform, json=org_profile("Merge " + _tag())).json()["id"]
    route = f"{API}/organizations/{org}"
    original = client.get(route, headers=platform).json()["preferences"]

    def save(previous, **fields):
        return client.put(route + "/preferences", headers=platform, json={**previous, **fields, "previous": previous})

    assert client.put(route + "/preferences", headers=platform, json=original).status_code == 428
    assert save(original, date_format="DD/MM/YYYY").status_code == 200
    merged = save(original, time_format="12h").json()
    assert (merged["date_format"], merged["time_format"]) == ("DD/MM/YYYY", "12h")
    assert save(original, time_format="12h").json() == merged
    assert save(original, date_format="MM/DD/YYYY", notify_email=True).status_code == 409
    assert client.get(route, headers=platform).json()["preferences"] == merged
    with SessionLocal() as db:
        assert db.query(AuditLogModel).filter_by(org_id=org, action="ORGANIZATION_PREFERENCES_UPDATED").count() == 2


def test_shared_settings_validation_phone_and_request_audit(platform, mailbox):  # noqa: F811
    org = client.post(API + "/organizations", headers=platform, json=org_profile("Settings " + _tag())).json()["id"]
    route = f"{API}/organizations/{org}"
    email = _tag() + "@example.org"
    _db_user(email, UserRole.ORGANIZATION_ADMINISTRATOR.value, org_id=org)
    owner = _h(email)
    for invalid in ("ar", None):
        assert client.post(API + "/settings", headers=owner, json={"language": invalid}).status_code == 422
    assert client.get(route, headers=owner).json()["preferences"]["language"] == "en"
    phone = client.post(API + "/settings", headers=owner, json={"practice_phone": "+971 55-987 6543"})
    assert phone.status_code == 200 and phone.json()["practice_phone"] == "+971559876543"
    assert client.get(route, headers=owner).json()["contact_phone"] == "+971559876543"
    invite = client.post(API + "/super-admin/users/invite", headers=platform, json={
        "org_id": org, "email": "invite-" + _tag() + "@example.org", "role": UserRole.ORGANIZATION_ADMINISTRATOR.value})
    assert invite.status_code == 200
    with SessionLocal.begin() as db:
        assert phone.headers["x-correlation-id"] != invite.headers["x-correlation-id"]
        for action, response in (("ORGANIZATION_UPDATED", phone), ("SETTINGS_UPDATED", phone), ("USER_INVITED", invite)):
            event = db.query(AuditLogModel).filter_by(action=action, org_id=org).one()
            assert event.correlation_id == response.headers["x-correlation-id"]
        row = db.query(SettingsModel).filter_by(org_id=org, clinic_id=None).one()
        row.language = "ar"
        row.practice_phone = "+971 55 987 6543"
    legacy = client.get(route, headers=owner)
    assert legacy.status_code == 200 and legacy.json()["preferences"]["language"] == "ar"
    previous = legacy.json()["preferences"]
    assert client.put(route + "/preferences", headers=owner, json={**previous, "language": "en", "previous": previous}).status_code == 200
    repair = client.post(API + "/settings", headers=owner, json={"practice_phone": "+971 55 987 6543"})
    assert repair.json()["practice_phone"] == "+971559876543"


def test_archive_failure_rolls_back_status_and_audit(platform):  # noqa: F811
    org = client.post(API + "/organizations", headers=platform, json=org_profile("Atomic " + _tag(), status="Draft")).json()["id"]

    def reject(mapper, conn, row):
        if row.action == "ORGANIZATION_ARCHIVED":
            raise RuntimeError("Archive audit unavailable")
    event.listen(AuditLogModel, "before_insert", reject)
    try:
        with pytest.raises(RuntimeError, match="Archive audit unavailable"):
            client.post(f"{API}/organizations/{org}/archive", headers=platform)
    finally:
        event.remove(AuditLogModel, "before_insert", reject)
    with SessionLocal() as db:
        assert db.get(OrganizationModel, org).status == "Draft"
        assert not db.query(AuditLogModel).filter_by(org_id=org, action="ORGANIZATION_ARCHIVED").count()


def test_platform_rules_reader_available_alongside_directory(platform):  # noqa: F811
    from app.services.governance_registry import governance_registry
    expected = {(rule.rule_id, rule.version) for rule in governance_registry.list_rule_versions()}
    assert expected
    rules = client.get(API + "/pasme/rules", headers=platform)
    assert rules.status_code == 200
    assert {(row["rule_id"], row["version"]) for row in rules.json()} == expected
