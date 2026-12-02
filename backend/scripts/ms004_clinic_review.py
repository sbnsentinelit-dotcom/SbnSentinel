"""Read-only clinic rollout review. Reports stable clinic identifiers and field names."""
import os
import sys
from pathlib import Path

import sqlalchemy as sa
from alembic.config import Config
from alembic.script import ScriptDirectory
from dotenv import load_dotenv

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src/runtime"))
config = Config()
config.set_main_option("script_location", str(BACKEND / "alembic"))
review = ScriptDirectory.from_config(config).get_revision("r15_ms004_clinic_gate").module.review


def main():
    load_dotenv(Path.cwd() / ".env")
    url = os.environ.get("DATABASE_URL") or os.environ.get("SQLALCHEMY_DATABASE_URL")
    if not url:
        print("MS-004 review requires the target database URL.")
        return 1
    target = sa.engine.make_url(url)
    if target.drivername == "postgresql":
        target = target.set(drivername="postgresql+psycopg2")
    # Connecting to a missing SQLite file normally creates it even when only SELECTs follow.
    if target.get_backend_name() == "sqlite" and (
        not target.database or not Path(target.database).is_file()
    ):
        print("MS-004 review requires an existing SQLite database file.")
        return 1
    engine = sa.create_engine(target)
    try:
        with engine.connect() as conn:
            blocked = False
            head = conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one()
            if not sa.inspect(conn).has_table("clinic_settings"):
                print("Apply the clinic profile expansion through r14 before reviewing clinic fields.")
                return 1
            for clinic_id, issue in review(conn, compare_legacy=head == "r14_ms004_clinic_profiles"):
                print(f"{clinic_id}: {issue}")
                blocked = True
    finally:
        engine.dispose()
    if blocked:
        print("MS-004 profile review blocked. Platform Admin must complete or correct the listed fields before rollout.")
        return 1
    print("MS-004 clinic profile review passed.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (sa.exc.SQLAlchemyError, ImportError, OSError, ValueError):
        sys.exit("MS-004 profile review could not read the configured database. Check the URL, driver and read access.")
