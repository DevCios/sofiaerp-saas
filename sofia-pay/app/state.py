"""Estados de pago y transiciones válidas (docs/architecture/sofia-pay.md § 4)."""
from decimal import Decimal

# Mercado Pago → SOFIA
_MP_STATUS = {
    "pending": "pending",
    "in_process": "pending",
    "authorized": "pending",
    "approved": "approved",
    "rejected": "rejected",
    "cancelled": "cancelled",
    "refunded": "refunded",
    "charged_back": "disputed",
    "in_mediation": "disputed",
}

_TRANSITIONS = {
    "pending": {"approved", "rejected", "cancelled", "refunded", "disputed"},
    "rejected": {"pending", "approved", "cancelled"},   # un nuevo intento puede quedar pendiente o aprobarse
    "approved": {"refunded", "disputed"},
    "disputed": {"approved", "refunded"},
    # El checkout de Mercado Pago sigue abierto hasta su vencimiento: si el cliente paga una orden ya cancelada,
    # el dinero es real y se notifica al producto, que decide (activar o reembolsar).
    "cancelled": {"approved", "refunded", "disputed"},
    "refunded": set(),
}

EVENT_FOR_STATUS = {
    "approved": "payment.approved",
    "rejected": "payment.rejected",
    "cancelled": "payment.cancelled",
    "refunded": "payment.refunded",
    "disputed": "payment.disputed",
}


def map_provider_status(provider_status: str) -> str:
    """Estado de Mercado Pago → estado SOFIA. Un valor desconocido se trata como pendiente (no activa nada)."""
    return _MP_STATUS.get((provider_status or "").lower(), "pending")


def can_transition(current: str, new: str) -> bool:
    return new == current or new in _TRANSITIONS.get(current, set())


def order_status_from_transaction(tx_status: str, tx_amount_refunded: Decimal, order_amount: Decimal) -> str:
    """Un reembolso parcial deja la transacción 'approved' en Mercado Pago: la orden sigue aprobada."""
    if tx_status == "approved" and tx_amount_refunded >= order_amount:
        return "refunded"
    return tx_status
