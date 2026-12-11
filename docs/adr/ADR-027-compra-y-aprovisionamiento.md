# ADR-027: Compra y aprovisionamiento sin cobros sin entrega

- **Estado:** Aceptado
- **Fecha:** 2026-12-11
- **Relacionado:** ADR-005 (aprovisionamiento), ADR-018 (SOFIA PAY)

## Contexto

La revisión del flujo compra → instancia encontró que se podía cobrar un subdominio ajeno, que la web mostraba éxito
antes de que la instancia existiera, que la contraseña podía perderse, que no se copiaban los adjuntos de la plantilla
y que sin plantilla se activaba una base vacía.

## Decisión

1. **El Control Plane decide la disponibilidad**, y Odoo la consulta antes de cobrar. Si no responde, no se cobra.
2. **Creación idempotente por referencia de pago:** repetir `POST /tenants` con la misma referencia devuelve el mismo
   cliente (y reencola si quedó `FAILED`). Con otra referencia, un subdominio ocupado es un error, nunca un éxito.
3. **"Listo" significa `ACTIVE`:** hasta entonces la compra queda pendiente y se reintenta; tras una hora cuenta como fallo.
4. **Contraseña temporal derivada** (HMAC de la referencia con `INTERNAL_SERVICE_KEY`): todos los reintentos obtienen la
   misma sin guardarla. Solo se muestra al navegador que compró.
5. **Sin plantilla no hay aprovisionamiento:** el pipeline falla en vez de crear una base vacía. Al agotar los
   reintentos el cliente queda `FAILED`.
6. **Adjuntos de la plantilla:** Odoo copia los archivos que falten al primer acceso de cada cliente
   (`sofia_dbfilter_header`), con su propio usuario. Repara también los clientes ya creados.

## Pendiente

- Enviar los datos de acceso por correo (requiere SMTP configurado).
- Renovar una suscripción existente desde la web: hoy se rechaza el subdominio ocupado.
