"""A mobile is eligible only with an authoritative visit link and current purpose-specific consent."""
from datetime import datetime, timedelta, timezone
import json
import re

from app.core.config import settings
from app.models.clinic import PatientDelayContact
from app.models.connector import ConnectorModel
from app.models.evidence import EvidenceModel
from app.models.integration_evidence import ConnectorProbeModel


def _instant(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone(timezone.utc).replace(tzinfo=None) if parsed.tzinfo else None
    except (OverflowError, ValueError):
        return None


def mapped_mobile(resource):
    """Read only purpose-specific extensions explicitly configured for the approved EHR."""
    urls = (settings.EHR_SMS_VERIFIED_EXTENSION, settings.EHR_SMS_DELAY_OPT_IN_EXTENSION,
            settings.EHR_SMS_VALID_UNTIL_EXTENSION)
    if not all(urls) or len(set(urls)) != len(urls) or resource.get("active") is False:
        return None
    candidates = []
    telecom = resource.get("telecom")
    if not isinstance(telecom, list):
        return None
    for point in telecom:
        if not isinstance(point, dict) or point.get("system") != "phone" or point.get("use") != "mobile":
            continue
        ext = point.get("extension") or []
        if not isinstance(ext, list):
            continue
        matches = [[e for e in ext if isinstance(e, dict) and e.get("url") == url] for url in urls]
        if not all(len(items) == 1 for items in matches):
            continue
        verified, allowed, until = (items[0] for items in matches)
        number = point.get("value")
        expiry = _instant(until.get("valueDateTime"))
        if (verified.get("valueBoolean") is True and allowed.get("valueBoolean") is True and expiry
                and isinstance(number, str) and re.fullmatch(r"\+[1-9][0-9]{1,14}", number)):
            period = point.get("period") or {}
            if not isinstance(period, dict):
                continue
            end = _instant(period.get("end"))
            start = _instant(period.get("start"))
            if ("end" in period and not end) or ("start" in period and (not start or start > datetime.utcnow())):
                continue
            candidates.append((number, min(expiry, end) if end else expiry))
    return candidates[0] if len(candidates) == 1 else None


def record_patient(db, connector, resource, deleted, eligible, source_version, now):
    if not connector or connector.vendor_id != "practice_fusion" or connector.type.lower() != "ehr":
        return
    patient = resource.get("id")
    if not isinstance(patient, str) or not patient:
        return
    key = (connector.clinic_id, connector.id, patient)
    row = db.get(PatientDelayContact, key, with_for_update=True)
    if row is None:
        row = PatientDelayContact(clinic_id=key[0], connector_id=key[1], patient_ref=patient)
        db.add(row)
    changed = _instant((resource.get("meta") or {}).get("lastUpdated"))
    if changed and row.source_at and changed < row.source_at:
        return
    valid = eligible and not deleted and changed and changed <= now
    conflict = row.source_at == changed and row.source_version and row.source_version != source_version
    contact = mapped_mobile(resource) if valid and not conflict else None
    row.mobile, row.valid_until = contact or (None, None)
    row.source_version = source_version
    row.source_at = changed if changed and changed <= now else now


def patient_destination(db, clinic, visit_id, patient_ref):
    if not patient_ref or not visit_id:
        return None
    now = datetime.utcnow()
    # Numeric identifiers can repeat across EHRs. Resolve the visit and patient together.
    visits = db.query(EvidenceModel).filter_by(clinic_id=clinic.id, resource_kind="Encounter",
                                               external_record_id=visit_id).order_by(EvidenceModel.version.desc()).all()
    latest = {}
    for visit in visits:
        latest.setdefault(visit.source_connector, visit)
    if len(latest) != 1:
        return None
    visit = next(iter(latest.values()))
    facts = json.loads(visit.fact_value_str or "{}")
    updated = _instant(facts.get("last_updated"))
    if not updated or updated > now:
        return None
    # A delayed or conflicting encounter version cannot establish the current visit owner.
    for prior in visits[1:]:
        prior_at = _instant(json.loads(prior.fact_value_str or "{}").get("last_updated"))
        if prior_at is None or prior_at >= updated:
            return None
    if (visit.tombstone or facts.get("quality_state") != "VALID"
            or facts.get("subject_reference") != f"Patient/{patient_ref}"):
        return None
    connector = db.query(ConnectorModel).filter_by(id=visit.source_connector, clinic_id=clinic.id,
                                                   state="AUTHORIZED_READY", vendor_id="practice_fusion").with_for_update().first()
    if (not connector or connector.type.lower() != "ehr" or connector.failure_code
            or not {"Patient", "Encounter"} <= set(connector.permitted_resources or [])):
        return None
    probe = db.query(ConnectorProbeModel).filter_by(clinic_id=clinic.id, connector_id=connector.id).order_by(
        ConnectorProbeModel.probed_at.desc(), ConnectorProbeModel.id.desc()).first()
    oldest = now - timedelta(hours=1)
    if (not probe or probe.outcome != "verified" or not oldest <= probe.probed_at <= now
            or not connector.last_sync or not oldest <= connector.last_sync <= now):
        return None
    row = db.get(PatientDelayContact, (clinic.id, connector.id, patient_ref), with_for_update=True)
    if not row or not row.source_at or not row.valid_until or not row.source_at <= now < row.valid_until:
        return None
    return row.mobile
