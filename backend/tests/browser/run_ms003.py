"""Exercise the MS-003 organization UI and verify its durable writes on a disposable database."""
import argparse
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
from contextlib import ExitStack, closing
from pathlib import Path
from sqlite3 import connect

from run_ms001 import BACKEND, FRONTEND, stop, wait_ready


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dev", action="store_true", help="use the Next development server")
    args = parser.parse_args()
    node = os.environ.get("NODE_BINARY", "node")
    with tempfile.TemporaryDirectory(prefix="ms003-browser-") as folder, ExitStack() as stack:
        db = Path(folder) / "browser.sqlite"
        url = "sqlite:///" + db.as_posix()
        env = dict(os.environ, DATABASE_URL=url, SQLALCHEMY_DATABASE_URL=url, TESTING="1", ENVIRONMENT="DEVELOPMENT",
                   REQUIRED_CONNECTORS="[]", SECRET_KEY=secrets.token_hex(32), AUDIT_PW=secrets.token_urlsafe(22) + "A9",
                   NEXT_PUBLIC_BACKEND_URL="http://127.0.0.1:58231", NEXT_TELEMETRY_DISABLED="1",
                   ALLOWED_WS_ORIGINS='["http://127.0.0.1:58230"]',
                   PYTHONPATH=str(BACKEND / "src/runtime") + os.pathsep + os.environ.get("PYTHONPATH", ""))

        def backend(*argv):
            subprocess.run([sys.executable, *argv], cwd=BACKEND, env=env, check=True)
        backend("-m", "alembic", "upgrade", "head")
        backend("-c", """import os
from app.db.database import SessionLocal
from app.core.security import get_password_hash
from app.models.user import User, UserRole
from app.models.organization import OrganizationModel
with SessionLocal.begin() as db:
    db.add(User(email='platform@audit.example.org', full_name='QA Platform', role=UserRole.SYSTEM_ADMINISTRATOR.value,
                hashed_password=get_password_hash(os.environ['AUDIT_PW']), is_active=True))
    org = OrganizationModel(id='archive-qa', name='Archived Browser Fixture', display_name='Archive QA',
        legal_name='Archive QA Limited', organization_code='ARCH-QA', country='GB', time_zone='Europe/London',
        contact_person='QA Contact', contact_email='archive@example.org', contact_phone='+442079460001', status='Active')
    db.add(org)
    db.flush()
    for name, role in [('owner', UserRole.ORGANIZATION_ADMINISTRATOR), ('reviewer', UserRole.READ_ONLY_AUDITOR)]:
        db.add(User(email=name+'@audit.example.org', full_name=name, role=role.value, org_id=org.id,
                    hashed_password=get_password_hash(os.environ['AUDIT_PW']), is_active=True))
    db.flush()
    live = OrganizationModel(id='clinic-browser-org', name='Clinic Browser Fixture', display_name='Clinic QA',
        legal_name='Clinic QA Limited', organization_code='CLINIC-QA', country='GB', time_zone='Europe/London',
        contact_person='QA Contact', contact_email='clinic@example.org',contact_phone='+442079460002',status='Active')
    db.add(live)
    db.flush()
    db.add(User(email='clinic-owner@audit.example.org',full_name='Clinic owner',role=UserRole.ORGANIZATION_ADMINISTRATOR.value,
                org_id=live.id,hashed_password=get_password_hash(os.environ['AUDIT_PW']),is_active=True))
    db.add(User(email='qa-member@audit.example.org',full_name='QA member',role=UserRole.UNASSIGNED.value,
                org_id=live.id,hashed_password=get_password_hash(os.environ['AUDIT_PW']),is_active=True))
    org.status='Suspended'
    db.flush()
    org.status='Archived'""")
        api = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port",
                                "58231", "--no-access-log"], cwd=BACKEND, env=env)
        stack.callback(stop, api)
        wait_ready(58231, api)
        if args.dev:
            command, cwd = [node, "node_modules/next/dist/bin/next", "dev", "--webpack", "-H", "127.0.0.1", "-p", "58230"], FRONTEND
        else:
            cwd, command = FRONTEND / ".next/standalone", [node, "server.js"]
            shutil.copytree(FRONTEND / ".next/static", cwd / ".next/static", dirs_exist_ok=True)
            if (FRONTEND / "public").is_dir():
                shutil.copytree(FRONTEND / "public", cwd / "public", dirs_exist_ok=True)
        ui = subprocess.Popen(command, cwd=cwd, env=dict(env, HOSTNAME="127.0.0.1", PORT="58230"))
        stack.callback(stop, ui)
        wait_ready(58230, ui)
        subprocess.run([node, Path(__file__).with_name("ms003.cjs")], env=env, check=True, timeout=240)
        with closing(connect(db)) as conn:
            clinic_id, city, clinic_status = conn.execute("SELECT id,city,status FROM clinics WHERE code='BROWSER-CLINIC'").fetchone()
            assert (city, clinic_status) == ("Liverpool", "Inactive")
            for action in ("CLINIC_CREATED", "CLINIC_UPDATED", "CLINIC_ACTIVATED", "CLINIC_DEACTIVATED", "CLINIC_ADMINISTRATOR_ASSIGNED"):
                assert conn.execute("SELECT count(*) FROM audit_logs WHERE clinic_id=? AND action=? AND correlation_id IS NOT NULL",
                                    (clinic_id, action)).fetchone()[0] == 1
            org, status, zone = conn.execute("SELECT id,status,time_zone FROM organizations WHERE organization_code=?",
                                             ("HARBOR-BROWSER",)).fetchone()
            assert (status, zone) == ("Suspended", "America/Chicago")
            assert conn.execute("SELECT date_format,time_format FROM settings WHERE org_id=? AND clinic_id IS NULL",
                                (org,)).fetchone() == ("MM/DD/YYYY", "12h")
            events = conn.execute("SELECT action, correlation_id FROM audit_logs WHERE org_id=?", (org,)).fetchall()
            expected = {"ORGANIZATION_CREATED", "ORGANIZATION_UPDATED",
                        "ORGANIZATION_SUSPENDED", "ORGANIZATION_ARCHIVED", "ORGANIZATION_RESTORED"}
            assert all(sum(action == key and bool(cid) for action, cid in events) == 1 for key in expected), events
            assert sum(action == "ORGANIZATION_PREFERENCES_UPDATED" and bool(cid) for action, cid in events) == 3, events


if __name__ == "__main__":
    main()
