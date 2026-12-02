"""Require reviewed clinic profiles before activating the MS-004 release."""
from alembic import op
import sqlalchemy as sa
from pydantic import ValidationError
from app.schemas.clinic import ClinicProfile


revision = "r15_ms004_clinic_gate"
down_revision = "r14_ms004_clinic_profiles"
branch_labels = None
depends_on = None
INDEXES = {"uq_clinics_code": ["code"], "uq_clinics_org_name_key": ["org_id", "name_key"]}


def review(conn, *, compare_legacy=True):
    seen_codes, seen_names = {}, {}
    fields = ", ".join(ClinicProfile.model_fields)
    for row in conn.execute(sa.text(f"SELECT id, postal_verified_by, {fields} FROM clinics ORDER BY id")).mappings():
        cid = row["id"]
        if not (row["postal_verified_by"] or "").strip():
            yield cid, "postal code requires identified reviewer"
        try:
            ClinicProfile.model_validate({key: row[key] for key in ClinicProfile.model_fields})
        except ValidationError as exc:
            yield cid, "verify fields: " + ", ".join(str(e["loc"][0]) if e["loc"] else "country/time_zone"
                                                     for e in exc.errors(include_input=False))
        key = (row["org_id"], " ".join((row["name"] or "").split()).casefold())
        for value, seen, label in ((key, seen_names, "organization/name"), (row["code"], seen_codes, "code")):
            if value and value in seen:
                yield cid, f"{label} conflicts with clinic {seen[value]}"
            seen[value] = cid
    for cid, in conn.execute(sa.text("SELECT c.id FROM clinics c LEFT JOIN organizations o ON o.id=c.org_id "
                                     "WHERE o.id IS NULL ORDER BY c.id")):
        yield cid, "verify organization owner"
    if not compare_legacy:
        return
    for cid, in conn.execute(sa.text("SELECT l.id FROM org_clinics l LEFT JOIN clinics c ON c.id=l.id "
                                     "WHERE c.id IS NULL OR l.organization_id <> c.org_id OR l.name <> c.name "
                                     "OR l.is_active <> (c.status = 'Active') ORDER BY l.id")):
        yield cid, "reconcile legacy name, owner or status by stable clinic ID"


def upgrade():
    conn = op.get_bind()
    issues = list(review(conn))
    if issues:
        raise RuntimeError("MS-004 requires Platform Admin review at r14; " +
                           "; ".join(f"{cid}: {issue}" for cid, issue in issues))
    for cid, name, stored_key in conn.execute(sa.text("SELECT id, name, name_key FROM clinics")).all():
        key = " ".join(name.split()).casefold()
        if key != stored_key:
            conn.execute(sa.text("UPDATE clinics SET name_key=:key WHERE id=:id"), {"key": key, "id": cid})
    for code, source in (("clinics.assign_administrator", "clinics.create_clinic"),
                         ("clinics.registration_options", "clinics.update_clinic")):
        conn.execute(sa.text("INSERT INTO permissions (code) VALUES (:code) ON CONFLICT DO NOTHING"), {"code": code})
        conn.execute(sa.text("INSERT INTO role_permissions (role,permission) SELECT role,:code FROM role_permissions "
                             "WHERE permission=:source ON CONFLICT DO NOTHING"), {"code": code, "source": source})
    indexes = {i["name"] for i in sa.inspect(conn).get_indexes("clinics")}
    for key, fields in INDEXES.items():
        if key not in indexes:
            op.create_index(key, "clinics", fields, unique=True)
    required = [*ClinicProfile.model_fields, "name_key", "postal_verified_by"]
    invalid = " OR ".join(f"NULLIF(trim(NEW.{field}), '') IS NULL" for field in required)
    invalid += " OR NEW.status NOT IN ('Draft','Active','Inactive','Suspended')"
    immutable = "OLD.code IS DISTINCT FROM NEW.code OR OLD.org_id IS DISTINCT FROM NEW.org_id"
    for event in ("INSERT", "UPDATE"):
        bad = invalid
        if event == "UPDATE":
            bad += " OR " + immutable
        else:
            bad += " OR NOT EXISTS (SELECT 1 FROM organizations WHERE id=NEW.org_id AND status='Active')"
        name = f"ms004_profile_{event.lower()}"
        if conn.dialect.name == "sqlite":
            conn.exec_driver_sql(f"CREATE TRIGGER {name} BEFORE {event} ON clinics WHEN {bad} "
                                 "BEGIN SELECT RAISE(ABORT,'Invalid clinic profile'); END")
        else:
            conn.exec_driver_sql(f"CREATE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
                                 f"IF {bad} THEN RAISE EXCEPTION 'Invalid clinic profile'; END IF; RETURN NEW; END; $$")
            conn.exec_driver_sql(f"CREATE TRIGGER {name} BEFORE {event} ON clinics FOR EACH ROW EXECUTE FUNCTION {name}()")


def downgrade():
    conn = op.get_bind()
    for event in ("insert", "update"):
        name = "ms004_profile_" + event
        if conn.dialect.name == "sqlite":
            conn.exec_driver_sql(f"DROP TRIGGER IF EXISTS {name}")
        else:
            conn.exec_driver_sql(f"DROP TRIGGER IF EXISTS {name} ON clinics")
            conn.exec_driver_sql(f"DROP FUNCTION IF EXISTS {name}()")
    for code in ("clinics.assign_administrator", "clinics.registration_options"):
        conn.execute(sa.text("DELETE FROM role_permissions WHERE permission=:code"), {"code": code})
        conn.execute(sa.text("DELETE FROM permissions WHERE code=:code"), {"code": code})
    for key in INDEXES:
        op.drop_index(key, table_name="clinics")
