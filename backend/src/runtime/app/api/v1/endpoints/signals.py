from app.core.authorization_errors import AuthorizationRefusal, scoped_lookup_error
from typing import Optional
from datetime import datetime, timedelta, timezone
from app.api.permissions import PermissionRouter
from app.models.user import UserRole
from app.api.deps import RoleChecker
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends
from sqlalchemy.orm import Session
import asyncio
import json

from app.services.simulation_engine import simulation_engine
from app.db.database import get_db
from app.models.signal import SignalModel
from app.models.governance_storage import RecommendationModel, HumanDecisionModel
from app.services.risk_level_evaluator import current_evaluation, current_level
from app.services.revenue_intelligence_engine import dependency_for_signal

router = PermissionRouter()


def _scoped_signal_query(db: Session, actor):
    """Signals visible to the actor: all for System Administrators, otherwise the
    actor's organization, narrowed to the actor's clinic for clinic-scoped roles."""
    from app.core.config import settings
    q = db.query(SignalModel)
    if getattr(settings, "SOURCE_PROFILE", "") == "workbook" or not getattr(settings, "ENABLE_PRACTICE_FUSION", False):
        q = q.filter(~SignalModel.source.ilike("%practice%"))
    if actor.role == UserRole.SYSTEM_ADMINISTRATOR.value:
        return q
    org_id = getattr(actor, "org_id", None)
    if not org_id or org_id == "UNASSIGNED":
        raise AuthorizationRefusal(status_code=403, detail="Missing required organization scope")
    q = q.filter(SignalModel.org_id == org_id)
    if actor.role == UserRole.CLINIC_MANAGER.value:
        clinic_id = getattr(actor, "clinic_id", None)
        if not clinic_id:
            raise AuthorizationRefusal(status_code=403, detail="Missing required clinic scope")
        q = q.filter(SignalModel.clinic_id == clinic_id)
    return q


def _journey_id(signal: SignalModel):
    metadata = signal.metadata_data or {}
    return metadata.get("correlation_id") or metadata.get("pipeline_event_id")


def _recorded_decisions_by_journey(db: Session, signals):
    """Map journey_id -> latest recorded human decision for the signals' recommendations."""
    journey_ids = {j for j in (_journey_id(s) for s in signals) if j}
    if not journey_ids:
        return {}
    recs = db.query(RecommendationModel).filter(RecommendationModel.journey_id.in_(journey_ids)).all()
    rec_to_journey = {r.recommendation_id: r.journey_id for r in recs}
    if not rec_to_journey:
        return {}
    decisions = db.query(HumanDecisionModel).filter(
        HumanDecisionModel.recommendation_id.in_(list(rec_to_journey)),
        HumanDecisionModel.status == "RECORDED",
    ).all()
    result = {}
    for d in decisions:
        journey = rec_to_journey.get(d.recommendation_id)
        current = result.get(journey)
        if current is None or str(d.decision_timestamp or "") > str(current["decision_timestamp"] or ""):
            result[journey] = {
                "decision_id": d.decision_id,
                "recommendation_id": d.recommendation_id,
                "decision_type": d.decision_type,
                "decision_timestamp": d.decision_timestamp,
            }
    return result


RECENT_SIGNAL_LIMIT = 100
OPEN_SIGNAL_LIMIT = 500
_NOT_ACTIONABLE = ("None required.", "Monitor progress.", "NO_RECOMMENDATION", "")


def _review_status(signal: SignalModel) -> str:
    return ((signal.metadata_data or {}).get("review_state") or {}).get("status", "active")


def _to_utc_dt(val) -> Optional[datetime]:
    if val is None:
        return None
    if isinstance(val, str):
        try:
            dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
        except Exception:
            return None
    elif isinstance(val, datetime):
        dt = val
    else:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt


def _is_open(signal: SignalModel, decisions) -> bool:
    """Open = no human decision recorded and not dismissed."""
    return decisions.get(_journey_id(signal)) is None and _review_status(signal) != "dismissed"


