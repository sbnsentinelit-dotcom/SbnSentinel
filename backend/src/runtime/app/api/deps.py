from typing import List

from app.core.config import settings
from app.db.database import get_db
from app.models.user import User, UserRole, canonical_role
from app.services.data_audit_engine import data_audit_engine
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

# This expects the token in the Authorization header: `Bearer <token>`
oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.API_V1_STR}/auth/login")


def get_current_user(
    db: Session = Depends(get_db),
    token: str = Depends(oauth2_scheme)
) -> User:
    """
    Validates the JWT token and returns the current user.
    Enforces SIAME Session Management and Authentication.
    """
    # One validator for HTTP and both WebSocket transports (MS-001 / PR #8 A3): the token must name a
    # live server session; reading never extends the session (only recorded user activity does).
    from app.services import session_service
    return session_service.authenticate(db, token)


class RoleChecker:
    """
    Enforces Role-Based Access Control (RBAC).
    Usage: Depends(RoleChecker(["system_admin", "executive"]))
    """

    def __init__(self, allowed_roles: List[str]):
        self.allowed_roles = [canonical_role(r) for r in allowed_roles]

    def __call__(self, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> User:
        if canonical_role(current_user.role) not in self.allowed_roles:
            # SIAME & SES-008 Audit hook: Log permission denial. The request's own session is used, so it
            # is closed with the request (a session opened here with next(get_db()) was never closed).
            data_audit_engine._log_internal(
                db,
                user_system=current_user.email,
                action="PERMISSION_DENIED",
                module="Authorization",
                correlation_id=None
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied. Required roles: {', '.join(self.allowed_roles)}"
            )
        return current_user


def get_scoped_user(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role == UserRole.SYSTEM_ADMINISTRATOR.value:
        return current_user
    if not current_user.org_id or current_user.org_id == "UNASSIGNED":
        raise HTTPException(status_code=403, detail="Missing required organization scope")
    return current_user


def get_signal_for_actor(db: Session, actor: User, signal_id: str):
    from app.models.signal import SignalModel
    q = db.query(SignalModel).filter(SignalModel.id == signal_id)
    if actor.role != UserRole.SYSTEM_ADMINISTRATOR.value:
        if not actor.org_id:
            raise HTTPException(status_code=403, detail="Missing required organization scope")
        q = q.filter(SignalModel.org_id == actor.org_id)
        from app.core.access import CLINIC_BOUND
        if canonical_role(actor.role) in CLINIC_BOUND:
            if hasattr(actor, 'clinic_id') and actor.clinic_id:
                q = q.filter(SignalModel.clinic_id == actor.clinic_id)
            else:
                q = q.filter(SignalModel.clinic_id == "UNASSIGNED_FORCE_FAIL")
    obj = q.first()
    if not obj:
        raise HTTPException(status_code=404, detail="Signal not found or out of scope")
    return obj
