"""PR #8 re-audit (A10) replay with the real previous applications, as the reviewer ran it.

1. main 665fa4f creates the pre-MS-001 schema; a clinic administrator's older sign-in is on record.
2. c48511b (the previous PR head) migrates it (its r1 copies the actor's scope onto that older row) and
   its application records, through the API, a screen action, an inactive-account sign-in and a sign-in.
3. Corrected path: this revision upgrades that database. The three events keep their scope and stay in
   the clinic administrator's audit history; the older row is restricted with its value archived.
4. Recovery path: a copy upgraded first with ad8c6f2 (the reviewed revision) loses the two events, as
   reported; this revision lists them, and scripts/restore_audit_scope.py restores them from the
   pre-upgrade backup, accounting for every changed row; the clinic history shows them again.

  python tests/migrations/verify_ms001_audit_upgrade.py BASE_BACKEND PREVIOUS_BACKEND INSTALLED_BACKEND
      [--report report.json]
SQLite by default; MS001_AUDIT_DATABASE_URL (an empty PostgreSQL database) runs it on PostgreSQL.
"""
import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

import sqlalchemy as sa

CURRENT = Path(__file__).resolve().parents[2]
ADMIN, INACTIVE, PLATFORM = "clinic.admin@qa.example.org", "inactive.staff@qa.example.org", "platform@qa.example.org"


def env_for(backend, url, **extra):
    env = dict(os.environ, SQLALCHEMY_DATABASE_URL=url, TESTING="1", **extra)
    env.pop("DATABASE_URL", None)
    env["PYTHONPATH"] = str(backend / "src/runtime") + os.pathsep + env.get("PYTHONPATH", "")
    return env


def migrate(backend, url, revision="head"):
    subprocess.run([sys.executable, "-B", "-m", "alembic", "upgrade", revision], cwd=backend,
                   env=env_for(backend, url), check=True, stdout=subprocess.DEVNULL)


def upgrade_reviewed_fixture(url, engine):
    """Complete the synthetic legacy clinic at the MS-004 review stage on both upgrade paths."""
    migrate(CURRENT, url, "r14_ms004_clinic_profiles")
    try:
        with engine.begin() as conn:
            result = conn.execute(sa.text(
                "UPDATE clinics SET code='QA-LEGACY', email='clinic@example.org', phone='+12025550123', "
                "address='42 QA Road', city='Boston', state='MA', zip_code='02108', "
                "postal_verified_by='synthetic-reviewer', country='US', time_zone='America/New_York' "
                "WHERE id='CLINIC-QA' AND org_id='ORG-QA'"
            ))
            assert result.rowcount == 1
    finally:
        engine.dispose()
    migrate(CURRENT, url)


def run_app(backend, url, code, **extra):
    """Run code against that revision's own application (fresh process); returns its JSON output."""
    prelude = """
import json, os
from fastapi.testclient import TestClient
from app.main import app
from app.db.database import SessionLocal
from app.models.user import User
from app.core.security import get_password_hash
client = TestClient(app)
PW = os.environ["FIXTURE_PASSWORD"]
def login(email):
    return client.post("/api/v1/auth/login", json={"email": email, "password": PW})
"""
    out = subprocess.run([sys.executable, "-B", "-c", prelude + code], cwd=backend, check=True,
                         env=env_for(backend, url, **extra), capture_output=True, text=True)
    return json.loads(out.stdout.strip().splitlines()[-1])


PREVIOUS_EVENTS = """
with SessionLocal() as db:
    for u in db.query(User).filter(User.email.in_([os.environ["ADMIN"], os.environ["INACTIVE"]])):
        u.hashed_password = get_password_hash(PW)
    db.commit()
first = login(os.environ["ADMIN"])
assert first.status_code == 200, first.text
h = {"Authorization": "Bearer " + first.json()["access_token"]}
screen = client.post("/api/v1/audit/", headers=h, json={"action": "VIEWED_PATIENT_CHART", "module": "Clinical"})
assert screen.status_code == 200, screen.text
refused = login(os.environ["INACTIVE"])
assert refused.status_code == 400, refused.text
control = login(os.environ["ADMIN"])
assert control.status_code == 200, control.text
print(json.dumps({"screen": screen.json()["id"]}))
"""

CURRENT_READ = """
with SessionLocal() as db:
    if not db.query(User).filter_by(email=os.environ["PLATFORM"]).first():
        db.add(User(email=os.environ["PLATFORM"], full_name="Platform", role="System Administrator", is_active=True,
                    hashed_password=get_password_hash(PW)))
    for u in db.query(User).filter(User.email == os.environ["ADMIN"]):
        u.hashed_password = get_password_hash(PW)
    db.commit()
r = login(os.environ["ADMIN"])
assert r.status_code == 200, r.text
history = client.get("/api/v1/audit/?limit=500", headers={"Authorization": "Bearer " + r.json()["access_token"]})
assert history.status_code == 200, history.text
p = login(os.environ["PLATFORM"])
assert p.status_code == 200, p.text
review = client.get("/api/v1/organizations/ownership-review", headers={"Authorization": "Bearer " + p.json()["access_token"]})
assert review.status_code == 200, review.text
print(json.dumps({"clinic_history": [[e["id"], e["action"]] for e in history.json()],
                  "review": [[x["subject_type"], x["subject_id"], x["kind"]] for x in review.json()]}))
"""