def _is_open_at_cutoff(signal: SignalModel, decisions: dict, cutoff_dt: datetime) -> bool:
    """Open queue at cutoff: created at or before cutoff, not dismissed before cutoff,
    and no human decision recorded on its journey at or before cutoff."""
    sig_time = _to_utc_dt(signal.timestamp)
    cutoff_utc = _to_utc_dt(cutoff_dt)
    if sig_time and cutoff_utc and sig_time > cutoff_utc:
        return False

    meta = signal.metadata_data or {}
    review = meta.get("review_state") or {}
    if review.get("status") == "dismissed":
        dismissed_at = _to_utc_dt(review.get("at"))
        if dismissed_at and cutoff_utc and dismissed_at <= cutoff_utc:
            return False
        if not dismissed_at:
            return False

    jid = _journey_id(signal)
    dec = decisions.get(jid)
    if dec:
        dec_time = _to_utc_dt(dec.get("decision_timestamp"))
        if dec_time and cutoff_utc and dec_time <= cutoff_utc:
            return False
        if not dec_time:
            return False

    return True


def _signal_matches_provider(signal: SignalModel, target_provider: Optional[str], encounter_providers: dict) -> bool:
    if not target_provider or target_provider.lower().strip() in ("all", "all providers", "", "*"):
        return True
    target = target_provider.lower().strip()
    target_clean = target.replace("dr.", "").replace("dr ", "").strip()

    meta = signal.metadata_data or {}
    for field in ("provider", "provider_id", "doctor_name", "doctor"):
        val = str(meta.get(field) or "").lower()
        if val and (target in val or target_clean in val):
            return True

    eid = meta.get("encounter_id")
    if eid and eid in encounter_providers:
        val = encounter_providers[eid].lower()
        if target in val or target_clean in val:
            return True

    return False


def _actionable(signal: SignalModel) -> bool:
    return bool(signal.recommended_action) and signal.recommended_action not in _NOT_ACTIONABLE


def _exposure(signal: SignalModel):
    """(amount, currency) of a signal's estimated exposure, or (None, None) when not established."""
    import re
    amount = getattr(signal, "exposure_amount", None)
    currency = getattr(signal, "exposure_currency", None) or (signal.metadata_data or {}).get("currency")
    if amount is None:
        text = signal.estimated_financial_exposure or ""
        match = re.search(r"([0-9]+(?:\.[0-9]+)?)", text.replace(",", ""))
        if match:
            amount = float(match.group(1))
        code = re.search(r"\b([A-Z]{3})\b", text)
        currency = currency or (code.group(1) if code else None)
    if amount is None or not currency:
        return None, None
    return float(amount), currency


def _count_trend(current: int, previous: Optional[int], rising_is_good: Optional[bool]) -> dict:
    """Change against the earlier cutoff. Without history at that cutoff the trend is unavailable;
    from a verified zero the count change is shown without a percentage."""
    if previous is None:
        return {"trend": None, "trend_up": None, "trend_good": None, "previous": None}
    diff = current - previous
    if previous == 0:
        trend = f"+{diff}" if diff >= 0 else str(diff)
    else:
        pct = diff / previous * 100
        if abs(pct) > 999:
            trend = ">+999%" if pct > 0 else "<-999%"
        else:
            whole = int(round(pct))
            trend = f"+{whole}%" if whole >= 0 else f"{whole}%"
    good = None if diff == 0 or rising_is_good is None else (diff > 0) == rising_is_good
    return {"trend": trend, "trend_up": diff >= 0, "trend_good": good, "previous": previous}


