# -*- coding: utf-8 -*-
"""Impuestos SUNAT (Perú) para cada empresa de SOFIA ERP.

Completa de forma idempotente los impuestos exigidos por SUNAT (catálogo 05) cuando la empresa
quedó con el plan contable genérico de Odoo (p. ej. un "15%" de IVA genérico):

- IGV 18% (1000) venta y compra, Exonerado (9997), Inafecto (9998), Exportación (9995),
  Gratuito (9996), IVAP 4% (1016) e ICBPER S/ 0.50 por bolsa (7152).
- Grupos de impuesto con su código EDI (l10n_pe_edi_code) y cuentas PCGE (40111 IGV, 40112 IVAP,
  40189 ICBPER) si no existen.
- IGV 18% como impuesto por defecto de ventas y compras; los productos que tenían el impuesto
  genérico pasan al IGV 18% y los impuestos genéricos sin código SUNAT se archivan.

Se ejecuta al instalar/actualizar el módulo (plantilla y tenants) y al cargar un plan contable.
Nunca duplica: reutiliza los impuestos que ya tengan el código SUNAT.
"""
import logging

from odoo import models

_logger = logging.getLogger(__name__)

# (clave de grupo, nombre, código EDI del grupo)
PE_TAX_GROUPS = [
    ('IGV', 'IGV', 'IGV'),
    ('IVAP', 'IVAP', 'IVAP'),
    ('EXO', 'Exonerado', 'EXO'),
    ('INA', 'Inafecto', 'INA'),
    ('EXP', 'Exportación', 'EXP'),
    ('GRA', 'Gratuito', 'GRA'),
    ('ICBPER', 'ICBPER', 'ICBPER'),
]

# (nombre, uso, tipo de cálculo, importe, grupo, código SUNAT catálogo 05, etiqueta, cuenta PCGE)
PE_TAXES = [
    ('IGV 18% Venta', 'sale', 'percent', 18.0, 'IGV', '1000', 'IGV', '40111'),
    ('IGV 18% Compra', 'purchase', 'percent', 18.0, 'IGV', '1000', 'IGV', '40111'),
    ('Exonerado Venta', 'sale', 'percent', 0.0, 'EXO', '9997', 'EXO', None),
    ('Exonerado Compra', 'purchase', 'percent', 0.0, 'EXO', '9997', 'EXO', None),
    ('Inafecto Venta', 'sale', 'percent', 0.0, 'INA', '9998', 'INA', None),
    ('Inafecto Compra', 'purchase', 'percent', 0.0, 'INA', '9998', 'INA', None),
    ('Exportación', 'sale', 'percent', 0.0, 'EXP', '9995', 'EXP', None),
    ('Gratuito', 'sale', 'percent', 0.0, 'GRA', '9996', 'GRA', None),
    ('IVAP 4% Venta', 'sale', 'percent', 4.0, 'IVAP', '1016', 'IVAP', '40112'),
    ('ICBPER S/ 0.50 por bolsa', 'sale', 'fixed', 0.50, 'ICBPER', '7152', 'ICBPER', '40189'),
]

PE_ACCOUNTS = {
    '40111': 'IGV - Cuenta propia',
    '40112': 'IVAP - Impuesto a la venta de arroz pilado',
    '40189': 'ICBPER - Impuesto al consumo de bolsas de plástico',
}

# Categoría UNECE 5305 por código SUNAT (solo si la localización tiene el campo)
UNECE_BY_CODE = {'1000': 'S', '1016': 'S', '9997': 'E', '9998': 'O', '9995': 'G', '9996': 'Z', '7152': 'S'}


