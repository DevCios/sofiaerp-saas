"""Baseline schema for SOFIA Control Plane (idempotent sync of tenants billing columns).

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-02
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0001_baseline"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Garantiza de forma idempotente las columnas de suscripción en tenants existentes.
    # Las tablas iniciales nuevas se crean con Base.metadata.create_all; los cambios futuros
    # deben agregarse como revisiones Alembic (0002_...) sin DDL silencioso en main.py.
    op.execute("ALTER TABLE IF EXISTS tenants ADD COLUMN IF NOT EXISTS plan_code VARCHAR(50) DEFAULT 'SOFIA-ERP-PRO'")
    op.execute("ALTER TABLE IF EXISTS tenants ADD COLUMN IF NOT EXISTS billing_cycle VARCHAR(20) DEFAULT 'MONTHLY'")
    op.execute("ALTER TABLE IF EXISTS tenants ADD COLUMN IF NOT EXISTS subscription_expires_at TIMESTAMPTZ")
    op.execute("ALTER TABLE IF EXISTS tenants ADD COLUMN IF NOT EXISTS payment_status VARCHAR(30) DEFAULT 'PAID'")
    op.execute("ALTER TABLE IF EXISTS tenants ADD COLUMN IF NOT EXISTS last_payment_date TIMESTAMPTZ")
    op.execute("ALTER TABLE IF EXISTS tenants ADD COLUMN IF NOT EXISTS last_payment_reference VARCHAR(100)")


def downgrade() -> None:
    # Migraciones solo hacia adelante en producción (ADR-018).
    pass