def _summary_payload(signals, decisions, cutoff_dt, prior_cutoff_dt, now_utc, now_clinic, is_uae) -> dict:
    """Card values at the reporting cutoff, each compared with the same measure at the earlier
    cutoff (open queue at both times; decisions and patient events recorded by each time)."""
    def level(s):
        return current_level(s.risk_level, s.metadata_data)

    def measures(cut):
        open_now = [s for s in signals if _is_open_at_cutoff(s, decisions, cut)]
        awaiting = [s for s in open_now if _actionable(s)]
        decided = 0
        for s in signals:
            dec = decisions.get(_journey_id(s))
            dec_time = _to_utc_dt(dec.get("decision_timestamp")) if dec else None
            if dec and (dec_time is None or dec_time <= cut):
                decided += 1
        return {
            "active": len(open_now),
            "awaiting": awaiting,
            "critical": sum(1 for s in open_now if level(s) == "Critical"),
            "critical_awaiting": sum(1 for s in awaiting if level(s) == "Critical"),
            "high": sum(1 for s in open_now if level(s) == "High"),
            "patient_flow": sum(1 for s in signals if s.type in ("EHR", "Patient")
                                and (not s.timestamp or _to_utc_dt(s.timestamp) <= cut)),
            "actions": decided,
        }

    now = measures(cutoff_dt)
    has_history = any(s.timestamp and _to_utc_dt(s.timestamp) <= prior_cutoff_dt for s in signals)
    prev = measures(prior_cutoff_dt) if has_history else None

    def prev_of(key):
        return prev[key] if prev else None

    totals: dict = {}
    known = 0
    for s in now["awaiting"]:
        amount, currency = _exposure(s)
        if amount is not None:
            totals[currency] = round(totals.get(currency, 0.0) + amount, 2)
            known += 1

    active_trend = _count_trend(now["active"], prev_of("active"), None)
    clinic_ts_str = f"{now_clinic.strftime('%H:%M')} GST" if is_uae else f"{now_utc.strftime('%H:%M')} UTC"
    return {
        "active_signals": now["active"],
        "awaiting_decision": len(now["awaiting"]),
        "patient_flow": now["patient_flow"],
        "critical_events": now["critical"],
        "high_events": now["high"],
        "critical_awaiting": now["critical_awaiting"],
        "actions_taken": now["actions"],
        "awaiting_exposure": {"totals": totals, "known_count": known, "count": len(now["awaiting"])},
        "prior_active_signals": prev_of("active"),
        "trend": active_trend["trend"],
        "trend_up": active_trend["trend_up"],
        "card_trends": {
            "active_signals": active_trend,
            "patient_flow": _count_trend(now["patient_flow"], prev_of("patient_flow"), None),
            "critical_events": _count_trend(now["critical"], prev_of("critical"), False),
            "actions_taken": _count_trend(now["actions"], prev_of("actions"), True),
        },
        "history_available": has_history,
        "server_timestamp": now_utc.isoformat(),
        "reporting_cutoff": cutoff_dt.isoformat(),
        "clinic_timestamp": clinic_ts_str,
        "clinic_timezone": "Asia/Dubai" if is_uae else "UTC",
    }


@router.get("/summary")
def get_signal_summary(
    provider: Optional[str] = None,
    date_range: Optional[str] = None,
    cutoff: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user=Depends(RoleChecker([
        UserRole.CLINIC_MANAGER.value,
        UserRole.ORGANIZATION_ADMINISTRATOR.value,
        UserRole.SYSTEM_ADMINISTRATOR.value
    ]))
):
    """Authoritative dashboard card counts with provider and reporting cutoff filtering."""
    from app.core.config import settings
    is_uae = getattr(settings, "DEPLOYMENT_REGION", "") == "UAE" or getattr(settings, "CLINIC_TIMEZONE", "") == "GST"
    clinic_tz = timezone(timedelta(hours=4)) if is_uae else timezone.utc
    now_utc = datetime.now(timezone.utc)
    now_clinic = now_utc.astimezone(clinic_tz)

    # 1. Determine reporting cutoff & prior cutoff
    if cutoff:
        cutoff_dt = _to_utc_dt(cutoff) or now_utc
        prior_cutoff_dt = cutoff_dt - timedelta(days=1)
    elif date_range:
        dr = date_range.lower().strip()
        if dr in ("today", "current"):
            cutoff_dt = now_utc
            prior_cutoff_dt = now_utc - timedelta(days=1)
        elif dr in ("yesterday",):
            yesterday_clinic_end = (now_clinic - timedelta(days=1)).replace(
                hour=23, minute=59, second=59, microsecond=999999
            )
            cutoff_dt = yesterday_clinic_end.astimezone(timezone.utc)
            prior_cutoff_dt = (yesterday_clinic_end - timedelta(days=1)).astimezone(timezone.utc)
        elif dr in ("last 7 days", "7d", "last_7_days"):
            cutoff_dt = now_utc
            prior_cutoff_dt = now_utc - timedelta(days=7)
        elif dr in ("last 30 days", "30d", "last_30_days"):
            cutoff_dt = now_utc
            prior_cutoff_dt = now_utc - timedelta(days=30)
        else:
            cutoff_dt = now_utc
            prior_cutoff_dt = now_utc - timedelta(days=1)
    else:
        cutoff_dt = now_utc
        prior_cutoff_dt = now_utc - timedelta(days=1)

    scoped_signals = _scoped_signal_query(db, current_user).all()

    encounter_providers = {}
    enc_ids = [
        s.metadata_data.get("encounter_id")
        for s in scoped_signals
        if s.metadata_data and s.metadata_data.get("encounter_id")
    ]
    if enc_ids:
        try:
            from app.models.encounter import EncounterModel
            encs = db.query(
                EncounterModel.id, EncounterModel.provider_id
            ).filter(EncounterModel.id.in_(enc_ids)).all()
            for row in encs:
                encounter_providers[row.id] = row.provider_id or ""
        except Exception:
            pass

    signals = [s for s in scoped_signals if _signal_matches_provider(s, provider, encounter_providers)
               and not (s.metadata_data or {}).get("notification")]  # bell notifications are not signals
    decisions = _recorded_decisions_by_journey(db, signals)
    return _summary_payload(signals, decisions, cutoff_dt, prior_cutoff_dt, now_utc, now_clinic, is_uae)


