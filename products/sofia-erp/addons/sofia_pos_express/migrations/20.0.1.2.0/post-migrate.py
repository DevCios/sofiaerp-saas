# -*- coding: utf-8 -*-
"""20.0.1.2.0: apertura de turno con fondo inicial desde el POS.

Los turnos que ya existían se consideran abiertos correctamente (no se les pide
el fondo inicial de nuevo).
"""


def migrate(cr, version):
    if not version:
        return
    cr.execute("UPDATE pos_express_session SET opening_confirmed = TRUE WHERE opening_confirmed IS NOT TRUE")
