from app.core.authorization_errors import AuthorizationRefusal
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional, Union
from app.api.permissions import PermissionRouter
from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session
from app.db.database import get_db
from app.models.settings import SettingsModel
from app.models.user import User, UserRole, ROLE_LABELS, canonical_role
from app.api.finance_access import refuse
from app.api.deps import get_current_user, RoleChecker
from app.schemas.settings import SettingsUpdate, SettingsResponse
from app.schemas.organization import OrganizationPreferences
from app.core.email import send_email
from app.core.config import settings as app_config
from app.core import passwords
from app.core.access import (OPERATIONS_ROLES, SETTINGS_WRITERS, USER_ADMINS, CLINIC_BOUND, ORG_WIDE, audit_request_id,
                             changed_fields, check_assignable, clinic_for, is_platform, record,
                             require_clinic, require_org, role_of, target_org, user_for)
from app.services import session_service

router = PermissionRouter()

SETTINGS_READ_ROLES = OPERATIONS_ROLES + [UserRole.READ_ONLY_AUDITOR.value]
_SETTING_FIELDS = tuple(k for k in SettingsUpdate.model_fields if k not in {"payment_card", "active_plan"})


# ---------------------------------------------------------------------------------------------------
# Configuration: one row per organization, and one per clinic that keeps its own practice details.
# ---------------------------------------------------------------------------------------------------

def _owner(db: Session, user: User, org_id: Optional[str], clinic_id: Optional[str]):
    """(org_id, clinic_id) of the configuration this caller reads or writes."""
    if role_of(user) in CLINIC_BOUND:
        own = require_clinic(user, db)
        if clinic_id and clinic_id != own:
            raise AuthorizationRefusal(status_code=403, detail="Cross-scope access denied")
        return require_org(user), own
    org = target_org(user, org_id)
    if clinic_id:
        clinic = clinic_for(db, user, clinic_id)
        if clinic.org_id != org:
            raise AuthorizationRefusal(status_code=403, detail="Cross-scope access denied")
        return org, clinic.id
    return org, None


def _row(db: Session, org_id: str, clinic_id: Optional[str], create: bool, *, commit=True) -> Optional[SettingsModel]:
    row = db.query(SettingsModel).filter(SettingsModel.org_id == org_id, SettingsModel.clinic_id == clinic_id).first() \
        if clinic_id else db.query(SettingsModel).filter(SettingsModel.org_id == org_id,
                                                         SettingsModel.clinic_id.is_(None)).first()
    if row is not None or not create:
        return row
    # A clinic starts from its organization's configuration; an organization from its own name.
    base = _row(db, org_id, None, create=False) if clinic_id else None
    row = SettingsModel(org_id=org_id, clinic_id=clinic_id)
    if base is not None:
        for f in _SETTING_FIELDS:
            setattr(row, f, getattr(base, f))
    from app.models.clinic import ClinicModel
    from app.models.organization import OrganizationModel
    clinic = db.query(ClinicModel).filter(ClinicModel.id == clinic_id).first() if clinic_id else None
    org = db.query(OrganizationModel).filter(OrganizationModel.id == org_id).first()
    if clinic is not None:
        row.practice_name = clinic.name
        if clinic.time_zone:
            row.timezone = clinic.time_zone
        if clinic.phone:
            row.practice_phone = clinic.phone
    elif base is None and org is not None:
        row.practice_name = org.name
        if org.contact_phone:
            row.practice_phone = org.contact_phone
    db.add(row)
    if not commit:
        db.flush()
        return row
    try:
        db.commit()
    except Exception:
        db.rollback()
        return _row(db, org_id, clinic_id, create=False)
    db.refresh(row)
    return row


def _response(row: SettingsModel) -> SettingsModel:
    from app.core.config import get_deployment_currency
    row.currency = get_deployment_currency()
    row.deployment_region = getattr(app_config, "DEPLOYMENT_REGION", "US")
    row.scope = "clinic" if row.clinic_id else "organization"
    return row


