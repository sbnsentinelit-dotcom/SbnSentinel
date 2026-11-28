from sqlalchemy import Column, String, Float, JSON, Index, text
from app.db.database import Base


class EncounterModel(Base):
    __tablename__ = "encounters"
    __table_args__ = (
        Index("uq_encounters_clinic_source", "clinic_id", "source_kind", "source_id", unique=True,
              sqlite_where=text("source_id IS NOT NULL"), postgresql_where=text("source_id IS NOT NULL")),
    )

    id = Column(String, primary_key=True, index=True)
    # Historically holds the patient's display name (patient_name reads it). The patient's stable
    # identifier and MRN are patient_ref and mrn; patient lookups and actions use those.
    patient_id = Column(String, index=True, nullable=False)
    patient_ref = Column(String, index=True, nullable=True)  # e.g. PAT20260001
    mrn = Column(String, nullable=True)                       # e.g. MRN-000001
    provider_id = Column(String, index=True, nullable=False)
    clinic_id = Column(String, index=True, nullable=True)
    date = Column(String, nullable=False)
    diagnosis = Column(String, nullable=True)
    type = Column(String, nullable=False)  # Consultation, Urgent Care, Checkup, etc.
    status = Column(String, default="Completed")  # Waiting, In Room, Completed, Delayed
    journey_stage = Column(String, default="Check In")  # Check In, Waiting, Consultation, Lab, Billing, Completed
    stage_timestamps = Column(JSON, nullable=True)  # {"Check In": "...", "Waiting": "..."}
    billing_status = Column(String, default="Pending")  # Pending, Billed, Paid, Claim Denied
    copay = Column(Float, nullable=True)
    priority = Column(String, default="Normal")  # High, Normal, Urgent
    wait_time = Column(String, nullable=True)
    department = Column(String, nullable=True)
    avatar = Column(String, nullable=True)
    clinical_notes = Column(String, nullable=True)
    medications = Column(String, nullable=True)
    payer_network = Column(String, nullable=True)
    cpt_code = Column(String, nullable=True)
    billing_amount = Column(Float, nullable=True)
    denial_reason = Column(String, nullable=True)  # e.g. "Coverage Expired", "Invalid CPT Code"
    # Where an imported encounter came from (PR #8 re-audit, A8): the source system and that system's own
    # visit id. Unique per clinic and source, so two clinics may use the same local ids.
    source_kind = Column(String, nullable=True)    # workbook | connector; None for encounters typed in
    source_id = Column(String, nullable=True)

    @property
    def patient_name(self) -> str:
        return self.patient_id

    @patient_name.setter
    def patient_name(self, value: str):
        self.patient_id = value

    @property
    def provider_name(self) -> str:
        return self.provider_id

    @provider_name.setter
    def provider_name(self, value: str):
        self.provider_id = value

    @property
    def currency(self) -> str:
        from app.core.config import get_deployment_currency
        return get_deployment_currency()
