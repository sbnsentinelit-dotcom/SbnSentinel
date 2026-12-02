"""Persist synthetic primary assignments for integration tests that override authentication."""
from hashlib import sha256

from app.db.database import SessionLocal
from app.models.clinic import ClinicModel
from app.models.organization import OrganizationModel
from app.models.user import User


def assigned_user(role="System Administrator", org=None, clinic=None, email=None):
    identity = f"{role}/{org}/{clinic}"
    with SessionLocal() as db:
        if org and not db.get(OrganizationModel, org):
            db.add(OrganizationModel(id=org, name=org if len(org) >= 3 else "QA " + org, status="Active",
                                     organization_code=sha256(org.encode()).hexdigest()[:20].upper(), country="AE",
                                     legal_name="QA Organization", display_name="QA Organization", time_zone="Asia/Dubai",
                                     contact_person="QA Contact", contact_email="qa@example.org", contact_phone="+971500000001"))
            db.flush()
        if clinic and not db.get(ClinicModel, clinic):
            db.add(ClinicModel(id=clinic, org_id=org, name=clinic,
                               code=sha256(clinic.encode()).hexdigest()[:16].upper(),
                               phone="+971500000001", email="qa@example.org", address="QA Street",
                               city="Dubai", state="Dubai", country="AE", zip_code="QA01",
                               postal_verified_by="qa@example.org", time_zone="Asia/Dubai"))
            db.flush()
        email = email or identity.replace(" ", "-") + "@matrix.test"
        actor = db.query(User).filter_by(email=email).first()
        if not actor:
            actor = User(email=email, full_name=role, role=role, org_id=org, clinic_id=clinic,
                         hashed_password="unused-test-credential", is_active=True)
            db.add(actor)
        actor.role, actor.org_id, actor.clinic_id = role, org, clinic
        db.commit()
        db.refresh(actor)
        db.expunge(actor)
        return actor
