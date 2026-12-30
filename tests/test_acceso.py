"""Entrar por Cloudflare Access: solo con firma válida, y cada correo a su panel."""
import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.testclient import TestClient

from midia.acceso import Acceso
from midia.servidor import crear
from test_midia import VozFalsa

EQUIPO, AUD = "https://prueba.cloudflareaccess.com", "a" * 64
BUENA, MALA = (rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2))
LLAVES = SimpleNamespace(get_signing_key_from_jwt=lambda t: SimpleNamespace(key=BUENA.public_key()))


def pase(correo="ana@example.com", llave=BUENA, **k):
    d = {"email": correo, "aud": [AUD], "iss": EQUIPO, "iat": int(time.time()), "exp": int(time.time()) + 60, **k}
    return jwt.encode({a: b for a, b in d.items() if b is not None}, llave, algorithm="RS256")


@pytest.fixture
def c(tmp_path, monkeypatch):
    monkeypatch.setenv("NOMBRE", "Ana"); monkeypatch.setenv("NOMBRE_2", "Luz")
    a = Acceso(EQUIPO, AUD, {"Ana@example.com": 1, "luz@example.com": 2, "": 1}, LLAVES)
    return TestClient(crear(tmp_path, {"panel": "p" * 30, "panel2": "q" * 30, "muse": "m" * 30},
                            voz=VozFalsa(tmp_path, "s", "v"), arrancar=False, acceso=a))


def entra(c, t, **h): return c.post("/api/estado", headers={"Cf-Access-Jwt-Assertion": t, "X-Midia": "1", **h})


def test_cada_correo_a_su_panel(c):
    assert entra(c, pase()).json()["persona"] == "Ana" and entra(c, pase("LUZ@example.com")).json()["persona"] == "Luz"
    assert entra(c, pase("luz@example.com"), Authorization="Bearer " + "p" * 30).json()["persona"] == "Luz"


@pytest.mark.parametrize("t", ["", "basura", pase(llave=MALA), pase("otra@example.com"), pase(email=None), pase(aud=["b" * 64]),
                               pase(iss="https://otro.cloudflareaccess.com"), pase(exp=int(time.time()) - 60), pase(exp=None),
                               jwt.encode({"email": "ana@example.com", "aud": [AUD], "iss": EQUIPO}, "x" * 40, algorithm="HS256")])
def test_lo_dudoso_no_entra(c, t):
    assert entra(c, t).status_code == 401
    assert entra(c, t, Authorization="Bearer " + "p" * 30).json()["persona"] == "Ana"  # la clave sigue sirviendo


def test_otra_pagina_no_puede_actuar_por_ti(c):
    assert c.post("/api/estado", headers={"Cf-Access-Jwt-Assertion": pase()}).status_code == 401


def test_el_correo_no_abre_el_mcp(c):
    assert c.post("/mcp", json={}, headers={"Cf-Access-Jwt-Assertion": pase(), "X-Midia": "1"}).status_code == 401


def test_apagado_si_falta_algo():
    assert not Acceso("", AUD, {"ana@example.com": 1}).activo and not Acceso(EQUIPO, "", {"ana@example.com": 1}).activo
    with pytest.raises(SystemExit): Acceso("https://malo.example.com", AUD, {"ana@example.com": 1})
