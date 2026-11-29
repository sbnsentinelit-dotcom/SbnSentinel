"""MS-002 catalog, primary role bindings and action ownership."""
from alembic import op
import sqlalchemy as sa

revision = "r7_ms002_permissions"
down_revision = "r6_ms002_finance"
branch_labels = None
depends_on = None


def upgrade():
    from app.models.authorization import Permission, Role, RolePermission, UserRoleAssignment
    from app.models.user import UserRole, canonical_role
    bind = op.get_bind()
    for model in (Role, Permission, UserRoleAssignment, RolePermission):
        model.__table__.create(bind, checkfirst=True)
    from app.models.clinic_message import ClinicMessage
    ClinicMessage.__table__.create(bind, checkfirst=True)
    assignments = UserRoleAssignment.__table__
    known = {role.value for role in UserRole}
    for uid, raw in bind.execute(sa.text(
        "SELECT id, role FROM users WHERE NOT EXISTS (SELECT 1 FROM user_roles WHERE user_id = users.id)"
    )):
        if canonical_role(raw) in known:
            bind.execute(assignments.insert().values(user_id=uid, role=canonical_role(raw), active=True))
    for table, names in (("pipeline_events", ("org_id", "clinic_id")), ("governed_actions", ("org_id", "clinic_id")), ("patient_insurances", ("clinic_id",))):
        cols = {c["name"] for c in sa.inspect(bind).get_columns(table)}
        for name in names:
            if name not in cols:
                op.add_column(table, sa.Column(name, sa.String(), nullable=True))


def downgrade():
    for table, names in (("pipeline_events", ("org_id", "clinic_id")), ("patient_insurances", ("clinic_id",)), ("governed_actions", ("org_id", "clinic_id"))):
        with op.batch_alter_table(table) as batch:
            for name in names:
                batch.drop_column(name)
    for table in ("clinic_messages", "role_permissions", "user_roles", "permissions", "roles"):
        op.drop_table(table)
