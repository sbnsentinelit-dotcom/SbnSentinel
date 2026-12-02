"""Canonical organization directory, profile and lifecycle operations."""
from app.core.authorization_errors import AuthorizationRefusal
from datetime import datetime
from typing import Literal, Optional, get_args
from uuid import uuid4

from app.api.permissions import PermissionRouter, effective_permissions
from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, or_, update
from sqlalchemy.orm import Session

from app.api.deps import RoleChecker, get_current_user
from app.core.access import is_platform, record, require_org
from app.db.database import get_db
from app.models.clinic import ClinicModel
from app.models.settings import SettingsModel
from app.models.organization import OrganizationModel
from app.models.user import User, UserRole
from app.schemas.organization import OrganizationCreate, OrganizationUpdate, OrganizationProfile, OrganizationPreferences, PreferenceUpdate, ConnectorType, LAUNCH_TIME_ZONES
from app.services import session_service
from app.services.organization_service import register_organization, update_profile

router = PermissionRouter()
platform_only = RoleChecker([UserRole.SYSTEM_ADMINISTRATOR.value])


def _iso(d):
    return d.isoformat() + "Z" if d else None


def view(db: Session, org: OrganizationModel) -> dict:
    clinics = db.query(func.count(ClinicModel.id)).filter(ClinicModel.org_id == org.id).scalar() or 0
    active_clinics = db.query(func.count(ClinicModel.id)).filter(ClinicModel.org_id == org.id,
                                                                 ClinicModel.status == "Active").scalar() or 0
    users = db.query(func.count(User.id)).filter(User.org_id == org.id).scalar() or 0
    return {**{field: getattr(org, field) for field in OrganizationProfile.model_fields}, "address": org.address,
            "id": org.id, "name": org.name, "status": org.status or "Active", "time_zone": org.time_zone,
            "created_at": _iso(org.created_date), "updated_at": _iso(org.updated_at),
            "suspended_at": _iso(org.suspended_at), "suspended_reason": org.suspended_reason,
            "clinics": clinics, "active_clinics": active_clinics, "users": users}


def _read_view(db, org, actor):
    if actor.role == UserRole.READ_ONLY_AUDITOR.value:
        return {"id": org.id, "name": org.name, "status": org.status}
    if org.status == "Archived" and not is_platform(actor):
        return {key: getattr(org, key) for key in ("id", "name", "display_name", "organization_code", "status", "country", "time_zone")}
    return view(db, org)


def _org(db: Session, org_id: str) -> OrganizationModel:
    org = db.query(OrganizationModel).filter(OrganizationModel.id == org_id).first()
    if org is None:
        raise HTTPException(status_code=404, detail="Organization not found")
    return org


class RestoreRequest(BaseModel):
    reason: str = Field(min_length=1)


class StatusChange(BaseModel):
    reason: Optional[str] = None


