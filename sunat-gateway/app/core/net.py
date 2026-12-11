# -*- coding: utf-8 -*-
"""Comprobación de destinos de red para URLs que registran los clientes (anti-SSRF)."""
import ipaddress
import socket


def resolves_to_public_host(host: str) -> bool:
    """True solo si el nombre resuelve y TODAS sus direcciones son públicas."""
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
        return bool(addresses) and all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addresses)
    except (OSError, ValueError, UnicodeError):
        return False
