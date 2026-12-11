# ADR-020: Guías de remisión electrónicas enviadas directamente desde Odoo

- **Estado:** Aceptado
- **Fecha:** 2026-12-10

## Contexto
Las guías de remisión (GRE) pueden emitirse desde Odoo o desde `sunat-gateway`. El gateway no emite GRE
(solo almacena credenciales) y el módulo `l10n_pe_edi_stock` ya implementa el flujo de la API REST de SUNAT.

## Decisión
Odoo envía las GRE directamente a SUNAT con `l10n_pe_edi_stock`. El gateway no interviene.

- El XML (`DespatchAdvice` UBL 2.1) se **firma en el tenant** con su certificado digital, con el mismo firmador
  de las facturas. Antes de este cambio se enviaba sin firma.
- Se guarda como adjunto el XML firmado que se envió; mientras haya un ticket pendiente, el reintento solo consulta.
- Antes de enviar se exige certificado vigente y licencia del conductor en transporte privado (salvo vehículos M1/L).
- Al validar la transferencia se respeta la fecha de traslado planificada.

## Configuración por empresa
Certificado digital, y en Ajustes las credenciales de la API de guías (client id y secret generados en el menú SOL,
usuario y clave SOL). Las credenciales nunca se guardan en el repositorio.

## Consecuencias
- Cada tenant necesita salida HTTPS a `api-seguridad.sunat.gob.pe` y `api-cpe.sunat.gob.pe`.
- Las pruebas usan una SUNAT simulada que verifica la firma. **La aceptación por la SUNAT real está pendiente**
  de la primera guía emitida con credenciales de producción.
