from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, String, Text, false

from app.db.database import Base


class ClinicMessage(Base):
    __tablename__ = "clinic_messages"
    id = Column(Integer, primary_key=True)
    org_id = Column(String, ForeignKey("organizations.id"), nullable=False)
    clinic_id = Column(String, ForeignKey("clinics.id"), nullable=False)
    sender_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    recipient_id = Column(Integer, ForeignKey("users.id"), nullable=True)  # null for an explicit clinic announcement
    request_id = Column(String(36), nullable=False)
    body = Column(Text, nullable=False)
    # Historic messages predate receipts. Only new application messages enter the unread count.
    track_reads = Column(Boolean, nullable=False, default=True, server_default=false())
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    __table_args__ = (Index("ix_clinic_message_thread", "clinic_id", "recipient_id", "id"),
                      Index("uq_clinic_message_request", "sender_id", "request_id", unique=True))


class ClinicMessageRead(Base):
    __tablename__ = "clinic_message_reads"
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    message_id = Column(Integer, ForeignKey("clinic_messages.id", ondelete="CASCADE"), primary_key=True)
