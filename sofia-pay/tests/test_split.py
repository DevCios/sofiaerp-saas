"""Pruebas unitarias para Split de Pagos 1:1 (comisiones configurables y desglose real de fee_details)."""
from decimal import Decimal

from app.providers.mercadopago import MercadoPagoProvider
from app.split import calculate_application_fee


def test_split_disabled_always_zero():
    fee = calculate_application_fee(
        Decimal("100.00"),
        split_enabled=False,
        fee_mode="percent",
        fee_percent=Decimal("0.0500"),
    )
    assert fee == Decimal("0.00")


def test_split_percent_example_100_pen():
    # Ejemplo del modelo económico: S/ 100.00 con 1% = S/ 1.00 (nunca se suma al comprador)
    fee = calculate_application_fee(
        Decimal("100.00"),
        split_enabled=True,
        fee_mode="percent",
        fee_percent=Decimal("0.0100"),
    )
    assert fee == Decimal("1.00")


def test_split_fixed_and_percent_plus_fixed_and_caps():
    assert calculate_application_fee(
        Decimal("100.00"), split_enabled=True, fee_mode="fixed", fee_fixed=Decimal("1.50")
    ) == Decimal("1.50")

    assert calculate_application_fee(
        Decimal("100.00"),
        split_enabled=True,
        fee_mode="percent_plus_fixed",
        fee_percent=Decimal("0.0200"),
        fee_fixed=Decimal("0.50"),
    ) == Decimal("2.50")

    # Respeto de fee_min y fee_max
    assert calculate_application_fee(
        Decimal("10.00"),
        split_enabled=True,
        fee_mode="percent",
        fee_percent=Decimal("0.0100"),
        fee_min=Decimal("0.50"),
    ) == Decimal("0.50")

    assert calculate_application_fee(
        Decimal("1000.00"),
        split_enabled=True,
        fee_mode="percent",
        fee_percent=Decimal("0.0500"),
        fee_max=Decimal("15.00"),
    ) == Decimal("15.00")

    # Tope de seguridad 80% del monto
    assert calculate_application_fee(
        Decimal("10.00"),
        split_enabled=True,
        fee_mode="fixed",
        fee_fixed=Decimal("99.00"),
    ) == Decimal("8.00")


def test_mercadopago_fee_details_separates_mp_fee_and_application_fee():
    provider = MercadoPagoProvider("TEST-token", "wh-secret")
    ptx = provider._to_transaction({
        "id": 99887766,
        "status": "approved",
        "status_detail": "accredited",
        "external_reference": "po_test-1",
        "transaction_amount": 100.00,
        "transaction_amount_refunded": 0.00,
        "currency_id": "PEN",
        "collector_id": 555666777,
        "payment_method_id": "master",
        "payer": {"email": "comprador@ejemplo.pe"},
        "fee_details": [
            {"type": "mercadopago_fee", "amount": 4.49, "fee_payer": "collector"},
            {"type": "application_fee", "amount": 1.00, "fee_payer": "collector"},
        ],
        "transaction_details": {"net_received_amount": 94.51},
    })
    assert ptx.amount == Decimal("100.00")
    assert ptx.mp_fee_amount == Decimal("4.49")
    assert ptx.application_fee_amount == Decimal("1.00")
    assert ptx.fee_amount == Decimal("5.49")
    assert ptx.net_amount == Decimal("94.51")
    assert ptx.collector_id == "555666777"
