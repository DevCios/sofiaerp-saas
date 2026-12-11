# -*- coding: utf-8 -*-
"""Portada pública y consola (ADR-022)."""
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_root_shows_the_landing_with_real_prices():
    page = client.get("/").text
    assert "Planes en soles" in page and "S/ 6.90" in page and "S/ 9.90" in page
    assert "<!--PLANES-->" not in page and "guías" not in page.lower()


def test_existing_links_still_open_the_console():
    for url in ("/app", "/?invite=abc", "/?billing=success", "/?sofia_token=x"):
        assert 'id="loginView"' in client.get(url).text, url
