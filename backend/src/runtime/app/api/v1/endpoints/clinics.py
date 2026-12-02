"""Clinic management (MS-001): every clinic belongs to one organization. A Platform Administrator sees
all (or one organization's); an Organization Administrator or auditor their organization's; a
clinic-bound role only its own clinic. Creation is for Platform and Organization Administrators;
a Clinic Administrator may edit their own clinic. Every change is audited."""
from datetime import datetime
from typing import Annotated, Any, Dict, List, Literal, Optional

from app.api.permissions import PermissionRouter
from fastapi import Depends, HTTPException, Query, Response
from pydantic import BaseModel, ValidationError
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import RoleChecker, get_current_user
from app.core.access import (CLINIC_CREATORS, CLINIC_EDITORS, audit_request_id, clinic_for, is_platform, record, target_org,
                             visible_clinic_ids)
from app.db.database import get_db
from app.models.clinic import ClinicModel, ClinicSettings
from app.models.organization import OrganizationModel
from app.schemas.clinic import ClinicCreate, ClinicUpdate, ClinicProfile, ClinicPreferences, ClinicChannels, ClinicStatus
from app.core.authorization_errors import AuthorizationRefusal
from app.services.clinic_lifecycle import require_active_parent
from app.models.user import User, UserRole

router = PermissionRouter()


def _read_view(db, clinic, actor):
    if actor.role in CLINIC_EDITORS:
        return view(db, clinic)
    return {key: getattr(clinic, key) for key in ("id", "name", "code", "org_id", "status", "city", "state", "created_at")}


def _iso(d):
    return d.isoformat() + "Z" if d else None


def _sources(db: Session, clinic: ClinicModel) -> List[Dict[str, Any]]:
    """What this clinic's data actually comes from: recorded imports only (PR #8 A8). Records typed in
    by hand are not an import. A clinic with no recorded workbook import shows it as not configured."""
    from app.models.integration_evidence import DataImportModel
    rows = db.query(DataImportModel.source_kind, DataImportModel.source_label, DataImportModel.connector_id,
                    func.sum(DataImportModel.accepted_count), func.max(DataImportModel.completed_at),
                    func.count(DataImportModel.id)) \
        .filter(DataImportModel.clinic_id == clinic.id, DataImportModel.source_kind.in_(("connector", "workbook"))) \
        .group_by(DataImportModel.source_kind, DataImportModel.source_label, DataImportModel.connector_id).all()
    sources = [{"kind": kind, "label": label, "connector_id": connector_id, "sha256": None, "sheets": None, "records_count": int(total or 0),
                "imports": int(n), "last_import_at": _iso(last), "status": "Imported"}
               for kind, label, connector_id, total, last, n in rows]
    if not any(s["kind"] == "workbook" for s in sources):
        sources.insert(0, {"kind": "workbook", "label": "Clinic billing workbook", "sha256": None, "sheets": None,
                           "records_count": 0, "imports": 0, "last_import_at": None, "status": "Not configured"})
    return sources


def _external(db: Session, clinic: ClinicModel) -> List[Dict[str, Any]]:
    """The clinic's registered connections, with what their newest provider check proved."""
    from app.models.connector import ConnectorModel
    from app.api.v1.endpoints.reality_connectors import connector_view
    return [connector_view(db, c) for c in db.query(ConnectorModel).filter(ConnectorModel.clinic_id == clinic.id).all()]


def view(db: Session, c: ClinicModel) -> Dict[str, Any]:
    from app.models.organization import OrganizationModel
    org = db.query(OrganizationModel).filter(OrganizationModel.id == c.org_id).first() if c.org_id else None
    return {
        **{key: getattr(c, key) for key in ClinicProfile.model_fields},
        "version": c.version,
        "id": str(c.id),
        "name": c.name,
        "address": c.address,
        "phone": c.phone,
        "status": c.status or "Active",
        "org_id": c.org_id,
        "organization": org.name if org else None,
        "created_at": _iso(c.created_at),
        "updated_at": _iso(c.updated_at),
        "deactivated_at": _iso(c.deactivated_at),
        "data_sources": _sources(db, c),
        "external_connectors": _external(db, c),
    }


@router.get("/", response_model=List[Dict[str, Any]])
def get_clinics(response: Response = None, org_id: Optional[str] = None, search: str = "", city: str = "",
                status: Optional[ClinicStatus] = None,
                sort: Literal["name", "-name", "code", "-code", "city", "-city", "created", "-created"] = "name",
                offset: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int | None, Query(ge=1, le=200)] = None,
                db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    ids = visible_clinic_ids(db, current_user, org_id)
    q = db.query(ClinicModel)
    if ids is not None:
        q = q.filter(ClinicModel.id.in_(ids))
    if status:
        q = q.filter(ClinicModel.status == status)
    if city.strip():
        q = q.filter(func.lower(ClinicModel.city) == city.strip().lower())
    if search.strip():
        phrase = " ".join(search.split()).casefold()
        q = q.filter(or_(ClinicModel.name_key.contains(phrase, autoescape=True),
                         func.lower(ClinicModel.code).contains(phrase, autoescape=True)))
    if response is not None:
        response.headers["X-Total-Count"] = str(q.count())
    key = {"name": ClinicModel.name_key, "city": ClinicModel.city, "code": ClinicModel.code,
           "created": ClinicModel.created_at}[sort.lstrip("-")]
    q = q.order_by(key.desc() if sort.startswith("-") else key, ClinicModel.id).offset(offset)
    if limit is not None:
        q = q.limit(limit)
    return [_read_view(db, c, current_user) for c in q]


