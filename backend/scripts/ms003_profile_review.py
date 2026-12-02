"""Read-only MS-003 rollout check. Print record IDs and field names that need attention."""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from pydantic import ValidationError
import sqlalchemy as sa

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "runtime"))
from app.schemas.organization import OrganizationPreferences, OrganizationProfile  # noqa: E402


def review(conn):
    inspector = sa.inspect(conn)
    if not inspector.has_table("organizations"):
        yield "Missing table: organizations"
        return
    table = sa.Table("organizations", sa.MetaData(), autoload_with=conn, resolve_fks=False)
    fields = OrganizationProfile.model_fields.keys()
    missing = sorted(fields - set(table.c.keys()))
    if missing:
        yield "Missing organization columns: " + ", ".join(missing)
    names, codes = {}, {}
    selected = [table.c.id] + [table.c[field] for field in fields if field in table.c]
    for row in conn.execute(sa.select(*selected).order_by(table.c.id)).mappings():
        try:
            OrganizationProfile.model_validate({key: row[key] for key in fields if key in row})
        except ValidationError as error:
            invalid = sorted({str(problem["loc"][0]) for problem in error.errors(include_input=False)})
            yield f"Organization {row['id']}: check " + ", ".join(invalid)
        for key, seen, label in ((" ".join((row.get("name") or "").split()).casefold(), names, "name"),
                                 (row.get("organization_code"), codes, "code")):
            if key and key in seen:
                yield f"Organizations {seen[key]} and {row['id']}: duplicate {label}"
            elif key:
                seen[key] = row["id"]

    if not inspector.has_table("settings"):
        yield "Missing table: settings"
    else:
        settings = sa.Table("settings", sa.MetaData(), autoload_with=conn)
        fields = list(OrganizationPreferences.model_fields)
        missing = sorted(set(fields + ["org_id", "clinic_id", "practice_phone"]) - set(settings.c.keys()))
        if missing:
            yield "Missing organization settings columns: " + ", ".join(missing)
        elif "contact_phone" in table.c:
            query = sa.select(table.c.id, table.c.contact_phone, settings.c.practice_phone,
                              *(settings.c[key] for key in fields)).select_from(
                table.outerjoin(settings, (settings.c.org_id == table.c.id) & settings.c.clinic_id.is_(None)))
            for row in conn.execute(query).mappings():
                try:
                    OrganizationPreferences.model_validate({key: row[key] for key in fields})
                except ValidationError as error:
                    invalid = sorted({str(issue["loc"][0]) for issue in error.errors(include_input=False)})
                    yield f"Organization {row['id']}: check preferences " + ", ".join(invalid)
                if row["practice_phone"] != row["contact_phone"]:
                    yield f"Organization {row['id']}: review organization settings phone"

    # Legacy data is kept for the Platform Administrator. Only IDs appear in the reconciliation list.
    for resource in ("clinics", "users", "settings", "integrations"):
        if not inspector.has_table(resource):
            continue
        columns = {column["name"] for column in inspector.get_columns(resource)}
        if "org_id" not in columns:
            if conn.execute(sa.text(f"SELECT COUNT(*) FROM {resource}")).scalar_one():
                yield f"{resource}: ownership column requires migration and review"
            continue
        required = "t.role NOT IN ('System Administrator','Unassigned')" if resource == "users" else "1=1"
        query = (f"SELECT t.id FROM {resource} t LEFT JOIN organizations o ON t.org_id=o.id "
                 f"WHERE o.id IS NULL AND (t.org_id IS NOT NULL OR {required}) ORDER BY t.id")
        for identifier in conn.execute(sa.text(query)).scalars():
            yield f"{resource} {identifier}: resolve organization ownership"


def main():
    load_dotenv(Path.cwd() / ".env")
    url = os.environ.get("DATABASE_URL") or os.environ.get("SQLALCHEMY_DATABASE_URL")
    if not url:
        print("MS-003 review requires the target database URL.")
        return 1
    target = sa.engine.make_url(url)
    if target.drivername == "postgresql":
        target = target.set(drivername="postgresql+psycopg2")
    # Connecting to a missing SQLite file normally creates it even when only SELECTs follow.
    if target.get_backend_name() == "sqlite" and (
        not target.database or not Path(target.database).is_file()
    ):
        print("MS-003 review requires an existing SQLite database file.")
        return 1
    engine = sa.create_engine(target)
    try:
        with engine.connect() as conn:
            blocked = False
            for issue in review(conn):
                print(issue)
                blocked = True
    finally:
        engine.dispose()
    if blocked:
        print("MS-003 profile review blocked. Platform Admin must complete or correct the listed fields before rollout.")
        return 1
    print("MS-003 organization profile review passed.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (sa.exc.SQLAlchemyError, ImportError, OSError, ValueError):
        sys.exit("MS-003 profile review could not read the configured database. Check the URL, driver and read access.")
