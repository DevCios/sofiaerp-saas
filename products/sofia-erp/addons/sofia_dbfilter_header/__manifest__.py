# -*- coding: utf-8 -*-
{
    'name': 'SOFIA dbfilter por Header (X-Odoo-dbfilter)',
    'version': '20.0.1.0.0',
    'category': 'Hidden/Tools',
    'summary': 'Selecciona la base de datos del tenant desde el header X-Odoo-dbfilter inyectado por Nginx',
    'description': """
Módulo server-wide (cargar con server_wide_modules). Odoo solo usa la base de datos
indicada por el header X-Odoo-dbfilter que fija Nginx tras resolver el Host en el
Control Plane. Si el header falta o no coincide con ninguna base, no se selecciona
ninguna (falla cerrado). Ver ADR-015.
    """,
    'author': 'SOFIA ERP / DevCios',
    'website': 'https://sofiaerp.com',
    'license': 'LGPL-3',
    'depends': ['base', 'web'],
    'data': [],
    'installable': True,
    'auto_install': False,
}
