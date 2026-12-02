"""Replay the published pre-MS-001 schema with synthetic, attributable legacy records."""
import argparse
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

import sqlalchemy as sa

CURRENT = Path(__file__).resolve().parents[2]


def runtime_env(backend, url):
    env = dict(os.environ, SQLALCHEMY_DATABASE_URL=url)
    env.pop("DATABASE_URL", None)
    env["PYTHONPATH"] = str(backend / "src/runtime") + os.pathsep + env.get("PYTHONPATH", "")
    return env


def migrate(backend, url, revision="head"):
    subprocess.run([sys.executable, "-B", "-m", "alembic", "upgrade", revision],
                   cwd=backend, env=runtime_env(backend, url), check=True)


def verify_session(backend, url, ticket, before):
    # Import this revision's routes and validator in a fresh process.
    common = """
import os
from pathlib import Path
from fastapi.testclient import TestClient
from app.main import app
from app.db.database import SessionLocal
from app.models.user import User
from app.core.security import get_password_hash
client = TestClient(app)
ticket = Path(os.environ["CUTOVER_TICKET"])
"""
    sign_in = """
with SessionLocal() as db:
    user = db.query(User).filter_by(email="staffed@example.org").one()
    user.hashed_password = get_password_hash(os.environ["FIXTURE_PASSWORD"])
    user.is_active = True
    db.commit()
login = client.post("/api/v1/auth/login", json={"email": "staffed@example.org", "password": os.environ["FIXTURE_PASSWORD"]})
assert login.status_code == 200, login.status_code
ticket.write_text(login.json()["access_token"])
"""
    check = """
response = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer " + ticket.read_text()})
assert response.status_code == int(os.environ["EXPECTED_STATUS"]), response.status_code
"""
    env = runtime_env(backend, url)
    env.update(TESTING="1", CUTOVER_TICKET=str(ticket), FIXTURE_PASSWORD=secrets.token_urlsafe(24),
               EXPECTED_STATUS="200" if before else "401")
    subprocess.run([sys.executable, "-B", "-c", common + (sign_in if before else "") + check],
                   env=env, cwd=backend, check=True)


