"""Clinic membership, directed messages and administrative announcements."""
from app.core.authorization_errors import AuthorizationRefusal, scoped_lookup_error
from datetime import timezone
from typing import Optional
from uuid import UUID

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import and_, case, func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.case_scope import selected_clinic
from app.api.deps import get_current_user
from app.api.permissions import PermissionRouter, effective_permissions
from app.core.permission_catalog import ORG
from app.db.database import get_db
from app.models.authorization import RolePermission, UserRoleAssignment
from app.models.clinic import ClinicModel
from app.models.clinic_message import ClinicMessage, ClinicMessageRead
from app.models.user import User

router = PermissionRouter()


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    request_id: UUID


class ReadMessages(BaseModel):
    message_ids: list[int] = Field(min_length=1, max_length=200)
    peer_id: Optional[int] = None  # null selects the clinic announcement thread


def members(db, clinic):
    return db.query(User).join(UserRoleAssignment, UserRoleAssignment.user_id == User.id).join(
        RolePermission, RolePermission.role == UserRoleAssignment.role).filter(
            User.org_id == clinic.org_id, User.is_active.is_(True), UserRoleAssignment.active.is_(True),
            UserRoleAssignment.role == User.role, RolePermission.permission == "pasme.websocket_chat",
            or_(User.clinic_id == clinic.id, User.role == ORG))


def chat_clinic(db, actor, clinic_id):
    clinic = selected_clinic(db, actor, clinic_id)
    if (clinic.status or "").lower() != "active" or "pasme.websocket_chat" not in effective_permissions(db, actor):
        raise AuthorizationRefusal(403, "Access denied")
    return clinic


@router.get("/contacts")
def contacts(clinic_id: str, db: Session = Depends(get_db), actor: User = Depends(get_current_user)):
    clinic = chat_clinic(db, actor, clinic_id)
    return [{"id": u.id, "name": u.full_name or u.email, "role": u.role}
            for u in members(db, clinic).filter(User.id != actor.id).order_by(User.full_name, User.id)]


def view(row):
    timestamp = row.created_at
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return {"id": row.id, "sender_id": row.sender_id, "recipient_id": row.recipient_id,
            "clinic_id": row.clinic_id, "text": row.body, "created_at": timestamp.isoformat()}


def incoming(db, clinic, actor):
    return db.query(ClinicMessage).filter_by(clinic_id=clinic.id, org_id=clinic.org_id).filter(
        ClinicMessage.sender_id != actor.id, or_(ClinicMessage.recipient_id == actor.id,
                                                 ClinicMessage.recipient_id.is_(None)))


def unread_rows(db, clinic, actor):
    seen = db.query(ClinicMessageRead.message_id).filter(
        ClinicMessageRead.message_id == ClinicMessage.id, ClinicMessageRead.user_id == actor.id).exists()
    return incoming(db, clinic, actor).filter(ClinicMessage.track_reads.is_(True), ~seen)


def unread_by_thread(db, clinic, actor):
    peer = case((ClinicMessage.recipient_id.is_(None), None), else_=ClinicMessage.sender_id)
    return [{"peer_id": sender, "count": count} for sender, count in
            unread_rows(db, clinic, actor).with_entities(peer, func.count(ClinicMessage.id)).group_by(peer)]


@router.get("/inbox")
def inbox(clinic_id: str, db: Session = Depends(get_db), actor: User = Depends(get_current_user)):
    clinic = chat_clinic(db, actor, clinic_id)
    if "clinic_chat.messages" not in effective_permissions(db, actor):
        raise AuthorizationRefusal(403, "Access denied")
    counts = unread_by_thread(db, clinic, actor)
    rows = incoming(db, clinic, actor).outerjoin(User, ClinicMessage.sender_id == User.id).add_columns(
        User.full_name, User.email).order_by(ClinicMessage.id.desc()).limit(40)
    return {"unread_count": sum(t["count"] for t in counts), "items": [
        {**view(row), "sender_name": name or email or "Former clinic member"} for row, name, email in rows]}


@router.post("/read")
def mark_read(clinic_id: str, body: ReadMessages, db: Session = Depends(get_db), actor: User = Depends(get_current_user)):
    clinic = chat_clinic(db, actor, clinic_id)
    if "clinic_chat.messages" not in effective_permissions(db, actor):
        raise AuthorizationRefusal(403, "Access denied")
    ids = set(body.message_ids)
    thread = (ClinicMessage.recipient_id.is_(None) if body.peer_id is None else
              and_(ClinicMessage.sender_id == body.peer_id, ClinicMessage.recipient_id == actor.id))
    rows = incoming(db, clinic, actor).filter(thread, ClinicMessage.id.in_(ids)).with_entities(
        ClinicMessage.id, ClinicMessage.track_reads).all()
    if len(rows) != len(ids):
        missing = ids.difference(mid for mid, _ in rows)
        if db.query(ClinicMessage.id).filter(ClinicMessage.id.in_(missing)).first():
            raise AuthorizationRefusal(404, "Not found")
        raise HTTPException(404, "Not found")
    receipts = [{"user_id": actor.id, "message_id": mid} for mid, tracked in rows if tracked]
    if receipts:
        if db.get_bind().dialect.name == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
        else:
            from sqlalchemy.dialects.sqlite import insert
        db.execute(insert(ClinicMessageRead).values(receipts).on_conflict_do_nothing(
            index_elements=["user_id", "message_id"]))
        db.commit()
    return {"read": len(receipts)}