class Databases:
    """Fresh databases for each stage: SQLite files, or PostgreSQL databases on the given server."""

    def __init__(self, scratch, pg_url=None):
        # The explicit driver: the earlier revisions' alembic reads the URL as given (B-121).
        if pg_url:
            pg_url = pg_url.replace("postgresql://", "postgresql+psycopg2://", 1)
        self.scratch, self.pg_url, self.made = Path(scratch), pg_url, []

    def url(self, name):
        if not self.pg_url:
            return "sqlite:///" + (self.scratch / f"{name}.sqlite").as_posix()
        return self.pg_url.rsplit("/", 1)[0] + f"/ms001_audit_{name}"

    def _admin(self):
        return sa.create_engine(self.pg_url, isolation_level="AUTOCOMMIT")

    def create(self, name, template=None):
        if not self.pg_url:
            target = self.scratch / f"{name}.sqlite"
            if template:
                shutil.copy(self.scratch / f"{template}.sqlite", target)
            return self.url(name)
        engine = self._admin()
        with engine.connect() as c:
            c.execute(sa.text(f"DROP DATABASE IF EXISTS ms001_audit_{name}"))
            c.execute(sa.text(f"CREATE DATABASE ms001_audit_{name}"
                              + (f" TEMPLATE ms001_audit_{template}" if template else "")))
        engine.dispose()
        self.made.append(name)
        return self.url(name)

    def engine(self, name):
        return sa.create_engine(self.url(name))

    def drop_all(self):
        if self.pg_url and self.made:
            engine = self._admin()
            with engine.connect() as c:
                for name in self.made:
                    c.execute(sa.text(f"DROP DATABASE IF EXISTS ms001_audit_{name}"))
            engine.dispose()


def rows(engine):
    with engine.connect() as c:
        cols = {x["name"] for x in sa.inspect(c).get_columns("audit_logs")}
        pick = "id, action, user_system, org_id, clinic_id" + (", scope_source" if "scope_source" in cols else "")
        return {str(r[0]): tuple(r[1:]) for r in c.execute(sa.text(f"SELECT {pick} FROM audit_logs"))}


