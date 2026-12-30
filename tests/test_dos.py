"""Dos personas en casa: horarios separados, una sola voz y el refri con ambos."""
import pytest
from starlette.testclient import TestClient

from midia.nucleo import Invalido, Nucleo
from midia.servidor import crear
from test_midia import HOY, Reloj, VozFalsa, b

CLAVES = {"panel": "p" * 30, "muse": "m" * 30, "panel2": "q" * 30, "muse2": "n" * 30}
YO, OTRA = ({"Authorization": "Bearer " + k * 30} for k in "pq")


@pytest.fixture
def casa(tmp_path, monkeypatch):
    monkeypatch.setenv("NOMBRE", "Ana"); monkeypatch.setenv("NOMBRE_2", "Luz")
    r = Reloj()
    app = crear(tmp_path, CLAVES, voz=VozFalsa(tmp_path, "s", "v"), nucleo=Nucleo(str(tmp_path / "midia.db"), r), arrancar=False)
    app.motores[1].n.cambiar_ajustes({"modo": "real"}, "panel")
    for m in app.motores.values():
        m.oido, m.noti = [], []
        m.hablar = lambda t, l="", forzar=False, m=m: m.oido.append(t) or "x"
        m.notificar = lambda t, bl=None, bo=(), m=m: m.noti.append(t)
    return TestClient(app), app, r


def test_cada_quien_ve_solo_lo_suyo(casa):
    c, app, r = casa
    c.post("/api/agregar_bloque", headers=YO, json={"fecha": HOY, "bloque": b("entrevista", "10:00", "11:00", "cita")})
    c.post("/api/agregar_bloque", headers=OTRA, json={"fecha": HOY, "bloque": b("doctora", "10:00", "11:00", "cita")})
    for h, t, nombre in ((YO, "entrevista", "Ana"), (OTRA, "doctora", "Luz")):
        assert [x["titulo"] for x in c.post("/api/ver_dia", headers=h).json()["bloques"]] == [t]
        assert c.post("/api/estado", headers=h).json()["persona"] == nombre
        assert all(t in x["texto"] or x["que"] == "ajustes" for x in c.post("/api/historial", headers=h).json()["historial"])
    c.post("/api/deshacer", headers=OTRA)
    assert app.motores[1].n.bloques(HOY) and not app.motores[2].n.bloques(HOY)


def test_la_segunda_no_cambia_los_aparatos(casa):
    c, app, r = casa
    assert c.post("/api/cambiar_ajustes", headers=OTRA, json={"cambios": {"modo": "sombra"}}).status_code == 400
    assert c.post("/api/conectar_refri", headers=OTRA).status_code == 400
    assert c.post("/api/cambiar_ajustes", headers=OTRA, json={"cambios": {"silencio_desde": "21:00"}}).status_code == 200
    assert app.motores[1].n.ajustes()["silencio_desde"] == "22:30" and app.motores[2].n.ajustes()["modo"] == "real"


def test_avisos_con_nombre_y_sin_interrumpir_a_la_otra(casa):
    c, app, r = casa
    uno, dos = app.motores[1], app.motores[2]
    dos.n.agregar_bloque(HOY, b("trastes", "09:00", "09:30", "quehacer"), "ia")
    r.a("09:00"); dos.tick(); assert dos.oido == ["Luz, es hora de trastes."]
    uno.n.agregar_bloque(HOY, b("entrevista", "10:00", "11:00", "cita"), "panel")
    dos.n.agregar_bloque(HOY, b("barrer", "10:30", "11:00", "quehacer"), "ia")
    r.a("10:30"); dos.tick()
    assert dos.oido == ["Luz, es hora de trastes."] and dos.noti[-1] == "Es hora de barrer."
    with pytest.raises(Invalido): dos.permiso_para_hablar()


def test_refri_ve_a_las_dos(casa):
    c, app, r = casa
    cod = c.post("/api/conectar_refri", headers=YO, json={}).json()["codigo"]
    c.post("/casa/conectar", json={"codigo": cod})
    for i, t in ((1, "basura"), (2, "barrer")):
        app.motores[i].n.agregar_bloque(HOY, b(t, "12:00", "12:30", "quehacer"), "ia")
        app.motores[i].n.agregar_bloque(HOY, b("privado", "13:00", "13:30", "trabajo"), "ia")
    p = c.get("/casa").json()["personas"]
    assert [(x["nombre"], [y["titulo"] for y in x["bloques"]]) for x in p] == [("Ana", ["basura", "privado"]), ("Luz", ["barrer", "privado"])]
    assert c.post("/casa", json={"persona": 2, "id": p[1]["bloques"][0]["id"], "estado": "hecho"}).status_code == 200
    assert app.motores[2].n.bloques(HOY)[0]["estado"] == "hecho" and app.motores[1].n.bloques(HOY)[0]["estado"] == "pendiente"
    app.motores[1].n.agregar_bloque("2026-12-30", b("riego", "12:00", "12:30", "quehacer"), "ia")
    assert c.get("/casa?dia=1").json()["personas"][0]["bloques"][0]["titulo"] == "riego" and not c.get("/casa?dia=-1").json()["personas"][0]["bloques"]
    assert c.post("/casa", json={"persona": 3, "id": 1, "estado": "hecho"}).status_code == 400


def test_la_prueba_trae_botones_y_contesta(casa):
    c, app, r = casa
    dos = app.motores[2]; vio = []
    dos.notificar = lambda t, bl=None, bo=(): vio.append((bl, tuple(bo)))
    c.post("/api/probar_celular", headers=OTRA)
    assert vio == [(0, ("voy", "mas15", "saltado"))]
    assert c.post(dos.notif.enlace("", 0, "voy")).status_code == 200 and len(vio) == 2


def test_iconos(casa):
    c, app, r = casa
    for cual in ("1", "2", "casa"):
        for i in c.get("/manifiesto/" + cual).json()["icons"]:
            assert c.get(i["src"]).headers["content-type"] == "image/png"
    assert c.get("/iconos/..%2fservidor.py").status_code == 404 and c.get("/manifiesto/3").status_code == 404


def test_boton_del_celular_de_una_no_sirve_en_la_otra(casa):
    c, app, r = casa
    for m in app.motores.values(): m.n.agregar_bloque(HOY, b("x", "12:00", "12:30", "quehacer"), "ia")
    u = app.motores[2].notif.enlace("", 1, "hecho")
    assert c.post(u.replace("/2/", "/1/")).status_code == 403 and c.post(u).status_code == 200
    assert app.motores[1].n.bloque(1)["estado"] == "pendiente" and app.motores[2].n.bloque(1)["estado"] == "hecho"
