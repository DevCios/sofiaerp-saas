"""Crea o consulta órdenes en el sandbox (se ejecuta dentro del contenedor `payments`).

    python sandbox/order.py create 1.00          → crea una orden de S/ 1.00 y muestra el enlace de pago
    python sandbox/order.py get <payment_order_id>
    python sandbox/order.py refund <payment_order_id> [importe]
"""
import json
import secrets
import sys

import httpx

BASE = "http://127.0.0.1:8101"
KEY = open("/state/consumer_key").read().strip()


def headers(idem: bool = False) -> dict:
    h = {"Authorization": f"Bearer {KEY}"}
    if idem:
        h["Idempotency-Key"] = "sandbox-" + secrets.token_hex(8)
    return h


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "create"
    if cmd == "create":
        amount = sys.argv[2] if len(sys.argv) > 2 else "1.00"
        ref = "SBX-" + secrets.token_hex(4).upper()
        r = httpx.post(f"{BASE}/v1/payment-orders", headers=headers(True), timeout=30, json={
            "consumer_order_ref": ref, "product_code": "SOFIA_WEB", "organization_ref": "org_sandbox",
            "concept": "Prueba sandbox SOFIA PAYMENTS", "currency": "PEN", "amount": amount,
            "return_url": f"https://sofiaerp.com/mi-cuenta/pedidos/{ref}"})
    elif cmd == "get":
        r = httpx.get(f"{BASE}/v1/payment-orders/{sys.argv[2]}", headers=headers(), timeout=30)
    elif cmd == "refund":
        body = {"reason": "prueba de reembolso en sandbox"}
        if len(sys.argv) > 3:
            body["amount"] = sys.argv[3]
        r = httpx.post(f"{BASE}/v1/payment-orders/{sys.argv[2]}/refunds", headers=headers(True), json=body, timeout=30)
    else:
        sys.exit(__doc__)
    print(f"HTTP {r.status_code}")
    print(json.dumps(r.json(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
