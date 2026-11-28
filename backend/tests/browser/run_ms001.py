"""Run the MS-001 browser acceptance test against a disposable database and this checkout."""
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from contextlib import ExitStack, closing
from pathlib import Path
from sqlite3 import connect

ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
SCRIPT = Path(__file__).with_name("idle.cjs")


def wait_ready(port, process):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline and process.poll() is None:
        try:
            with opener.open(f"http://127.0.0.1:{port}", timeout=3) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.4)
    raise RuntimeError(f"Local server on port {port} failed to start")


def stop(process):
    if process.poll() is None:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
        else:
            process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def main():
    node = os.environ.get("NODE_BINARY", "node")
    with tempfile.TemporaryDirectory(prefix="ms001-browser-") as tmp, ExitStack() as stack:
        db = Path(tmp) / "sessions.sqlite"
        os.environ.pop("DATABASE_URL", None)
        os.environ.update(TESTING="1", SECRET_KEY=secrets.token_hex(32), AUDIT_PW=secrets.token_hex(18) + "A9",
                          SQLALCHEMY_DATABASE_URL="sqlite:///" + db.as_posix(),
                          NEXT_PUBLIC_BACKEND_URL="http://127.0.0.1:58231", NEXT_TELEMETRY_DISABLED="1",
                          ALLOWED_WS_ORIGINS='["http://127.0.0.1:58230"]', SESSION_IDLE_TIMEOUT_MINUTES="2")
        runtime = str(BACKEND / "src/runtime")
        sys.path.insert(0, runtime)
        os.environ["PYTHONPATH"] = runtime + os.pathsep + os.environ.get("PYTHONPATH", "")
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)
        from app.db.database import SessionLocal
        from app.core.security import get_password_hash
        from app.models.organization import OrganizationModel
        from app.models.user import User
        with SessionLocal() as session:
            session.add(OrganizationModel(id="AUDIT", name="Browser fixture", status="Active"))
            for tag in ("idle", "active"):
                session.add(User(email=tag + "@audit.example.org", full_name=tag.title() + " Reviewer",
                                 hashed_password=get_password_hash(os.environ["AUDIT_PW"]), is_active=True,
                                 org_id="AUDIT", role="Organization Administrator"))
            session.commit()
        from app.db.database import engine
        engine.dispose()
        backend = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                                    "--port", "58231", "--log-level", "warning", "--no-access-log"], cwd=BACKEND)
        stack.callback(stop, backend)
        standalone = FRONTEND / ".next/standalone"
        shutil.copytree(FRONTEND / ".next/static", standalone / ".next/static", dirs_exist_ok=True)
        if (FRONTEND / "public").is_dir():
            shutil.copytree(FRONTEND / "public", standalone / "public", dirs_exist_ok=True)
        frontend = subprocess.Popen([node, "server.js"], cwd=standalone,
                                    env=dict(os.environ, HOSTNAME="127.0.0.1", PORT="58230"))
        stack.callback(stop, frontend)
        wait_ready(58231, backend)
        wait_ready(58230, frontend)
        subprocess.run([node, SCRIPT], check=True, timeout=330)
        with closing(connect(db)) as conn:
            rows = dict((email, (created, seen, ended, reason)) for email, created, seen, ended, reason in conn.execute(
                "SELECT email, s.created_at, last_seen_at, ended_at, end_reason FROM user_sessions s "
                "JOIN users u ON u.id=s.user_id"))
            created, seen, ended, reason = rows["idle@audit.example.org"]
            assert created == seen and ended and reason == "idle_timeout", rows
            created, seen, ended, reason = rows["active@audit.example.org"]
            assert created < seen and ended is None, rows
            assert conn.execute("SELECT count(*) FROM audit_logs WHERE action='SECURITY:SESSION_IDLE_TIMEOUT'").fetchone() == (1,)
            print("Idle redirected, last activity unchanged, one timeout. Typing kept second session active.")


if __name__ == "__main__":
    main()
