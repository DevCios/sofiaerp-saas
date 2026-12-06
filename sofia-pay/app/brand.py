"""Helper compartido para incrustar el logo oficial de SOFIA PAY en todas las pantallas."""
from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def sofia_pay_logo_data_uri() -> str:
    path = Path(__file__).resolve().parent / "assets" / "sofia_pay_logo.jpg"
    if not path.is_file():
        return ""
    return "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def sofia_pay_logo_html(height: int = 38) -> str:
    uri = sofia_pay_logo_data_uri()
    if uri:
        return (
            f'<img src="{uri}" alt="SOFIA PAY · Pago Seguro" '
            f'style="height:{height}px;width:auto;display:block;object-fit:contain;mix-blend-mode:multiply;">'
        )
    return '<span style="font-size:19px;font-weight:700;color:#0B2545;">SOFIA <span style="color:#2563EB;">PAY</span></span>'
