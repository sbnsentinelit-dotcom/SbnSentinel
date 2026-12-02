"""
SES-004: Database & Domain Model Architecture
Domain 1 - Organization
"""
import uuid
from datetime import datetime
from sqlalchemy import Column, String, DateTime, Boolean, ForeignKey, Index
from sqlalchemy.orm import relationship, validates
from app.db.database import Base


class OrganizationModel(Base):
    """
    Represents the customer organization.
    """
    __tablename__ = "organizations"
    __table_args__ = (Index("uq_organizations_name_key", "name_key", unique=True),
                      Index("uq_organizations_code", "organization_code", unique=True))

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String, nullable=False)
    name_key = Column(String, nullable=False)
    legal_name = Column(String)
    display_name = Column(String)
    organization_code = Column(String(20))
    contact_person = Column(String)
    contact_email = Column(String)
    contact_phone = Column(String)
    address = Column(String)
    country = Column(String(2))
    status = Column(String, default="Active")
    time_zone = Column(String, default="UTC")
    created_date = Column(DateTime, default=datetime.utcnow)
    # Lifecycle (MS-001): who changed it last, and when it was suspended and why.
    updated_at = Column(DateTime, nullable=True)
    suspended_at = Column(DateTime, nullable=True)
    suspended_reason = Column(String, nullable=True)

    billing_card_last4 = Column(String(4), nullable=True)

    @validates("name")
    def _set_name_key(self, key, name):
        # Keep the spelling for display, use the same Unicode comparison on both databases.
        self.name_key = " ".join(name.split()).casefold()
        return name

    # Relationships
    clinics = relationship(
        "OrganizationClinicModel",
        back_populates="organization",
        cascade="all, delete")


class OrganizationClinicModel(Base):
    """
    Earlier care-location table; not written by the product. Clinics live in the "clinics" table
    (models/clinic.py), which carries the owning organization since MS-001.
    """
    __tablename__ = "org_clinics"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    organization_id = Column(String, ForeignKey("organizations.id"), nullable=False)
    name = Column(String, nullable=False)
    location = Column(String, nullable=True)
    is_active = Column(Boolean, default=True)

    # Relationships
    organization = relationship("OrganizationModel", back_populates="clinics")
