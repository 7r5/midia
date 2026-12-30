"""Agua de la primera persona: registro, deshacer, meta y ritmo 07:00–22:30."""
import pytest
from starlette.testclient import TestClient

from midia.nucleo import Invalido, Nucleo
from midia.servidor import crear
from test_midia import HOY, Reloj, VozFalsa

CLAVES = {"panel": "p" * 30, "muse": "m" * 30, "panel2": "q" * 30, "muse2": "n" * 30}
P1, P2 = ({"Authorization": "Bearer " + k * 30} for k in "pq")


@pytest.fixture
def r():
    return Reloj()


@pytest.fixture
def n(r, tmp_path):
    return Nucleo(str(tmp_path / "x.db"), r)


def test_registrar_suma_y_estado(n, r):
    r.a("14:45")  # mitad de la ventana 07:00–22:30: debería llevar la mitad de la meta
    e = n.registrar_agua(250, "muse")
    assert e["total_ml"] == 250 and e["meta_ml"] == 2600 and e["porcentaje"] == 10
    assert e["esperado_ml"] == 1300 and e["falta_ml"] == 1050 and e["atrasado"] is True
    e = n.registrar_agua(500, "muse")
    assert e["total_ml"] == 750 and len(e["registros"]) == 2
    assert [x["ml"] for x in e["registros"]] == [250, 500]


def test_ritmo_en_los_bordes(n, r):
    r.a("06:30")
    assert n.estado_agua()["esperado_ml"] == 0
    r.a("07:00")
    assert n.estado_agua()["esperado_ml"] == 0
    r.a("22:30")
    e = n.estado_agua()
    assert e["esperado_ml"] == 2600 and e["falta_ml"] == 2600 and e["atrasado"] is True
    r.a("23:15")
    assert n.estado_agua()["esperado_ml"] == 2600


def test_atraso_solo_desde_250(n, r):
    r.a("14:45")
    n.registrar_agua(1100, "muse")          # faltan 200 contra el ritmo: aún no es atraso
    e = n.estado_agua()
    assert e["falta_ml"] == 200 and e["atrasado"] is False
    n.deshacer_agua("muse")
    n.registrar_agua(1050, "muse")          # faltan 250: ya es atraso
    assert n.estado_agua()["atrasado"] is True


def test_deshacer(n):
    n.registrar_agua(250, "muse")
    n.registrar_agua(500, "muse")
    assert n.deshacer_agua("muse")["total_ml"] == 250
    assert n.deshacer_agua("muse")["total_ml"] == 0
    with pytest.raises(Invalido):
        n.deshacer_agua("muse")


def test_validacion(n):
    for malo in (0, -5, 3001, "250", 250.5, True):
        with pytest.raises(Invalido):
            n.registrar_agua(malo, "muse")
    for mala in (0, 249, 10001, "2600"):
        with pytest.raises(Invalido):
            n.fijar_meta_agua(mala, "muse")
    assert n.estado_agua()["total_ml"] == 0 and n.meta_agua() == 2600


def test_meta_configurable(n):
    e = n.fijar_meta_agua(3000, "muse")
    assert e["meta_ml"] == 3000 and n.meta_agua() == 3000


def test_historial_de_dias_pasados(n, r):
    n.registrar_agua(750, "muse")
    r.t = r.t.replace(day=30)               # amanece el día siguiente
    assert n.estado_agua()["total_ml"] == 0
    e = n.estado_agua(HOY)
    assert e["total_ml"] == 750 and e["esperado_ml"] == 2600 and e["fecha"] == HOY
    assert n.estado_agua("2026-12-31")["esperado_ml"] == 0   # un día futuro aún no espera nada
    with pytest.raises(Invalido):
        n.estado_agua("29/12/2026")


@pytest.fixture
def casa(tmp_path, monkeypatch):
    monkeypatch.setenv("NOMBRE", "Ana")
    monkeypatch.setenv("NOMBRE_2", "Luz")
    app = crear(tmp_path, CLAVES, voz=VozFalsa(tmp_path, "s", "v"),
                nucleo=Nucleo(str(tmp_path / "midia.db"), Reloj()), arrancar=False)
    return TestClient(app), app


def test_solo_la_primera_persona(casa):
    c, app = casa
    r = c.post("/api/registrar_agua", headers=P1, json={"ml": 250})
    assert r.status_code == 200 and r.json()["total_ml"] == 250
    for ruta, datos in (("registrar_agua", {"ml": 250}), ("deshacer_agua", {}),
                        ("estado_agua", {}), ("fijar_meta_agua", {"ml": 3000})):
        r = c.post(f"/api/{ruta}", headers=P2, json=datos)
        assert r.status_code == 400 and "primera persona" in r.json()["error"]
    assert app.motores[2].n.estado_agua()["total_ml"] == 0
    assert c.post("/api/estado_agua", headers=P1, json={}).json()["total_ml"] == 250
    assert c.post("/api/deshacer_agua", headers=P1, json={}).json()["total_ml"] == 0
