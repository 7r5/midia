"""La app de Home Assistant: barra en vivo, botones firmados y respaldo por ntfy. Contra un Home Assistant de mentira."""
import json
import threading
import time
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from websockets.sync.server import serve

from midia.ha import BOTON, HomeAssistant
from midia.nucleo import Nucleo
from midia.servidor import crear
from test_midia import HOY, Reloj, VozFalsa, b


@pytest.fixture
def casa(tmp_path, monkeypatch):
    llego = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            assert self.headers["Authorization"] == "Bearer tok"
            llego.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(200); self.end_headers()
        def log_message(self, *a): pass
    s = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setenv("HA_CELULAR", "mobile_app_ana"); monkeypatch.setenv("HA_CELULAR_2", "mobile_app_luz")
    r = Reloj()
    app = crear(tmp_path, {"panel": "p" * 30, "panel2": "q" * 30}, voz=VozFalsa(tmp_path, "s", "v"), arrancar=False,
                nucleo=Nucleo(str(tmp_path / "x.db"), r), ha=HomeAssistant(f"http://127.0.0.1:{s.server_port}", "tok"))
    yield app, r, llego
    s.shutdown()


def test_barra_en_vivo_y_sus_botones(casa):
    app, r, llego = casa; m = app.motores[1]
    m.n.agregar_bloque(HOY, b("estudio", "09:00", "10:00", "estudio", detalle="Tema uno."), "ia")
    m.n.agregar_bloque(HOY, b("comer", "11:00", "12:00", "comida"), "ia")
    r.a("09:15"); m.en_vivo(); assert not llego  # apagada de fábrica
    m.n.cambiar_ajustes({"en_vivo": True}, "panel"); m.en_vivo(); m.en_vivo()
    assert len(llego) == 1
    ruta, c = llego[0]; d = c["data"]
    assert ruta == "/api/services/notify/mobile_app_ana" and c["title"] == "Estudio" and "Sigue comer a las 11:00" in c["message"]
    assert (d["progress"], d["progress_max"], d["live_update"], d["tag"]) == (900, 3600, True, "midia-ahora")
    assert [x["title"] for x in d["actions"]] == ["Voy", "15 min más", "Saltar"]
    app.boton(d["actions"][0]["action"][len(BOTON):])
    assert m.n.bloques(HOY)[0]["confirmado"] and [x["title"] for x in llego[-1][1]["data"]["actions"]][0] == "Hecho"
    app.boton(llego[-1][1]["data"]["actions"][0]["action"][len(BOTON):])
    assert m.n.bloques(HOY)[0]["estado"] == "hecho" and llego[-1][1]["message"] == "clear_notification"


def test_dice_que_falta(casa):
    m = casa[0].motores[1]; assert m.estado()["falta_ha"] == []
    m.celular.servicio = ""; assert m.estado()["falta_ha"] == ["registrar tu celular en la app de Home Assistant"]
    m.celular.ha.token = ""; assert len(m.estado()["falta_ha"]) == 2


def test_boton_ajeno_o_falso_no_hace_nada(casa):
    app, r, llego = casa
    for m in app.motores.values(): m.n.agregar_bloque(HOY, b("x", "09:00", "10:00", "quehacer"), "ia")
    p = app.motores[2].notif.permiso(1, "hecho")
    for t in ("1/" + p, "3/" + p, "basura", "2/1.hecho.99999999999.aaaa"): app.boton(t)
    assert all(m.n.bloque(1)["estado"] == "pendiente" for m in app.motores.values())
    app.boton("2/" + p); assert app.motores[2].n.bloque(1)["estado"] == "hecho"


def test_en_cita_no_aparece(casa):
    app, r, llego = casa; m = app.motores[1]; m.n.cambiar_ajustes({"en_vivo": True}, "panel")
    m.n.agregar_bloque(HOY, b("entrevista", "09:00", "10:00", "cita"), "panel"); r.a("09:10"); m.en_vivo(); assert not llego


def test_si_ha_falla_va_por_ntfy(casa):
    app, r, llego = casa; m = app.motores[1]; m.notif.url, m.notif.tema = "http://x", "t"; fue = []
    m.notif.enviar = lambda *a: fue.append(a[0]); m.celular.ha.url = "http://127.0.0.1:9"
    m.notificar("hola"); assert fue == ["hola"]


def test_escucha_los_toques():
    oidos, alto = [], threading.Event()

    def ha_falso(ws):
        ws.send(json.dumps({"type": "auth_required"})); assert json.loads(ws.recv())["access_token"] == "tok"
        ws.send(json.dumps({"type": "auth_ok"})); json.loads(ws.recv()); ws.send(json.dumps({"id": 1, "type": "result", "success": True}))
        for a in ("OTRA_COSA", BOTON + "1/abc"): ws.send(json.dumps({"id": 1, "type": "event", "event": {"data": {"action": a}}}))
        alto.wait(5)
    with serve(ha_falso, "127.0.0.1", 0) as s:
        threading.Thread(target=s.serve_forever, daemon=True).start()
        h = HomeAssistant(f"http://127.0.0.1:{s.socket.getsockname()[1]}", "tok")
        threading.Thread(target=h.escuchar, args=(oidos.append, alto), daemon=True).start()
        for _ in range(50):
            if oidos: break
            time.sleep(0.1)
        assert oidos == ["1/abc"] and h.conectado
        alto.set()
