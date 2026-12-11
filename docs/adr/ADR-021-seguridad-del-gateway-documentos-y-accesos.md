# ADR-021: Gateway: salida filtrada, documentos por entorno y accesos de IA revocables

- **Estado:** Aceptado
- **Fecha:** 2026-12-10

## Contexto
Una revisión de apisunat.pro encontró: XSS almacenado en el panel, borrado de documentos de producción al volver una
empresa a beta, tokens OAuth de 30 días imposibles de revocar, error 500 al registrar webhooks y al recibir reembolsos.

## Decisión
- Todo dato que el panel inserta como HTML pasa por `esc()`.
- Cada documento guarda su entorno (`documents.is_beta`). Solo se borran los beta, y se envían y consultan donde se
  emitieron. Los anteriores se marcan beta solo si todos sus envíos fueron al servidor beta; el resto se conserva.
- Cada acceso OAuth depende de una API Key (`akid`). Con correo y contraseña se crea una credencial "Conector IA",
  visible y revocable en el panel. Quitar a un miembro revoca sus conectores.
- Los webhooks solo pueden apuntar a servidores públicos, y se comprueba también al enviar.
- Un pedido reembolsado o disputado no vuelve a activarse.

## Consecuencias
- Los asistentes de IA conectados antes de este cambio deben volver a conectarse.
- La migración se ejecuta sola al arrancar la API; hay que reconstruir **API y worker** a la vez.
- Pendiente: la comprobación DNS de webhooks no cubre un cambio de DNS entre la comprobación y el envío.
