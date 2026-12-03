"""Baseline schema for API SUNAT / SUNAT Gateway.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-02
"""
from typing import Sequence, Union

revision: str = "0001_baseline"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Punto de referencia inicial para migraciones Alembic de sunat-gateway.
    # Todos los cambios futuros de esquema deben agregarse como revisiones 0002_+ aquí.
    pass


def downgrade() -> None:
    # Migraciones solo hacia adelante en producción.
    pass