class DisplaySettings(BaseModel):
    practice_name: Optional[str] = None
    theme_mode: Optional[str] = None
    timezone: Optional[str] = None
    language: Optional[str] = None


@router.get("", response_model=Union[SettingsResponse, DisplaySettings], dependencies=[Depends(RoleChecker(SETTINGS_READ_ROLES))])
def get_settings(org_id: Optional[str] = None, clinic_id: Optional[str] = None, db: Session = Depends(get_db),
                 current_user: User = Depends(get_current_user)):
    """The configuration of the caller's organization (or clinic, for clinic roles or with clinic_id)."""
    owner_org, owner_clinic = _owner(db, current_user, org_id, clinic_id)
    if current_user.role not in SETTINGS_WRITERS:
        row = _row(db, owner_org, owner_clinic, create=False) or _row(db, owner_org, None, create=False)
        return DisplaySettings(**{field: getattr(row, field, None) for field in DisplaySettings.model_fields})
    return _response(_row(db, owner_org, owner_clinic, create=True))


@router.post("", response_model=SettingsResponse, dependencies=[Depends(RoleChecker(SETTINGS_WRITERS))])
def update_settings(payload: SettingsUpdate, request: Request, org_id: Optional[str] = None, clinic_id: Optional[str] = None,
                    correlation_id: str = Depends(audit_request_id),
                    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Update the configuration of the caller's organization or clinic; the change is audited."""
    if {"active_plan", "payment_card"} & payload.model_fields_set:
        refuse(request, db, current_user, target_type="billing_settings")
    owner_org, owner_clinic = _owner(db, current_user, org_id, clinic_id)
    if owner_clinic:
        from app.services.clinic_lifecycle import require_active_parent
        require_active_parent(db, owner_org, lock=True)
    row = _row(db, owner_org, owner_clinic, create=True, commit=False)
    update_data = payload.model_dump(exclude_unset=True)
    before = {k: getattr(row, k) for k in update_data}
    if not owner_clinic:
        from app.api.permissions import effective_permissions
        from app.models.organization import OrganizationModel
        from app.services.organization_service import update_profile
        org = db.get(OrganizationModel, owner_org)
        preference_fields = OrganizationPreferences.model_fields.keys() & update_data.keys()
        if preference_fields:
            try:
                OrganizationPreferences.model_validate({
                    **OrganizationPreferences.stored_values(row),
                    **{key: update_data[key] for key in preference_fields},
                })
            except ValidationError as error:
                raise HTTPException(422, [{"loc": ["body", *issue["loc"]], "msg": issue["msg"]}
                                          for issue in error.errors(include_input=False)]) from error
        aliases = {"practice_name": "name", "practice_phone": "contact_phone", "timezone": "time_zone"}
        updates = {field: update_data[key] for key, field in aliases.items()
                   if key in update_data and org and getattr(org, field) != update_data[key]}
        if updates:
            if "organizations.update_organization" not in effective_permissions(db, current_user):
                raise AuthorizationRefusal(403, "Access denied")
            update_profile(db, org, current_user, updates, correlation_id=correlation_id)
        if org:
            for alias, field in aliases.items():
                if alias in update_data:
                    update_data[alias] = getattr(org, field)
    if owner_clinic:
        from app.models.clinic import ClinicModel, ClinicSettings
        from app.schemas.clinic import ClinicPreferences, WEEK
        from app.schemas.organization import LAUNCH_TIME_ZONES
        clinic = db.query(ClinicModel).filter_by(id=owner_clinic).with_for_update().one()
        zone = update_data.get("timezone")
        if zone and zone != row.timezone:
            if zone not in LAUNCH_TIME_ZONES.get(clinic.country, ()):
                raise HTTPException(422, "Choose a supported time zone for the clinic country")
            clinic.time_zone = zone
            clinic.version += 1
        if any(k in update_data and update_data[k] != getattr(row, k) for k in ("open_time", "close_time")):
            policy = db.get(ClinicSettings, owner_clinic)
            if policy and policy.hours and len({str(v) for v in policy.hours.values()}) > 1:
                raise HTTPException(409, "Edit this clinic's weekly schedule in Clinics & Facilities")
            shift = {"start": update_data.get("open_time", row.open_time), "end": update_data.get("close_time", row.close_time)}
            try:
                schedule = ClinicPreferences(hours={day: shift for day in WEEK}).model_dump()["hours"]
            except ValidationError as exc:
                raise HTTPException(422, "Enter distinct opening and closing times in HH:MM format") from exc
            if not policy:
                policy = ClinicSettings(clinic_id=owner_clinic)
                db.add(policy)
            policy.hours = schedule
            clinic.version += 1
    for key, value in update_data.items():
        setattr(row, key, value)
    diff = changed_fields(before, {k: getattr(row, k) for k in update_data}, update_data)
    if diff:
        record(db, current_user, "SETTINGS_UPDATED", "Configuration", org_id=owner_org, clinic_id=owner_clinic,
               target_type="clinic_settings" if owner_clinic else "organization_settings", target_id=row.id,
               detail="Changed fields: " + ", ".join(sorted(k for k in update_data if before[k] != update_data[k])),
               correlation_id=correlation_id)
    db.commit()
    db.refresh(row)
    return _response(row)


# ---------------------------------------------------------------------------------------------------
# Users and roles
# ---------------------------------------------------------------------------------------------------

def _member(db: Session, u: User) -> Dict[str, Any]:
    from app.models.clinic import ClinicModel
    clinic = db.query(ClinicModel).filter(ClinicModel.id == u.clinic_id).first() if u.clinic_id else None
    pending = not u.is_active and not u.hashed_password
    return {
        "id": str(u.id),
        "name": u.full_name or "Unknown",
        "email": u.email,
        "role": canonical_role(u.role),
        "role_label": ROLE_LABELS.get(canonical_role(u.role), u.role),
        "org_id": u.org_id,
        "clinic_id": u.clinic_id,
        "clinic": clinic.name if clinic else None,
        "status": "Pending" if pending else ("Active" if u.is_active else "Inactive"),
    }


@router.get("/roles", dependencies=[Depends(RoleChecker(USER_ADMINS))])
def assignable_roles(current_user: User = Depends(get_current_user)):
    """The roles this administrator may give, with whether each needs a clinic."""
    from app.core.access import ASSIGNABLE
    return [{"role": r, "label": ROLE_LABELS[r], "needs_clinic": r in CLINIC_BOUND}
            for r in ASSIGNABLE.get(role_of(current_user), [])]


@router.get("/team", dependencies=[Depends(RoleChecker(USER_ADMINS))])
def get_team_members(org_id: Optional[str] = None, db: Session = Depends(get_db),
                     current_user: User = Depends(get_current_user)) -> List[Dict[str, Any]]:
    """Users the caller administers: the organization's (platform: all, or one organization's); a
    Clinic Administrator sees their clinic's."""
    query = db.query(User).filter(User.role != UserRole.SYSTEM_ADMINISTRATOR.value)
    if is_platform(current_user):
        if org_id:
            query = query.filter(User.org_id == org_id)
    else:
        query = query.filter(User.org_id == target_org(current_user, org_id))
        if role_of(current_user) == UserRole.CLINIC_ADMINISTRATOR.value:
            query = query.filter(User.clinic_id == require_clinic(current_user, db))
    return [_member(db, u) for u in query.order_by(User.id).all()]


def _clinic_for_role(db: Session, actor: User, role: str, org: str, clinic_id: Optional[str]) -> Optional[str]:
    """The clinic a user of this role is assigned to: clinic roles need one inside the organization
    (a Clinic Administrator can only assign their own); organization-wide roles have none."""
    from app.services.clinic_lifecycle import require_active_parent, require_active_clinic
    require_active_parent(db, org, lock=True)
    if role in ORG_WIDE or role == UserRole.ORGANIZATION_ADMINISTRATOR.value:
        return None
    if role_of(actor) == UserRole.CLINIC_ADMINISTRATOR.value:
        own = require_clinic(actor, db)
        if clinic_id and clinic_id != own:
            raise AuthorizationRefusal(status_code=403, detail="You can only assign users to your own clinic")
        return require_active_clinic(db, own, lock=True).id
    from app.models.clinic import ClinicModel
    if not clinic_id:
        clinics = db.query(ClinicModel).filter(ClinicModel.org_id == org, ClinicModel.status == "Active").all()
        if len(clinics) != 1:
            raise HTTPException(status_code=400, detail=f"Choose the clinic for the {ROLE_LABELS.get(role, role)}")
        return require_active_clinic(db, clinics[0].id, lock=True).id
    clinic = clinic_for(db, actor, clinic_id)
    if clinic.org_id != org:
        raise AuthorizationRefusal(status_code=403, detail="Cross-scope access denied")
    return require_active_clinic(db, clinic.id, lock=True).id


def _send_invitation(user: User, code: str, token: str, inviter: User) -> bool:
    url = passwords.link("/", invite_token=token)
    hours = int(getattr(app_config, "INVITE_EXPIRE_HOURS", 72))
    html_content = f"""
    <html><body>
        <h2>Welcome to SBN Sentinel</h2>
        <p>Hi {user.full_name or ''},</p>
        <p>{inviter.full_name or inviter.email} invited you to SBN Sentinel as {ROLE_LABELS.get(canonical_role(user.role), user.role)}.</p>
        <p><a href="{url}">Accept the invitation</a>: you will accept the terms of use and choose your password.
        The link works once and expires in {hours} hours.</p>
        <p>Or choose "Activate Account" on the sign-in screen and enter this code: <strong>{code}</strong></p>
    </body></html>
    """
    return bool(send_email(to_email=user.email, subject="You are invited to SBN Sentinel", body=html_content, is_html=True))


class InviteIn(BaseModel):
    email: str
    name: Optional[str] = None
    role: Optional[str] = None
    clinic_id: Optional[str] = None
    org_id: Optional[str] = None


@router.post("/team/invite", dependencies=[Depends(RoleChecker(USER_ADMINS))])
def invite_team_member(payload: InviteIn, db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
                       correlation_id: str = Depends(audit_request_id)):
    """Invite a user into the caller's organization with one of the approved roles. The user receives a
    link to accept the terms and set a password; until then the account is pending."""
    email = (payload.email or "").strip().lower()
    if not email or "@" not in email:
        raise HTTPException(status_code=400, detail="Email is required")
    role = canonical_role(payload.role or UserRole.STAFF_USER.value)
    valid = [e.value for e in UserRole]
    if role not in valid:
        raise HTTPException(status_code=400, detail=f"Invalid role. Must be one of {valid}")
    check_assignable(current_user, role)
    org = target_org(current_user, payload.org_id)
    from app.core.access import organization_status
    status = organization_status(db, org)
    if status in {"draft", "suspended", "archived"}:
        raise HTTPException(status_code=409, detail=f"Invitations are unavailable while the organization is {status}")
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="Email already registered")
    clinic_id = _clinic_for_role(db, current_user, role, org, payload.clinic_id)

    new_user = User(email=email, full_name=(payload.name or "").strip() or "New Staff", role=role, hashed_password="",
                    is_active=False, org_id=org, clinic_id=clinic_id, invited_by=current_user.email,
                    updated_at=datetime.utcnow())
    db.add(new_user)
    db.flush()
    _, code, token = passwords.issue(db, email, "invite",
                                     timedelta(hours=int(getattr(app_config, "INVITE_EXPIRE_HOURS", 72))))
    record(db, current_user, "USER_INVITED", "User Management", org_id=org, clinic_id=clinic_id, target_type="user",
           target_id=new_user.id, detail=f"{email} as {role}", correlation_id=correlation_id)
    db.commit()
    db.refresh(new_user)
    sent = _send_invitation(new_user, code, token, current_user)
    out = _member(db, new_user)
    out["email_sent"] = sent
    return out


