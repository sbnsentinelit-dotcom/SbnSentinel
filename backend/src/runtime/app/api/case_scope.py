"""Resolve governed subjects from saved records and verify their owning clinic."""
from app.core.authorization_errors import AuthorizationRefusal
from fastapi import HTTPException

from app.core.access import clinic_for, is_platform
from app.models.encounter import EncounterModel
from app.models.governance_storage import OperationalActionModel
from app.models.signal import SignalModel
from app.models.organization import OrganizationModel


def selected_clinic(db, actor, clinic_id=None):
    chosen = clinic_id or (None if is_platform(actor) else actor.clinic_id)
    if not chosen:
        raise HTTPException(400, "Select a clinic")
    clinic = clinic_for(db, actor, chosen)
    if not clinic.org_id or not db.get(OrganizationModel, clinic.org_id):
        raise AuthorizationRefusal(404, "Not found")
    return clinic


def target_clinic(db, actor, reference):
    signal = db.get(SignalModel, reference) if reference else None
    if signal:
        clinic = clinic_for(db, actor, signal.clinic_id)
        if not signal.org_id or signal.org_id != clinic.org_id:
            raise AuthorizationRefusal(404, "Not found")
        return clinic
    encounter = db.get(EncounterModel, reference) if reference else None
    clinic = clinic_for(db, actor, encounter.clinic_id if encounter else reference)
    if not clinic.org_id or not db.get(OrganizationModel, clinic.org_id):
        raise AuthorizationRefusal(404, "Not found")
    return clinic


def recommendation_clinic(db, actor, rec):
    if rec.intended_target_reference:
        return target_clinic(db, actor, rec.intended_target_reference)
    # Older recommendations can bind to a unique clinic through the persisted signal journey.
    # Include every matching owner before applying the actor scope so ambiguity cannot be hidden.
    from sqlalchemy import or_
    rows = db.query(SignalModel.org_id, SignalModel.clinic_id).filter(or_(
        SignalModel.metadata_data["correlation_id"].as_string() == rec.journey_id,
        SignalModel.metadata_data["pipeline_event_id"].as_string() == rec.journey_id)).distinct().all()
    if len(rows) != 1 or not rows[0].org_id or not rows[0].clinic_id:
        raise AuthorizationRefusal(404, "Not found")
    clinic = clinic_for(db, actor, rows[0].clinic_id)
    if clinic.org_id != rows[0].org_id:
        raise AuthorizationRefusal(404, "Not found")
    return clinic


def action_for(db, actor, action_id):
    action = db.get(OperationalActionModel, action_id)
    if not action:
        raise HTTPException(404, "Not found")
    if not action.org_id or not action.clinic_id:
        raise AuthorizationRefusal(404, "Not found")
    clinic = clinic_for(db, actor, action.clinic_id)
    if clinic.org_id != action.org_id or target_clinic(db, actor, action.target_reference).id != clinic.id:
        raise AuthorizationRefusal(404, "Not found")
    return action
