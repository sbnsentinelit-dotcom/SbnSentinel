"""Persist synthetic primary assignments for integration tests that override authentication."""
from app.db.database import SessionLocal
from app.models.clinic import ClinicModel
from app.models.organization import OrganizationModel
from app.models.user import User


def assigned_user(role="System Administrator", org=None, clinic=None, email=None):
    identity = f"{role}/{org}/{clinic}"
    with SessionLocal() as db:
        if org and not db.get(OrganizationModel, org):
            db.add(OrganizationModel(id=org, name=org))
            db.flush()
        if clinic and not db.get(ClinicModel, clinic):
            db.add(ClinicModel(id=clinic, org_id=org, name=clinic))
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
