"""Expand the existing clinic table without changing clinic IDs or deriving business data."""
from alembic import op
import sqlalchemy as sa


revision = "r14_ms004_clinic_profiles"
down_revision = "r13_ms003_lifecycle"
branch_labels = None
depends_on = None
FIELDS = ("name_key", "code", "email", "city", "state", "zip_code", "postal_verified_by", "country", "time_zone")


def upgrade():
    conn = op.get_bind()
    created_tables = set()
    columns = {column["name"] for column in sa.inspect(conn).get_columns("clinics")}
    for name in FIELDS:
        if name not in columns:
            op.add_column("clinics", sa.Column(name, sa.String(), nullable=True))
    if "version" not in columns:
        op.add_column("clinics", sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
    if not sa.inspect(conn).has_table("clinic_settings"):
        created_tables.add("clinic_settings")
        op.create_table("clinic_settings",
                        sa.Column("clinic_id", sa.String(36), sa.ForeignKey("clinics.id"), primary_key=True),
                        sa.Column("hours", sa.JSON()),
                        sa.Column("delay_threshold_minutes", sa.Integer(), nullable=False, server_default="30"),
                        sa.Column("consult_slot_minutes", sa.Integer(), nullable=False, server_default="20"),
                        sa.Column("cleaning_minutes", sa.Integer(), nullable=False, server_default="10"))

    if not sa.inspect(conn).has_table("clinic_deliveries"):
        created_tables.add("clinic_deliveries")
        op.create_table("clinic_deliveries",
                        sa.Column("id", sa.String(36), primary_key=True),
                        sa.Column("clinic_id", sa.String(36), sa.ForeignKey("clinics.id"), nullable=False),
                        sa.Column("source_id", sa.String(), nullable=False),
                        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id")),
                        sa.Column("patient_ref", sa.String()),
                        sa.Column("channel", sa.String(10), nullable=False),
                        sa.Column("status", sa.String(20), nullable=False),
                        sa.Column("provider_id", sa.String(40)),
                        sa.Column("detail", sa.String(255)),
                        sa.Column("next_check_at", sa.DateTime(), nullable=False))
        op.create_index("uq_clinic_staff_delivery", "clinic_deliveries",
                        ["clinic_id", "source_id", "user_id", "channel"], unique=True)
        op.create_index("ix_clinic_delivery_due", "clinic_deliveries", ["status", "next_check_at"])

    if not sa.inspect(conn).has_table("patient_delay_contacts"):
        created_tables.add("patient_delay_contacts")
        op.create_table("patient_delay_contacts",
                        sa.Column("clinic_id", sa.String(36), sa.ForeignKey("clinics.id"), primary_key=True),
                        sa.Column("connector_id", sa.String(), primary_key=True),
                        sa.Column("patient_ref", sa.String(), primary_key=True),
                        sa.Column("mobile", sa.String(16)),
                        sa.Column("source_at", sa.DateTime()),
                        sa.Column("valid_until", sa.DateTime()),
                        sa.Column("source_version", sa.String()))

    if created_tables:
        from alembic.script import ScriptDirectory
        previous = ScriptDirectory.from_config(op.get_context().config).get_revision(down_revision).module
        previous._archive_guards(conn, created_tables)


def downgrade():
    conn = op.get_bind()
    if conn.dialect.name == "postgresql":
        for table in ("patient_delay_contacts", "clinic_deliveries", "clinic_settings"):
            for operation in ("insert", "update", "delete"):
                conn.exec_driver_sql(f'DROP FUNCTION IF EXISTS "ms003_frozen_{table}_{operation}"() CASCADE')
    op.drop_table("patient_delay_contacts")
    op.drop_table("clinic_deliveries")
    op.drop_table("clinic_settings")
    for field in ("version", *reversed(FIELDS)):
        op.drop_column("clinics", field)
