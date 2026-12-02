"""Check upgraded databases against the application catalog, independently of ORM create hooks."""
import os
from pathlib import Path
import subprocess
import sys


def assert_catalog(connection):
    from sqlalchemy import text
    from app.core.permission_catalog import GROUPS
    from app.models.user import UserRole

    assert set(connection.execute(text("SELECT name FROM roles")).scalars()) == {r.value for r in UserRole}
    assert set(connection.execute(text("SELECT code FROM permissions")).scalars()) == {
        code for _, codes in GROUPS for code in codes}
    expected = {(role, code) for roles, codes in GROUPS for role in roles for code in codes}
    actual = set(connection.execute(text("SELECT role, permission FROM role_permissions")))
    assert expected == actual, f"Missing grants: {sorted(expected - actual)}. Extra grants: {sorted(actual - expected)}"


def verify_upgrade():
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect, text

    url = os.environ.get("SENTINEL_TEST_DATABASE_URL")
    if not url or os.environ.get("SQLALCHEMY_DATABASE_URL") != url or os.environ.get("DATABASE_URL", url) != url:
        raise RuntimeError("Set both test database URLs to the same disposable database before running migrations")
    engine = create_engine(url)
    if inspect(engine).get_table_names():
        engine.dispose()
        raise RuntimeError("Catalog round trip requires a new, empty test database")
    config = Config("alembic.ini")

    def complete_clinic_review():
        command.upgrade(config, "r14_ms004_clinic_profiles")
        with engine.begin() as conn:
            conn.execute(text("UPDATE clinics SET code='QA-MIG', email='qa@example.org', phone='+12025550123', "
                              "address='QA Street', city='Boston', state='MA', zip_code='02108', postal_verified_by='synthetic-reviewer', country='US', "
                              "time_zone='America/New_York', status='Active' WHERE id='qa-migration-clinic'"))

    command.upgrade(config, "head")
    # The baseline uses live metadata. Rebuild from r6 in this process so the
    # migration itself must create and seed the authorization tables.
    command.downgrade(config, "r6_ms002_finance")
    command.upgrade(config, "r8_scoped_flow_receipts")
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO organizations (id, name) VALUES ('qa-migration-org', 'Synthetic')"))
        conn.execute(text("INSERT INTO clinics (id, org_id, name) VALUES ('qa-migration-clinic', 'qa-migration-org', 'Synthetic')"))
        conn.execute(text("INSERT INTO users (email, hashed_password, role) VALUES ('qa-migration@example.invalid', 'unusable', 'Staff User')"))
        conn.execute(text("INSERT INTO clinic_messages (org_id, clinic_id, sender_id, request_id, body, created_at) "
                          "SELECT 'qa-migration-org', 'qa-migration-clinic', id, 'qa-before-rollout', 'Legacy fixture', CURRENT_TIMESTAMP "
                          "FROM users WHERE email='qa-migration@example.invalid'"))
        conn.execute(text("DELETE FROM role_permissions WHERE role='Staff User' AND permission='clinic_chat.messages'"))
    complete_clinic_review()
    command.upgrade(config, "head")
    with engine.begin() as conn:
        assert conn.execute(text("SELECT track_reads FROM clinic_messages WHERE request_id='qa-before-rollout'")).scalar_one() in (0, False)
        assert conn.execute(text("SELECT count(*) FROM role_permissions WHERE role='Staff User' AND "
                                 "permission IN ('clinic_chat.inbox', 'clinic_chat.mark_read')")).scalar_one() == 0
    # Restore the pristine r8 policy in this throwaway database to compare the
    # default upgrade with the full workbook, including both new operations.
    command.downgrade(config, "r8_scoped_flow_receipts")
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO role_permissions (role, permission) VALUES ('Staff User', 'clinic_chat.messages')"))
    complete_clinic_review()
    command.upgrade(config, "head")
    with engine.connect() as conn:
        assert_catalog(conn)
        # A rolled-back mutation proves the comparison catches one missing grant.
        conn.execute(text("DELETE FROM role_permissions WHERE role='Staff User' AND permission='dashboard.view'"))
        try:
            assert_catalog(conn)
        except AssertionError as exc:
            assert "('Staff User', 'dashboard.view')" in str(exc)
        else:
            raise AssertionError("A removed grant was not detected")
        conn.rollback()
        assert_catalog(conn)
    engine.dispose()


def test_upgrade_head_matches_permission_catalog(tmp_path):
    backend = Path(__file__).resolve().parents[2]
    url = "sqlite:///" + (tmp_path / "catalog.sqlite").as_posix()
    env = dict(os.environ, DATABASE_URL=url, SQLALCHEMY_DATABASE_URL=url, SENTINEL_TEST_DATABASE_URL=url,
               PYTHONPATH=str(backend / "src/runtime") + os.pathsep + os.environ.get("PYTHONPATH", ""))
    subprocess.run([sys.executable, "-B", __file__], env=env, cwd=backend, check=True)


if __name__ == "__main__":
    verify_upgrade()
