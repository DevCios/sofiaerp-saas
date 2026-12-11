"""
Tareas Celery de Aprovisionamiento Seguro de Tenants (ADR-005).
Crea base de datos PostgreSQL, inicializa filestore y actualiza estado sin exponer Docker socket.
"""
import os
import psycopg2
from app.tasks.celery_app import celery_app
from app.core.config import settings
from app.services.provisioning_service import ProvisioningService


def dispatch_tenant_provisioning(
    tenant_id: str,
    db_name: str,
    filestore_path: str,
    company_name: str | None = None,
    admin_email: str | None = None,
    admin_password: str | None = None,
):
    """Encola la tarea de aprovisionamiento en Celery."""
    provision_tenant_task.delay(
        tenant_id,
        db_name,
        filestore_path,
        company_name,
        admin_email,
        admin_password,
    )


def _marcar_estado(tenant_id, estado, central_db, user, password, host, port):
    conn = psycopg2.connect(dbname=central_db, user=user, password=password, host=host, port=port,
                            connect_timeout=10)
    try:
        with conn.cursor() as cur:
            cur.execute("UPDATE tenants SET status = %s WHERE id = %s;", (estado, tenant_id))
        conn.commit()
    finally:
        conn.close()


@celery_app.task(bind=True, max_retries=3, default_retry_delay=60)
def provision_tenant_task(
    self,
    tenant_id: str,
    db_name: str,
    filestore_path: str,
    company_name: str | None = None,
    admin_email: str | None = None,
    admin_password: str | None = None,
):
    """
    Orquestador asíncrono de aprovisionamiento:
    1. Clona sofia_template_db en la base física aislada del cliente con cuota de conexiones.
    2. Personaliza razón social, correo/contraseña del admin, web.base.url y UUID único.
    3. Crea el directorio de filestore con permisos 0750.
    4. Actualiza el estado del tenant a ACTIVE en la base de datos central.
    """
    pg_host = os.getenv("POSTGRES_HOST", "postgres")
    pg_port = int(os.getenv("POSTGRES_PORT", 5432))
    admin_user = os.getenv("POSTGRES_USER", "sofia_admin")
    admin_password_pg = os.getenv("POSTGRES_PASSWORD", "sofia_pass")
    central_db = os.getenv("POSTGRES_DB", "sofia_central_db")
    owner_user = os.getenv("ODOO_DB_USER", admin_user)

    try:
        slug = db_name.replace("sofia_tenant_", "").replace("_", "-")
        result = ProvisioningService.provision_tenant_pipeline(
            slug=slug,
            base_filestore_dir=settings.SOFIA_FILESTORES_DIR,
            pg_host=pg_host,
            pg_port=pg_port,
            admin_user=admin_user,
            admin_password=admin_password_pg,
            owner_user=owner_user,
            company_name=company_name,
            tenant_admin_email=admin_email,
            tenant_admin_password=admin_password,
        )

        # Actualizar estado a ACTIVE en la base de datos central
        _marcar_estado(tenant_id, "ACTIVE", central_db, admin_user, admin_password_pg, pg_host, pg_port)

        return {
            "status": "SUCCESS",
            "tenant_id": tenant_id,
            "pipeline_result": result,
        }
    except Exception as exc:
        if self.request.retries >= self.max_retries:
            _marcar_estado(tenant_id, "FAILED", central_db, admin_user, admin_password_pg, pg_host, pg_port)
            raise
        raise self.retry(exc=exc)
