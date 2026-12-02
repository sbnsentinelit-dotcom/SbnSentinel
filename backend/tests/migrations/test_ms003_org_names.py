"""A legacy name collision needs an owner decision. Migration must leave the records intact."""
import os
from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory


@pytest.fixture(params=["sqlite"] + (["postgresql"] if os.environ.get("SENTINEL_TEST_DATABASE_URL", "").startswith("postgresql") else []))
def legacy_connection(request, tmp_path):
    postgres = request.param == "postgresql"
    url = os.environ["SENTINEL_TEST_DATABASE_URL"] if postgres else "sqlite:///" + (tmp_path / "legacy.sqlite").as_posix()
    target = sa.engine.make_url(url)
    if target.drivername == "postgresql":
        target = target.set(drivername="postgresql+psycopg2")
    engine = sa.create_engine(target)
    try:
        with engine.connect() as conn, conn.begin() as transaction:
            if postgres:
                schema = "ms003_test_" + uuid4().hex
                conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
                conn.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
            else:
                conn.exec_driver_sql("PRAGMA foreign_keys = ON")
            yield conn
            transaction.rollback()
    finally:
        engine.dispose()


def test_legacy_name_conflict_can_be_resolved_and_retried(legacy_connection):
    backend = Path(__file__).resolve().parents[2]
    config = Config(str(backend / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "alembic"))
    revision = ScriptDirectory.from_config(config).get_revision("r11_ms003_org_names").module
    conn = legacy_connection
    conn.exec_driver_sql("CREATE TABLE organizations (id TEXT PRIMARY KEY, name TEXT NOT NULL)")
    conn.exec_driver_sql("CREATE TABLE org_clinics (id TEXT PRIMARY KEY, organization_id TEXT REFERENCES organizations(id))")
    conn.exec_driver_sql("INSERT INTO organizations VALUES ('A', 'Harbor   Clinic'), ('B', 'harbor CLINIC')")
    conn.exec_driver_sql("INSERT INTO org_clinics VALUES ('clinic-a', 'A')")
    with Operations.context(MigrationContext.configure(conn)):
        with pytest.raises(RuntimeError, match="IDs A and B"):
            revision.upgrade()
        assert "name_key" not in {c["name"] for c in sa.inspect(conn).get_columns("organizations")}
        conn.exec_driver_sql("UPDATE organizations SET name='Different Clinic' WHERE id='B'")
        revision.upgrade()
        assert conn.exec_driver_sql("SELECT name, name_key FROM organizations ORDER BY id").all() == [
            ("Harbor   Clinic", "harbor clinic"), ("Different Clinic", "different clinic")]
        revision.downgrade()
        assert conn.exec_driver_sql("SELECT organization_id FROM org_clinics").scalar_one() == "A"
        with pytest.raises(sa.exc.IntegrityError), conn.begin_nested():
            conn.exec_driver_sql("INSERT INTO org_clinics VALUES ('foreign-clinic', 'unknown-org')")


def test_archive_preserves_legacy_and_blocks_indirect_business_writes(legacy_connection):
    backend = Path(__file__).resolve().parents[2]
    config = Config(str(backend / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "alembic"))
    revision = ScriptDirectory.from_config(config).get_revision("r13_ms003_lifecycle").module
    conn = legacy_connection
    conn.exec_driver_sql("CREATE TABLE organizations (id TEXT PRIMARY KEY, status TEXT, name TEXT)")
    conn.exec_driver_sql("CREATE TABLE clinics (id TEXT PRIMARY KEY, org_id TEXT REFERENCES organizations(id))")
    conn.exec_driver_sql("CREATE TABLE users (id INTEGER PRIMARY KEY, org_id TEXT, clinic_id TEXT, role TEXT, is_active BOOLEAN, "
                         "email TEXT, full_name TEXT, phone TEXT, job_title TEXT)")
    conn.exec_driver_sql("CREATE TABLE integrations (id TEXT PRIMARY KEY, org_id TEXT)")
    conn.exec_driver_sql("CREATE TABLE connectors (id TEXT PRIMARY KEY, clinic_id TEXT)")
    conn.exec_driver_sql("CREATE TABLE connector_events (id TEXT PRIMARY KEY, connector_id TEXT, note TEXT)")
    conn.exec_driver_sql("INSERT INTO organizations VALUES ('a','Active','A'),('b','Active','B')")
    conn.exec_driver_sql("INSERT INTO clinics VALUES ('ca','a'),('cb','b'),('orphan',NULL)")
    conn.exec_driver_sql("INSERT INTO connectors VALUES ('xa','ca'),('xb','cb')")
    conn.exec_driver_sql("INSERT INTO connector_events VALUES ('old','xa','prior')")
    revision._archive_guards(conn)
    revision._ownership(conn)
    assert conn.exec_driver_sql("SELECT org_id FROM clinics WHERE id='orphan'").scalar_one() is None
    with pytest.raises(sa.exc.IntegrityError, match="Tenant organization is required"), conn.begin_nested():
        conn.exec_driver_sql("INSERT INTO clinics VALUES ('unowned',NULL)")
    conn.exec_driver_sql("UPDATE organizations SET status='Suspended' WHERE id='a'")
    conn.exec_driver_sql("UPDATE organizations SET status='Archived' WHERE id='a'")
    for statement in ("INSERT INTO connector_events VALUES ('new','xa','background sync')",
                      "UPDATE connector_events SET connector_id='xb' WHERE id='old'",
                      "DELETE FROM connector_events WHERE id='old'",
                      "UPDATE organizations SET name='changed' WHERE id='a'"):
        with pytest.raises(sa.exc.IntegrityError, match="Archived organization is read-only"), conn.begin_nested():
            conn.exec_driver_sql(statement)
    assert conn.exec_driver_sql("SELECT note FROM connector_events WHERE id='old'").scalar_one() == 'prior'
    conn.exec_driver_sql("INSERT INTO connector_events VALUES ('allowed','xb','other organization')")