@router.get("")
@router.get("/")
def get_historical_signals(
    provider: Optional[str] = None,
    date_range: Optional[str] = None,
    cutoff: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user=Depends(RoleChecker([
        UserRole.CLINIC_MANAGER.value,
        UserRole.ORGANIZATION_ADMINISTRATOR.value,
        UserRole.SYSTEM_ADMINISTRATOR.value
    ]))
):
    """The newest signals plus every open signal that carries a recommendation, scoped by provider/cutoff."""
    from app.core.config import settings
    is_uae = getattr(settings, "DEPLOYMENT_REGION", "") == "UAE" or getattr(settings, "CLINIC_TIMEZONE", "") == "GST"
    clinic_tz = timezone(timedelta(hours=4)) if is_uae else timezone.utc
    now_utc = datetime.now(timezone.utc)
    now_clinic = now_utc.astimezone(clinic_tz)

    if cutoff:
        cutoff_dt = _to_utc_dt(cutoff) or now_utc
    elif date_range:
        dr = date_range.lower().strip()
        if dr in ("yesterday",):
            yesterday_clinic_end = (now_clinic - timedelta(days=1)).replace(
                hour=23, minute=59, second=59, microsecond=999999
            )
            cutoff_dt = yesterday_clinic_end.astimezone(timezone.utc)
        else:
            cutoff_dt = now_utc
    else:
        cutoff_dt = now_utc

    scoped = _scoped_signal_query(db, current_user)
    all_scoped = scoped.all()

    encounter_providers = {}
    enc_ids = [
        s.metadata_data.get("encounter_id")
        for s in all_scoped
        if s.metadata_data and s.metadata_data.get("encounter_id")
    ]
    if enc_ids:
        try:
            from app.models.encounter import EncounterModel
            encs = db.query(
                EncounterModel.id, EncounterModel.provider_id
            ).filter(EncounterModel.id.in_(enc_ids)).all()
            for row in encs:
                encounter_providers[row.id] = row.provider_id or ""
        except Exception:
            pass

    filtered_scoped = [
        s for s in all_scoped
        if _signal_matches_provider(s, provider, encounter_providers)
        and (not s.timestamp or _to_utc_dt(s.timestamp) <= cutoff_dt)
    ]
    filtered_scoped_ids = {s.id for s in filtered_scoped}

    recent = [s for s in scoped.order_by(SignalModel.timestamp.desc()).limit(RECENT_SIGNAL_LIMIT).all() if s.id in filtered_scoped_ids]
    recent_ids = {s.id for s in recent}
    candidates = [
        s for s in (
            scoped.filter(
                SignalModel.recommended_action.isnot(None),
                SignalModel.recommended_action.notin_(_NOT_ACTIONABLE)
            ).order_by(SignalModel.priority_score.desc(), SignalModel.timestamp.desc()).all()
        )
        if s.id in filtered_scoped_ids and s.id not in recent_ids
    ]
    candidate_decisions = _recorded_decisions_by_journey(db, candidates)
    older_open = [s for s in candidates if _is_open_at_cutoff(s, candidate_decisions, cutoff_dt)][:OPEN_SIGNAL_LIMIT]
    signals = recent + older_open
    decisions = _recorded_decisions_by_journey(db, signals)
    result = []
    for s in signals:
        meta = s.metadata_data or {}
        dec = decisions.get(_journey_id(s))
        decision_status = dec["decision_type"] if dec else None

        import re
        from app.core.config import get_deployment_currency
        curr = getattr(s, "exposure_currency", None) or meta.get("currency") or get_deployment_currency()
        raw_exp = s.estimated_financial_exposure or ""
        exp_amount = getattr(s, "exposure_amount", None)
        if exp_amount is None and raw_exp:
            m = re.search(r'([0-9]+(?:\.[0-9]+)?)', raw_exp)
            exp_amount = float(m.group(1)) if m else None
        # Re-evaluated now from the stored source inputs: level, time left, problem, reason and action.
        risk = current_evaluation(meta)

        origin = meta.get("origin")
        if not origin:
            if s.source in ("UAE Billing Workbook", "DHPO", "Sentinel UAE Governance Engine") or "WB" in str(s.id) or meta.get("claim_id"):
                origin = {
                    "kind": "workbook",
                    "import_id": "REC-WB-DXB-01",
                    "sheet": "Claims" if (meta.get("claim_id") or s.type == "Claim") else "Encounters",
                    "external_record_id": meta.get("claim_id") or meta.get("encounter_id") or s.id,
                    "connector_instance_id": None
                }
            elif "Practice Fusion" in str(s.source) or "Twilio" in str(s.source) or "Outlook" in str(s.source):
                origin = {
                    "kind": "simulator",
                    "import_id": None,
                    "sheet": None,
                    "external_record_id": s.id,
                    "connector_instance_id": None
                }
            else:
                origin = {
                    "kind": "unknown",
                    "import_id": None,
                    "sheet": None,
                    "external_record_id": s.id,
                    "connector_instance_id": None
                }

        result.append({
            "decision": dec,
            "id": s.id,
            "origin": origin,
            "source": s.source,
            "type": s.type,
            "message": s.message,
            "timestamp": s.timestamp.isoformat() if s.timestamp else None,
            "metadata": s.metadata_data,
            "risk_level": risk["level"] if risk else current_level(s.risk_level, meta),
            "risk_evaluation": risk,
            "problem": (risk["problem"] if risk and risk.get("problem") else s.problem) or "Appointment marked as no-show",
            "reason": (risk["reason"] if risk and risk.get("reason") else s.reason) or "Reason unavailable",
            "business_impact": s.business_impact,
            "recommended_action": risk["recommended_action"] if risk else s.recommended_action,
            "expected_outcome": risk["expected_outcome"] if risk else s.expected_outcome,
            "primary_context": s.primary_context,
            "secondary_context": s.secondary_context,
            "context_confidence": s.context_confidence,
            "context_reason": s.context_reason,
            "revenue_risk_category": s.revenue_risk_category,
            "estimated_financial_exposure": s.estimated_financial_exposure,
            "exposure_amount": exp_amount,
            "exposure_currency": curr,
            "currency": curr,
            "revenue_confidence": s.revenue_confidence,
            "operational_dependency": s.operational_dependency or dependency_for_signal(meta.get("risk_kind"), s.message),
            "explainability_log": getattr(s, "explainability_log", None),
            "priority_score": getattr(s, "priority_score", None),
            # Review state (active / dismissed) and the recorded human decision, kept separate.
            "status": _review_status(s),
            "decision_status": decision_status,
            "decision_id": dec["decision_id"] if dec else None,
        })
    return result


