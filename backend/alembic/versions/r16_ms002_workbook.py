"""Restore the December 1 role matrix while preserving MS-003 organization profile editing."""
from alembic import op
import sqlalchemy as sa


revision = "r16_ms002_workbook"
down_revision = "r15_ms004_clinic_gate"
branch_labels = None
depends_on = None

OA = "Organization Administrator"
CA = "Clinic Administrator"
OM = "Operations Manager"
PM = "Practice Manager"
RA = "Read-Only Auditor"

WITHDRAWN = (
    ((CA, OM), ("actions.create_operational_action",)),
    ((OA, OM), ("actions.execute_operational_action",)),
    ((OM,), ("action_lifecycle.get_action_lifecycle", "decision_basis.get_decision_basis",
             "decisions.get_recommendation_review", "history.get_historical_journey",
             "history.get_historical_recommendation", "history.get_reproduction",
             "outcomes.get_outcome_by_action")),
    ((PM, RA), ("encounters.get_revenue_overview", "financial_reports.get_ageing",
                "financial_reports.get_claim_register", "financial_reports.get_completeness",
                "financial_reports.get_daily_receipts", "financial_reports.get_denials",
                "financial_reports.get_owner_summary", "financial_reports.get_payer_summary",
                "financial_reports.get_reconciliation", "financial_reports.get_unpaid_lines")),
    ((PM,), ("financial_reports.create_report_snapshot", "encounters.export_encounters",
             "financial_reports.download_snapshot_csv")),
    ((OM, RA), ("signals.get_daily_signal_stats", "signals.get_historical_signals",
                "signals.get_signal_summary", "signals.websocket_endpoint")),
    ((OM,), ("signals.acknowledge_signal", "severity.get_checks")),
)


def upgrade():
    op.create_table(
        "ms002_r16_removed_grants",
        sa.Column("role", sa.String(), primary_key=True),
        sa.Column("permission", sa.String(), primary_key=True),
    )
    conn = op.get_bind()
    for roles, permissions in WITHDRAWN:
        for role in roles:
            for permission in permissions:
                conn.execute(sa.text(
                    "INSERT INTO ms002_r16_removed_grants (role, permission) "
                    "SELECT role, permission FROM role_permissions WHERE role=:role AND permission=:permission"
                ), {"role": role, "permission": permission})
    conn.execute(sa.text(
        "DELETE FROM role_permissions WHERE (role, permission) IN "
        "(SELECT role, permission FROM ms002_r16_removed_grants)"
    ))


def downgrade():
    op.get_bind().execute(sa.text(
        "INSERT INTO role_permissions (role, permission) "
        "SELECT role, permission FROM ms002_r16_removed_grants WHERE true ON CONFLICT DO NOTHING"
    ))
    op.drop_table("ms002_r16_removed_grants")
