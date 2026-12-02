"""Authorization shared by financial reports, exports and organization billing."""
from typing import Optional

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.access import CLINIC_BOUND, is_platform, record, role_of, visible_clinic_ids
from app.db.database import get_db
from app.models.clinic import ClinicModel
from app.models.organization import OrganizationModel
from app.models.user import User, UserRole

PLATFORM = UserRole.SYSTEM_ADMINISTRATOR.value
ORG = UserRole.ORGANIZATION_ADMINISTRATOR.value
CLINIC = UserRole.CLINIC_ADMINISTRATOR.value
PRACTICE = UserRole.PRACTICE_MANAGER.value
AUDITOR = UserRole.READ_ONLY_AUDITOR.value


def refuse(request, db, actor, status=403, target_type=None, target_id=None):
    route = request.scope["route"].path
    if not target_type:
        for key in ("snapshot_id", "invoice_id", "clinic_id", "org_id"):
            value = request.path_params.get(key) or request.query_params.get(key)
            if value:
                target_type, target_id = key.removesuffix("_id"), value
                break
    record(db, actor, "PERMISSION_DENIED", "Finance", target_type=target_type or "route",
           target_id=target_id or route, detail=f"{request.method} {route}")
    request.state.denial_logged = True
    db.commit()  # All finance authorization checks run before business writes.
    raise HTTPException(status, "Not found" if status == 404 else "Access denied")


def valid_assignment(db, actor):
    if is_platform(actor):
        return True
    if not actor.org_id or not db.get(OrganizationModel, actor.org_id):
        return False
    # A clinic-bound role (Clinic Administrator, Practice Manager) must hold a clinic of its organization.
    return role_of(actor) not in CLINIC_BOUND or bool(db.query(ClinicModel.id).filter_by(
        id=actor.clinic_id, org_id=actor.org_id).first())


# Owner-approved MS-002 grant matrix (2026-12-02): Practice Manager own clinic, Read-Only Auditor own
# organization (read only). These must stay equal to the permission catalog's financial report grants.
REPORT_READ = (PLATFORM, ORG, CLINIC, PRACTICE, AUDITOR)
REPORT_WRITE = (ORG, CLINIC, PRACTICE)
BILLING_READ = (PLATFORM, ORG)
BILLING_WRITE = (ORG,)


def finance_actor(*roles):
    def authorize(request: Request, db: Session = Depends(get_db), actor: User = Depends(get_current_user)):
        if role_of(actor) not in roles or not valid_assignment(db, actor):
            refuse(request, db, actor)
        return actor
    return authorize


report_reader = finance_actor(*REPORT_READ)
report_writer = finance_actor(*REPORT_WRITE)
billing_reader = finance_actor(*BILLING_READ)
billing_writer = finance_actor(*BILLING_WRITE)


def report_clinics(request, db, actor, org_id=None, clinic_id=None):
    """IDs for an aggregate or a single clinic. A platform read always names a tenant."""
    if org_id and not is_platform(actor) and org_id != actor.org_id:
        refuse(request, db, actor, 404, "organization", org_id)
    if is_platform(actor) and not (clinic_id or org_id):
        raise HTTPException(400, "Select an organization or clinic")
    if org_id and not db.get(OrganizationModel, org_id):
        raise HTTPException(404, "Not found")
    ids = visible_clinic_ids(db, actor, org_id)
    if clinic_id:
        if ids is None:
            # An explicitly selected platform clinic must belong to an existing organization.
            exists = db.query(ClinicModel.id).join(
                OrganizationModel, OrganizationModel.id == ClinicModel.org_id).filter(ClinicModel.id == clinic_id).first()
            if not exists:
                if not db.get(ClinicModel, clinic_id):
                    raise HTTPException(404, "Not found")
                refuse(request, db, actor, 404, "clinic", clinic_id)
        elif clinic_id not in ids:
            if not db.get(ClinicModel, clinic_id):
                raise HTTPException(404, "Not found")
            refuse(request, db, actor, 404, "clinic", clinic_id)
        return [clinic_id]
    return ids


def report_clinic(request: Request, clinic_id: Optional[str] = None, org_id: Optional[str] = None,
                  actor: User = Depends(report_reader), db: Session = Depends(get_db)):
    selected = clinic_id or (None if is_platform(actor) else actor.clinic_id)
    if not selected:
        raise HTTPException(400, "Select a clinic")
    return report_clinics(request, db, actor, org_id, selected)[0]


def billing_org(request: Request, org_id: Optional[str] = None, actor: User = Depends(billing_reader),
                db: Session = Depends(get_db)):
    if not is_platform(actor) and org_id and org_id != actor.org_id:
        refuse(request, db, actor, 404, "organization", org_id)
    selected = org_id if is_platform(actor) else actor.org_id
    if not selected:
        raise HTTPException(400, "Select an organization")
    if not db.get(OrganizationModel, selected):
        raise HTTPException(404, "Not found")
    return selected
