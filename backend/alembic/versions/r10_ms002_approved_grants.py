"""Grants from the owner-approved MS-002 grant matrix (2026-12-02).

Q3: Operations Manager reads signals, intelligence and severity checks of its own clinic and may
acknowledge (not dismiss) a signal. Q4: Practice Manager reads, snapshots and exports financial
reports of its own clinic. Q7: Organization Administrator edits its own organization's profile.
Read-Only Auditor reads signals and financial reports of its organization. Operational actions:
Organization Administrator, Clinic Administrator and Operations Manager create and execute.

The pairs are written out here (not read from the catalog module), so this revision always adds
exactly what it added when it was written.
"""
from alembic import op
import sqlalchemy as sa

revision = "r10_ms002_approved_grants"
down_revision = "r9_clinic_message_reads"
branch_labels = None
depends_on = None

OA = "Organization Administrator"
CA = "Clinic Administrator"
OM = "Operations Manager"
PM = "Practice Manager"
RA = "Read-Only Auditor"

GRANTS = (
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
    ((OA,), ("organizations.update_organization",)),
    ((OM, RA), ("signals.get_daily_signal_stats", "signals.get_historical_signals",
                "signals.get_signal_summary", "signals.websocket_endpoint")),
    ((OM,), ("signals.acknowledge_signal", "severity.get_checks")),
)


def _pairs():
    return [(role, code) for roles, codes in GRANTS for role in roles for code in codes]


def upgrade():
    bind = op.get_bind()
    for role, code in _pairs():
        bind.execute(sa.text("INSERT INTO permissions (code) SELECT :code WHERE NOT EXISTS "
                             "(SELECT 1 FROM permissions WHERE code = :code)"), {"code": code})
        bind.execute(sa.text("INSERT INTO role_permissions (role, permission) SELECT :role, :code WHERE NOT EXISTS "
                             "(SELECT 1 FROM role_permissions WHERE role = :role AND permission = :code)"),
                     {"role": role, "code": code})


def downgrade():
    bind = op.get_bind()
    for role, code in _pairs():
        bind.execute(sa.text("DELETE FROM role_permissions WHERE role = :role AND permission = :code"),
                     {"role": role, "code": code})
