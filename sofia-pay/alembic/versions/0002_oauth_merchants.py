"""Soporte OAuth multi-negocio de Mercado Pago y secretos cifrados por consumidor.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payment_accounts", sa.Column("oauth_access_token_enc", sa.Text(), nullable=True))
    op.add_column("payment_accounts", sa.Column("oauth_refresh_token_enc", sa.Text(), nullable=True))
    op.add_column("payment_accounts", sa.Column("oauth_public_key", sa.String(length=120), nullable=True))
    op.add_column("payment_accounts", sa.Column("oauth_user_id", sa.String(length=40), nullable=True))
    op.add_column("payment_accounts", sa.Column("oauth_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("payment_accounts", sa.Column("oauth_live_mode", sa.Boolean(), nullable=True))

    op.add_column("consumer_apps", sa.Column("webhook_secret_enc", sa.Text(), nullable=True))
    op.add_column("consumer_apps", sa.Column("payment_account_id", sa.String(length=36), nullable=True))
    op.create_foreign_key(
        "fk_consumer_payment_account",
        "consumer_apps",
        "payment_accounts",
        ["payment_account_id"],
        ["id"],
    )


def downgrade() -> None:
    op.drop_constraint("fk_consumer_payment_account", "consumer_apps", type_="foreignkey")
    op.drop_column("consumer_apps", "payment_account_id")
    op.drop_column("consumer_apps", "webhook_secret_enc")

    op.drop_column("payment_accounts", "oauth_live_mode")
    op.drop_column("payment_accounts", "oauth_expires_at")
    op.drop_column("payment_accounts", "oauth_user_id")
    op.drop_column("payment_accounts", "oauth_public_key")
    op.drop_column("payment_accounts", "oauth_refresh_token_enc")
    op.drop_column("payment_accounts", "oauth_access_token_enc")
