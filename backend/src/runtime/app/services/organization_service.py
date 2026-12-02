"""Organization mutations share the caller's transaction with settings and audit records."""
from datetime import datetime
import sqlite3
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.authorization_errors import AuthorizationRefusal
from app.core.access import is_platform, record
from app.schemas.organization import OrganizationCreate, OrganizationProfile
from app.models.organization import OrganizationModel
from app.models.settings import SettingsModel


def flush_organization(db: Session) -> None:
    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        original = error.orig
        for field, column, constraint in (("name", "name_key", "uq_organizations_name_key"),
                                          ("code", "organization_code", "uq_organizations_code")):
            if (getattr(getattr(original, "diag", None), "constraint_name", None) == constraint or
                    (isinstance(original, sqlite3.IntegrityError)
                     and str(original) == f"UNIQUE constraint failed: organizations.{column}")):
                raise HTTPException(409, f"An organization with this {field} already exists") from error
        raise


def register_organization(db: Session, actor, profile: OrganizationCreate) -> OrganizationModel:
    now = datetime.utcnow()
    org = OrganizationModel(**profile.model_dump(), created_date=now, updated_at=now)
    db.add(org)
    flush_organization(db)
    db.add(SettingsModel(org_id=org.id, practice_name=org.name, timezone=org.time_zone, language="en",
                         practice_phone=org.contact_phone))
    record(db, actor, "ORGANIZATION_CREATED", "Organization", org_id=org.id, target_type="organization",
           target_id=org.id, detail=f"name: {org.name!r}, status: {org.status}", correlation_id=str(uuid4()))
    return org


def update_profile(db, org, actor, data, *, correlation_id=None):
    if org.status == "Archived":
        raise HTTPException(409, "Archived organizations are read-only")
    if not is_platform(actor) and {"legal_name", "country", "organization_code"} & data.keys():
        raise AuthorizationRefusal(403, "Access denied")
    if "organization_code" in data and org.organization_code and data["organization_code"] != org.organization_code:
        raise HTTPException(409, "Organization code cannot be changed")
    current = {key: getattr(org, key) for key in OrganizationProfile.model_fields}
    try:
        checked = OrganizationProfile.model_validate({**current, **{k: v for k, v in data.items() if k in current}})
    except ValidationError as exc:
        raise HTTPException(422, [{"loc": ["body", *issue["loc"]], "msg": issue["msg"]}
                                  for issue in exc.errors(include_input=False)]) from exc
    changes = {k: (data[k] if k == "address" else getattr(checked, k))
               for k in data if getattr(org, k) != (data[k] if k == "address" else getattr(checked, k))}
    if changes:
        # Compare the snapshot again when writing. A concurrent archive or edit wins exactly once.
        predicates = [getattr(OrganizationModel, key) == value for key, value in current.items()]
        predicates.append(OrganizationModel.address == org.address)
        locked = db.execute(update(OrganizationModel).where(OrganizationModel.id == org.id, *predicates)
                            .values(updated_at=datetime.utcnow()).execution_options(synchronize_session=False))
        if locked.rowcount != 1:
            raise HTTPException(409, "Organization changed. Reload before saving.")
        for key, value in changes.items():
            setattr(org, key, value)
        flush_organization(db)
        settings = db.query(SettingsModel).filter_by(org_id=org.id, clinic_id=None).one_or_none()
        if settings is not None:
            settings.practice_name, settings.practice_phone, settings.timezone = org.name, org.contact_phone, org.time_zone
        record(db, actor, "ORGANIZATION_UPDATED", "Organization", org_id=org.id, target_type="organization",
               target_id=org.id, detail="Changed fields: " + ", ".join(sorted(changes)), correlation_id=correlation_id or str(uuid4()))
