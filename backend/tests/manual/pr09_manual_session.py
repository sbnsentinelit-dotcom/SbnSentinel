"""Local PR #9 manual QA fixture. Run from the checkout with its backend interpreter."""
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4


def add_chart_visit(db, clinic, now):
    from app.models.encounter import EncounterModel
    from app.models.patient_flow import ARRIVED, CONSULT_START, ClinicRoomModel, VisitEventModel

    db.add(ClinicRoomModel(clinic_id=clinic, name="QA Room", kind="consult"))
    db.add(EncounterModel(id="qa-chart", clinic_id=clinic, patient_id="QA Chart Visitor",
                          patient_ref="QA-CHART", provider_id="QA Doctor", date=now.date().isoformat(),
                          type="Fixture visit"))
    for event, when in [(ARRIVED, now - timedelta(minutes=2)), (CONSULT_START, now)]:
        db.add(VisitEventModel(event_key="qa-chart-" + event, clinic_id=clinic, visit_id="qa-chart",
                               event_type=event, event_time=when, known_at=when, room="QA Room",
                               patient_name="QA Chart Visitor", patient_ref="QA-CHART", provider="QA Doctor",
                               department="QA", source="synthetic"))


def main():
    repo = Path.cwd()
    backend = repo / "backend"
    if not (backend / "alembic.ini").is_file():
        sys.exit("Start this command at the repository root.")
    branch = subprocess.check_output(["git", "branch", "--show-current"], text=True).strip()
    if branch != "fix/ms-002-authorization":
        sys.exit("Open the checkout for fix/ms-002-authorization first.")
    port = 8019
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", port))
    with tempfile.TemporaryDirectory(prefix="sentinel-pr09-manual-") as tmp:
        runtime = str(backend / "src/runtime")
        url = "sqlite:///" + (Path(tmp) / "manual.sqlite").as_posix()
        os.environ.update(TESTING="1", ENVIRONMENT="DEVELOPMENT", DATABASE_URL=url,
                          SENTINEL_TEST_DATABASE_URL=url, SQLALCHEMY_DATABASE_URL=url, SECRET_KEY=secrets.token_hex(32),
                          ENABLE_PRACTICE_FUSION="false", ENABLE_LIVE_SIMULATION="false",
                          LEARNING_ENGINE_ENABLED="false", SYNTHETIC_TEST_ENABLED="false",
                          ALLOWED_WS_ORIGINS='["http://127.0.0.1:3009"]',
                          PYTHONPATH=runtime + os.pathsep + os.environ.get("PYTHONPATH", ""))
        sys.path.insert(0, runtime)
        subprocess.run([sys.executable, "-B", "-m", "alembic", "upgrade", "head"], cwd=backend, check=True)
        from app.db.database import SessionLocal, engine
        from app.core.security import get_password_hash
        from app.models.audit import AuditLogModel
        from app.models.authorization import RolePermission
        from app.models.clinic import ClinicModel
        from app.models.clinic_message import ClinicMessage
        from app.models.encounter import EncounterModel
        from app.models.organization import OrganizationModel
        from app.models.patient_flow import PatientFlowActionModel, VisitEventModel
        from app.models.user import User

        org, clinic, visit = "qa-org", "qa-clinic", "qa-visit"
        roles = {"staff": "Staff User", "owner": "Organization Administrator",
                 "peer": "Practice Manager", "audit": "Read-Only Auditor",
                 "clinic": "Clinic Administrator", "platform": "System Administrator",
                 "ops": "Operations Manager"}
        password = secrets.token_urlsafe(18) + "7a"
        now = datetime.utcnow() - timedelta(seconds=30)
        with SessionLocal() as db:
            db.add(OrganizationModel(id=org, name="QA Organization", status="Active", organization_code="QA-MANUAL",
                                     legal_name="QA Organization", display_name="QA Organization", country="AE",
                                     time_zone="Asia/Dubai", contact_person="QA Contact",
                                     contact_email="contact@example.org", contact_phone="+971500000001"))
            db.add(ClinicModel(id=clinic, org_id=org, name="QA Clinic", status="Active"))
            for name, role in roles.items():
                db.add(User(email=name + "@example.org", full_name="QA " + name, role=role,
                            org_id=None if name == "platform" else org,
                            clinic_id=clinic if name in ("staff", "peer", "clinic", "ops") else None,
                            is_active=True, hashed_password=get_password_hash(password)))
            db.add(EncounterModel(id=visit, clinic_id=clinic, patient_id="QA Visitor", patient_ref="PAT20260001",
                                  provider_id="QA Doctor", date=now.date().isoformat(), type="Fixture visit"))
            db.add(VisitEventModel(event_key="qa-arrived", clinic_id=clinic, visit_id=visit, patient_name="QA Visitor",
                                   patient_ref="PAT20260001", event_type="ARRIVED", event_time=now,
                                   known_at=now, source="synthetic", provider="QA Doctor", department="QA"))
            add_chart_visit(db, clinic, now)
            db.commit()
            users = {name: db.query(User.id).filter_by(email=name + "@example.org").scalar() for name in roles}

        def add_messages(first, last):
            with SessionLocal() as db:
                for number in range(first, last + 1):
                    for recipient in ("staff", "peer"):
                        db.add(ClinicMessage(org_id=org, clinic_id=clinic, sender_id=users["owner"],
                                             recipient_id=users[recipient], request_id=str(uuid4()),
                                             body=f"{recipient} fixture {number}"))
                db.commit()

        add_messages(1, 5)
        last = 5
        args = [sys.executable, "-B", "-m", "uvicorn", "app.main:app",
                "--host", "127.0.0.1", "--port", str(port), "--no-access-log"]
        with (Path(tmp) / "server.log").open("w", encoding="utf-8") as log:
            server = subprocess.Popen(args, cwd=backend, stdout=log, stderr=subprocess.STDOUT)
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                for _ in range(120):
                    if server.poll() is not None:
                        raise RuntimeError("QA backend stopped during startup.")
                    try:
                        with opener.open("http://127.0.0.1:8019/", timeout=1):
                            break
                    except OSError:
                        time.sleep(0.5)
                else:
                    raise RuntimeError("QA backend startup timed out.")
                print("QA backend ready on http://127.0.0.1:8019")
                print("Local logins:", ", ".join(name + "@example.org" for name in roles))
                print("Temporary password:", password)
                grant = "patient_flow.post_visit_status"
                while True:
                    choice = input("1 revoke staff status edit | 2 restore | 3 add 130 | 4 counts | p password | q quit > ").strip().lower()
                    if choice == "q":
                        break
                    if choice == "p":
                        print("Temporary password:", password)
                        continue
                    if choice in ("1", "2"):
                        with SessionLocal() as db:
                            key = (roles["staff"], grant)
                            row = db.get(RolePermission, key)
                            if choice == "1" and row is not None:
                                db.delete(row)
                            if choice == "2" and row is None:
                                db.add(RolePermission(role=key[0], permission=key[1]))
                            db.commit()
                        print("Staff status edit", "revoked" if choice == "1" else "restored")
                    elif choice == "3":
                        add_messages(last + 1, last + 130)
                        last += 130
                        print("Numbered rows per recipient:", last)
                    elif choice == "4":
                        with SessionLocal() as db:
                            actions = db.query(PatientFlowActionModel).filter_by(org_id=org, clinic_id=clinic).count()
                            denials = db.query(AuditLogModel).filter_by(org_id=org, action="PERMISSION_DENIED").count()
                        print("Visit actions:", actions, "| Organization permission denials:", denials)
            finally:
                if server.poll() is None:
                    server.terminate()
                    server.wait(timeout=20)
                engine.dispose()


if __name__ == "__main__":
    main()
