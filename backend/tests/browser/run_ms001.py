"""Run the MS-001 browser acceptance test (two-minute and one-minute idle policies) against disposable
databases and this checkout."""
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


USERS = (("idle", "Organization Administrator"), ("active", "Organization Administrator"),
         ("slow", "Organization Administrator"), ("platform", "System Administrator"))


def run_policy(minutes, node, tmp, stack):
    """One idle policy: fresh database, backend with that limit, the Chromium scenarios, then the server's
    record of every session (PR #8 re-audit A2: one-minute and two-minute policies)."""
    db = Path(tmp) / f"sessions_{minutes}.sqlite"
    env = dict(os.environ, SQLALCHEMY_DATABASE_URL="sqlite:///" + db.as_posix(), SESSION_IDLE_TIMEOUT_MINUTES=str(minutes))
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True, env=env,
                   stdout=subprocess.DEVNULL)
    seed = (
        "import os\n"
        "from app.db.database import SessionLocal\n"
        "from app.core.security import get_password_hash\n"
        "from app.models.organization import OrganizationModel\n"
        "from app.models.user import User\n"
        "with SessionLocal() as session:\n"
        "    session.add(OrganizationModel(id='AUDIT', name='Browser fixture', status='Active', organization_code='BROWSER', legal_name='Browser QA', display_name='Browser QA', country='AE', time_zone='Asia/Dubai', contact_person='Browser QA', contact_email='qa@example.org', contact_phone='+971500000001'))\n"
        f"    for tag, role in {USERS!r}:\n"
        "        session.add(User(email=tag + '@audit.example.org', full_name=tag.title() + ' Reviewer',\n"
        "                         hashed_password=get_password_hash(os.environ['AUDIT_PW']), is_active=True,\n"
        "                         org_id=None if role == 'System Administrator' else 'AUDIT', role=role))\n"
        "    session.commit()\n")
    subprocess.run([sys.executable, "-c", seed], cwd=BACKEND, check=True, env=env)
    backend = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                                "--port", "58231", "--log-level", "warning", "--no-access-log"], cwd=BACKEND, env=env)
    try:
        wait_ready(58231, backend)
        subprocess.run([node, SCRIPT], check=True, timeout=minutes * 60 + 330, env=dict(env, IDLE_MINUTES=str(minutes)))
    finally:
        stop(backend)
    with closing(connect(db)) as conn:
        rows = dict((email, (created, seen, ended, reason)) for email, created, seen, ended, reason in conn.execute(
            "SELECT email, s.created_at, last_seen_at, ended_at, end_reason FROM user_sessions s "
            "JOIN users u ON u.id=s.user_id"))
        for untouched in ("idle", "platform"):
            created, seen, ended, reason = rows[untouched + "@audit.example.org"]
            assert created == seen and ended and reason == "idle_timeout", (minutes, untouched, rows)
        for typing in ("active", "slow"):
            created, seen, ended, reason = rows[typing + "@audit.example.org"]
            assert created < seen and ended is None, (minutes, typing, rows)
        timeouts = conn.execute("SELECT count(*) FROM audit_logs WHERE action='SECURITY:SESSION_IDLE_TIMEOUT'").fetchone()
        assert timeouts == (2,), timeouts
    print(f"{minutes}-minute policy: both untouched screens (dashboard, Platform Admin) returned to sign-in with "
          "last activity unchanged and one timeout each; both typing sessions (one with 3 s delays) stayed active.")


def main():
    node = os.environ.get("NODE_BINARY", "node")
    with tempfile.TemporaryDirectory(prefix="ms001-browser-") as tmp, ExitStack() as stack:
        os.environ.pop("DATABASE_URL", None)
        os.environ.update(TESTING="1", SECRET_KEY=secrets.token_hex(32), AUDIT_PW=secrets.token_hex(18) + "A9",
                          NEXT_PUBLIC_BACKEND_URL="http://127.0.0.1:58231", NEXT_TELEMETRY_DISABLED="1",
                          ALLOWED_WS_ORIGINS='["http://127.0.0.1:58230"]')
        runtime = str(BACKEND / "src/runtime")
        os.environ["PYTHONPATH"] = runtime + os.pathsep + os.environ.get("PYTHONPATH", "")
        standalone = FRONTEND / ".next/standalone"
        shutil.copytree(FRONTEND / ".next/static", standalone / ".next/static", dirs_exist_ok=True)
        if (FRONTEND / "public").is_dir():
            shutil.copytree(FRONTEND / "public", standalone / "public", dirs_exist_ok=True)
        frontend = subprocess.Popen([node, "server.js"], cwd=standalone,
                                    env=dict(os.environ, HOSTNAME="127.0.0.1", PORT="58230"))
        stack.callback(stop, frontend)
        wait_ready(58230, frontend)
        policies = [int(m) for m in os.environ.get("MS001_IDLE_POLICIES", "2,1").split(",")]
        for minutes in policies:
            run_policy(minutes, node, tmp, stack)


if __name__ == "__main__":
    main()
