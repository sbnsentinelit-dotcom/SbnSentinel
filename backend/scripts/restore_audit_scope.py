"""Restore audit scope that an earlier MS-001 upgrade withdrew (PR #8 re-audit, A10).

For a database that already ran the earlier r2 (ad8c6f2 or before): audit rows recorded with their
organization and clinic by the MS-001 writer lost both values. This script reads a trusted backup taken
before that upgrade and accounts for every withdrawn row:

  restored    the backup shows the scope and the row is the MS-001 writer's own (its action, a named
              subject, or written once the MS-001 application was running): the scope is put back;
  restricted  the backup shows a scope with no event-time evidence (copied by an earlier r1 from the
              actor's account): the value is kept in audit_scope_archive, platform only, with a review;
  unchanged   the row is not in the backup, or the backup has no scope for it either.

Nothing is written without --apply. A JSON report lists every row with its before and after values.

  python scripts/restore_audit_scope.py --backup sqlite:///pre_upgrade_copy.db [--live URL] [--apply]
      [--report restore_report.json]
"""
import argparse
import importlib.util
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import sqlalchemy as sa

BACKEND = Path(__file__).resolve().parents[1]


def _revision(name):
    spec = importlib.util.spec_from_file_location(name + "_for_restore", BACKEND / "alembic" / "versions" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _engine(url):
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
    return sa.create_engine(url)


def plan(live, backup):
    """What would change, row by row (reads only)."""
    r2 = _revision("r2_ms001_ownership")
    r4 = _revision("r4_ms001_audit_recovery")
    live_insp, backup_insp = sa.inspect(live), sa.inspect(backup)
    stamps = [s for s in (r2.ms001_writer_since(live, live_insp), r2.ms001_writer_since(backup, backup_insp)) if s]
    since = min(stamps) if stamps else None
    ms001_only = set(r2.MS001_ONLY_ACTIONS)
    candidates = live.execute(sa.text(
        "SELECT id, action FROM audit_logs WHERE scope_source = 'unresolved' "
        "AND org_id IS NULL AND clinic_id IS NULL ORDER BY id")).fetchall()
    bcols = {c["name"] for c in backup_insp.get_columns("audit_logs")}
    pick = ", ".join(c for c in ("id", "org_id", "clinic_id", "action", "target_type", "timestamp") if c in bcols)
    saved = {str(r._mapping["id"]): r._mapping for r in backup.execute(sa.text(f"SELECT {pick} FROM audit_logs"))}
    attributable_ids = set(r4.withdrawn_by_earlier_r2(live, live_insp, r2))
    rows = []
    for audit_id, action in candidates:
        key = str(audit_id)
        entry = {"audit_id": key, "action": action, "before": {"org_id": None, "clinic_id": None,
                                                               "scope_source": "unresolved"}}
        b = saved.get(key)
        if b is None:
            entry.update(outcome="unchanged", reason="not in the backup")
        elif b.get("org_id") is None and b.get("clinic_id") is None:
            entry.update(outcome="unchanged", reason="the backup has no scope for this row either")
        else:
            stamp = b.get("timestamp")
            own = (b.get("target_type") is not None or b.get("action") in ms001_only or key in attributable_ids
                   or (since is not None and stamp is not None and r2._as_datetime(stamp) >= since))
            if own:
                entry.update(outcome="restored", reason="recorded by the MS-001 writer when the event happened",
                             after={"org_id": b["org_id"], "clinic_id": b["clinic_id"], "scope_source": "event"})
            else:
                entry.update(outcome="restricted",
                             reason="scope present before the MS-001 writer ran; kept in audit_scope_archive",
                             archived={"org_id": b["org_id"], "clinic_id": b["clinic_id"]})
        rows.append(entry)
    counts = {k: sum(1 for r in rows if r["outcome"] == k) for k in ("restored", "restricted", "unchanged")}
    assert sum(counts.values()) == len(candidates)
    return {"ms001_writer_since": since.isoformat() if since else None, "withdrawn_rows": len(candidates),
            "counts": counts, "rows": rows}


def apply(live, report, now=None):
    now = now or datetime.utcnow()
    for r in report["rows"]:
        if r["outcome"] == "restored":
            a = r["after"]
            live.execute(sa.text("UPDATE audit_logs SET org_id = :o, clinic_id = :c, scope_source = 'event' "
                                 "WHERE CAST(id AS VARCHAR) = :a"), {"o": a["org_id"], "c": a["clinic_id"], "a": r["audit_id"]})
            live.execute(sa.text("UPDATE ownership_review SET resolved_at = :now WHERE subject_type = 'audit_event' "
                                 "AND subject_id = :a AND resolved_at IS NULL"), {"now": now, "a": r["audit_id"]})
        elif r["outcome"] == "restricted":
            a = r["archived"]
            if not live.execute(sa.text("SELECT COUNT(*) FROM audit_scope_archive WHERE audit_id = :a"),
                                {"a": r["audit_id"]}).scalar():
                live.execute(sa.text("INSERT INTO audit_scope_archive (audit_id, org_id, clinic_id, reason, archived_at) "
                                     "VALUES (:a, :o, :c, :r, :now)"),
                             {"a": r["audit_id"], "o": a["org_id"], "c": a["clinic_id"], "r": r["reason"], "now": now})
            live.execute(sa.text("UPDATE ownership_review SET kind = 'ambiguous_scope', detail = :d "
                                 "WHERE subject_type = 'audit_event' AND subject_id = :a AND resolved_at IS NULL"),
                         {"a": r["audit_id"], "d": "original scope kept in audit_scope_archive, platform only"})
            if not live.execute(sa.text("SELECT COUNT(*) FROM ownership_review WHERE subject_type = 'audit_event' "
                                        "AND subject_id = :a"), {"a": r["audit_id"]}).scalar():
                live.execute(sa.text("INSERT INTO ownership_review (subject_type, subject_id, kind, detail, created_at) "
                                     "VALUES ('audit_event', :a, 'ambiguous_scope', :d, :now)"),
                             {"a": r["audit_id"], "now": now,
                              "d": "original scope kept in audit_scope_archive, platform only"})
    c = report["counts"]
    live.execute(sa.text("INSERT INTO audit_logs (id, timestamp, user_system, action, module, detail, scope_source) "
                         "VALUES (:id, :now, 'System', 'AUDIT_SCOPE_RESTORED', 'Audit', :d, 'event')"),
                 {"id": f"restore-{now.strftime('%Y%m%d%H%M%S%f')}", "now": now,
                  "d": f"restored {c['restored']}, restricted {c['restricted']}, unchanged {c['unchanged']} "
                       f"of {report['withdrawn_rows']} withdrawn rows"})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--backup", required=True, help="database URL of the trusted pre-upgrade backup (read only)")
    parser.add_argument("--live", default=os.environ.get("SQLALCHEMY_DATABASE_URL") or os.environ.get("DATABASE_URL"),
                        help="database URL to repair (default: SQLALCHEMY_DATABASE_URL / DATABASE_URL)")
    parser.add_argument("--apply", action="store_true", help="write the changes (default: report only)")
    parser.add_argument("--report", type=Path, help="where to write the JSON report")
    args = parser.parse_args(argv)
    if not args.live:
        parser.error("--live or SQLALCHEMY_DATABASE_URL is required")
    live_engine, backup_engine = _engine(args.live), _engine(args.backup)
    try:
        with backup_engine.connect() as backup, live_engine.begin() as live:
            report = plan(live, backup)
            if args.apply:
                apply(live, report)
        report["applied"] = bool(args.apply)
        text = json.dumps(report, indent=2, default=str)
        if args.report:
            args.report.write_text(text, encoding="utf-8")
        print(json.dumps({k: report[k] for k in ("withdrawn_rows", "counts", "applied")}))
    finally:
        live_engine.dispose()
        backup_engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
