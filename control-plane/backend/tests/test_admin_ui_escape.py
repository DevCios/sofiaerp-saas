"""El panel de superadministrador no debe insertar datos de la API sin escapar (XSS almacenado)."""
import re
from pathlib import Path

FUENTE = (Path(__file__).parent.parent / "app" / "api" / "admin_ui.py").read_text(encoding="utf-8")


def test_onclick_no_interpola_textos_sin_escapar():
    assert not re.search(r"""onclick="[^"]*'\$\{""", FUENTE)


def test_html_no_interpola_datos_de_la_api_sin_escapar():
    crudos = [
        linea.strip()
        for linea in FUENTE.splitlines()
        if "<" in linea and re.search(r"\$\{(t|d|b|a|l|err)\.\w+", linea)
    ]
    assert crudos == []


def test_login_no_trae_el_usuario_escrito():
    assert "admin@sofiaerp.com" not in FUENTE
