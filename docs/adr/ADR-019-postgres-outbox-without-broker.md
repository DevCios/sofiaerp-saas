# ADR-019: Outbox en PostgreSQL sin broker para los servicios nuevos

- **Estado:** Propuesto (Fase 1, pendiente de aprobación)
- **Fecha:** 2026-11-30

## Contexto

SOFIA PAYMENTS necesita tareas en segundo plano: verificar pagos contra Mercado Pago, notificar a los productos
consumidores con reintentos y vencer órdenes. El ERP usa Celery + Redis, pero PAYMENTS corre solo en un VPS de 1 GB sin
Docker (`pay-01`, ADR-018), donde cada proceso adicional es superficie de ataque y memoria. No se justifica añadir
Redis ni un broker.

## Decisión

1. Cada servicio guarda sus tareas en una tabla `outbox` de **su propia base PostgreSQL**, escrita en la **misma
   transacción** que el cambio de estado que la origina. Así nunca hay un pago aprobado sin su evento, ni un evento sin pago.
2. Una tarea de fondo del mismo proceso FastAPI toma lotes con `SELECT … FOR UPDATE SKIP LOCKED`, con reintentos y espera
   exponencial (`attempts`, `next_attempt_at`), y marca `failed` tras el máximo de intentos, con alerta.
3. Los receptores son idempotentes por `event_id` o `Idempotency-Key`.
4. La implementación vive en `sofia-payments/app/outbox.py`; la firma de eventos es común (`shared/python/sofia_common/signing.py`).

## Consecuencias

- Sin procesos ni memoria adicionales. Garantía de entrega "al menos una vez" con consistencia transaccional.
- El rendimiento es suficiente para cientos de eventos por minuto. Si se supera, se puede pasar a varios procesos
  consumidores (el `SKIP LOCKED` ya lo permite) o a un broker, sin cambiar el contrato de eventos.
- Si el proceso del servicio está caído, sus tareas esperan. Es aceptable porque todo es idempotente y se reanuda al arrancar.
