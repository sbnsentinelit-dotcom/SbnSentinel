from app.api.permissions import PermissionRouter
from fastapi import Depends
from typing import Any
from app.services.governance_registry import governance_registry
from app.api.deps import get_current_user
from app.db.database import get_db
from sqlalchemy.orm import Session
from app.models.user import UserRole
from app.api.case_scope import action_for

router = PermissionRouter()


@router.get("/action/{action_id}")
async def get_outcome_by_action(
    action_id: str,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user)
):
    """
    SESR-007: Retrieve Governed Operational Outcome for an Action.
    """
    action_for(db, current_user, action_id)
    outcome = governance_registry.get_operational_outcome_by_action(action_id)
    if not outcome:
        return {"status": "NOT_FOUND"}

    if current_user.role == UserRole.READ_ONLY_AUDITOR.value:
        return {"action_id": action_id, "confirmation_state": outcome.confirmation_state.value,
                "resolution_state": outcome.resolution_state.value}
    return {
        "outcome_id": outcome.outcome_id,
        "action_id": outcome.action_id,
        "expected_outcome": outcome.expected_outcome,
        "observed_outcome": outcome.observed_outcome,
        "confirmation_state": outcome.confirmation_state.value,
        "resolution_state": outcome.resolution_state.value,
        "closure_reason": outcome.closure_reason,
        "confirmed_at": outcome.confirmed_at,
        "closed_at": outcome.closed_at
    }
