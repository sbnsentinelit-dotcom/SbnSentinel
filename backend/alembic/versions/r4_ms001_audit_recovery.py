"""r4_ms001_audit_recovery

PR #8 re-audit (ad8c6f2), A10 for installations that already ran the earlier r2. That r2 withdrew the
organization and clinic from audit rows the MS-001 writer had recorded with their real scope (a screen
action sent through the audit API, a failed sign-in of an inactive account). The values are gone from
those databases, so nothing is guessed here:

* every withdrawn row the MS-001 writer produced (its own action names, a named subject, or written once
  the MS-001 application was running) is listed in ownership_review as missing_scope;
* the restricted audit_scope_archive table exists for the recovery step;
* backend/scripts/restore_audit_scope.py restores those rows from a trusted pre-upgrade backup and
  accounts for every changed row (restored, kept restricted with its original value, or unchanged).

On a database upgraded with the corrected r2 nothing qualifies and this revision changes nothing.

Revision ID: r4_ms001_audit_recovery
Revises: r3_ms001_closeout
Create Date: 2026-11-29 10:00:00.000000

"""
import importlib.util
import os
from datetime import datetime

from alembic import op
import sqlalchemy as sa

revision = "r4_ms001_audit_recovery"
down_revision = "r3_ms001_closeout"
branch_labels = None
depends_on = None

DETAIL = ("written by the MS-001 writer; an earlier upgrade withdrew its scope. Restore it with "
          "scripts/restore_audit_scope.py from a backup taken before that upgrade")


def _r2():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "r2_ms001_ownership.py")
    spec = importlib.util.spec_from_file_location("r2_ms001_ownership_for_r4", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def withdrawn_by_earlier_r2(bind, insp, r2=None):
    """Ids of unresolved, scope-less rows that the MS-001 writer produced (their scope was recorded)."""
    r2 = r2 or _r2()
    if not insp.has_table("audit_logs"):
        return []
    cols = {c["name"] for c in insp.get_columns("audit_logs")}
    if "scope_source" not in cols:
        return []
    clause = "target_type IS NOT NULL OR action IN " + r2._in_list(r2.MS001_ONLY_ACTIONS)
    params = {}
    since = r2.ms001_writer_since(bind, insp)
    if since is not None and "timestamp" in cols:
        clause += " OR timestamp >= :since"
        params["since"] = since
    return [str(r[0]) for r in bind.execute(sa.text(
        "SELECT id FROM audit_logs WHERE scope_source = 'unresolved' AND org_id IS NULL AND clinic_id IS NULL "
        "AND (" + clause + ")"), params).fetchall()]


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    r2 = _r2()
    if insp.has_table("audit_logs"):
        r2._ensure_scope_archive(insp)
    now = datetime.utcnow()
    for audit_id in withdrawn_by_earlier_r2(bind, sa.inspect(bind), r2):
        listed = bind.execute(sa.text("SELECT COUNT(*) FROM ownership_review WHERE subject_type = 'audit_event' "
                                      "AND subject_id = :a"), {"a": audit_id}).scalar()
        if not listed:
            bind.execute(sa.text("INSERT INTO ownership_review (subject_type, subject_id, kind, detail, created_at) "
                                 "VALUES ('audit_event', :a, 'missing_scope', :d, :now)"),
                         {"a": audit_id, "d": DETAIL, "now": now})


def downgrade() -> None:
    # Review entries are evidence of what an earlier upgrade did; they are kept.
    pass
