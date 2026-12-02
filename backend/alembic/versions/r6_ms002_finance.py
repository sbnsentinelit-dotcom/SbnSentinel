"""Persist organization ownership for subscription billing.

Old user IDs (including the historical default user 1) do not establish the paying
organization at transaction time. Preserve those rows with unresolved ownership.
"""
from alembic import op
import sqlalchemy as sa

revision = "r6_ms002_finance"
down_revision = "r5_ms001_sync_and_sources"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("invoices", "subscriptions"):
        inspector = sa.inspect(op.get_bind())
        columns = {col["name"] for col in inspector.get_columns(table)}
        if "org_id" not in columns:
            with op.batch_alter_table(table) as batch:
                batch.add_column(sa.Column("org_id", sa.String(), nullable=True))
                batch.create_foreign_key("fk_" + table + "_organization", "organizations", ["org_id"], ["id"])
        index = "ix_" + table + "_org_id"
        if index not in {i["name"] for i in inspector.get_indexes(table)}:
            op.create_index(index, table, ["org_id"], unique=table == "subscriptions")
        if table == "invoices" and "plan_id" not in columns:
            op.add_column(table, sa.Column("plan_id", sa.String(), nullable=True))
    if "billing_card_last4" not in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("organizations")}:
        op.add_column("organizations", sa.Column("billing_card_last4", sa.String(4), nullable=True))


def downgrade():
    for table in ("invoices", "subscriptions"):
        op.drop_index("ix_" + table + "_org_id", table_name=table)
        constraints = sa.inspect(op.get_bind()).get_foreign_keys(table)
        with op.batch_alter_table(table) as batch:
            for key in constraints:
                if key["constrained_columns"] == ["org_id"] and key["name"]:
                    batch.drop_constraint(key["name"], type_="foreignkey")
            batch.drop_column("org_id")
            if table == "invoices":
                batch.drop_column("plan_id")
    with op.batch_alter_table("organizations") as batch:
        batch.drop_column("billing_card_last4")