@router.get("/registration-options")
def registration_options(db: Session = Depends(get_db), actor: User = Depends(RoleChecker(CLINIC_EDITORS))):
    from app.schemas.organization import LAUNCH_TIME_ZONES
    parents = db.query(OrganizationModel).filter_by(status="Active")
    if not is_platform(actor):
        parents = parents.filter_by(id=actor.org_id)
    from typing import get_args
    from app.schemas.organization import ConnectorType
    return {"countries": LAUNCH_TIME_ZONES, "connector_types": get_args(ConnectorType),
            "operational_defaults": ClinicPreferences().model_dump(), "can_suspend": is_platform(actor),
            "parents": [{"id": row.id, "name": row.name, "country": row.country, "time_zone": row.time_zone}
                        for row in parents.order_by(OrganizationModel.name)]}


@router.get("/{clinic_id}")
def get_clinic(clinic_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    clinic = clinic_for(db, current_user, clinic_id)
    result = _read_view(db, clinic, current_user)
    if current_user.role in CLINIC_EDITORS:
        prefs = db.get(ClinicSettings, clinic.id)
        result["settings"] = (ClinicPreferences.model_validate(prefs) if prefs else ClinicPreferences()).model_dump()
        from app.api.v1.endpoints.settings import _row
        config = _row(db, clinic.org_id, clinic.id, False) or _row(db, clinic.org_id, None, False)
        result["channels"] = (ClinicChannels.model_validate(config).model_dump() if config else
                              {"notify_sms": True, "notify_desktop": True, "notify_email": False,
                               "preferred_connector_types": []})
        admins = db.query(User).filter_by(org_id=clinic.org_id, clinic_id=clinic.id,
                                          role=UserRole.CLINIC_ADMINISTRATOR.value, is_active=True)
        result["administrators"] = [{"id": u.id, "name": u.full_name or u.email} for u in admins.order_by(User.id)]
    return result


def _flush(db):
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        for key, sqlite_error, field in (
            ("uq_clinics_code", "UNIQUE constraint failed: clinics.code", "code"),
            ("uq_clinics_org_name_key", "UNIQUE constraint failed: clinics.org_id, clinics.name_key", "name"),
        ):
            if constraint == key or str(exc.orig) == sqlite_error:
                raise HTTPException(409, f"A clinic with this {field} already exists") from exc
        raise


@router.post("/", status_code=201)
def create_clinic(payload: ClinicCreate, db: Session = Depends(get_db),
                  actor: User = Depends(RoleChecker(CLINIC_CREATORS)), correlation_id: str = Depends(audit_request_id)):
    org_id = target_org(actor, payload.org_id)
    require_active_parent(db, org_id, lock=True)
    now = datetime.utcnow()
    clinic = ClinicModel(**payload.model_dump(exclude={"settings", "postal_code_verified"}), postal_verified_by=actor.email, created_at=now, updated_at=now)
    db.add(clinic)
    _flush(db)
    db.add(ClinicSettings(clinic_id=clinic.id, **payload.settings.model_dump()))
    record(db, actor, "CLINIC_CREATED", "Clinic Management", org_id=org_id, clinic_id=clinic.id,
           target_type="clinic", target_id=clinic.id, detail="Created as " + clinic.status, correlation_id=correlation_id)
    db.commit()
    return view(db, clinic)


def _lock_clinic(db, actor, clinic_id):
    clinic = clinic_for(db, actor, clinic_id, write=True)
    require_active_parent(db, clinic.org_id, lock=True)
    return db.query(ClinicModel).filter_by(id=clinic_id).with_for_update().populate_existing().one()


@router.patch("/{clinic_id}")
def update_clinic(clinic_id: str, payload: ClinicUpdate, db: Session = Depends(get_db),
                  actor: User = Depends(RoleChecker(CLINIC_EDITORS)), correlation_id: str = Depends(audit_request_id)):
    clinic = _lock_clinic(db, actor, clinic_id)
    if payload.expected_version is not None and payload.expected_version != clinic.version:
        raise HTTPException(409, "Clinic changed. Reload before saving.")
    data = payload.model_dump(exclude_unset=True, exclude={"settings", "channels", "expected_version", "postal_code_verified"})
    try:
        checked = ClinicProfile.model_validate({**{f: getattr(clinic, f) for f in ClinicProfile.model_fields}, **data})
    except ValidationError as exc:
        raise HTTPException(422, [{"loc": ["body", *e["loc"]], "msg": e["msg"]}
                                  for e in exc.errors(include_input=False)]) from exc
    changes = [f for f in data if getattr(clinic, f) != getattr(checked, f)]
    if {"country", "zip_code"} & set(changes):
        if not payload.postal_code_verified:
            raise HTTPException(422, "Verify the postal code for the new address before saving")
        clinic.postal_verified_by = actor.email
    for f in changes:
        setattr(clinic, f, getattr(checked, f))
    if payload.settings is not None:
        row = db.get(ClinicSettings, clinic.id)
        if row is None:
            row = ClinicSettings(clinic_id=clinic.id)
            db.add(row)
        for key, value in payload.settings.model_dump(exclude_unset=True).items():
            if getattr(row, key) != value:
                setattr(row, key, value)
                changes.append(key)
    from app.api.v1.endpoints.settings import _row
    config = _row(db, clinic.org_id, clinic.id, create=payload.channels is not None, commit=False)
    if config:
        config.practice_name, config.practice_phone, config.timezone = clinic.name, clinic.phone, clinic.time_zone
        if payload.channels:
            for key, value in payload.channels.model_dump().items():
                if getattr(config, key) != value:
                    setattr(config, key, value)
                    changes.append(key)
    if changes:
        clinic.version += 1
        clinic.updated_at = datetime.utcnow()
        _flush(db)
        record(db, actor, "CLINIC_UPDATED", "Clinic Management", org_id=clinic.org_id, clinic_id=clinic.id,
               target_type="clinic", target_id=clinic.id, detail="Changed fields: " + ", ".join(sorted(changes)),
               correlation_id=correlation_id)
    db.commit()
    return view(db, clinic)


class StatusRequest(BaseModel):
    status: ClinicStatus
    reason: Optional[str] = None


@router.post("/{clinic_id}/status")
def set_clinic_status(clinic_id: str, payload: StatusRequest, db: Session = Depends(get_db),
                      actor: User = Depends(RoleChecker(CLINIC_CREATORS)), correlation_id: str = Depends(audit_request_id)):
    clinic = _lock_clinic(db, actor, clinic_id)
    old, new = clinic.status, payload.status
    if "Suspended" in (old, new) and not is_platform(actor):
        raise AuthorizationRefusal(403, "Only Platform Admin can suspend or release a clinic")
    if old != new:
        allowed = {"Draft": {"Active"}, "Active": {"Inactive", "Suspended"},
                   "Inactive": {"Active", "Suspended"}, "Suspended": {"Inactive"}}
        if new not in allowed.get(old, set()):
            raise HTTPException(409, f"A {old} clinic cannot become {new}")
        clinic.status = new
        clinic.updated_at = datetime.utcnow()
        clinic.deactivated_at = None if new == "Active" else clinic.updated_at
        clinic.version += 1
        event = {"Active": "CLINIC_ACTIVATED", "Inactive": "CLINIC_DEACTIVATED", "Suspended": "CLINIC_SUSPENDED"}[new]
        record(db, actor, event, "Clinic Management", org_id=clinic.org_id, clinic_id=clinic.id,
               target_type="clinic", target_id=clinic.id, detail=f"{old} to {new}", correlation_id=correlation_id)
    db.commit()
    return view(db, clinic)


@router.put("/{clinic_id}/administrators/{user_id}")
def assign_administrator(clinic_id: str, user_id: int, db: Session = Depends(get_db),
                         actor: User = Depends(RoleChecker(CLINIC_CREATORS)), correlation_id: str = Depends(audit_request_id)):
    from app.core.access import user_for
    from app.services import session_service
    from app.services.clinic_lifecycle import require_active_clinic
    clinic_for(db, actor, clinic_id, write=True)
    clinic = require_active_clinic(db, clinic_id, lock=True)
    user_for(db, actor, user_id)
    user = db.query(User).filter_by(id=user_id).with_for_update().populate_existing().one()
    if user.org_id != clinic.org_id:
        raise AuthorizationRefusal(404, "User not found")
    eligible = {UserRole.UNASSIGNED.value, UserRole.STAFF_USER.value, UserRole.OPERATIONS_MANAGER.value,
                UserRole.PRACTICE_MANAGER.value, UserRole.CLINIC_ADMINISTRATOR.value}
    if not user.is_active or user.role not in eligible or user.clinic_id not in (None, clinic_id):
        raise HTTPException(409, "Choose an active eligible member of this clinic or an unassigned member of its organization")
    if user.role != UserRole.CLINIC_ADMINISTRATOR.value or user.clinic_id != clinic_id:
        user.role, user.clinic_id = UserRole.CLINIC_ADMINISTRATOR.value, clinic_id
        user.updated_at = datetime.utcnow()
        session_service.end_all(db, user.id, "role_changed")
        record(db, actor, "CLINIC_ADMINISTRATOR_ASSIGNED", "Clinic Management", org_id=clinic.org_id,
               clinic_id=clinic.id, target_type="user", target_id=user.id, correlation_id=correlation_id)
    db.commit()
    return {"clinic_id": clinic.id, "user_id": user.id, "role": user.role}
