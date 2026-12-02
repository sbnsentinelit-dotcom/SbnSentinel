"""
Severity checks for the billing dashboard: review capacity (the clinic's open claims and review roster)
and payer filing risk (each open claim evaluated on its own). Reads never write; a backup preview never
changes the live result. Assigning or releasing a roster reviewer is a recorded change.
"""
from app.core.authorization_errors import scoped_lookup_error
from datetime import datetime, timezone
from typing import Optional

from app.api.case_scope import selected_clinic
from app.core.access import is_platform
from app.models.signal import SignalModel

from app.api.permissions import PermissionRouter
from fastapi import Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import RoleChecker
from app.db.database import get_db
from app.models.review_roster import ReviewRosterModel
from app.models.user import User, UserRole
from app.services import severity_checks as checks

router = PermissionRouter()

_READ_ROLES = [UserRole.SYSTEM_ADMINISTRATOR.value, UserRole.ORGANIZATION_ADMINISTRATOR.value,
               UserRole.CLINIC_MANAGER.value, UserRole.READ_ONLY_AUDITOR.value]
_WRITE_ROLES = [UserRole.SYSTEM_ADMINISTRATOR.value, UserRole.ORGANIZATION_ADMINISTRATOR.value,
                UserRole.CLINIC_MANAGER.value]


def _selected_id(db, user, clinic_id):
    if clinic_id or is_platform(user):
        return selected_clinic(db, user, clinic_id).id
    return None


def _open_claims(db: Session, user: User, clinic_id=None):
    """Open claim signals awaiting a decision in the user's scope, each with its own evaluation."""
    from app.api.v1.endpoints.signals import (
        _actionable, _is_open_at_cutoff, _recorded_decisions_by_journey, _scoped_signal_query)
    from app.services.risk_level_evaluator import CLAIM_DENIAL, current_evaluation
    signals = _scoped_signal_query(db, user)
    if clinic_id:
        signals = signals.filter(SignalModel.clinic_id == clinic_id)
    rows = [s for s in signals.all()
            if (s.metadata_data or {}).get("risk_kind") == CLAIM_DENIAL and not (s.metadata_data or {}).get("notification")]
    decisions = _recorded_decisions_by_journey(db, rows)
    now = datetime.now(timezone.utc)
    out = []
    for s in rows:
        if not (_is_open_at_cutoff(s, decisions, now) and _actionable(s)):
            continue
        meta = s.metadata_data or {}
        out.append({"signal_id": s.id, "claim_id": (meta.get("risk_inputs") or {}).get("claim_id") or meta.get("claim_id"),
                    "evaluation": current_evaluation(meta)})
    return out


def _roster(db: Session, user: User, clinic_id=None):
    from app.core.access import visible_clinic_ids
    q = db.query(ReviewRosterModel)
    clinics = [clinic_id] if clinic_id else visible_clinic_ids(db, user)
    if clinics is not None:
        q = q.filter(ReviewRosterModel.clinic_id.in_(clinics or ["-"]))
    return q.order_by(ReviewRosterModel.id).all()


@router.get("/checks")
def get_checks(preview_backup: bool = False, clinic_id: Optional[str] = None, db: Session = Depends(get_db),
               current_user: User = Depends(RoleChecker(_READ_ROLES))):
    chosen = _selected_id(db, current_user, clinic_id)
    claims, roster = _open_claims(db, current_user, chosen), _roster(db, current_user, chosen)
    if current_user.role == UserRole.READ_ONLY_AUDITOR.value:
        return {"open_claim_count": len(claims), "reviewer_count": len(roster)}
    return checks.live_checks(claims, checks.roster_rows(roster), preview_backup=preview_backup)


class AssignIn(BaseModel):
    assigned: bool


@router.post("/roster/{entry_id}")
def assign_reviewer(entry_id: int, body: AssignIn, clinic_id: Optional[str] = None, db: Session = Depends(get_db),
                    current_user: User = Depends(RoleChecker(_WRITE_ROLES))):
    """Assigns (or releases) a qualified reviewer from the clinic roster; the live result is recalculated."""
    chosen = _selected_id(db, current_user, clinic_id)
    entry = next((e for e in _roster(db, current_user, chosen) if e.id == entry_id), None)
    if entry is None:
        raise scoped_lookup_error(db, ReviewRosterModel.id, entry_id)
    if body.assigned and not entry.qualified:
        raise HTTPException(status_code=409, detail="Only a qualified reviewer can be assigned to claim reviews.")
    entry.assigned = body.assigned
    entry.updated_at = datetime.utcnow()
    entry.updated_by = getattr(current_user, "email", None)
    db.commit()
    return {"id": entry.id, "reviewer": entry.reviewer, "assigned": entry.assigned,
            "updated_at": entry.updated_at.isoformat() + "Z", "updated_by": entry.updated_by}
