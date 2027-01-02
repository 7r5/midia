"""Ventanas dinámicas de Pi-hole, todo en seco.

El cliente de Pi-hole aquí es falso y el flag activo_real nace APAGADO:
estas pruebas garantizan que en seco no sale ni una llamada real, y que
si el interruptor real falla, el bloqueo queda CERRADO (fail-safe).
"""
from datetime import datetime

import pytest

from midia import pihole
from midia.nucleo import Nucleo
from midia.secretaria import notas_del_dia

HOY = "2026-12-29"


class Reloj:
    def __init__(self): self.t = datetime(2026, 12, 29, 8, 0)
    def __call__(self): return self.t


@pytest.fixture
def n(tmp_path):
    return Nucleo(str(tmp_path / "x.db"), Reloj())


def b(t, i, f, tipo="otro", **k):
    return {"titulo": t, "inicio": i, "fin": f, "tipo": tipo, **k}


class ClienteFalso:
    def __init__(self, falla=False):
        self.llamadas, self.falla = [], falla

    def fijar_grupo(self, nombre, activo):
        self.llamadas.append((nombre, activo))
        if self.falla and len(self.llamadas) == 1:
            raise RuntimeError("Pi-hole no contestó")
        return activo


# --- cálculo de ventanas ---------------------------------------------------------
def test_ventanas_siguen_a_los_bloques(n):
    n.planear_dia(HOY, [b("vacantes", "08:00", "09:30", "trabajo"),
                        b("descanso", "09:30", "09:50", "descanso"),
                        b("estudio", "09:50", "11:00", "estudio"),
                        b("proyecto", "11:30", "12:30", "creativo")], "ia")
    v = pihole.ventanas_del_dia(n, HOY)
    assert [(x["inicio"][11:], x["fin"][11:]) for x in v] == [("09:30", "09:50"), ("11:00", "11:30")]


def test_sin_ventanas_tras_bajar_pantallas(n):
    n.planear_dia(HOY, [b("película", "22:00", "23:30", "juego")], "ia")
    v = pihole.ventanas_del_dia(n, HOY)
    assert [(x["inicio"][11:], x["fin"][11:]) for x in v] == [("22:00", "22:30")]  # se recorta a las 22:30


def test_calculo_nocturno_guarda_y_consulta(n):
    n.planear_dia(HOY, [b("descanso", "13:00", "13:20", "descanso")], "ia")
    v = pihole.calculo_nocturno(n, HOY)
    assert len(v) == 1
    assert pihole.ventana_en(n, HOY, datetime(2026, 12, 29, 13, 10))
    assert not pihole.ventana_en(n, HOY, datetime(2026, 12, 29, 15, 0))


# --- el interruptor ------------------------------------------------------------------
def test_en_seco_no_llama_a_pihole(n):
    falso = ClienteFalso()
    c = pihole.ControlVentanas(n, cliente=falso)  # activo_real=False por defecto
    r = c.aplicar(True, "prueba")
    assert r["simulado"] and falso.llamadas == []
    assert any("en seco" in x["texto"] for x in notas_del_dia(n, HOY))


def test_interruptor_en_vivo_segun_tipo(n):
    c = pihole.ControlVentanas(n)
    assert c.al_iniciar_bloque({"titulo": "descanso", "tipo": "descanso"})["bloqueo_activo"] is False
    assert c.al_iniciar_bloque({"titulo": "vacantes", "tipo": "trabajo"})["bloqueo_activo"] is True


def test_real_apaga_y_prende_el_grupo(n):
    falso = ClienteFalso()
    c = pihole.ControlVentanas(n, cliente=falso, activo_real=True)
    c.aplicar(True, "descanso")
    c.aplicar(False, "enfoque")
    assert falso.llamadas == [("ricardo", False), ("ricardo", True)]


def test_falla_real_deja_el_bloqueo_cerrado(n):
    falso = ClienteFalso(falla=True)
    c = pihole.ControlVentanas(n, cliente=falso, activo_real=True)
    with pytest.raises(RuntimeError):
        c.aplicar(True, "descanso")
    # tras el fallo, el reintento de seguridad pidió dejar el grupo ACTIVO (bloqueo puesto)
    assert falso.llamadas[-1] == ("ricardo", True)
