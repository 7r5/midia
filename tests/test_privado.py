"""Que nada personal llegue al repo. La lista vive en .env (PRIVADO), así que en la CI esta prueba se omite."""
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).parent.parent


def test_nada_privado_en_el_repo():
    env = RAIZ / ".env"
    lineas = env.read_text().splitlines() if env.exists() else []
    valores = dict(l.split("=", 1) for l in lineas if "=" in l and not l.startswith("#"))
    palabras = [p.strip().lower() for p in f"{valores.get('NOMBRE', '')},{valores.get('PRIVADO', '')}".split(",") if p.strip()]
    if not palabras:
        pytest.skip("sin NOMBRE ni PRIVADO en .env")
    archivos = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                              cwd=RAIZ, capture_output=True, text=True, check=True).stdout.split("\0")
    malos = [a for a in archivos if a and (RAIZ / a).is_file()
             and any(p in (a + "\n" + (RAIZ / a).read_text(errors="ignore")).lower() for p in palabras)]
    assert not malos, f"Hay algo privado en: {malos}"
