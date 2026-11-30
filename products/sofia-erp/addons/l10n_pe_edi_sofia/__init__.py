# -*- coding: utf-8 -*-
# Meta-módulo orquestador de la Suite Fiscal Perú SOFIA ERP (instala todos los módulos unitarios de addons_pe)
# Nota: la carpeta models/ (código heredado) no se importa intencionalmente.
from . import pe_taxes
from .pe_taxes import post_init_ensure_pe_taxes
