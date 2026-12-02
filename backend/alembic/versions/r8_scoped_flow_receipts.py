"""Scope Patient Flow retries and retain unresolved legacy receipts for review."""
import sqlalchemy as sa
from alembic import op

revision = "r8_scoped_flow_receipts"
down_revision = "r7_ms002_permissions"
branch_labels = None
depends_on = None
TABLE = "patient_flow_actions"


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    constraints = {item["name"] for item in inspector.get_unique_constraints(TABLE)}
    if "org_id" not in {col["name"] for col in inspector.get_columns(TABLE)}:
        op.add_column(TABLE, sa.Column("org_id", sa.String(), nullable=True))
    # Use the recorded clinic and corroborating local visit. Conflicting suggestion decisions
    # and records without a verifiable owner stay intact, outside the replayable set.
    op.execute(sa.text("""
        UPDATE patient_flow_actions AS a SET org_id = (
            SELECT c.org_id FROM clinics c JOIN organizations o ON o.id = c.org_id WHERE c.id = a.clinic_id)
        WHERE a.org_id IS NULL AND a.visit_id IS NOT NULL
          AND ((a.action_type = 'CALL_PATIENT' AND a.suggestion_id IS NULL)
            OR (a.action_type IN ('NOTIFY_PATIENT_DELAY', 'DISMISS_SUGGESTION') AND a.suggestion_id IS NOT NULL))
          AND (EXISTS (SELECT 1 FROM encounters e WHERE e.clinic_id = a.clinic_id AND e.id = a.visit_id)
            OR EXISTS (SELECT 1 FROM visit_events v WHERE v.clinic_id = a.clinic_id AND v.visit_id = a.visit_id))
          AND NOT EXISTS (SELECT 1 FROM patient_flow_actions b WHERE b.id <> a.id AND b.clinic_id = a.clinic_id
                          AND b.suggestion_id = a.suggestion_id)
    """))
    with op.batch_alter_table(TABLE) as batch:
        if "uq_patient_flow_actions_key" in constraints:
            batch.drop_constraint("uq_patient_flow_actions_key", type_="unique")
        if "uq_flow_action_retry" not in constraints:
            batch.create_unique_constraint("uq_flow_action_retry", ["org_id", "clinic_id", "action_type", "idempotency_key"])
        if "uq_flow_suggestion_decision" not in constraints:
            batch.create_unique_constraint("uq_flow_suggestion_decision", ["org_id", "clinic_id", "suggestion_id"])


def downgrade():
    # Older versions cannot represent independent clinics using the same key.
    if op.get_bind().execute(sa.text(
            "SELECT 1 FROM patient_flow_actions GROUP BY idempotency_key HAVING COUNT(*) > 1 LIMIT 1")).first():
        raise RuntimeError("Cannot restore global retry keys while scoped duplicates exist")
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_constraint("uq_flow_action_retry", type_="unique")
        batch.drop_constraint("uq_flow_suggestion_decision", type_="unique")
        batch.create_unique_constraint("uq_patient_flow_actions_key", ["idempotency_key"])
        batch.drop_column("org_id")
