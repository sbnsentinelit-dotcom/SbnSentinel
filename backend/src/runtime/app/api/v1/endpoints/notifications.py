"""MS-001 Notification Center: the signals in the caller's scope as an inbox, with a read mark per
user. Two users see the same alert; when one marks it read, only that user's status changes."""
from app.core.authorization_errors import AuthorizationRefusal, scoped_lookup_error
from datetime import datetime
from typing import Optional

from app.api.permissions import PermissionRouter
from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.access import CLINIC_BOUND, is_platform, require_clinic, require_org, role_of
from app.db.database import get_db
from app.models.identity import NotificationReadModel, UserNotificationPreferences
from app.models.signal import SignalModel
from app.models.user import User

router = PermissionRouter()


def _scoped(db: Session, user: User):
    """Signals the caller is entitled to as notifications. A role outside the known roles (for example
    Unassigned after a role removal) has no inbox at all, rather than falling back to its organization."""
    from app.core.access import ORG_WIDE, PLATFORM
    if role_of(user) not in PLATFORM | ORG_WIDE | CLINIC_BOUND:
        raise AuthorizationRefusal(status_code=403, detail="You don't have permission to do this.")
    from sqlalchemy import and_, or_
    from app.models.clinic import ClinicDelivery
    from app.services.evidence_retrieval import NOTIFICATION_SOURCE
    delivered = db.query(ClinicDelivery.id).join(
        UserNotificationPreferences, UserNotificationPreferences.user_id == ClinicDelivery.user_id
    ).filter(ClinicDelivery.user_id == user.id, ClinicDelivery.channel == "desktop",
             ClinicDelivery.status == "AVAILABLE", ClinicDelivery.clinic_id == SignalModel.clinic_id,
             ClinicDelivery.source_id == SignalModel.id, UserNotificationPreferences.notify_desktop.is_(True)).exists()
    q = db.query(SignalModel).filter(or_(
        SignalModel.source.is_(None), SignalModel.source != NOTIFICATION_SOURCE, SignalModel.clinic_id.is_(None),
        and_(user.is_active is True, user.role == "Clinic Administrator",
             SignalModel.clinic_id == user.clinic_id, SignalModel.org_id == user.org_id, delivered)))
    if is_platform(user):
        return q
    q = q.filter(SignalModel.org_id == require_org(user))
    if role_of(user) in CLINIC_BOUND:
        q = q.filter(SignalModel.clinic_id == require_clinic(user, db))
    return q


def _signal(db: Session, user: User, signal_id: str) -> SignalModel:
    s = _scoped(db, user).filter(SignalModel.id == signal_id).first()
    if s is None:
        raise scoped_lookup_error(db, SignalModel.id, signal_id)
    return s


def _iso(d):
    return d.isoformat() + "Z" if d else None


@router.get("")
def inbox(status: str = "all", risk_level: Optional[str] = None, type: Optional[str] = None, limit: int = 50,
          db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Notifications newest first. status: all | unread | read; filter by risk level or type."""
    if status not in ("all", "unread", "read"):
        raise HTTPException(status_code=400, detail="status must be all, unread or read")
    reads = {r.signal_id: r.read_at for r in
             db.query(NotificationReadModel).filter(NotificationReadModel.user_id == current_user.id).all()}
    q = _scoped(db, current_user)
    if risk_level:
        q = q.filter(SignalModel.risk_level == risk_level)
    if type:
        q = q.filter(SignalModel.type == type)
    total_unread = sum(1 for (sid,) in q.with_entities(SignalModel.id).all() if sid not in reads)
    if status == "unread":
        q = q.filter(~SignalModel.id.in_(list(reads) or ["__none__"]))
    elif status == "read":
        q = q.filter(SignalModel.id.in_(list(reads) or ["__none__"]))
    rows = q.order_by(SignalModel.timestamp.desc()).limit(max(1, min(int(limit or 50), 200))).all()
    return {
        "unread_count": total_unread,
        "items": [{
            "id": s.id, "source": s.source, "type": s.type, "message": (s.type if current_user.role == "Read-Only Auditor" else s.message), "risk_level": s.risk_level,
            "timestamp": _iso(s.timestamp), "clinic_id": s.clinic_id,
            "read": s.id in reads, "read_at": _iso(reads.get(s.id)),
        } for s in rows],
    }


@router.post("/{signal_id}/read")
def mark_read(signal_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    _signal(db, current_user, signal_id)
    row = db.query(NotificationReadModel).filter(NotificationReadModel.user_id == current_user.id,
                                                 NotificationReadModel.signal_id == signal_id).first()
    if row is None:
        row = NotificationReadModel(user_id=current_user.id, signal_id=signal_id, read_at=datetime.utcnow())
        db.add(row)
        try:
            db.commit()
        except IntegrityError:          # the same user marked it read at the same moment elsewhere
            db.rollback()
            row = db.query(NotificationReadModel).filter(NotificationReadModel.user_id == current_user.id,
                                                         NotificationReadModel.signal_id == signal_id).first()
    return {"id": signal_id, "read": True, "read_at": _iso(row.read_at)}


@router.post("/{signal_id}/unread")
def mark_unread(signal_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    _signal(db, current_user, signal_id)
    db.query(NotificationReadModel).filter(NotificationReadModel.user_id == current_user.id,
                                           NotificationReadModel.signal_id == signal_id).delete()
    db.commit()
    return {"id": signal_id, "read": False, "read_at": None}


@router.post("/read-all")
def mark_all_read(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    have = {sid for (sid,) in db.query(NotificationReadModel.signal_id)
            .filter(NotificationReadModel.user_id == current_user.id).all()}
    now = datetime.utcnow()
    added = 0
    for (sid,) in _scoped(db, current_user).with_entities(SignalModel.id).all():
        if sid not in have:
            db.add(NotificationReadModel(user_id=current_user.id, signal_id=sid, read_at=now))
            added += 1
    db.commit()
    return {"marked": added}


class NotificationPreferences(BaseModel):
    notify_sms: bool = True
    notify_email: bool = False
    notify_desktop: bool = True
    notify_copay: bool = True
    reminder_interval: str = Field(default="24h", min_length=1, max_length=40)


@router.get("/preferences", response_model=NotificationPreferences)
def get_preferences(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    from app.models.settings import SettingsModel
    _scoped(db, current_user)
    row = db.get(UserNotificationPreferences, current_user.id)
    if row is None and current_user.org_id:
        q = db.query(SettingsModel).filter_by(org_id=current_user.org_id)
        row = q.filter_by(clinic_id=current_user.clinic_id).first() or q.filter_by(clinic_id=None).first()
    if row is None:
        return NotificationPreferences()
    return {k: getattr(row, k) for k in NotificationPreferences.model_fields if getattr(row, k) is not None}


@router.put("/preferences", response_model=NotificationPreferences)
def save_preferences(payload: NotificationPreferences, db: Session = Depends(get_db),
                     current_user: User = Depends(get_current_user)):
    from app.core.access import record
    _scoped(db, current_user)
    if db.get_bind().dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    values = payload.model_dump()
    stmt = insert(UserNotificationPreferences).values(user_id=current_user.id, **values)
    db.execute(stmt.on_conflict_do_update(index_elements=["user_id"], set_=values))
    record(db, current_user, "NOTIFICATION_PREFERENCES_UPDATED", "Notifications",
           target_type="user", target_id=current_user.id)
    db.commit()
    return payload
