"""Serialize tenant/clinic status changes with sensitive writes; keep administrative reads separate."""
from fastapi import HTTPException
from sqlalchemy import update
from app.models.clinic import ClinicModel
from app.models.organization import OrganizationModel


def require_active_parent(db, org_id, *, lock=False):
    query = db.query(OrganizationModel).filter_by(id=org_id)
    if lock:
        if db.bind.dialect.name == "sqlite":
            db.execute(update(OrganizationModel).where(OrganizationModel.id == org_id,
                                                       OrganizationModel.status == "Active")
                       .values(id=OrganizationModel.id).execution_options(synchronize_session=False))
        query = query.with_for_update()
    org = query.populate_existing().first()
    if org is None:
        raise HTTPException(404, "Organization not found")
    if org.status != "Active":
        raise HTTPException(409, "The parent organization must be active")
    return org


def require_active_clinic(db, clinic_id, *, lock=False):
    clinic = db.get(ClinicModel, clinic_id)
    if clinic is None:
        raise HTTPException(404, "Clinic not found")
    require_active_parent(db, clinic.org_id, lock=lock)
    query = db.query(ClinicModel).filter_by(id=clinic_id)
    if lock:
        query = query.with_for_update()
    clinic = query.populate_existing().first()
    if not clinic or clinic.status != "Active":
        raise HTTPException(409, "This operation requires an active clinic")
    return clinic
