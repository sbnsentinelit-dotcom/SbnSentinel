from datetime import datetime
import uuid
from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, JSON, String
from sqlalchemy.orm import validates
from app.db.database import Base


class ClinicModel(Base):
    __tablename__ = "clinics"
    __table_args__ = (Index("uq_clinics_code", "code", unique=True),
                      Index("uq_clinics_org_name_key", "org_id", "name_key", unique=True))

    id = Column(String(36), primary_key=True, index=True, default=lambda: str(uuid.uuid4()))
    name = Column(String, index=True)
    name_key = Column(String)
    code = Column(String(20))
    email = Column(String)
    address = Column(String)
    city = Column(String)
    state = Column(String)
    zip_code = Column(String)
    postal_verified_by = Column(String)
    country = Column(String(2))
    time_zone = Column(String)
    phone = Column(String)
    status = Column(String, default="Active")
    org_id = Column(String, ForeignKey("organizations.id"), index=True)
    version = Column(Integer, nullable=False, default=1, server_default="1")
    created_at = Column(DateTime)
    updated_at = Column(DateTime)
    deactivated_at = Column(DateTime)

    @validates("name")
    def normalize_name(self, _, value):
        self.name_key = " ".join(value.split()).casefold() if value else None
        return value


class ClinicSettings(Base):
    __tablename__ = "clinic_settings"
    clinic_id = Column(String(36), ForeignKey("clinics.id"), primary_key=True)
    hours = Column(JSON)
    delay_threshold_minutes = Column(Integer, nullable=False, server_default="30")
    consult_slot_minutes = Column(Integer, nullable=False, server_default="20")
    cleaning_minutes = Column(Integer, nullable=False, server_default="10")


class ClinicDelivery(Base):
    """Recipient-scoped outbox. Contact numbers and message bodies are resolved at dispatch."""
    __tablename__ = "clinic_deliveries"
    __table_args__ = (Index("uq_clinic_staff_delivery", "clinic_id", "source_id", "user_id", "channel", unique=True),
                      Index("ix_clinic_delivery_due", "status", "next_check_at"))

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    clinic_id = Column(String(36), ForeignKey("clinics.id"), nullable=False)
    source_id = Column(String, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"))
    patient_ref = Column(String)
    channel = Column(String(10), nullable=False)
    status = Column(String(20), nullable=False)
    provider_id = Column(String(40))
    detail = Column(String(255))
    next_check_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class PatientDelayContact(Base):
    """Latest clinic-owned patient contact evidence. Never returned by directory or evidence APIs."""
    __tablename__ = "patient_delay_contacts"
    clinic_id = Column(String(36), ForeignKey("clinics.id"), primary_key=True)
    connector_id = Column(String, primary_key=True)
    patient_ref = Column(String, primary_key=True)
    mobile = Column(String(16))
    source_at = Column(DateTime)
    valid_until = Column(DateTime)
    source_version = Column(String)
