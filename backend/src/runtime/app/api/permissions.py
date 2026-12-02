"""MS-002 operation grants and scoped denial evidence."""
from app.core.authorization_errors import AuthorizationRefusal
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.access import CLINIC_BOUND, ORG_WIDE, is_platform, record, role_of
from app.core.permission_catalog import GROUPS, PUBLIC
from app.db.database import get_db
from app.models.authorization import RolePermission, UserRoleAssignment
from app.models.clinic import ClinicModel
from app.models.organization import OrganizationModel
from app.models.user import User

ACCOUNT = {"auth.logout", "auth.record_activity", "auth.session_status", "auth.list_sessions",
           "auth.end_session", "auth.change_password", "auth.read_user_me", "auth.permissions", "billing.finance_access"}
KNOWN = {code for _, operations in GROUPS for code in operations}


ARCHIVE_READS = {"organizations.get_organization", "organizations.list_organizations", "audit.get_audit_logs"}


def archive_reviewer(db, actor):
    if role_of(actor) not in ORG_WIDE or not actor.org_id:
        return False
    return db.query(UserRoleAssignment.user_id).join(RolePermission, RolePermission.role == UserRoleAssignment.role).filter(
        UserRoleAssignment.user_id == actor.id, UserRoleAssignment.active.is_(True),
        UserRoleAssignment.role == role_of(actor), RolePermission.permission.in_(ARCHIVE_READS)).first() is not None


def resolve_permissions(db, actor):
    if not getattr(actor, "is_active", False):
        return set(), "inactive account"
    role = role_of(actor)
    assignment = db.get(UserRoleAssignment, actor.id)
    if not assignment or not assignment.active or assignment.role != role or role == "Unassigned":
        return set(), "missing, invalid or inactive primary assignment"
    archived = False
    if not is_platform(actor):
        if not actor.org_id:
            return set(), "missing organization"
        status = db.query(OrganizationModel.status).filter_by(id=actor.org_id).scalar()
        archived = (status or "").lower() == "archived" and role in ORG_WIDE
        if (status or "").lower() != "active" and not archived:
            return set(), "organization unavailable"
        if role in CLINIC_BOUND:
            if not actor.clinic_id:
                return set(), "missing clinic"
            owned = db.query(ClinicModel.id).filter(
                ClinicModel.id == actor.clinic_id, ClinicModel.org_id == actor.org_id,
                func.lower(ClinicModel.status) == "active")
            if not owned.first():
                return set(), "clinic outside active assignment"
    rows = db.query(RolePermission.permission).filter_by(role=assignment.role)
    from app.core.config import settings
    grants = {code for code, in rows}
    if archived:
        return grants & ARCHIVE_READS, None
    production = settings.ENVIRONMENT.upper() in {"PROD", "PRODUCTION"}
    if production:
        grants.discard("encounters.trigger_seed_dubai")
    if production or not settings.SYNTHETIC_TEST_ENABLED:
        grants.difference_update({"insurance.simulate_ocr_scan", "insurance.verify_patient_eligibility"})
    return grants, None


def effective_permissions(db, actor):
    grants, _ = resolve_permissions(db, actor)
    return grants


def log_denial(db, actor, operation, reason, target_type="operation", target_id=None):
    # Discard any uncommitted business writes before appending the denial.
    db.rollback()
    record(db, actor, "PERMISSION_DENIED", "Authorization", target_type=target_type,
           target_id=target_id or operation, detail=f"{operation} ({reason})")
    db.commit()


def authorize(operation):
    def check(request: Request, actor: User = Depends(get_current_user), db: Session = Depends(get_db)):
        rejection = None
        try:
            if operation not in ACCOUNT:
                grants, rejection = resolve_permissions(db, actor)
                if operation not in grants:
                    rejection = rejection or "role lacks operation grant"
                    raise AuthorizationRefusal(403, "Access denied")
            yield
        except AuthorizationRefusal as exc:
            if not getattr(request.state, "denial_logged", False):
                reason = rejection or "operation or ownership refused"
                if exc.status_code == 404:
                    reason = "target unavailable in authorized scope"
                target = next(((key, value) for key, value in request.path_params.items()
                               if key.endswith("_id")), (None, None))
                log_denial(db, actor, operation, reason, target[0] or "operation", target[1])
                request.state.denial_logged = True
            raise HTTPException(exc.status_code, "Not found" if exc.status_code == 404 else "Access denied") from exc
        except HTTPException as exc:
            if exc.status_code == 404:
                raise HTTPException(404, "Not found") from exc
            raise
    return check


class PermissionRouter(APIRouter):
    """Attach the operation guard when FastAPI first builds each protected route."""
    def add_api_route(self, path, endpoint, **options):
        key = endpoint.__module__.rsplit(".", 1)[-1] + "." + endpoint.__name__
        if key not in PUBLIC:
            if key not in KNOWN:
                raise RuntimeError(f"MS-002 permission missing for {key}")
            options["dependencies"] = [Depends(authorize(key)), *(options.get("dependencies") or [])]
        return super().add_api_route(path, endpoint, **options)
