"""El listado de clientes serializa sus dominios sin errores de carga perezosa (ADR-027)."""
import asyncio
import unittest

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.database import Base
from app.models.tenant import Tenant, TenantDomain
from app.schemas.tenant import TenantResponse


class TestListadoDeClientes(unittest.TestCase):
    def test_listar_clientes_con_dominios(self):
        async def correr():
            motor = create_async_engine("sqlite+aiosqlite:///:memory:")
            async with motor.begin() as conn:
                await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=[Tenant.__table__, TenantDomain.__table__]))
            sesion = async_sessionmaker(motor, expire_on_commit=False)
            async with sesion() as db:
                db.add(Tenant(name="Cliente", slug="cliente", database_name="sofia_tenant_cliente",
                              filestore_path="/tmp/x", runtime_mode="SHARED_PROTECTED"))
                await db.commit()
            async with sesion() as db:
                filas = (await db.execute(select(Tenant))).scalars().all()
                return [TenantResponse.model_validate(f).domains for f in filas]
        self.assertEqual(asyncio.run(correr()), [[]])


if __name__ == "__main__":
    unittest.main()
