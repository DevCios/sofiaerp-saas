"""Motor y sesiones asíncronas de SQLAlchemy."""
from collections.abc import AsyncIterator
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def aware(value: datetime | None) -> datetime | None:
    """SQLite devuelve fechas sin zona; se interpretan como UTC (PostgreSQL ya las devuelve con zona)."""
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=timezone.utc)


def make_engine(url: str) -> AsyncEngine:
    if url.startswith("sqlite"):
        return create_async_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    # Pocas conexiones: core-01 tiene 1 GB y PostgreSQL max_connections=30 para tres servicios
    return create_async_engine(url, pool_size=5, max_overflow=2, pool_pre_ping=True)


class Database:
    def __init__(self, url: str):
        self.engine = make_engine(url)
        self.sessionmaker = async_sessionmaker(self.engine, expire_on_commit=False)

    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self.sessionmaker() as session:
            yield session

    async def create_all(self) -> None:
        """Solo para pruebas; en servidores se usa Alembic."""
        from app import models  # noqa: F401  registra las tablas
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
