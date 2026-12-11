# ADR-023: Pruebas sin credenciales y activación explícita de producción

- **Estado:** Aceptado
- **Fecha:** 2026-12-11

## Contexto
Un solo formulario mezclaba pruebas y producción, y permitía pasar a producción sin usuario SOL propio.

## Decisión
- Registrar una empresa pide solo el RUC (con búsqueda en SUNAT) y la deja en pruebas.
- En pruebas no se exige usuario SOL ni certificado: se envía como MODDATOS y, si no hay certificado propio,
  el Gateway firma con uno de prueba temporal.
- Producción exige usuario SOL secundario y su clave, y firma propia: certificado en el Gateway o en SOFIA ERP.
- Pantallas separadas para pruebas, producción, series y edición. Una empresa sin documentos se puede eliminar.

## Consecuencias
- El asistente de Odoo (`l10n_pe_sunat`) recibirá un 400 si intenta registrar producción sin usuario SOL.
- "Activar producción" no verifica la clave SOL contra SUNAT: un error se verá al enviar el primer comprobante.

## Ampliación: selector Prueba / Producción
El selector de la barra lateral cambia la vista de la consola: estado y configuración de cada empresa, documentos,
series y cifras del entorno elegido. Es una vista: cada empresa sigue emitiendo en un solo entorno a la vez
(emitir en ambos a la vez requeriría claves de prueba y de producción separadas).
