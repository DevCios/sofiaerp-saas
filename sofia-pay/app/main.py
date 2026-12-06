"""Aplicación FastAPI de SOFIA PAY. En core-01 corre con uvicorn (1 worker) detrás de nginx."""
import asyncio
import logging
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from sqlalchemy import select

from app.api import router
from app.config import Settings, get_settings, startup_problems
from app.db import Database
from app.merchant_portal import router as portal_router
from app.models import ConsumerApp, PaymentAccount
from app.oauth_mp import router as oauth_router
from app.outbox import ProviderRegistry, mercadopago_factory, run_worker


def create_app(settings: Settings | None = None, db: Database | None = None, registry: ProviderRegistry | None = None,
               http: httpx.AsyncClient | None = None) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(level=settings.LOG_LEVEL, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    db = db or Database(settings.DATABASE_URL)
    registry = registry or ProviderRegistry(mercadopago_factory(settings))
    http = http or httpx.AsyncClient(timeout=settings.HTTP_TIMEOUT_SECONDS)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with db.sessionmaker() as session:
            refs = (await session.execute(select(PaymentAccount.credentials_ref).where(
                PaymentAccount.environment == settings.MP_ENVIRONMENT,
                PaymentAccount.oauth_access_token_enc.is_(None)))).scalars().all()
            consumer_refs = (await session.execute(select(ConsumerApp.webhook_secret_ref).where(
                ConsumerApp.is_active.is_(True),
                ConsumerApp.webhook_secret_enc.is_(None)))).scalars().all()
        problems = startup_problems(settings, list(refs), list(consumer_refs))
        if problems:
            message = "Configuración insegura o incompleta: " + "; ".join(problems)
            if settings.is_production:
                raise RuntimeError(message)        # falla cerrado en producción (mismo criterio que ADR-015)
            logging.getLogger("sofia.pay").warning(message)

        stop = asyncio.Event()
        worker = None
        if settings.OUTBOX_ENABLED:
            worker = asyncio.create_task(run_worker(db.sessionmaker, registry, settings, http, stop))
        try:
            yield
        finally:
            stop.set()
            if worker:
                await worker
            await registry.aclose()
            await http.aclose()
            await db.engine.dispose()

    app = FastAPI(title="SOFIA PAY", version="0.1.0", lifespan=lifespan,
                  docs_url="/swagger", redoc_url=None, openapi_url="/openapi.json")
    app.state.settings = settings
    app.state.db = db
    app.state.registry = registry
    app.state.http = http
    app.include_router(router)
    app.include_router(oauth_router)
    app.include_router(portal_router)
    return app
