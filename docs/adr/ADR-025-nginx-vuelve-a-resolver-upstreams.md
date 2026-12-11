# ADR-025: Nginx vuelve a resolver las direcciones de los servicios

- **Estado:** Aceptado
- **Fecha:** 2026-12-11

## Contexto
Nginx resolvía los servicios solo al arrancar. Al recrear la API del Gateway cambió su IP y `apisunat.pro` respondió 502
hasta reiniciar el proxy.

## Decisión
Los upstreams usan `zone` y `server ... resolve`, con el DNS interno de Docker (`resolver 127.0.0.11`). La imagen se
fija en `nginx:1.27.5-alpine` (requiere 1.27.3 o superior).

## Consecuencias
- Un servicio recreado puede dar 502 unos segundos (hasta 10 s) y se recupera solo.
- Para aplicarlo hay que recrear `edge-router` una vez.
