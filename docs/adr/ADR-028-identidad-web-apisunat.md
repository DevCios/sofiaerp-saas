# ADR-028: Identidad visual de las páginas de apisunat.pro

## Estado
Aceptado.

## Contexto
La portada, la documentación, la consulta y el acceso de apisunat.pro se veían
como una plantilla genérica y cada una repetía sus propios estilos.

## Decisión
- Estilo común en `sunat-gateway/app/api/web_theme.py` (cabecera, pie, tokens y botones).
- Se mantiene la paleta oficial Odoo 20 (`docs/design-system-odoo20.md`).
- Tipografía IBM Plex Sans; IBM Plex Mono solo para código e identificadores.
- La portada muestra el producto: lo que se envía, lo que responde SUNAT y qué
  pasa cuando SUNAT no contesta. Sin tarjetas repetidas, degradados ni mayúsculas forzadas.
- Los ejemplos usan únicamente campos y estados que la API devuelve hoy.

## Consecuencias
Las páginas nuevas de apisunat.pro deben usar `web_theme`. La consola conserva su
estructura; solo cambian tipografía, acceso y los adornos.
