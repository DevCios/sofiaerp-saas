# -*- coding: utf-8 -*-
{
    'name': 'SOFIA ERP - Impuestos SUNAT Perú (IGV 18%, Exonerado, Inafecto, ICBPER)',
    'version': '20.0.1.0.0',
    'category': 'Accounting/Localizations',
    'summary': 'Completa los impuestos SUNAT (catálogo 05) en empresas con el plan contable genérico',
    'description': """
Crea o reutiliza, de forma idempotente, los impuestos exigidos por SUNAT con su grupo EDI:
IGV 18% venta/compra (1000), Exonerado (9997), Inafecto (9998), Exportación (9995),
Gratuito (9996), IVAP 4% (1016) e ICBPER S/ 0.50 (7152). Deja el IGV 18% por defecto,
pasa los productos del impuesto genérico (15%) al IGV 18% y archiva el genérico.
Se ejecuta al instalar, al actualizar y al cargar un plan contable en una empresa peruana.
    """,
    'author': 'SOFIA ERP / DevCios',
    'website': 'https://sofiaerp.com',
    'license': 'LGPL-3',
    'depends': ['account', 'l10n_pe_edi'],
    'data': [],
    'post_init_hook': 'post_init_ensure_pe_taxes',
    'installable': True,
    'application': False,
    'auto_install': False,
}
