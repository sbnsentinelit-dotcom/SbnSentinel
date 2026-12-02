"""Keep per-reader receipts for messages sent after rollout."""
from alembic import op
import sqlalchemy as sa

revision = "r9_clinic_message_reads"
down_revision = "r8_scoped_flow_receipts"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "track_reads" not in {c["name"] for c in inspector.get_columns("clinic_messages")}:
        op.add_column("clinic_messages", sa.Column("track_reads", sa.Boolean(), nullable=False, server_default=sa.false()))
    if not inspector.has_table("clinic_message_reads"):
        op.create_table("clinic_message_reads",
                        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
                        sa.Column("message_id", sa.Integer(), sa.ForeignKey("clinic_messages.id", ondelete="CASCADE"), primary_key=True))
    # Inherit the deployed room-read policy, including any administrator revocations.
    for code in ("clinic_chat.inbox", "clinic_chat.mark_read"):
        bind.execute(sa.text("INSERT INTO permissions (code) SELECT :code WHERE NOT EXISTS "
                             "(SELECT 1 FROM permissions WHERE code = :code)"), {"code": code})
        bind.execute(sa.text("INSERT INTO role_permissions (role, permission) SELECT p.role, :code FROM role_permissions p "
                             "WHERE p.permission = 'clinic_chat.messages' AND NOT EXISTS "
                             "(SELECT 1 FROM role_permissions n WHERE n.role = p.role AND n.permission = :code)"), {"code": code})


def downgrade():
    for code in ("clinic_chat.inbox", "clinic_chat.mark_read"):
        for table, field in (("role_permissions", "permission"), ("permissions", "code")):
            op.get_bind().execute(sa.text(f"DELETE FROM {table} WHERE {field} = :code"), {"code": code})
    op.drop_table("clinic_message_reads")
    with op.batch_alter_table("clinic_messages") as batch:
        batch.drop_column("track_reads")
