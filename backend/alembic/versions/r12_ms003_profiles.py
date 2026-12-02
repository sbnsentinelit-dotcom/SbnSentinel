"""Expand legacy organization profiles for owner review; preserve existing identifiers and values."""
from alembic import op
import sqlalchemy as sa


revision = "r12_ms003_profiles"
down_revision = "r11_ms003_org_names"
branch_labels = None
depends_on = None

COLUMNS = {"legal_name": None, "display_name": None, "organization_code": 20, "contact_person": None,
           "contact_email": None, "contact_phone": None, "address": None, "country": 2}
CODE_INDEX = "uq_organizations_code"
OPTIONS = "organizations.registration_options"


REGIONS = {'AE': ('Asia/Dubai',),
 'GB': ('Europe/London',),
 'US': ('America/Adak',
        'America/Anchorage',
        'America/Boise',
        'America/Chicago',
        'America/Denver',
        'America/Detroit',
        'America/Indiana/Indianapolis',
        'America/Indiana/Knox',
        'America/Indiana/Marengo',
        'America/Indiana/Petersburg',
        'America/Indiana/Tell_City',
        'America/Indiana/Vevay',
        'America/Indiana/Vincennes',
        'America/Indiana/Winamac',
        'America/Juneau',
        'America/Kentucky/Louisville',
        'America/Kentucky/Monticello',
        'America/Los_Angeles',
        'America/Menominee',
        'America/Metlakatla',
        'America/New_York',
        'America/Nome',
        'America/North_Dakota/Beulah',
        'America/North_Dakota/Center',
        'America/North_Dakota/New_Salem',
        'America/Phoenix',
        'America/Sitka',
        'America/Yakutat',
        'Pacific/Honolulu')}

REQUIRED = ("legal_name", "display_name", "contact_person", "contact_email", "contact_phone", "organization_code")


def _profile_guard(conn):
    # Legacy rows can be inspected and corrected at r12. Once a profile is complete, all subsequent
    # writes must maintain it. Every new registration must be complete, including direct SQL writes.
    sqlite = conn.dialect.name == "sqlite"
    missing = " OR ".join(f"NULLIF(trim(NEW.{field}), '') IS NULL" for field in REQUIRED)
    valid_region = " OR ".join(
        "(NEW.country = '{}' AND NEW.time_zone IN ({}))".format(country, ", ".join(repr(z) for z in names))
        for country, names in REGIONS.items())
    code = ("NEW.organization_code GLOB '*[^A-Z0-9-]*'" if sqlite else
            "NEW.organization_code !~ '^[A-Z0-9-]+$'")
    invalid = (f"{missing} OR length(trim(NEW.name)) NOT BETWEEN 3 AND 100 "
               f"OR length(NEW.organization_code) NOT BETWEEN 1 AND 20 OR {code} "
               "OR NEW.status IS NULL OR NEW.status NOT IN ('Draft','Active','Suspended','Archived') "
               f"OR NEW.country IS NULL OR NEW.time_zone IS NULL OR NOT ({valid_region})")
    immutable = "OLD.organization_code IS NOT NULL AND NEW.organization_code IS DISTINCT FROM OLD.organization_code"
    if sqlite:
        # IS NOT is SQLite's null-safe comparison and works on older supported SQLite versions.
        immutable = immutable.replace("IS DISTINCT FROM", "IS NOT")
        for action, condition in (("INSERT", invalid), ("UPDATE", f"({immutable}) OR "
                                  f"(NEW.organization_code IS NOT NULL AND ({invalid}))")):
            conn.exec_driver_sql(f"CREATE TRIGGER ms003_profile_{action.lower()} BEFORE {action} ON organizations "
                                 f"WHEN {condition} BEGIN SELECT RAISE(ABORT, 'Invalid organization profile'); END")
    else:
        conn.exec_driver_sql(f"""CREATE FUNCTION ms003_validate_profile() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                IF TG_OP = 'UPDATE' THEN
                    IF {immutable} THEN RAISE EXCEPTION 'Organization code is immutable'; END IF;
                    IF NEW.organization_code IS NULL THEN RETURN NEW; END IF;
                END IF;
                IF {invalid} THEN RAISE EXCEPTION 'Invalid organization profile'; END IF;
                RETURN NEW;
            END; $$""")
        conn.exec_driver_sql("CREATE TRIGGER ms003_profile_write BEFORE INSERT OR UPDATE ON organizations "
                             "FOR EACH ROW EXECUTE FUNCTION ms003_validate_profile()")


def upgrade():
    conn = op.get_bind()
    current = {c["name"] for c in sa.inspect(conn).get_columns("organizations")}
    for name, length in COLUMNS.items():
        if name not in current:
            op.add_column("organizations", sa.Column(name, sa.String(length), nullable=True))
    _profile_guard(conn)
    if CODE_INDEX not in {i["name"] for i in sa.inspect(conn).get_indexes("organizations")}:
        op.create_index(CODE_INDEX, "organizations", ["organization_code"], unique=True)
    for code, source in ((OPTIONS, "organizations.update_organization"),
                         ("organizations.restore_organization", "organizations.activate_organization")):
        conn.execute(sa.text("INSERT INTO permissions (code) SELECT :code WHERE NOT EXISTS "
                             "(SELECT 1 FROM permissions WHERE code=:code)"), {"code": code})
        conn.execute(sa.text("INSERT INTO role_permissions (role, permission) "
                             "SELECT p.role, :code FROM role_permissions p WHERE p.permission=:source "
                             "AND NOT EXISTS (SELECT 1 FROM role_permissions r WHERE r.role=p.role AND r.permission=:code)"),
                     {"code": code, "source": source})


def downgrade():
    conn = op.get_bind()
    if conn.dialect.name == "sqlite":
        for action in ("insert", "update"):
            conn.exec_driver_sql(f"DROP TRIGGER IF EXISTS ms003_profile_{action}")
    else:
        conn.exec_driver_sql("DROP TRIGGER IF EXISTS ms003_profile_write ON organizations")
        conn.exec_driver_sql("DROP FUNCTION IF EXISTS ms003_validate_profile()")
    for code in (OPTIONS, "organizations.restore_organization"):
        conn.execute(sa.text("DELETE FROM role_permissions WHERE permission=:code"), {"code": code})
        conn.execute(sa.text("DELETE FROM permissions WHERE code=:code"), {"code": code})
    op.drop_index(CODE_INDEX, table_name="organizations")
    for name in reversed(COLUMNS):
        op.drop_column("organizations", name)
