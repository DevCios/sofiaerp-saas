# -*- coding: utf-8 -*-
{
    'name': 'SOFIA PAYMENTS — Cliente para Odoo',
    'version': '20.0.1.0.0',
    'category': 'Accounting/Payment',
    'summary': 'Cobra a través de SOFIA PAYMENTS (pay-01): Odoo nunca guarda el token de Mercado Pago',
    'description': """
Cliente de SOFIA PAYMENTS (ADR-018)
===================================
* Crea órdenes de pago en el servicio central de pagos y redirige al checkout de Mercado Pago.
* Recibe los eventos firmados (HMAC) en /api/payments/events, sin duplicados y verificando importe y moneda.
* Respaldo por cron: consulta a PAYMENTS las órdenes pendientes cuyo evento no llegó.
* Configuración por variables de entorno: SOFIA_PAYMENTS_URL, SOFIA_PAYMENTS_API_KEY, SOFIA_PAYMENTS_EVENTS_SECRET.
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