@router.get("/daily-stats")
def get_daily_signal_stats(days: int = 7, db: Session = Depends(get_db),
                           current_user=Depends(RoleChecker([UserRole.CLINIC_MANAGER.value,
                                                             UserRole.ORGANIZATION_ADMINISTRATOR.value,
                                                             UserRole.SYSTEM_ADMINISTRATOR.value]))):
    """Per-day counts for the dashboard cards over the last `days` days (UTC, today last):
    signals received, EHR/patient signals, critical or high signals, and human decisions recorded."""
    from datetime import datetime, timedelta, timezone
    days = max(2, min(days, 31))
    today = datetime.now(timezone.utc).date()
    first_day = today - timedelta(days=days - 1)
    buckets = {(first_day + timedelta(days=i)).isoformat(): {"signals": 0, "patient_flow": 0, "critical": 0, "decisions": 0}
               for i in range(days)}

    scoped = _scoped_signal_query(db, current_user)
    window_start = datetime.combine(first_day, datetime.min.time())
    for s in scoped.filter(SignalModel.timestamp >= window_start).all():
        key = s.timestamp.date().isoformat() if s.timestamp else None
        if key not in buckets:
            continue
        buckets[key]["signals"] += 1
        if s.type in ("EHR", "Patient"):
            buckets[key]["patient_flow"] += 1
        if current_level(s.risk_level, s.metadata_data) in ("Critical", "High"):
            buckets[key]["critical"] += 1

    journeys = {j for j in (_journey_id(s) for s in scoped.all()) if j}
    if journeys:
        rec_ids = [r.recommendation_id for r in
                   db.query(RecommendationModel).filter(RecommendationModel.journey_id.in_(journeys)).all()]
        if rec_ids:
            for d in db.query(HumanDecisionModel).filter(HumanDecisionModel.recommendation_id.in_(rec_ids),
                                                         HumanDecisionModel.status == "RECORDED").all():
                key = str(d.decision_timestamp or "")[:10]
                if key in buckets:
                    buckets[key]["decisions"] += 1

    return {"days": [{"date": k, **v} for k, v in buckets.items()]}


