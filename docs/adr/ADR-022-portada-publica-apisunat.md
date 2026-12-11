# ADR-022: Portada pública en apisunat.pro

- **Estado:** Aceptado
- **Fecha:** 2026-12-11

## Contexto
`apisunat.pro` abría directamente el inicio de sesión: un visitante no sabía qué ofrece el servicio ni cuánto cuesta.

## Decisión
- `/` muestra una portada servida por el propio Gateway (`app/api/landing.py`), con la paleta Odoo 20.
- La consola pasa a `/app`. Si `/` llega con parámetros (invitación, pago, SSO) se sirve la consola, para no romper enlaces.
- La portada solo anuncia funciones existentes y toma los precios de `PLANS_CATALOG`. Sin cifras de clientes ni datos inventados.

## Consecuencias
- Pendientes: términos, privacidad, libro de reclamaciones y un canal de contacto. El plan "A medida" no se muestra hasta tenerlo.
- El plan Gratis anuncia 30 días y el sistema aún no aplica ese límite.
