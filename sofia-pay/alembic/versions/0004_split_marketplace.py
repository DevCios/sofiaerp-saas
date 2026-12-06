"""Soporte Mercado Pago Split de Pagos 1:1 (reglas de comisión por negocio y desglose real de fees).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "consumer_apps",
        sa.Column("split_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "consumer_apps",
        sa.Column("fee_mode", sa.String(length=24), nullable=False, server_default="none"),
    )
    op.alter_column("consumer_apps", "split_enabled", server_default=None)
    op.alter_column("consumer_apps", "fee_mode", server_default=None)

    op.add_column("consumer_apps", sa.Column("fee_percent", sa.Numeric(precision=5, scale=4), nullable=True))
    op.add_column("consumer_apps", sa.Column("fee_fixed", sa.Numeric(precision=12, scale=2), nullable=True))
    op.add_column("consumer_apps", sa.Column("fee_min", sa.Numeric(precision=12, scale=2), nullable=True))
    op.add_column("consumer_apps", sa.Column("fee_max", sa.Numeric(precision=12, scale=2), nullable=True))

    op.add_column("payment_orders", sa.Column("application_fee_planned", sa.Numeric(precision=12, scale=2), nullable=True))

    op.add_column("transactions", sa.Column("mp_fee_amount", sa.Numeric(precision=12, scale=2), nullable=True))
    op.add_column("transactions", sa.Column("application_fee_amount", sa.Numeric(precision=12, scale=2), nullable=True))


def downgrade() -> None:
    op.drop_column("transactions", "application_fee_amount")
    op.drop_column("transactions", "mp_fee_amount")
    op.drop_column("payment_orders", "application_fee_planned")
    op.drop_column("consumer_apps", "fee_max")
    op.drop_column("consumer_apps", "fee_min")
    op.drop_column("consumer_apps", "fee_fixed")
    op.drop_column("consumer_apps", "fee_percent")
    op.drop_column("consumer_apps", "fee_mode")
    op.drop_column("consumer_apps", "split_enabled")
