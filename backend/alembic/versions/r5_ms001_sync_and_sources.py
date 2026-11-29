"""r5_ms001_sync_and_sources

PR #8 re-audit (ad8c6f2):

* A6: a clinic "Sync Live Data" action is recorded as one operation (clinic_sync_operations) with the
  total of the connector runs it started; each run names its operation. At most one action runs per
  clinic at a time (partial unique index).
* A8: an imported encounter keeps its source system and that system's own visit id (encounters.source_kind,
  encounters.source_id), unique per clinic and source, so two clinics may use the same local ids.

Existing runs and encounters are left as they are (no operation, no source): nothing is inferred.

Revision ID: r5_ms001_sync_and_sources
Revises: r4_ms001_audit_recovery
Create Date: 2026-11-29 11:00:00.000000

"""
from alembic import op
import sqlalchemy as sa

revision = "r5_ms001_sync_and_sources"
down_revision = "r4_ms001_audit_recovery"
branch_labels = None
depends_on = None


def _cols(insp, table):
    return {c["name"] for c in insp.get_columns(table)} if insp.has_table(table) else set()


def _indexes(insp, table):
    return {i["name"] for i in insp.get_indexes(table)} if insp.has_table(table) else set()


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if not insp.has_table("clinic_sync_operations"):
        op.create_table(
            "clinic_sync_operations",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("clinic_id", sa.String(), nullable=False, index=True),
            sa.Column("started_at", sa.DateTime(), nullable=False),
            sa.Column("finished_at", sa.DateTime(), nullable=True),
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("connections", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("succeeded_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("imported_total", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("requested_by", sa.String(), nullable=True),
        )
    if "uq_clinic_sync_running" not in _indexes(sa.inspect(bind), "clinic_sync_operations"):
        op.create_index("uq_clinic_sync_running", "clinic_sync_operations", ["clinic_id"], unique=True,
                        sqlite_where=sa.text("status = 'running'"), postgresql_where=sa.text("status = 'running'"))
    if insp.has_table("connector_sync_runs") and "operation_id" not in _cols(insp, "connector_sync_runs"):
        op.add_column("connector_sync_runs", sa.Column("operation_id", sa.String(36), nullable=True))
        op.create_index("ix_connector_sync_runs_operation_id", "connector_sync_runs", ["operation_id"])
    if insp.has_table("encounters"):
        have = _cols(insp, "encounters")
        for name in ("source_kind", "source_id"):
            if name not in have:
                op.add_column("encounters", sa.Column(name, sa.String(), nullable=True))
        if "uq_encounters_clinic_source" not in _indexes(sa.inspect(bind), "encounters"):
            op.create_index("uq_encounters_clinic_source", "encounters", ["clinic_id", "source_kind", "source_id"],
                            unique=True, sqlite_where=sa.text("source_id IS NOT NULL"),
                            postgresql_where=sa.text("source_id IS NOT NULL"))


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "uq_encounters_clinic_source" in _indexes(insp, "encounters"):
        op.drop_index("uq_encounters_clinic_source", table_name="encounters")
    have = _cols(insp, "encounters")
    if {"source_kind", "source_id"} & have:
        with op.batch_alter_table("encounters") as batch:
            for name in ("source_id", "source_kind"):
                if name in have:
                    batch.drop_column(name)
    if "operation_id" in _cols(insp, "connector_sync_runs"):
        if "ix_connector_sync_runs_operation_id" in _indexes(insp, "connector_sync_runs"):
            op.drop_index("ix_connector_sync_runs_operation_id", table_name="connector_sync_runs")
        with op.batch_alter_table("connector_sync_runs") as batch:
            batch.drop_column("operation_id")
    if insp.has_table("clinic_sync_operations"):
        op.drop_table("clinic_sync_operations")
