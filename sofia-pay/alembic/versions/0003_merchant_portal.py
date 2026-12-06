"""Portal multi-cliente (merchants) y vínculo de sitios/apps por cliente.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "merchants",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("business_name", sa.String(length=120), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_merchants_email", "merchants", ["email"], unique=True)

    op.add_column("consumer_apps", sa.Column("merchant_id", sa.String(length=36), nullable=True))
    op.create_index("ix_consumer_apps_merchant_id", "consumer_apps", ["merchant_id"], unique=False)
    op.create_foreign_key(
        "fk_consumer_merchant",
        "consumer_apps",
        "merchants",
        ["merchant_id"],
        ["id"],
    )


def downgrade() -> None:
    op.drop_constraint("fk_consumer_merchant", "consumer_apps", type_="foreignkey")
    op.drop_index("ix_consumer_apps_merchant_id", table_name="consumer_apps")
    op.drop_column("consumer_apps", "merchant_id")

    op.drop_index("ix_merchants_email", table_name="merchants")
    op.drop_table("merchants")
