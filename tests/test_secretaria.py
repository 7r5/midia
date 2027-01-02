"""La secretaria: notas, validador, propuestas con confirmación y análisis semanal.

Todo en seco: bases temporales y un LLM falso inyectado. Ninguna propuesta
se aplica sin confirmación de una persona; eso se prueba, no se supone.
"""
from datetime import datetime

import pytest

from midia import secretaria as sec
from midia.nucleo import Invalido, Nucleo

HOY = "2026-12-29"  # martes


class Reloj:
    def __init__(self): self.t = datetime(2026, 12, 29, 8, 0)
    def __call__(self): return self.t


@pytest.fixture
def n(tmp_path):
    return Nucleo(str(tmp_path / "x.db"), Reloj())


def b(t, i, f, tipo="otro", **k):
    return {"titulo": t, "inicio": i, "fin": f, "tipo": tipo, **k}


def horas(n, dia=HOY):
    return {x["titulo"]: (x["inicio"][11:], x["fin"][11:], x["estado"]) for x in n.bloques(dia)}


# --- notas y tiempos reales -------------------------------------------------
def test_cierre_guarda_tiempos_y_nota(n):
    n.planear_dia(HOY, [b("trastes", "10:00", "11:00", "quehacer")], "ia")
    bid = n.bloques(HOY)[0]["id"]
    r = sec.registrar_cierre(n, bid, "hecho", "panel", real_min=40)
    assert r["planeado_min"] == 60 and r["real_min"] == 40
    assert sec.notas_del_dia(n, HOY)  # quedó la nota del cierre


def test_analisis_semanal_compara_planeado_y_real(n):
    n.planear_dia(HOY, [b("trastes", "10:00", "11:00", "quehacer"),
                        b("trastes", "18:00", "19:00", "quehacer")], "ia")
    for bloque, real in zip(n.bloques(HOY), (40, 50)):
        sec.registrar_cierre(n, bloque["id"], "hecho", "panel", real_min=real)
    a = sec.analisis_semanal(n, HOY)
    assert a["por_titulo"]["trastes"]["planeado_prom"] == 60
    assert a["por_titulo"]["trastes"]["real_prom"] == 45
    assert a["por_tipo"]["quehacer"]["hechos"] == 2


# --- el validador -------------------------------------------------------------
def test_validador_rechaza_choque(n):
    n.planear_dia(HOY, [b("a", "10:00", "11:00", "trabajo"), b("c", "12:00", "13:00", "otro")], "ia")
    ida = n.bloques(HOY)[0]["id"]
    p = sec.encolar_propuesta(n, HOY, [{"op": "mover", "id": ida, "inicio": "11:30", "fin": "12:30"}],
                              "prueba", "llm")
    assert p["errores"] and "enciman" in p["errores"][0]


def test_validador_rechaza_mover_ancla(n):
    n.planear_dia(HOY, [b("dentista", "10:00", "11:00", "cita")], "ia")
    ida = n.bloques(HOY)[0]["id"]
    p = sec.encolar_propuesta(n, HOY, [{"op": "mover", "id": ida, "inicio": "12:00", "fin": "13:00"}],
                              "prueba", "llm")
    assert any("ancla" in e for e in p["errores"])


def test_validador_acortar_solo_lo_permitido(n):
    n.planear_dia(HOY, [b("vacantes", "10:00", "11:30", "trabajo")], "ia")
    ida = n.bloques(HOY)[0]["id"]
    de_mas = sec.encolar_propuesta(n, HOY, [{"op": "acortar", "id": ida, "inicio": "10:00", "fin": "10:30"}],
                                   "prueba", "llm")
    assert any("30" in e for e in de_mas["errores"])  # 60 min de recorte > 30 permitidos
    bien = sec.encolar_propuesta(n, HOY, [{"op": "acortar", "id": ida, "inicio": "10:00", "fin": "11:00"}],
                                 "prueba", "llm")
    assert bien["errores"] == []  # −30 min: justo lo confirmado por Ricardo


def test_validador_rechaza_pasarse_de_la_dormida(n):
    n.planear_dia(HOY, [b("proyecto", "20:00", "21:00", "creativo")], "ia")
    ida = n.bloques(HOY)[0]["id"]
    p = sec.encolar_propuesta(n, HOY, [{"op": "mover", "id": ida, "inicio": "23:00", "fin": "23:59"}],
                              "prueba", "llm")
    assert any("dormir" in e for e in p["errores"])