_REVIEW_ROLES = [UserRole.CLINIC_MANAGER.value, UserRole.ORGANIZATION_ADMINISTRATOR.value,
                 UserRole.SYSTEM_ADMINISTRATOR.value]


def _record_review_state(db: Session, actor, signal_id: str, status: str, label: str):
    """Store an acknowledge/dismiss on the signal (by whom, when) and write an audit entry
    under the signed-in user. This is not a governed human decision on the recommendation."""
    from datetime import datetime, timezone
    from app.services.data_audit_engine import data_audit_engine
    signal = _scoped_signal_query(db, actor).filter(SignalModel.id == signal_id).first()
    if not signal:
        raise scoped_lookup_error(db, SignalModel.id, signal_id)
    metadata = dict(signal.metadata_data or {})
    metadata["review_state"] = {
        "status": status,
        "by": actor.email,
        "at": datetime.now(timezone.utc).isoformat(),
    }
    signal.metadata_data = metadata  # reassign so the JSON change is persisted
    data_audit_engine._log_internal(
        db, user_system=actor.email, action=f"{label} signal {signal_id}",
        module="SignalReview", correlation_id=signal_id, should_commit=False)
    db.commit()
    return {"id": signal_id, "status": status, "by": actor.email, "at": metadata["review_state"]["at"]}


@router.post("/{signal_id}/acknowledge")
def acknowledge_signal(signal_id: str, db: Session = Depends(get_db),
                       current_user=Depends(RoleChecker(_REVIEW_ROLES))):
    return _record_review_state(db, current_user, signal_id, "acknowledged", "Acknowledged")


@router.post("/{signal_id}/dismiss")
def dismiss_signal(signal_id: str, db: Session = Depends(get_db),
                   current_user=Depends(RoleChecker(_REVIEW_ROLES))):
    return _record_review_state(db, current_user, signal_id, "dismissed", "Dismissed")


