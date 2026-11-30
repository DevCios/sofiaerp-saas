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
"""
import logging
import re

from odoo import http
from odoo.tools import config

_logger = logging.getLogger(__name__)

HEADER_ENV_KEY = 'HTTP_X_ODOO_DBFILTER'
MAX_HEADER_LEN = 128

_original_db_filter = getattr(http, 'db_filter', None)


def _header_value():
    req = getattr(http, 'request', None)
    if not req:
        return None
    httprequest = getattr(req, 'httprequest', None)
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


def db_filter(dbs, host=None):
    dbs = _original_db_filter(dbs, host=host)
    value = _header_value()
    if value is None:
        # Fuera de una petición HTTP (CLI, cron, arranque): comportamiento estándar.
        return dbs
    return _match(value, dbs)


if _original_db_filter is None:
    _logger.critical(
        "sofia_dbfilter_header: odoo.http.db_filter no existe en esta versión; "
        "el filtrado por X-Odoo-dbfilter NO está activo."
    )
elif not config.get('proxy_mode'):
    _logger.critical(
        "sofia_dbfilter_header: proxy_mode desactivado; el filtrado por X-Odoo-dbfilter NO está activo."
    )
else:
    http.db_filter = db_filter
    _logger.info("sofia_dbfilter_header: selección de base por X-Odoo-dbfilter activa (falla cerrado).")
