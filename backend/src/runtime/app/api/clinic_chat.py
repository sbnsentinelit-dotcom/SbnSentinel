"""Clinic membership, directed messages and administrative announcements."""
from datetime import timezone
from typing import Optional
from uuid import UUID

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.case_scope import selected_clinic
from app.api.deps import get_current_user
from app.api.permissions import PermissionRouter, effective_permissions
from app.core.permission_catalog import ORG
from app.db.database import get_db
from app.models.authorization import RolePermission, UserRoleAssignment
from app.models.clinic_message import ClinicMessage
from app.models.user import User

router = PermissionRouter()


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    request_id: UUID


def members(db, clinic):
    return db.query(User).join(UserRoleAssignment, UserRoleAssignment.user_id == User.id).join(
        RolePermission, RolePermission.role == UserRoleAssignment.role).filter(
            User.org_id == clinic.org_id, User.is_active.is_(True), UserRoleAssignment.active.is_(True),
            UserRoleAssignment.role == User.role, RolePermission.permission == "pasme.websocket_chat",
            or_(User.clinic_id == clinic.id, User.role == ORG))


def chat_clinic(db, actor, clinic_id):
    clinic = selected_clinic(db, actor, clinic_id)
    if (clinic.status or "").lower() != "active" or "pasme.websocket_chat" not in effective_permissions(db, actor):
        raise HTTPException(403, "Access denied")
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


@router.get("/messages")
def messages(clinic_id: str, before: Optional[int] = None, limit: int = Query(100, ge=1, le=200),
             db: Session = Depends(get_db), actor: User = Depends(get_current_user)):
    clinic = chat_clinic(db, actor, clinic_id)
    q = db.query(ClinicMessage).filter_by(org_id=clinic.org_id, clinic_id=clinic.id).filter(
        or_(ClinicMessage.sender_id == actor.id, ClinicMessage.recipient_id == actor.id,
            ClinicMessage.recipient_id.is_(None)))
    if before is not None:
        q = q.filter(ClinicMessage.id < before)
    return [view(row) for row in reversed(q.order_by(ClinicMessage.id.desc()).limit(limit).all())]


async def deliver(db, actor, clinic, recipient_id, body):
    from app.api.v1.endpoints.pasme import manager
    content = body.text.strip()
    if not content:
        raise HTTPException(422, "Enter a message")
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
        raise HTTPException(404, "Recipient not available")
    return await deliver(db, actor, clinic, recipient_id, body)


@router.post("/announcements")
async def announce(clinic_id: str, body: MessageIn, db: Session = Depends(get_db), actor: User = Depends(get_current_user)):
    clinic = chat_clinic(db, actor, clinic_id)
    return await deliver(db, actor, clinic, None, body)
