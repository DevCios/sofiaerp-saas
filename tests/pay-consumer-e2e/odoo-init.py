# Se ejecuta con `odoo shell` sobre la base de PRUEBA: URL pública https (SOFIA PAY solo acepta retornos https a un
# dominio autorizado) y modo demo apagado (el flujo nuevo nunca lo usa).
icp = env["ir.config_parameter"].sudo()
icp.set_str("web.base.url", "https://sofiaerp.test")
icp.set_bool("web.base.url.freeze", True)
icp.set_bool("sofia.allow_demo_checkout", False)
env.cr.commit()
products = env["product.product"].search([("default_code", "like", "SOFIA-PLAN-%")]).mapped("default_code")
print("LISTO productos=%s" % sorted(products))