def verify(base, url, ticket):
    driver_url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
    engine = sa.create_engine(driver_url)
    try:
        if sa.inspect(engine).get_table_names():
            raise ValueError("The migration fixture requires an empty database")
        migrate(base, driver_url)
        with engine.begin() as db:
            assert db.scalar(sa.text("SELECT version_num FROM alembic_version")) == "p7_waiting_room_evidence"
            db.execute(sa.text("INSERT INTO organizations(id,name,status) VALUES(:id,:id,'Active')"),
                       [{"id": org} for org in ("O-A", "O-B")])
            db.execute(sa.text("INSERT INTO clinics(id,name,status) VALUES(:id,:id,'Active')"),
                       [{"id": cid} for cid in ("quiet", "staffed", "conflict", "orphan")])
            db.execute(sa.text("INSERT INTO org_clinics(id,name,organization_id,is_active) VALUES(:id,:id,'O-A',:active)"),
                       [{"id": cid, "active": True} for cid in ("quiet", "oldonly", "conflict")])
            db.execute(sa.text("INSERT INTO users(email,hashed_password,org_id,clinic_id,role) "
                               "VALUES(:email,'fixture','O-B',:clinic,'Staff User')"),
                       [{"email": cid + "@example.org", "clinic": cid} for cid in ("staffed", "conflict")])
            db.execute(sa.text("INSERT INTO audit_logs(id,user_system,action) VALUES('legacy','staffed@example.org','LEGACY_EVENT')"))
            db.execute(sa.text("INSERT INTO settings(id,practice_name) VALUES(1,'Original preference')"))
            before = dict(db.execute(sa.text("SELECT id, organization_id FROM org_clinics")).all())
            assert before == {"quiet": "O-A", "oldonly": "O-A", "conflict": "O-A"}
        verify_session(base, driver_url, ticket, before=True)
        migrate(CURRENT, url, "r1_ms001_foundation")
        with engine.begin() as db:
            db.execute(sa.text("INSERT INTO audit_logs(id,user_system,action,org_id,clinic_id) "
                               "VALUES('known','staffed@example.org','SECURITY:PASSWORD_CHANGE_FAILED','O-A','quiet')"))
            db.execute(sa.text("INSERT INTO settings(id,practice_name,org_id) VALUES "
                               "(2,'First organization preference','O-B'),(3,'Second organization preference','O-B')"))
        migrate(CURRENT, url, "r14_ms004_clinic_profiles")
        verify_session(CURRENT, url, ticket, before=False)
        with engine.connect() as db:
            owners = dict(db.execute(sa.text("SELECT id,org_id FROM clinics")).all())
            assert owners == {"quiet": "O-A", "staffed": "O-B", "oldonly": "O-A", "conflict": None, "orphan": None}
            review = set(db.execute(sa.text("SELECT subject_type,subject_id,kind FROM ownership_review")).all())
            assert {("clinic", "conflict", "conflict"), ("clinic", "orphan", "orphan"),
                    ("settings", "1", "orphan"), ("settings_copy", "3", "duplicate")} <= review
            # Visibility follows recorded event-time scope even when the actor currently belongs to O-B.
            historical = db.execute(sa.text("SELECT id,org_id,clinic_id,scope_source FROM audit_logs WHERE id IN ('known','legacy') ORDER BY id")).all()
            assert historical == [("known", "O-A", "quiet", "event"), ("legacy", None, None, "unresolved")]
            kept = db.execute(sa.text("SELECT practice_name,org_id FROM settings ORDER BY id")).all()
            assert kept == [("Original preference", None), ("First organization preference", "O-B"), ("O-A", "O-A")]
            archive = sa.Table("settings_duplicate_archive", sa.MetaData(), autoload_with=db)
            assert db.scalar(sa.select(archive.c.original_values))["practice_name"] == "Second organization preference"
            print("Original signed-in session accepted on base and rejected after upgrade.")
            print("Legacy mappings:", sorted(before.items()))
            print("Upgraded owners:", sorted(owners.items()))
            print("Review rows:", sorted(review))
            print("Event scope:", historical)
            print("Original settings retained, duplicate archived and missing organization defaults initialized.")
        # The unowned fixtures are intentionally incomplete. An unattended rollout must stop here.
        try:
            migrate(CURRENT, url)
        except subprocess.CalledProcessError:
            with engine.connect() as db:
                assert db.scalar(sa.text("SELECT version_num FROM alembic_version")) == "r14_ms004_clinic_profiles"
        else:
            raise AssertionError("Unreviewed legacy clinics were released")
        # These ownership choices are explicit synthetic owner input, after checking the original history above.
        with engine.begin() as db:
            for cid, org in {"quiet": "O-A", "oldonly": "O-A", "conflict": "O-A", "orphan": "O-B", "staffed": "O-B"}.items():
                db.execute(sa.text("UPDATE clinics SET org_id=:org, code=:code, email='test@example.org', "
                                   "phone='+12025550123', address='Synthetic QA street', city='Boston', state='MA', "
                                   "zip_code='02108', postal_verified_by='synthetic-reviewer', country='US', time_zone='America/New_York' WHERE id=:cid"),
                           {"cid": cid, "org": org, "code": "QA-" + cid.upper()})
        migrate(CURRENT, url)
        with engine.connect() as db:
            assert dict(db.execute(sa.text("SELECT id,organization_id FROM org_clinics")).all()) == before
            assert db.scalar(sa.text("SELECT count(*) FROM clinics")) == 5
    finally:
        engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("base_backend", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ms001-upgrade-") as scratch:
        default_url = "sqlite:///" + (Path(scratch) / "fixture.sqlite").as_posix()
        verify(args.base_backend.resolve(), os.environ.get("MS001_UPGRADE_DATABASE_URL", default_url), Path(scratch) / "ticket")