@router.get("/messages")
def messages(clinic_id: str, before: Optional[int] = Query(None, ge=1), after: Optional[int] = Query(None, ge=0),
             paged: bool = False, limit: int = Query(100, ge=1, le=200),
             peer_id: Optional[int] = None, announcements_only: bool = False,
             db: Session = Depends(get_db), actor: User = Depends(get_current_user)):
    clinic = chat_clinic(db, actor, clinic_id)
    q = db.query(ClinicMessage).filter_by(org_id=clinic.org_id, clinic_id=clinic.id).filter(
        or_(ClinicMessage.sender_id == actor.id, ClinicMessage.recipient_id == actor.id,
            ClinicMessage.recipient_id.is_(None)))
    if before is not None and after is not None:
        raise HTTPException(422, "Choose one cursor direction")
    if peer_id is not None and announcements_only:
        raise HTTPException(422, "Choose one conversation")
    if announcements_only:
        q = q.filter(ClinicMessage.recipient_id.is_(None))
    elif peer_id is not None:
        q = q.filter(or_(and_(ClinicMessage.sender_id == actor.id, ClinicMessage.recipient_id == peer_id),
                         and_(ClinicMessage.sender_id == peer_id, ClinicMessage.recipient_id == actor.id)))
    if before is not None:
        q = q.filter(ClinicMessage.id < before)
    if after is not None:
        q = q.filter(ClinicMessage.id > after)
    ordering = ClinicMessage.id.asc() if after is not None else ClinicMessage.id.desc()
    rows = q.order_by(ordering).limit(limit + 1).all()
    page = rows[:limit]
    if after is None:
        page.reverse()
    items = [view(row) for row in page]
    if not paged:
        return items
    if page:
        unread = {mid for mid, in unread_rows(db, clinic, actor).filter(
            ClinicMessage.id.in_([r.id for r in page])).with_entities(ClinicMessage.id)}
        for item in items:
            item["unread"] = item["id"] in unread
    return {"messages": items, "unread_threads": unread_by_thread(db, clinic, actor), "next_after": page[-1].id if page else (after or 0),
            "next_before": page[0].id if page else before, "has_more": len(rows) > limit}


async def deliver(db, actor, clinic, recipient_id, body):
    from app.api.v1.endpoints.pasme import manager
    content = body.text.strip()
    if not content:
        raise HTTPException(422, "Enter a message")
    # Serialize ID allocation with commit in each room so a forward cursor cannot
    # pass a lower, still-uncommitted message in PostgreSQL.
    db.query(ClinicModel.id).filter_by(id=clinic.id, org_id=clinic.org_id).with_for_update().one()
    request_id = str(body.request_id)
    row = ClinicMessage(org_id=clinic.org_id, clinic_id=clinic.id, sender_id=actor.id, recipient_id=recipient_id,
                        request_id=request_id, body=content)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        saved = db.query(ClinicMessage).filter_by(sender_id=actor.id, request_id=request_id).first()
        if not saved:
            raise
        if (saved.org_id, saved.clinic_id, saved.recipient_id, saved.body) != (
                clinic.org_id, clinic.id, recipient_id, content):
            raise HTTPException(409, "Message request already used")
        return view(saved)
    result = view(row)
    manager.notify(clinic.id, actor.id, recipient_id)
    return result


@router.post("/direct/{recipient_id}")
async def direct_message(recipient_id: int, clinic_id: str, body: MessageIn,
                         db: Session = Depends(get_db), actor: User = Depends(get_current_user)):
    clinic = chat_clinic(db, actor, clinic_id)
    if actor.id == recipient_id or not members(db, clinic).filter(User.id == recipient_id).first():
        raise scoped_lookup_error(db, User.id, recipient_id)
    return await deliver(db, actor, clinic, recipient_id, body)


@router.post("/announcements")
async def announce(clinic_id: str, body: MessageIn, db: Session = Depends(get_db), actor: User = Depends(get_current_user)):
    clinic = chat_clinic(db, actor, clinic_id)
    return await deliver(db, actor, clinic, None, body)
