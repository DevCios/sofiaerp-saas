"""Cálculo de comisión de marketplace (Split 1:1) sin valores hardcodeados.

Reglas:
- El comprador SIEMPRE paga exclusivamente `order.amount` (nunca se suma la comisión al precio).
- La comisión se calcula según la configuración del negocio (`fee_mode`, `fee_percent`, `fee_fixed`, `fee_min`, `fee_max`).
- Se redondea a 2 decimales (PEN) con ROUND_HALF_UP y se limita de forma segura para nunca superar el importe ni impedir el descuento de Mercado Pago.
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")
VALID_FEE_MODES = ("none", "percent", "fixed", "percent_plus_fixed")
MAX_FEE_RATIO = Decimal("0.80")


def calculate_application_fee(
    amount: Decimal,
    *,
    split_enabled: bool,
    fee_mode: str = "none",
    fee_percent: Decimal | None = None,
    fee_fixed: Decimal | None = None,
    fee_min: Decimal | None = None,
    fee_max: Decimal | None = None,
) -> Decimal:
    """Devuelve la comisión (PEN) que SOFIA PAY retendrá vía `application_fee` / `marketplace_fee`.

    Devuelve Decimal('0.00') cuando el split no está habilitado o la regla no produce comisión.
    """
    if not split_enabled or amount <= Decimal("0.00"):
        return Decimal("0.00")

    mode = (fee_mode or "none").strip().lower()
    if mode not in VALID_FEE_MODES or mode == "none":
        return Decimal("0.00")

    pct = Decimal(str(fee_percent)) if fee_percent is not None else Decimal("0")
    fixed = Decimal(str(fee_fixed)) if fee_fixed is not None else Decimal("0")
    if pct < 0:
        pct = Decimal("0")
    if fixed < 0:
        fixed = Decimal("0")

    raw = Decimal("0")
    if mode == "percent":
        raw = amount * pct
    elif mode == "fixed":
        raw = fixed
    elif mode == "percent_plus_fixed":
        raw = (amount * pct) + fixed

    if fee_min is not None and raw < Decimal(str(fee_min)):
        raw = Decimal(str(fee_min))
    if fee_max is not None and Decimal(str(fee_max)) > 0 and raw > Decimal(str(fee_max)):
        raw = Decimal(str(fee_max))

    # Límite de seguridad: nunca exceder 80% del importe (debe quedar margen para comisión de Mercado Pago y neto vendedor)
    safe_cap = (amount * MAX_FEE_RATIO).quantize(CENT, rounding=ROUND_HALF_UP)
    fee = raw.quantize(CENT, rounding=ROUND_HALF_UP)
    if fee < Decimal("0.00"):
        return Decimal("0.00")
    if fee > safe_cap:
        fee = safe_cap
    return fee
