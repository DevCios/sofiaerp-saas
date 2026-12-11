# -*- coding: utf-8 -*-
"""
Selección de base de datos por header X-Odoo-dbfilter (multi-tenant, falla cerrado).

Contrato con Nginx:
- En los vhosts de tenants, Nginx resuelve el Host en el Control Plane
  (/api/v1/tenants/resolve/<host>) y fija X-Odoo-dbfilter = ^<database_name>$.
- En vhosts fijos (sofiaerp.com, mercadowanka.com) fija el nombre exacto de la base.
- En el resto de ubicaciones Nginx borra el header que envíe el cliente.

Regla: la base debe coincidir COMPLETA (re.fullmatch) con el header. Sin header,
ninguna base es seleccionable por HTTP (las llamadas XML-RPC/JSON-RPC con db
explícita no pasan por este filtro).

Odoo 20 movió db_filter/db_list a odoo.http.router y los usa como globales del
módulo en _set_session_and_dbname (cookie de sesión, header X-Odoo-Database y
monodb), por lo que el parche se aplica allí. En versiones antiguas existía
odoo.http.db_filter. Nota: el header nativo X-Odoo-Database de Odoo 20 NO sirve
para navegadores (marca la sesión como stateless y no guarda el login).
"""
import importlib
import logging
import os
import re
import shutil

from odoo.tools import config

_logger = logging.getLogger(__name__)

HEADER_ENV_KEY = 'HTTP_X_ODOO_DBFILTER'
MAX_HEADER_LEN = 128

# Módulos donde puede vivir db_filter según la versión de Odoo (el primero encontrado es el original)
_CANDIDATE_MODULES = ('odoo.http.router', 'odoo.http')


def _load(name):
    try:
        return importlib.import_module(name)
    except ImportError:
        return None


_targets = [m for m in (_load(n) for n in _CANDIDATE_MODULES) if m is not None and hasattr(m, 'db_filter')]
_original_db_filter = _targets[0].db_filter if _targets else None


def _header_value():
    """Valor del header en la petición HTTP actual, o None si no hay petición."""
    try:
        from odoo.http import request
        if not request:
            return None
        httprequest = request.httprequest
    except Exception:
        return None
    if httprequest is None:
        return None
    return (httprequest.environ.get(HEADER_ENV_KEY) or '').strip()


def _match(pattern, dbs):
    if not pattern or len(pattern) > MAX_HEADER_LEN:
        return []
    try:
        rx = re.compile(pattern)
    except re.error:
        _logger.warning("X-Odoo-dbfilter inválido descartado: %r", pattern)
        return []
    return [db for db in dbs if rx.fullmatch(db)]


TEMPLATE_DB = 'sofia_template_db'
MARKER = '.sofia_plantilla'
_filestores_listos = set()


def completar_filestore(db):
    """Copia los adjuntos de la plantilla que le falten a un cliente (ADR-027). Se hace una vez por base."""
    if db in _filestores_listos or not db.startswith('sofia_tenant_'):
        return
    origen, destino = config.filestore(TEMPLATE_DB), config.filestore(db)
    try:
        if os.path.isdir(origen) and not os.path.exists(os.path.join(destino, MARKER)):
            for carpeta, _dirs, archivos in os.walk(origen):
                salida = os.path.join(destino, os.path.relpath(carpeta, origen))
                os.makedirs(salida, exist_ok=True)
                for archivo in archivos:
                    final = os.path.join(salida, archivo)
                    if not os.path.exists(final):  # nombres = hash del contenido: nunca se pisa nada
                        temporal = '%s.%s.tmp' % (final, os.getpid())
                        shutil.copyfile(os.path.join(carpeta, archivo), temporal)
                        os.replace(temporal, final)
            open(os.path.join(destino, MARKER), 'w').close()
        if os.path.isdir(origen):
            _filestores_listos.add(db)
    except OSError:
        _logger.exception("No se pudo completar el filestore de %s", db)


def db_filter(dbs, host=None):
    dbs = _original_db_filter(dbs, host=host)
    value = _header_value()
    if value is None:
        # Fuera de una petición HTTP (CLI, cron, arranque): comportamiento estándar.
        return dbs
    found = _match(value, dbs)
    if len(found) == 1:
        completar_filestore(found[0])
    return found


if _original_db_filter is None:
    _logger.critical(
        "sofia_dbfilter_header: no se encontró db_filter en %s; "
        "el filtrado por X-Odoo-dbfilter NO está activo.", ', '.join(_CANDIDATE_MODULES)
    )
elif not config['proxy_mode']:
    _logger.critical(
        "sofia_dbfilter_header: proxy_mode desactivado; el filtrado por X-Odoo-dbfilter NO está activo."
    )
else:
    for _mod in _targets:
        _mod.db_filter = db_filter
    _logger.info(
        "sofia_dbfilter_header: selección de base por X-Odoo-dbfilter activa (falla cerrado) en %s.",
        ', '.join(m.__name__ for m in _targets),
    )