@router.post("/{signal_id}/evidence-retrieval")
def retrieve_signal_evidence(signal_id: str, db: Session = Depends(get_db),
                             current_user=Depends(RoleChecker(_REVIEW_ROLES))):
    """Collects the evidence the payer needs for this signal's denied claim from the connected
    systems (EHR first, then the other sources) and stores the result on the signal. Anything that
    cannot be found raises a bell notification."""
    from app.services.evidence_retrieval import retrieve_claim_evidence
    signal = _scoped_signal_query(db, current_user).filter(SignalModel.id == signal_id).first()
    if signal is None:
        raise scoped_lookup_error(db, SignalModel.id, signal_id)
    retrieval = retrieve_claim_evidence(db, signal, requested_by=current_user.email)
    return {"signal_id": signal_id, "retrieval": retrieval,
            "risk_evaluation": current_evaluation(signal.metadata_data or {})}


@router.on_event("startup")
async def startup_event():
    # The live signal feed starts only with its own opt-in (checked inside start()).
    simulation_engine.start()
    # Patient Flow's synthetic visit events (synthetic mode only; checks its own conditions).
    simulation_engine.start_visit_generator()


@router.on_event("shutdown")
async def shutdown_event():
    simulation_engine.stop()


# Mounted without the router-level bearer-header dependency: browsers cannot send an
# Authorization header on a WebSocket, so the session token arrives as a query parameter
# and is validated here with the same rules as get_current_user.
ws_router = APIRouter()

STREAM_RECHECK_SECONDS = 15   # an open stream re-checks its session at least this often
_STREAM_ROLES = {UserRole.CLINIC_MANAGER.value, UserRole.ORGANIZATION_ADMINISTRATOR.value,
                 UserRole.SYSTEM_ADMINISTRATOR.value}


def _stream_visible_to(actor, message: str) -> bool:
    """Same scope rule as the signals list: the actor's organization (and clinic for clinic-scoped roles)."""
    from app.core.config import settings
    if getattr(settings, "SOURCE_PROFILE", "") == "workbook" or not getattr(settings, "ENABLE_PRACTICE_FUSION", False):
        if "practice fusion" in message.lower():
            return False
    if actor["role"] == UserRole.SYSTEM_ADMINISTRATOR.value:
        return True
    try:
        metadata = (json.loads(message) or {}).get("metadata") or {}
    except (ValueError, AttributeError):
        return False
    if not actor["org_id"] or metadata.get("org_id") != actor["org_id"]:
        return False
    if actor["role"] == UserRole.CLINIC_MANAGER.value:
        return bool(actor["clinic_id"]) and metadata.get("clinic_id") == actor["clinic_id"]
    return True


@ws_router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket, token: str = ""):
    origin = websocket.headers.get("origin")
    from app.core.config import settings
    from app.db.database import SessionLocal
    if not origin or origin not in settings.ALLOWED_WS_ORIGINS:
        await websocket.close(code=1008)
        return
    from app.services.session_service import SessionEnded, validate

    def current_actor():
        """The caller as the server sees them now (session alive, role and scope as stored), or None.
        Checked at connect, before every delivery and every 15 seconds, so logout, idle expiry,
        suspension and a role or clinic change stop the stream (MS-001 / PR #8 A3)."""
        db = SessionLocal()
        try:
            user, _ = validate(db, token)
            from app.api.permissions import effective_permissions, log_denial
            if "signals.websocket_endpoint" not in effective_permissions(db, user):
                log_denial(db, user, "signals.websocket_endpoint", "permission or assignment")
                return None
            return {"role": user.role, "org_id": getattr(user, "org_id", None),
                    "clinic_id": getattr(user, "clinic_id", None)}
        except SessionEnded:
            return None
        finally:
            db.close()

    actor = current_actor()
    if actor is None:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    q = asyncio.Queue()
    simulation_engine.add_client(q)
    try:
        while True:
            try:
                message = await asyncio.wait_for(q.get(), timeout=STREAM_RECHECK_SECONDS)
            except asyncio.TimeoutError:
                message = None
            actor = current_actor()
            if actor is None:
                await websocket.close(code=1008)
                return
            if message is not None and _stream_visible_to(actor, message):
                await websocket.send_text(message)
    except WebSocketDisconnect:
        pass
    finally:
        simulation_engine.remove_client(q)