class ResCompany(models.Model):
    _inherit = 'res.company'

    def _sofia_is_peru(self):
        self.ensure_one()
        return not self.country_id or self.country_id.code == 'PE'

    def _sofia_company_domain(self, model):
        Model = self.env[model]
        if hasattr(Model, '_check_company_domain'):
            return Model._check_company_domain(self)
        if 'company_ids' in Model._fields:
            return [('company_ids', 'in', self.id)]
        return [('company_id', '=', self.id)]

    def _sofia_pe_account(self, code):
        Account = self.env['account.account'].sudo().with_company(self)
        account = Account.search(self._sofia_company_domain('account.account') + [('code', '=like', f'{code}%')], limit=1)
        if account:
            return account
        vals = {'code': code, 'name': PE_ACCOUNTS[code], 'account_type': 'liability_current', 'reconcile': False}
        if 'company_ids' in Account._fields:
            vals['company_ids'] = [(6, 0, [self.id])]
        else:
            vals['company_id'] = self.id
        return Account.create(vals)

    def _sofia_pe_tax_group(self, key, name, edi_code):
        Group = self.env['account.tax.group'].sudo().with_company(self)
        domain = [('l10n_pe_edi_code', '=', edi_code)]
        if 'company_id' in Group._fields:
            domain += ['|', ('company_id', '=', self.id), ('company_id', '=', False)]
        group = Group.search(domain, limit=1)
        if group:
            return group
        vals = {'name': name, 'l10n_pe_edi_code': edi_code}
        if 'company_id' in Group._fields:
            vals['company_id'] = self.id
        pe = self.env.ref('base.pe', raise_if_not_found=False)
        if pe and 'country_id' in Group._fields:
            vals['country_id'] = pe.id
        return Group.create(vals)

    def _sofia_ensure_pe_taxes(self):
        """Completa los impuestos SUNAT de cada empresa peruana. Devuelve un resumen por empresa."""
        Tax = self.env['account.tax'].sudo()
        if 'l10n_pe_edi_tax_code' not in Tax._fields or 'l10n_pe_edi_code' not in self.env['account.tax.group']._fields:
            _logger.warning("SOFIA PE: la localización peruana (l10n_pe/l10n_pe_edi) no está instalada; se omite.")
            return {}
        summary = {}
        pe = self.env.ref('base.pe', raise_if_not_found=False)
        for company in self.sudo():
            if not company._sofia_is_peru():
                continue
            # Los impuestos son de Perú: el país (si falta) y el país fiscal de la empresa deben ser Perú;
            # si no, Odoo rechaza los asientos ("impuestos no compatibles con su país fiscal").
            if pe:
                company_vals = {}
                if not company.country_id:
                    company_vals['country_id'] = pe.id
                if 'account_fiscal_country_id' in company._fields and company.account_fiscal_country_id != pe:
                    company_vals['account_fiscal_country_id'] = pe.id
                if company_vals:
                    company.write(company_vals)
            created, groups = [], {}
            for key, name, edi in PE_TAX_GROUPS:
                groups[key] = company._sofia_pe_tax_group(key, name, edi)
            taxes = {}
            for name, use, amount_type, amount, group_key, code, label, account_code in PE_TAXES:
                tax = Tax.with_company(company).search([
                    ('company_id', '=', company.id), ('type_tax_use', '=', use),
                    ('l10n_pe_edi_tax_code', '=', code), ('amount_type', '=', amount_type),
                    ('amount', '=', amount),
                ], limit=1)
                if not tax:
                    vals = {
                        'name': name, 'type_tax_use': use, 'amount_type': amount_type, 'amount': amount,
                        'tax_group_id': groups[group_key].id, 'company_id': company.id,
                        'l10n_pe_edi_tax_code': code,
                    }
                    label_field = 'invoice_label' if 'invoice_label' in Tax._fields else 'description'
                    vals[label_field] = label
                    if pe and 'country_id' in Tax._fields:
                        vals['country_id'] = pe.id
                    if 'l10n_pe_edi_unece_category' in Tax._fields:
                        allowed = dict(Tax._fields['l10n_pe_edi_unece_category']._description_selection(self.env))
                        if UNECE_BY_CODE.get(code) in allowed:
                            vals['l10n_pe_edi_unece_category'] = UNECE_BY_CODE[code]
                    tax = Tax.with_company(company).create(vals)
                    if account_code:
                        account = company._sofia_pe_account(account_code)
                        rep_lines = tax.repartition_line_ids if 'repartition_line_ids' in Tax._fields else (
                            tax.invoice_repartition_line_ids | tax.refund_repartition_line_ids)
                        rep_lines.filtered(lambda l: l.repartition_type == 'tax').write({'account_id': account.id})
                    created.append(name)
                elif tax.tax_group_id.l10n_pe_edi_code != groups[group_key].l10n_pe_edi_code:
                    tax.tax_group_id = groups[group_key]
                taxes[(use, code)] = tax

            igv_sale, igv_purchase = taxes[('sale', '1000')], taxes[('purchase', '1000')]
            # Impuestos genéricos del plan de Odoo sin código SUNAT: el "15%" o el que era el impuesto por
            # defecto. Se reemplazan en productos y se archivan (otros impuestos, como retenciones, no se tocan).
            previous_defaults = (company.account_sale_tax_id | company.account_purchase_tax_id).ids
            generic = Tax.with_company(company).search([
                ('company_id', '=', company.id), ('type_tax_use', 'in', ('sale', 'purchase')),
                ('amount_type', '=', 'percent'), ('amount', '>', 0),
                ('l10n_pe_edi_tax_code', 'in', (False, '')),
                '|', ('amount', '=', 15.0), ('id', 'in', previous_defaults),
            ])
            generic_sale = generic.filtered(lambda t: t.type_tax_use == 'sale')
            generic_purchase = generic.filtered(lambda t: t.type_tax_use == 'purchase')
            Product = self.env['product.template'].sudo().with_context(active_test=False)
            moved = 0
            if generic_sale:
                for tmpl in Product.search([('taxes_id', 'in', generic_sale.ids)]):
                    tmpl.taxes_id = [(3, t.id) for t in generic_sale] + [(4, igv_sale.id)]
                    moved += 1
            if generic_purchase:
                for tmpl in Product.search([('supplier_taxes_id', 'in', generic_purchase.ids)]):
                    tmpl.supplier_taxes_id = [(3, t.id) for t in generic_purchase] + [(4, igv_purchase.id)]
                    moved += 1
            vals = {}
            if company.account_sale_tax_id != igv_sale:
                vals['account_sale_tax_id'] = igv_sale.id
            if company.account_purchase_tax_id != igv_purchase:
                vals['account_purchase_tax_id'] = igv_purchase.id
            if vals:
                company.write(vals)
            if generic:
                generic.write({'active': False})
            summary[company.name] = {
                'created': created,
                'archived_generic': generic.mapped('name'),
                'products_updated': moved,
                'default_sale_tax': igv_sale.name,
            }
            _logger.info("SOFIA PE: impuestos SUNAT de %s: %s", company.name, summary[company.name])
        return summary


class AccountChartTemplate(models.AbstractModel):
    _inherit = 'account.chart.template'

    def _post_load_data(self, *args, **kwargs):
        # Tras cargar cualquier plan contable en una empresa peruana, completar los impuestos SUNAT.
        # Firma genérica: tolera cambios de parámetros entre versiones de Odoo.
        res = super()._post_load_data(*args, **kwargs)
        company = kwargs.get('company') or next(
            (a for a in args if getattr(a, '_name', '') == 'res.company'), None)
        if company:
            try:
                with self.env.cr.savepoint():
                    company._sofia_ensure_pe_taxes()
            except Exception as exc:  # nunca bloquear la carga del plan contable
                _logger.warning("SOFIA PE: no se pudieron completar los impuestos SUNAT de %s: %s", company.name, exc)
        return res


def post_init_ensure_pe_taxes(env):
    env['res.company'].search([])._sofia_ensure_pe_taxes()
