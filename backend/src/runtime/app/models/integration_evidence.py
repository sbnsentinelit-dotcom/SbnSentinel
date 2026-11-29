"""PR #8 A6-A8: the evidence behind every integration status on screen.

* A connection is "verified" only by a completed server-side provider probe (connector_probes).
* "Synced" is a recorded sync run for that clinic's connection (connector_sync_runs).
* "Imported" is a recorded import of records (data_imports); records typed in by hand are not imports.
"""
import uuid
from datetime import datetime

from sqlalchemy import Column, DateTime, Index, Integer, String, text

from app.db.database import Base


class ConnectorProbeModel(Base):
    __tablename__ = "connector_probes"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    connector_id = Column(String, index=True, nullable=False)
    clinic_id = Column(String, index=True, nullable=True)
    probed_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    outcome = Column(String(16), nullable=False)        # verified | failed | unavailable
    detail = Column(String, nullable=True)
    requested_by = Column(String, nullable=True)


class ClinicSyncOperationModel(Base):
    """One "Sync Live Data" action for a clinic (PR #8 re-audit, A6): the parent of the connector runs it
    started, with the total they imported. The toast and the clinic card both show this operation."""
    __tablename__ = "clinic_sync_operations"
    # One running action per clinic: a second press while one runs is refused, never double-counted.
    __table_args__ = (
        Index("uq_clinic_sync_running", "clinic_id", unique=True,
              sqlite_where=text("status = 'running'"), postgresql_where=text("status = 'running'")),
    )

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    clinic_id = Column(String, index=True, nullable=False)
    started_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    finished_at = Column(DateTime, nullable=True)
    status = Column(String(16), nullable=False, default="running")   # running | succeeded | partial | failed
    connections = Column(Integer, nullable=False, default=0)
    succeeded_count = Column(Integer, nullable=False, default=0)
    failed_count = Column(Integer, nullable=False, default=0)
    imported_total = Column(Integer, nullable=False, default=0)
    requested_by = Column(String, nullable=True)


class ConnectorSyncRunModel(Base):
    __tablename__ = "connector_sync_runs"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    connector_id = Column(String, index=True, nullable=False)
    clinic_id = Column(String, index=True, nullable=True)
    started_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    finished_at = Column(DateTime, nullable=True)
    status = Column(String(16), nullable=False, default="running")   # running | succeeded | failed
    imported_count = Column(Integer, nullable=True)
    error = Column(String, nullable=True)
    requested_by = Column(String, nullable=True)
    operation_id = Column(String(36), index=True, nullable=True)   # the clinic sync action that started it


class DataImportModel(Base):
    __tablename__ = "data_imports"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    clinic_id = Column(String, index=True, nullable=False)
    source_kind = Column(String(16), nullable=False)    # workbook | connector
    source_label = Column(String, nullable=False)
    connector_id = Column(String, nullable=True)
    run_id = Column(String(36), nullable=True)
    accepted_count = Column(Integer, nullable=False, default=0)
    completed_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    recorded_by = Column(String, nullable=True)


class AuditScopeArchiveModel(Base):
    """The organization and clinic an audit row showed before the upgrade withdrew them for lack of
    event-time evidence (PR #8 A10). Restricted: no tenant endpoint reads it; each row has a review entry."""
    __tablename__ = "audit_scope_archive"

    audit_id = Column(String, primary_key=True)
    org_id = Column(String, nullable=True)
    clinic_id = Column(String, nullable=True)
    reason = Column(String, nullable=False)
    archived_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class OwnershipReviewModel(Base):
    """Rows the r2 upgrade could not assign from evidence (an orphaned clinic, conflicting owners).
    Nothing is guessed: they wait here for a Platform Administrator (PR #8 A9)."""
    __tablename__ = "ownership_review"

    id = Column(Integer, primary_key=True, autoincrement=True)
    subject_type = Column(String(16), nullable=False)      # clinic
    subject_id = Column(String, nullable=False)
    kind = Column(String(16), nullable=False)              # orphan | conflict
    detail = Column(String, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    resolved_at = Column(DateTime, nullable=True)