@router.get("")
def list_organizations(status: Optional[str] = None, country: Optional[str] = None, search: str = "",
                       sort: Literal["name", "-name", "created", "-created"] = "name", db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    q = db.query(OrganizationModel)
    if not is_platform(current_user):
        q = q.filter(OrganizationModel.id == require_org(current_user))
    if status:
        q = q.filter(func.lower(OrganizationModel.status) == status.lower())
    if country:
        q = q.filter(OrganizationModel.country == country.upper())
    if search.strip():
        phrase = " ".join(search.split()).casefold()
        q = q.filter(or_(OrganizationModel.name_key.contains(phrase, autoescape=True),
                         func.lower(OrganizationModel.organization_code).contains(phrase, autoescape=True)))
    order = OrganizationModel.created_date if sort.lstrip("-") == "created" else OrganizationModel.name_key
    rows = q.order_by(order.desc() if sort.startswith("-") else order, OrganizationModel.id).all()
    return [_read_view(db, org, current_user) for org in rows]


@router.post("", status_code=201)
def create_organization(payload: OrganizationCreate, db: Session = Depends(get_db), actor: User = Depends(platform_only)):
    org = register_organization(db, actor, payload)
    db.commit()
    return view(db, org)


@router.get("/ownership-review")
def ownership_review(db: Session = Depends(get_db), actor: User = Depends(platform_only)):
    """Clinics the upgrade could not give an owner from evidence (orphaned or conflicting), for the
    Platform Administrator to resolve. Nothing here was guessed."""
    from app.models.integration_evidence import OwnershipReviewModel
    rows = db.query(OwnershipReviewModel).filter(OwnershipReviewModel.resolved_at.is_(None)) \
        .order_by(OwnershipReviewModel.id).all()
    return [{"id": r.id, "subject_type": r.subject_type, "subject_id": r.subject_id, "kind": r.kind,
             "detail": r.detail, "created_at": _iso(r.created_at)} for r in rows]


@router.get("/registration-options")
def registration_options():
    return {"countries": LAUNCH_TIME_ZONES, "connector_types": get_args(ConnectorType)}


@router.get("/{org_id}")
def get_organization(org_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    if not is_platform(current_user) and org_id != require_org(current_user):
        raise AuthorizationRefusal(404, "Not found")
    org = _org(db, org_id)
    result = _read_view(db, org, current_user)
    if current_user.role == UserRole.READ_ONLY_AUDITOR.value or (org.status == "Archived" and not is_platform(current_user)):
        return result
    settings = db.query(SettingsModel).filter_by(org_id=org.id, clinic_id=None).one_or_none()
    result["preferences"] = OrganizationPreferences.stored_values(settings) if settings else None
    result["can_edit_preferences"] = org.status != "Archived" and "organizations.update_preferences" in effective_permissions(db, current_user)
    admins = db.query(User).filter_by(org_id=org.id, role=UserRole.ORGANIZATION_ADMINISTRATOR.value).order_by(User.id)
    result["administrators"] = [{"id": u.id, "name": u.full_name, "email": u.email, "active": u.is_active}
                                for u in admins]
    return result


@router.patch("/{org_id}")
def update_organization(org_id: str, payload: OrganizationUpdate, db: Session = Depends(get_db),
                        actor: User = Depends(get_current_user)):
    """Apply approved profile fields in the authorized organization."""
    if not is_platform(actor) and org_id != actor.org_id:
        raise AuthorizationRefusal(404, "Not found")
    org = _org(db, org_id)
    update_profile(db, org, actor, payload.model_dump(exclude_unset=True))
    db.commit()
    return view(db, org)


@router.put("/{org_id}/preferences", response_model=OrganizationPreferences)
def update_preferences(org_id: str, payload: PreferenceUpdate, db: Session = Depends(get_db),
                       actor: User = Depends(get_current_user)):
    if not is_platform(actor) and org_id != require_org(actor):
        raise AuthorizationRefusal(404, "Not found")
    org = _org(db, org_id)
    if org.status == "Archived":
        raise HTTPException(409, "Archived organizations are read-only")
    if payload.previous is None or payload.previous.keys() != OrganizationPreferences.model_fields.keys():
        raise HTTPException(428, "Read the organization and include its previous preferences before saving.")
    # The row lock also serializes a preference write with an archive on either supported database.
    lock = db.execute(update(OrganizationModel).where(OrganizationModel.id == org_id, OrganizationModel.status == org.status)
                      .values(updated_at=OrganizationModel.updated_at))
    if lock.rowcount != 1:
        raise HTTPException(409, "Organization changed. Reload before saving.")
    row = db.query(SettingsModel).filter_by(org_id=org_id, clinic_id=None).with_for_update().one_or_none()
    if row is None:
        row = SettingsModel(org_id=org_id, practice_name=org.name, practice_phone=org.contact_phone or "", timezone=org.time_zone)
        db.add(row)
        db.flush()
    current = OrganizationPreferences.stored_values(row)
    changes = {key: value for key, value in payload.model_dump(exclude={"previous"}).items()
               if value != payload.previous[key] and value != current[key]}
    if any(current[key] != payload.previous[key] for key in changes):
        raise HTTPException(409, "Another administrator changed these preferences. Reload the organization and review your changes.")
    # A legacy value can be corrected here, but must never be committed as an invalid merged result.
    try:
        OrganizationPreferences.model_validate({**current, **changes})
    except ValidationError:
        raise HTTPException(422, "Review the organization's stored preferences before saving.")
    for key, value in changes.items():
        setattr(row, key, value)
    if changes:
        org.updated_at = datetime.utcnow()
        record(db, actor, "ORGANIZATION_PREFERENCES_UPDATED", "Organization", org_id=org.id, target_type="organization",
               target_id=org.id, detail="Changed fields: " + ", ".join(changes), correlation_id=str(uuid4()))
    db.commit()
    return row


def _set_status(db, org, target, reason=None):
    if org.status == "Archived":
        raise HTTPException(409, "Restore the archived organization before changing its status")
    now = datetime.utcnow()
    result = db.execute(update(OrganizationModel).where(OrganizationModel.id == org.id,
                        OrganizationModel.status == org.status).values(
                            status=target, updated_at=now, suspended_at=now if target == "Suspended" else None,
                            suspended_reason=reason))
    if result.rowcount != 1:
        raise HTTPException(409, "Organization status changed. Reload before retrying.")


@router.post("/{org_id}/suspend")
def suspend_organization(org_id: str, payload: StatusChange, db: Session = Depends(get_db),
                         actor: User = Depends(platform_only)):
    """Suspends an organization: its users can no longer sign in and their open sessions end."""
    org = _org(db, org_id)
    if org.status != "Active":
        raise HTTPException(409, "Only active organizations can be suspended")
    _set_status(db, org, "Suspended", (payload.reason or "").strip() or None)
    ended = 0
    for (uid,) in db.query(User.id).filter(User.org_id == org.id).all():
        ended += session_service.end_all(db, uid, "org_suspended")
    record(db, actor, "ORGANIZATION_SUSPENDED", "Organization", org_id=org.id, target_type="organization",
           target_id=org.id, correlation_id=str(uuid4()), detail=f"reason: {org.suspended_reason!r}; {ended} session(s) ended")
    db.commit()
    return view(db, org)


@router.post("/{org_id}/activate")
def activate_organization(org_id: str, db: Session = Depends(get_db), actor: User = Depends(platform_only)):
    org = _org(db, org_id)
    if org.status not in {"Draft", "Suspended"}:
        raise HTTPException(409, "Only draft or suspended organizations can be activated")
    _set_status(db, org, "Active")
    record(db, actor, "ORGANIZATION_ACTIVATED", "Organization", org_id=org.id, target_type="organization",
           target_id=org.id, correlation_id=str(uuid4()))
    db.commit()
    return view(db, org)


@router.post("/{org_id}/archive")
def archive_organization(org_id: str, db: Session = Depends(get_db), actor: User = Depends(platform_only)):
    org = _org(db, org_id)
    if org.status not in {"Suspended", "Draft"}:
        raise HTTPException(409, "Archive requires a draft or suspended organization")
    prior = org.status
    _set_status(db, org, "Archived")
    for (uid,) in db.query(User.id).filter(User.org_id == org_id).all():
        session_service.end_all(db, uid, "org_archived")
    record(db, actor, "ORGANIZATION_ARCHIVED", "Organization", org_id=org_id, target_type="organization",
           target_id=org_id, detail=f"{prior} to Archived", correlation_id=str(uuid4()))
    db.commit()
    return view(db, org)


@router.post("/{org_id}/restore")
def restore_organization(org_id: str, payload: RestoreRequest, db: Session = Depends(get_db),
                         actor: User = Depends(platform_only)):
    reason = payload.reason.strip()
    if not reason:
        raise HTTPException(422, "A restore reason is required")
    org = _org(db, org_id)
    now = datetime.utcnow()
    restored = db.execute(update(OrganizationModel).where(OrganizationModel.id == org_id,
                          OrganizationModel.status == "Archived").values(
                              status="Suspended", updated_at=now, suspended_at=now, suspended_reason=reason))
    if restored.rowcount != 1:
        raise HTTPException(409, "Only an archived organization can be restored")
    for (uid,) in db.query(User.id).filter(User.org_id == org_id).all():
        session_service.end_all(db, uid, "org_suspended")
    record(db, actor, "ORGANIZATION_RESTORED", "Organization", org_id=org_id, target_type="organization",
           target_id=org_id, detail=f"Archived to Suspended. Reason: {reason}", correlation_id=str(uuid4()))
    db.commit()
    return view(db, org)