# --- propuestas: nada se aplica solo -------------------------------------------
def test_propuesta_espera_confirmacion_humana(n):
    n.planear_dia(HOY, [b("vacantes", "10:00", "11:30", "trabajo")], "ia")
    ida = n.bloques(HOY)[0]["id"]
    p = sec.encolar_propuesta(n, HOY, [{"op": "acortar", "id": ida, "inicio": "10:00", "fin": "11:00"}],
                              "para que quepa la comida familiar", "llm")
    assert horas(n)["vacantes"][:2] == ("10:00", "11:30")  # intacto: nadie confirmó
    assert [x["id"] for x in sec.propuestas_pendientes(n)] == [p["id"]]
    with pytest.raises(Invalido):
        sec.confirmar_propuesta(n, p["id"], "sistema")  # la máquina no se confirma a sí misma
    sec.confirmar_propuesta(n, p["id"], "panel")
    assert horas(n)["vacantes"][:2] == ("10:00", "11:00")
    assert sec.propuestas_pendientes(n) == []
    notas = [x for x in sec.notas_del_dia(n, HOY) if x["clase"] == "reorganizacion"]
    assert notas and "comida familiar" in notas[0]["porque"]  # el porqué quedó guardado


def test_rechazar_no_aplica(n):
    n.planear_dia(HOY, [b("vacantes", "10:00", "11:30", "trabajo")], "ia")
    ida = n.bloques(HOY)[0]["id"]
    p = sec.encolar_propuesta(n, HOY, [{"op": "saltar", "id": ida}], "no hoy", "llm")
    sec.rechazar_propuesta(n, p["id"], "panel")
    assert horas(n)["vacantes"][2] == "pendiente"


# --- la heurística determinista ---------------------------------------------------
def test_si_aprieta_primero_acorta(n):
    n.planear_dia(HOY, [b("vacantes", "20:30", "22:00", "trabajo"),
                        b("ejercicio", "22:00", "22:45", "ejercicio")], "ia")
    p = sec.proponer_si_aprieta(n, HOY)
    assert p and not any(c["op"] in ("saltar", "mover_manana") for c in p["cambios"])
    sec.confirmar_propuesta(n, p["id"], "panel")
    assert horas(n)["ejercicio"][1] == "22:30"  # cabe antes de dormir, sin saltar nada


def test_recurrente_saltada_muere_y_unica_se_recorre(n):
    n.guardar_plantilla("martes", [b("rutina", "22:00", "23:30", "ejercicio")], "panel")
    n.planear_dia(HOY, [b("vacantes", "18:00", "22:00", "trabajo"),
                        b("rutina", "22:00", "23:30", "ejercicio")], "ia")
    p = sec.proponer_si_aprieta(n, HOY)
    assert any(c["op"] == "saltar" for c in p["cambios"])  # recurrente: muere, no se acumula

    # tarea única con el mismo aprieto: pasa a mañana
    import os
    import tempfile
    n2 = Nucleo(os.path.join(tempfile.mkdtemp(), "y.db"), Reloj())
    n2.planear_dia(HOY, [b("vacantes", "18:00", "22:00", "trabajo"),
                         b("pagar el terreno", "22:00", "23:30", "quehacer")], "ia")
    p2 = sec.proponer_si_aprieta(n2, HOY)
    assert any(c["op"] == "mover_manana" for c in p2["cambios"])


def test_dia_que_cabe_no_propone_nada(n):
    n.planear_dia(HOY, [b("vacantes", "10:00", "11:00", "trabajo")], "ia")
    assert sec.proponer_si_aprieta(n, HOY) is None


# --- la secretaria LLM (con modelo falso) ------------------------------------------
def test_llm_sin_modelo_no_propone(n):
    with pytest.raises(Invalido):
        sec.SecretariaLLM().proponer(n, HOY)


def test_llm_con_modelo_encola_sin_aplicar(n):
    n.planear_dia(HOY, [b("vacantes", "10:00", "11:30", "trabajo")], "ia")
    ida = n.bloques(HOY)[0]["id"]

    def falso(ctx):
        assert ctx["fecha"] == HOY and ctx["reglas"]
        return {"cambios": [{"op": "acortar", "id": ida, "inicio": "10:00", "fin": "11:00"}],
                "porque": "la tarde viene cargada"}

    p = sec.SecretariaLLM(falso).proponer(n, HOY)
    assert p["errores"] == [] and horas(n)["vacantes"][:2] == ("10:00", "11:30")