@router.post("/team/{user_id}/resend-invite", dependencies=[Depends(RoleChecker(USER_ADMINS))])
def resend_invitation(user_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    target = user_for(db, current_user, user_id)
    if target.is_active or target.hashed_password:
        raise HTTPException(status_code=409, detail="This user has already activated their account")
    _, code, token = passwords.issue(db, target.email, "invite",
                                     timedelta(hours=int(getattr(app_config, "INVITE_EXPIRE_HOURS", 72))))
    record(db, current_user, "USER_INVITE_RESENT", "User Management", org_id=target.org_id, clinic_id=target.clinic_id,
           target_type="user", target_id=target.id)
    db.commit()
    return {"email_sent": _send_invitation(target, code, token, current_user)}


class MemberUpdate(BaseModel):
    name: Optional[str] = None
    role: Optional[str] = None
    clinic_id: Optional[str] = None


@router.patch("/team/{user_id}", dependencies=[Depends(RoleChecker(USER_ADMINS))])
def update_team_member(user_id: int, payload: MemberUpdate, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    """Change a user's name, role or clinic. A role can be removed by setting it to Unassigned."""
    target = user_for(db, current_user, user_id)
    data = payload.model_dump(exclude_unset=True)
    before = {"full_name": target.full_name, "role": canonical_role(target.role), "clinic_id": target.clinic_id}
    if "role" in data or "clinic_id" in data:
        if target.id == current_user.id:
            raise AuthorizationRefusal(status_code=403, detail="You cannot change your own role or clinic")
        role = canonical_role(data.get("role") or target.role)
        if role != UserRole.UNASSIGNED.value:
            check_assignable(current_user, role)
        org = target.org_id or target_org(current_user, None)
        clinic_id = None if role == UserRole.UNASSIGNED.value else \
            _clinic_for_role(db, current_user, role, org, data.get("clinic_id", target.clinic_id))
        target.role = role
        target.clinic_id = clinic_id
    if "name" in data:
        name = (data["name"] or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="Name is required")
        target.full_name = name
    after = {"full_name": target.full_name, "role": canonical_role(target.role), "clinic_id": target.clinic_id}
    diff = changed_fields(before, after, ("full_name", "role", "clinic_id"))
    if diff:
        target.updated_at = datetime.utcnow()
        action = "USER_ROLE_REMOVED" if after["role"] == UserRole.UNASSIGNED.value and before["role"] != after["role"] \
            else ("USER_ROLE_CHANGED" if before["role"] != after["role"] else "USER_UPDATED")
        if before["role"] != after["role"]:
            # New permissions apply from the next sign-in: open sessions end.
            session_service.end_all(db, target.id, "role_changed")
        record(db, current_user, action, "User Management", org_id=target.org_id, clinic_id=target.clinic_id,
               target_type="user", target_id=target.id, detail=diff)
    db.commit()
    return _member(db, target)


@router.post("/team/{user_id}/reset-password", dependencies=[Depends(RoleChecker(USER_ADMINS))])
def admin_reset_password(user_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Send the user a password reset link. The administrator never sees or sets the password."""
    target = user_for(db, current_user, user_id)
    if not target.is_active:
        raise HTTPException(status_code=409, detail="This user is not active")
    _, code, token = passwords.issue(db, target.email, "reset_password",
                                     timedelta(minutes=app_config.OTP_EXPIRE_MINUTES))
    record(db, current_user, "USER_PASSWORD_RESET_SENT", "User Management", org_id=target.org_id,
           clinic_id=target.clinic_id, target_type="user", target_id=target.id)
    db.commit()
    url = passwords.link("/", reset_token=token)
    sent = bool(send_email(target.email, "SBN Sentinel - Reset Password", f"""
    <h2>SBN Sentinel Reset Password</h2>
    <p>An administrator asked for your password to be reset.</p>
    <p><a href="{url}">Choose a new password</a> (the link works once and expires in {app_config.OTP_EXPIRE_MINUTES} minutes),
    or enter this code in the app: <strong>{code}</strong></p>""", is_html=True))
    return {"email_sent": sent}


@router.delete("/team/{user_id}", dependencies=[Depends(RoleChecker(USER_ADMINS))])
def revoke_team_member(user_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Revoke access for a team member: the account is deactivated and its sessions end."""
    user = user_for(db, current_user, user_id)
    if is_platform(user):
        raise AuthorizationRefusal(status_code=403, detail="Cannot revoke super admin")
    if user.id == current_user.id:
        raise AuthorizationRefusal(status_code=403, detail="You cannot revoke your own access")
    user.is_active = False
    user.token_invalid_before = datetime.utcnow()
    user.updated_at = datetime.utcnow()
    ended = session_service.end_all(db, user.id, "access_removed")
    record(db, current_user, "USER_ACCESS_REVOKED", "User Management", org_id=user.org_id, clinic_id=user.clinic_id,
           target_type="user", target_id=user.id, detail=f"{ended} session(s) ended")
    db.commit()
    return {"message": "Access revoked successfully"}


@router.post("/team/{user_id}/reactivate", dependencies=[Depends(RoleChecker(USER_ADMINS))])
def reactivate_team_member(user_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    user = user_for(db, current_user, user_id)
    if user.is_active:
        raise HTTPException(status_code=409, detail="This user is already active")
    if not user.hashed_password:
        raise HTTPException(status_code=409, detail="This user has not accepted the invitation yet")
    user.is_active = True
    user.updated_at = datetime.utcnow()
    record(db, current_user, "USER_ACCESS_RESTORED", "User Management", org_id=user.org_id, clinic_id=user.clinic_id,
           target_type="user", target_id=user.id)
    db.commit()
    return _member(db, user)


# ---------------------------------------------------------------------------------------------------
# Integrations
# ---------------------------------------------------------------------------------------------------

@router.get("/integrations", dependencies=[Depends(RoleChecker(SETTINGS_WRITERS))])
def get_integrations(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)) -> List[Dict[str, Any]]:
    """The caller's own connections (organization or clinic), with the same provider-check record the
    Integration Center shows: "connected" only when the newest check verified it (PR #8 A7)."""
    from app.models.connector import ConnectorModel
    from app.core.access import visible_clinic_ids
    from app.api.v1.endpoints.reality_connectors import connector_view
    ids = visible_clinic_ids(db, current_user)
    q = db.query(ConnectorModel).filter(ConnectorModel.status != "Draft")
    if ids is not None:
        q = q.filter(ConnectorModel.clinic_id.in_(ids or ["__none__"]))
    out = []
    for c in q.all():
        v = connector_view(db, c)
        out.append({"id": c.id, "name": c.type or c.name, "type": c.type, "clinic_id": c.clinic_id,
                    "connected": v["verification"] == "verified", "verification": v["verification"],
                    "verified_at": v.get("verified_at"), "lastSync": v["last_sync"] or "Never"})
    return out


@router.post("/integrations/{integration_id}/toggle", dependencies=[Depends(RoleChecker([UserRole.SYSTEM_ADMINISTRATOR.value, UserRole.ORGANIZATION_ADMINISTRATOR.value]))])
def toggle_integration(integration_id: str, db: Session = Depends(get_db)):
    """Toggle the connected status of an integration. Removed per F-20 (No shadow state allowed)."""
    raise AuthorizationRefusal(status_code=403, detail="Integrations cannot be manually toggled. They are governed by actual connector state.")


@router.post("/send-sms-reminder")
def trigger_sms_reminder(payload: Dict[str, Any]):
    """
    Trigger automated 24-hour appointment reminder SMS via Twilio / Outreach Engine.
    """
    raise HTTPException(status_code=501, detail="Outbound SMS is disabled in V1 per security audit (F-01).")


@router.post("/send-email-report")
def trigger_email_report(payload: Dict[str, Any] = None):
    """
    Trigger automated Daily Secure Email Executive Report via Gmail SMTP Gateway.
    """
    raise HTTPException(status_code=501, detail="Outbound Email is disabled in V1 per security audit (F-01).")