def verify(base, previous, installed, dbs, report_path=None):
    report = {}
    fixture = {"FIXTURE_PASSWORD": secrets.token_urlsafe(24), "ADMIN": ADMIN, "INACTIVE": INACTIVE, "PLATFORM": PLATFORM}
    url = dbs.create("previous")
    migrate(base, url)
    engine = dbs.engine("previous")
    with engine.begin() as c:
        assert c.execute(sa.text("SELECT version_num FROM alembic_version")).scalar() == "p7_waiting_room_evidence"
        c.execute(sa.text("INSERT INTO organizations (id, name, status, time_zone, created_date) "
                          "VALUES ('ORG-QA', 'QA Organization', 'Active', 'UTC', :d)"),
                  {"d": datetime.utcnow() - timedelta(days=60)})
        c.execute(sa.text("INSERT INTO clinics (id, name, status) VALUES ('CLINIC-QA', 'QA Clinic', 'Active')"))
        c.execute(sa.text("INSERT INTO users (email, hashed_password, full_name, role, org_id, clinic_id, is_active) "
                          "VALUES (:e, 'unset', 'Clinic Admin', 'Clinic Manager', 'ORG-QA', 'CLINIC-QA', :yes), "
                          "(:i, 'unset', 'Inactive Staff', 'Front Desk', 'ORG-QA', 'CLINIC-QA', :no)"),
                  {"e": ADMIN, "i": INACTIVE, "yes": True, "no": False})
        c.execute(sa.text("INSERT INTO audit_logs (id, timestamp, user_system, action, module, correlation_id) "
                          "VALUES ('legacy-login', :t, :e, 'SECURITY:USER_LOGIN', 'Authentication', 'Auth')"),
                  {"t": datetime.utcnow() - timedelta(days=1), "e": ADMIN})
    engine.dispose()
    migrate(previous, url)                                   # c48511b r1: copies scope onto the older row
    events = run_app(previous, url, PREVIOUS_EVENTS, **fixture)
    engine = dbs.engine("previous")
    before = rows(engine)
    engine.dispose()
    screen = events["screen"]
    inactive = next(k for k, v in before.items() if v[0] == "SECURITY:FAILED_LOGIN_INACTIVE")
    controls = [k for k, v in before.items() if v[0] == "SECURITY:USER_LOGIN" and k != "legacy-login"]
    assert len(controls) == 2
    for key in [screen, inactive, "legacy-login"] + controls:
        assert before[key][2:4] == ("ORG-QA", "CLINIC-QA"), (key, before[key])
    report["previous_rows"] = {k: list(v) for k, v in before.items()}
    dbs.create("backup", template="previous")                # the trusted pre-upgrade snapshot
    dbs.create("installed", template="previous")

    # Corrected path: c48511b -> this revision
    upgrade_reviewed_fixture(url, dbs.engine("previous"))
    engine = dbs.engine("previous")
    after = rows(engine)
    with engine.connect() as c:
        archive = {str(r[0]): (r[1], r[2]) for r in c.execute(sa.text(
            "SELECT audit_id, org_id, clinic_id FROM audit_scope_archive"))}
    engine.dispose()
    for key in [screen, inactive] + controls:
        assert after[key][2:5] == ("ORG-QA", "CLINIC-QA", "event"), (key, after[key])
    assert after["legacy-login"][2:5] == (None, None, "unresolved")
    assert archive == {"legacy-login": ("ORG-QA", "CLINIC-QA")}
    seen = run_app(CURRENT, url, CURRENT_READ, **fixture)
    visible = {i for i, _ in seen["clinic_history"]}
    assert {screen, inactive, *controls} <= visible, seen
    assert "legacy-login" not in visible
    assert ["audit_event", "legacy-login", "ambiguous_scope"] in seen["review"], seen["review"]
    report["corrected_upgrade"] = {"rows": {k: list(v) for k, v in after.items()}, "archive": archive,
                                   "clinic_history": seen["clinic_history"], "review": seen["review"]}

    # Recovery path: c48511b -> ad8c6f2 (reviewed) -> this revision + restore from the backup
    installed_url = dbs.url("installed")
    migrate(installed, installed_url)
    engine = dbs.engine("installed")
    lost = rows(engine)
    engine.dispose()
    assert lost[screen][2:5] == (None, None, "unresolved") and lost[inactive][2:5] == (None, None, "unresolved"), lost
    upgrade_reviewed_fixture(installed_url, dbs.engine("installed"))
    engine = dbs.engine("installed")
    with engine.connect() as c:
        listed = {str(r[0]): r[1] for r in c.execute(sa.text(
            "SELECT subject_id, kind FROM ownership_review WHERE subject_type = 'audit_event'"))}
    engine.dispose()
    assert listed.get(screen) == "missing_scope" and listed.get(inactive) == "missing_scope", listed
    restore_report = Path(dbs.scratch) / "restore_report.json"
    subprocess.run([sys.executable, "-B", str(CURRENT / "scripts/restore_audit_scope.py"), "--live", installed_url,
                    "--backup", dbs.url("backup"), "--apply", "--report", str(restore_report)],
                   cwd=CURRENT, env=env_for(CURRENT, installed_url), check=True)
    restored = json.loads(restore_report.read_text(encoding="utf-8"))
    outcome = {r["audit_id"]: r["outcome"] for r in restored["rows"]}
    assert outcome == {screen: "restored", inactive: "restored", "legacy-login": "restricted"}, outcome
    assert sum(restored["counts"].values()) == restored["withdrawn_rows"] == 3
    engine = dbs.engine("installed")
    fixed = rows(engine)
    engine.dispose()
    for key in [screen, inactive]:
        assert fixed[key][2:5] == ("ORG-QA", "CLINIC-QA", "event"), (key, fixed[key])
    seen = run_app(CURRENT, installed_url, CURRENT_READ, **fixture)
    visible = {i for i, _ in seen["clinic_history"]}
    assert {screen, inactive} <= visible and "legacy-login" not in visible, seen
    report["recovery"] = {"lost_after_reviewed_revision": {k: list(lost[k]) for k in (screen, inactive)},
                          "listed": listed, "restore": restored, "clinic_history": seen["clinic_history"]}

    print("Previous app wrote: screen action, inactive sign-in, two sign-ins (all ORG-QA / CLINIC-QA).")
    print("Corrected upgrade: all four kept with scope 'event' and visible to the clinic administrator;")
    print("  the older row copied by r1 is restricted, its value archived and listed for review.")
    print("Reviewed revision lost 2 events; this revision listed them; restore:", restored["counts"],
          "of", restored["withdrawn_rows"], "withdrawn rows; both visible again.")
    if report_path:
        Path(report_path).write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("base_backend", type=Path)
    parser.add_argument("previous_backend", type=Path)
    parser.add_argument("installed_backend", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ms001-audit-") as scratch:
        dbs = Databases(scratch, os.environ.get("MS001_AUDIT_DATABASE_URL"))
        try:
            verify(args.base_backend.resolve(), args.previous_backend.resolve(), args.installed_backend.resolve(),
                   dbs, args.report)
        finally:
            dbs.drop_all()
