# -*- coding: utf-8 -*-
{
    'name': 'SOFIA PAY — Cliente para Odoo',
    'version': '20.0.1.0.0',
    'category': 'Accounting/Payment',
    'summary': 'Cobra a través de SOFIA PAY (pay-01): Odoo nunca guarda el token de Mercado Pago',
    'description': """
Cliente de SOFIA PAY (ADR-018)
===================================
* Crea órdenes de pago en el servicio central de pagos y redirige al checkout de Mercado Pago.
* Recibe los eventos firmados (HMAC) en /api/payments/events, sin duplicados y verificando importe y moneda.
* Respaldo por cron: consulta a SOFIA PAY las órdenes pendientes cuyo evento no llegó.
* Configuración por variables de entorno: SOFIA_PAY_URL, SOFIA_PAY_API_KEY, SOFIA_PAY_EVENTS_SECRET.
    """,
    'author': 'SOFIA ERP Platform Architecture Team',
    'website': 'https://sofiaerp.com',
    'license': 'LGPL-3',
    'depends': ['base', 'sale'],
    'data': [
        'security/ir.access.csv',             # Odoo 20: ir.access reemplaza a ir.model.access
        'data/ir_cron.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
