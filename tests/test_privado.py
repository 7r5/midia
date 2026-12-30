"""Que nada personal llegue al repo: archivos, y autores y mensajes de todos los commits."""
import os
import re
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).parent.parent
# Se revisa siempre, con lista o sin ella. Las IP de ejemplo permitidas son 192.168.0.x y 192.168.1.x.
PATRONES = {
    "IP de una red real": r"\b(?:192\.168\.(?![01]\.)\d+\.\d+|10\.\d+\.\d+\.\d+|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d+\.\d+)\b",
    "correo": r"\b[\w.+-]+@(?!users\.noreply\.github\.com|example\.)[\w-]+\.[a-z]{2,}\b",
    "dirección MAC": r"\b(?!(?:00:){5}00)(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b",
    "clave": r"\b[0-9a-f]{48}\b",
    "calendario secreto": r"calendar\.google\.com/calendar/ical/",
}


def _git(*args):
    return subprocess.run(["git", *args], cwd=RAIZ, capture_output=True, text=True, check=True).stdout


def _textos():
    for a in _git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0"):
        if a and not a.endswith(".woff2") and (RAIZ / a).is_file():
            yield a, a + "\n" + (RAIZ / a).read_text(errors="ignore")
    yield "los commits", _git("log", "--format=%an %ae %cn %ce %B")


def test_patrones_privados():
    malos = [f"{n} en {a}" for a, t in _textos() for n, p in PATRONES.items()
             if re.search(p, t, re.I) and not a.startswith("midia/fuentes/LICENCIA")]
    assert not malos, malos


def test_palabras_privadas(request):
    env = RAIZ / ".env"
    lineas = env.read_text().splitlines() if env.exists() else []
    v = {**dict(l.split("=", 1) for l in lineas if "=" in l and not l.startswith("#"))}
    juntas = f"{v.get('NOMBRE', '')},{v.get('NOMBRE_2', '')},{v.get('CORREO', '')},{v.get('CORREO_2', '')},{v.get('PRIVADO', '')},{os.environ.get('PRIVADO', '')}"
    palabras = [p.strip().lower() for p in juntas.split(",") if p.strip()]
    if not palabras:
        falta = "Falta PRIVADO en .env (o el secreto PRIVADO en GitHub)"
        if request.config.getoption("--exigir-lista"):
            pytest.fail(falta)
        pytest.skip(falta)
    # No se dice cuál palabra: la salida de la CI es pública.
    malos = [a for a, t in _textos() if any(p in t.lower() for p in palabras)]
    assert not malos, f"Hay algo privado en: {malos}"
