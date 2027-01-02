"""El motor mueve el interruptor de Pi-hole: sigue a los bloques y a los huecos.

El cliente de Pi-hole es falso; el control va con activo_real=True solo
porque el cliente inyectado no toca la red. Lo que se garantiza: el motor
llama al empezar cada bloque, abre en descanso/juego y en los huecos del
cálculo, cierra al volver el enfoque, guarda el cálculo nocturno y, si el
interruptor falla, da el bloqueo por ACTIVO sin tumbar el día.
"""
from datetime import datetime

import pytest

from midia.motor import Motor
from midia.nucleo import Nucleo
from midia.pihole import ControlVentanas

HOY, MAN = "2026-12-29", "2026-12-30"


class Reloj:
    def __init__(self): self.t = datetime(2026, 12, 29, 8, 0)
    def __call__(self): return self.t
    def a(self, hhmm, dia=HOY): self.t = datetime.fromisoformat(f"{dia}T{hhmm}:00")


class ClienteFalso:
    def __init__(self, falla=False):
        self.llamadas, self.falla = [], falla

    def fijar_grupo(self, nombre, activo):
        self.llamadas.append((nombre, activo))
        if self.falla:
            raise RuntimeError("Pi-hole no contestó")
        return activo


@pytest.fixture
def r(): return Reloj()


@pytest.fixture
def n(r, tmp_path):
    n = Nucleo(str(tmp_path / "x.db"), r)
    n.cambiar_ajustes({"modo": "real"}, "panel")
    return n


def motor(n, cliente=None, real=True):
    control = ControlVentanas(n, cliente if cliente is not None else ClienteFalso(), real)
    return Motor(n, object(), object(), 8787, nombre="Ana", ventanas=control)


def b(t, i, f, tipo="otro", **k): return {"titulo": t, "inicio": i, "fin": f, "tipo": tipo, **k}


def dia(n):
    n.planear_dia(HOY, [b("vacantes", "08:00", "09:00", "trabajo"),
                        b("descanso", "09:00", "09:20", "descanso"),
                        b("estudio", "09:50", "10:30", "estudio")], "ia")


def test_el_interruptor_sigue_a_los_bloques_y_al_hueco(r, n):
    dia(n)
    cli = ClienteFalso()
    m = motor(n, cli)
    r.a("08:00"); m.ventanas_tick()
    assert cli.llamadas == [("ricardo", True)]            # enfoque: bloqueo ACTIVO
    r.a("08:30"); m.ventanas_tick()
    assert len(cli.llamadas) == 1                          # sin cambio, no insiste
    r.a("09:00"); m.ventanas_tick()
    assert cli.llamadas[-1] == ("ricardo", False)          # descanso: ventana abierta
    r.a("09:20"); m.ventanas_tick()                        # terminó el descanso, pero hay hueco ≥20
    assert len(cli.llamadas) == 2                          # sigue abierta por el cálculo
    r.a("09:50"); m.ventanas_tick()
    assert cli.llamadas[-1] == ("ricardo", True)           # estudio: se cierra


def test_guardia_el_calculo_de_hoy_y_manana(r, n):
    dia(n)
    m = motor(n)
    r.a("08:00"); m.ventanas_tick()
    assert n.kv(f"ventanas:{HOY}") is not None
    assert n.kv(f"ventanas:{MAN}") is None                 # mañana aún no: es temprano
    r.a("20:05"); m.ventanas_tick()
    assert n.kv(f"ventanas:{MAN}") is not None


def test_fallo_del_interruptor_no_tumba_el_dia(r, n):
    dia(n)
    m = motor(n, ClienteFalso(falla=True))
    r.a("08:00"); m.ventanas_tick()                        # no lanza
    assert m._v_abierta is False                           # fail-safe: se da por cerrado


def test_en_seco_no_llama_a_pihole(r, n):
    dia(n)
    cli = ClienteFalso()
    m = motor(n, cli, real=False)
    r.a("08:00"); m.ventanas_tick()
    r.a("09:00"); m.ventanas_tick()
    assert cli.llamadas == []                              # en seco, ni una llamada


def test_descanso_saltado_no_abre_ventana_fantasma(r, n):
    n.planear_dia(HOY, [b("vacantes", "08:00", "09:00", "trabajo"),
                        b("descanso", "09:00", "09:20", "descanso")], "ia")
    cli = ClienteFalso()
    m = motor(n, cli)
    r.a("08:00"); m.ventanas_tick()
    assert n.kv(f"ventanas:{HOY}")  # el cálculo sí traía la ventana del descanso
    descanso = next(x for x in n.bloques(HOY) if x["tipo"] == "descanso")
    n.marcar_bloque(descanso["id"], "saltado", "panel")
    r.a("09:00"); m.ventanas_tick()  # termina vacantes y el descanso ya no existe
    assert cli.llamadas == [("ricardo", True)]  # nunca se abrió
    assert n.kv(f"ventanas:{HOY}") == []        # y el cálculo quedó fresco


def test_sin_ventanas_no_hace_nada(r, n):
    dia(n)
    m = Motor(n, object(), object(), 8787, nombre="Ana")   # ventanas=None
    r.a("08:00"); m.ventanas_tick()                        # no lanza ni anota
    assert n.kv(f"ventanas:{HOY}") is None
