# ADR-024: Numeración independiente en pruebas y producción

- **Estado:** Aceptado
- **Fecha:** 2026-12-11

## Contexto
El número de comprobante era único sin distinguir entorno: al repetir en producción un número usado en pruebas, el
Gateway devolvía el comprobante de prueba y no lo enviaba a SUNAT.

## Decisión
- El índice único incluye el entorno. La emisión y la consulta por número miran solo el entorno vigente de la empresa.
- La consulta pública muestra el de producción si existe en ambos.
- Los archivos de prueba se guardan en `<ruc>/beta/`, y borrar pruebas nunca elimina archivos usados por producción.

## Consecuencias
- La API migra la base sola al arrancar; reconstruir **API y worker**.
