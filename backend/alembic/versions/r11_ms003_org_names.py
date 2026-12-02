"""Reserve normalized organization names globally without renaming legacy organizations."""
from alembic import op
import sqlalchemy as sa

revision = "r11_ms003_org_names"
down_revision = "r10_ms002_approved_grants"
branch_labels = None
depends_on = None

INDEX = "uq_organizations_name_key"


def upgrade():
    conn = op.get_bind()
    sqlite = conn.dialect.name == "sqlite"
    if not sqlite:
        conn.execute(sa.text("LOCK TABLE organizations IN SHARE ROW EXCLUSIVE MODE"))
    owners = {}
    for org_id, name in conn.execute(sa.text("SELECT id, name FROM organizations ORDER BY id")):
        key = " ".join(name.split()).casefold()
        if not key:
            raise RuntimeError(f"Organization {org_id} has an empty name. Review it before upgrading.")
        if key in owners:
            raise RuntimeError(f"Organization IDs {owners[key]} and {org_id} have the same normalized name. "
                               "Resolve the conflict before upgrading.")
        owners[key] = org_id

    # Fresh installations can already have this column because the baseline uses ORM metadata.
    if "name_key" not in {c["name"] for c in sa.inspect(conn).get_columns("organizations")}:
        # SQLite can add this column in place without rebuilding the parent of the clinic foreign keys.
        op.add_column("organizations", sa.Column("name_key", sa.String(), nullable=not sqlite,
                                                 server_default="" if sqlite else None))
    if owners:
        conn.execute(sa.text("UPDATE organizations SET name_key = :key WHERE id = :id"),
                     [{"id": org_id, "key": key} for key, org_id in owners.items()])
    if sqlite:
        # Reject omitted keys on upgraded SQLite tables, which required a default for ADD COLUMN.
        for event, suffix in (("INSERT", "insert"), ("UPDATE OF name, name_key", "update")):
            conn.execute(sa.text(f"CREATE TRIGGER IF NOT EXISTS ms003_name_key_{suffix} "
                                 f"BEFORE {event} ON organizations WHEN NEW.name_key = '' "
                                 "BEGIN SELECT RAISE(ABORT, 'Organization name key is required'); END"))
    else:
        op.alter_column("organizations", "name_key", nullable=False, existing_type=sa.String())
    if INDEX not in {i["name"] for i in sa.inspect(conn).get_indexes("organizations")}:
        op.create_index(INDEX, "organizations", ["name_key"], unique=True)


def downgrade():
    conn = op.get_bind()
    if conn.dialect.name == "sqlite":
        for suffix in ("insert", "update"):
            conn.execute(sa.text(f"DROP TRIGGER IF EXISTS ms003_name_key_{suffix}"))
    op.drop_index(INDEX, table_name="organizations")
    op.drop_column("organizations", "name_key")
