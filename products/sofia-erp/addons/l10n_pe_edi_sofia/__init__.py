# -*- coding: utf-8 -*-
# Meta-módulo orquestador de la Suite Fiscal Perú SOFIA ERP (instala todos los módulos unitarios de addons_pe)
# models/ solo carga el cliente del Gateway (ver models/__init__.py); el resto es código heredado sin importar.
# Los impuestos SUNAT viven en el módulo independiente sofia_pe_taxes (dependencia).
from . import models
