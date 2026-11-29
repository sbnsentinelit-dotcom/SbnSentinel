"""Correct existing r2 clinic assignments and isolate personal notification preferences."""
from datetime import datetime

from alembic import op
import sqlalchemy as sa

revision = "r3_ms001_closeout"
down_revision = "r2_ms001_ownership"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    # The original r2 registered conflicts but left the disputed owner on the live clinic.
    bind.execute(sa.text("UPDATE clinics SET org_id = NULL WHERE id IN "
                         "(SELECT subject_id FROM ownership_review WHERE subject_type = 'clinic' "
                         "AND kind = 'conflict' AND resolved_at IS NULL)"))
    # Original r2 can already have cleared the scope. Never infer it from today's user.
    lost = bind.execute(sa.text(
        "SELECT id FROM audit_logs WHERE scope_source = 'unresolved' AND org_id IS NULL "
        "AND action IN ('SECURITY:PASSWORD_CHANGE_FAILED','SECURITY:FAILED_LOGIN_ORG_SUSPENDED')"
    )).scalars().all()
    for event_id in lost:
        bind.execute(sa.text("INSERT INTO ownership_review (subject_type, subject_id, kind, detail, created_at) "
                             "SELECT 'audit_event', :id, 'missing_scope', :detail, :now WHERE NOT EXISTS "
                             "(SELECT 1 FROM ownership_review WHERE subject_type='audit_event' AND subject_id=:id)"),
                     {"id": str(event_id), "now": datetime.utcnow(),
                      "detail": "Restore scope only from dated evidence or a trusted pre-r2 backup."})
    # An inferred workbook import has no completion record. Retain the original ledger row for review.
    bind.execute(sa.text("UPDATE data_imports SET source_kind = 'unverified' "
                         "WHERE source_kind = 'workbook' AND recorded_by = :source"),
                 {"source": "recorded from the workbook's encounter ids"})
    if not sa.inspect(bind).has_table("user_notification_preferences"):
        op.create_table("user_notification_preferences",
                        sa.Column("user_id", sa.Integer(), primary_key=True),
                        sa.Column("notify_sms", sa.Boolean(), nullable=False),
                        sa.Column("notify_email", sa.Boolean(), nullable=False),
                        sa.Column("notify_desktop", sa.Boolean(), nullable=False),
                        sa.Column("notify_copay", sa.Boolean(), nullable=False),
                        sa.Column("reminder_interval", sa.String(), nullable=False))


def downgrade():
    op.drop_table("user_notification_preferences")
    # Disputed ownership and unsupported import claims remain quarantined on downgrade.
