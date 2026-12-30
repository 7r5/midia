from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from starlette.testclient import TestClient

from midia import calendario, motor as modulo_motor
from midia.celular import Notificador
from midia.motor import Motor
from midia.nucleo import Invalido, Nucleo
from midia.servidor import crear
from midia.voz import FONDO, Voz, esta_libre

HOY, MAN = "2026-12-29", "2026-12-30"


class Reloj:
    def __init__(self): self.t = datetime(2026, 12, 29, 8, 0)
    def __call__(self): return self.t
    def a(self, hhmm): self.t = datetime.fromisoformat(f"{HOY}T{hhmm}:00")


class VozFalsa(Voz):
    def _sintetizar(self, texto, w):
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b"\0\0" * 80)


@pytest.fixture
def r(): return Reloj()


@pytest.fixture
def n(r, tmp_path):
    n = Nucleo(str(tmp_path / "x.db"), r)
    n.cambiar_ajustes({"modo": "real"}, "panel")
    return n


@pytest.fixture
def m(n, tmp_path):
    m = Motor(n, VozFalsa(tmp_path, "s", "v"), Notificador("http://x", "t", "", "s"), 8787, nombre="Ana")
    m.voz_, m.noti = [], []
    m.hablar = lambda t, lugar="", forzar=False: m.voz_.append(t) or "Nest"
    m.notificar = lambda t, bloque=None, botones=(): m.noti.append((t, tuple(botones)))
    return m


def b(t, i, f, tipo="otro", **k): return {"titulo": t, "inicio": i, "fin": f, "tipo": tipo, **k}


def corre(r, m, desde, hasta):
    r.a(desde)
    fin = datetime.fromisoformat(f"{HOY}T{hasta}:00")
    while r.t < fin:
        m.tick(); r.t += timedelta(seconds=5)


def horas(n, dia=HOY): return {x["titulo"]: (x["inicio"][11:], x["fin"][11:], x["estado"]) for x in n.bloques(dia)}


# --- avisos ---
def test_confirmado_dice_cada_cosa_una_vez(r, n, m):
    n.planear_dia(HOY, [b("ejercicio", "10:00", "10:30", "ejercicio", pasos=[{"minuto": 10, "texto": "Sentadillas"}])], "ia")
    corre(r, m, "09:59", "10:02")
    n.marcar_bloque(n.bloques(HOY)[0]["id"], "voy", "panel")
    corre(r, m, "10:02", "10:33")
    assert m.voz_ == ["Es hora de ejercicio.", "Sentadillas", "Quedan 5 minutos de ejercicio."]
    assert m.noti == [("Terminó ejercicio. ¿Lo hiciste?", ("hecho", "saltado"))]
    assert horas(n)["ejercicio"][2] == "pasado"


def test_sin_respuesta_repite_una_vez_notifica_y_recorre(r, n, m):
    n.planear_dia(HOY, [b("trastes", "10:00", "10:30", "quehacer")], "ia")
    corre(r, m, "09:59", "10:33")
    assert m.voz_ == ["Es hora de trastes.", "Te recuerdo: trastes."]
    assert m.noti == [("Sigue pendiente: trastes", ("voy", "mas15", "saltado"))]
    assert horas(n)["trastes"][2] == "pendiente" and horas(n)["trastes"][0] > "10:30"


def test_no_se_recorre_para_siempre(r, n, m):
    n.planear_dia(HOY, [b("trastes", "10:00", "10:30", "quehacer")], "ia")
    corre(r, m, "09:59", "13:00")
    assert horas(n)["trastes"][2] == "saltado" and not n.bloques(MAN)


def test_fuera_de_casa_un_solo_aviso_al_celular(r, n, m):
    n.planear_dia(HOY, [b("estudio", "10:00", "11:00", "estudio")], "ia")
    m.en_casa = False
    corre(r, m, "09:59", "10:30")
    assert m.voz_ == [] and len(m.noti) == 1


def test_si_no_hay_voz_va_al_celular(r, n, m):
    def mudo(*a, **k): raise RuntimeError("en uso")
    m.hablar = mudo
    n.planear_dia(HOY, [b("trastes", "10:00", "10:30", "quehacer")], "ia")
    corre(r, m, "09:59", "10:20")
    assert [t for t, _ in m.noti] == ["Es hora de trastes."]


def test_falla_todo_y_queda_registrado(r, n, m):
    def mal(*a, **k): raise RuntimeError("sin red")
    m.hablar = m.notificar = mal
    n.planear_dia(HOY, [b("x", "10:00", "10:30")], "ia")
    corre(r, m, "09:59", "10:32")
    assert any(h["que"] == "FALLÓ" for h in n.historial(50))


def test_regreso_a_casa(r, n, m, monkeypatch):
    t = [0]; monkeypatch.setattr(modulo_motor.time, "monotonic", lambda: t[0])
    m._visto = 0; m.presencia(False); assert m.en_casa
    t[0] = 601; m.presencia(False); assert not m.en_casa
    n.planear_dia(HOY, [b("trastes", "10:00", "10:10", "quehacer")], "ia")
    corre(r, m, "09:59", "10:13"); m.presencia(True)
    assert m.en_casa and m.voz_[-1].startswith("Hola Ana. Mientras")


def test_silencios(r, n, m):
    n.guardar_eventos(0, [{"uid": "1", "inicio": f"{HOY}T13:00", "fin": f"{HOY}T14:00", "titulo": "Entrevista X", "todo_el_dia": 0}])
    n.agregar_bloque(HOY, b("cita", "16:00", "17:00", "cita"), "panel")
    for hora, dice in (("13:30", "en una cita"), ("14:00", None), ("16:30", "en una cita"), ("23:30", "horas de dormir"), ("05:00", "horas de dormir")):
        r.a(hora); assert n.callado() == dice
    r.a("12:50"); m.tick(); r.a("15:50"); m.tick()
    assert m.voz_ == ["En 10 minutos tienes Entrevista X.", "En 10 minutos: cita."]


def test_sombra_solo_anota_y_no_mueve(r, n, m):
    n.cambiar_ajustes({"modo": "sombra"}, "panel")
    n.planear_dia(HOY, [b("trastes", "10:00", "10:30", "quehacer", lugar="abajo")], "ia")
    corre(r, m, "09:59", "10:33")
    assert m.voz_ == m.noti == [] and horas(n)["trastes"] == ("10:00", "10:30", "pasado")
    assert sum("SOMBRA, habría hablado abajo" in h["que"] for h in n.historial(50)) == 2


def test_tras_un_reinicio_recupera_el_inicio(r, n, m):
    n.planear_dia(HOY, [b("estudio", "10:00", "11:00", "estudio", detalle="Tema uno.")], "ia")
    n.agregar_bloque(HOY, b("dentista", "12:00", "13:00", "cita"), "panel")
    corre(r, m, "10:10", "10:14")
    assert m.voz_ == ["Desde las 10:00 toca estudio. Tema uno."] and m.noti == []
    r.a("11:55"); m.tick(); assert m.voz_[-1] == "En 5 minutos: dentista."
    r.a("10:45"); n.planear_dia(HOY, [], "ia")


def test_aviso_muy_viejo_no_se_dice(r, n, m):
    n.planear_dia(HOY, [b("estudio", "10:00", "12:00", "estudio")], "ia")
    r.a("10:40"); m.tick(); assert m.voz_ == []


def test_cada_notificacion_lleva_sus_botones(r, n, m):
    def mudo(*a, **k): raise RuntimeError("no")
    m.hablar = mudo
    n.planear_dia(HOY, [b("a", "09:00", "10:00"), b("trastes", "10:00", "10:30", "quehacer")], "ia")
    n.guardar_eventos(0, [{"uid": "1", "inicio": f"{HOY}T10:10", "fin": f"{HOY}T10:12", "titulo": "Junta", "todo_el_dia": 0}])
    r.a("10:00"); m.tick()
    assert sorted(m.noti) == [("En 10 minutos tienes Junta.", ()), ("Es hora de trastes.", ("voy", "mas15", "saltado"))]


def test_voy_tarde_recorre_los_pasos(r, n):
    n.planear_dia(HOY, [b("ejercicio", "10:00", "10:30", "ejercicio", pasos=[{"minuto": 0, "texto": "x"}, {"minuto": 25, "texto": "y"}])], "ia")
    r.a("10:06"); n.marcar_bloque(n.bloques(HOY)[0]["id"], "voy", "panel")
    assert n.bloques(HOY)[0]["pasos"] == [{"minuto": 6, "texto": "x"}]


def test_la_ia_no_habla_cuando_no_debe(r, n, m):
    m.permiso_para_hablar()
    r.a("23:30")
    with pytest.raises(Invalido): m.permiso_para_hablar()
    r.a("10:00"); m.en_casa = False
    with pytest.raises(Invalido): m.permiso_para_hablar()


def test_evento_nuevo_quita_lo_que_estorba(r, n):
    n.planear_dia(HOY, [b("estudio", "10:00", "11:00", "estudio"), b("video", "11:00", "12:00", "creativo"), b("comer", "12:00", "13:00", "comida")], "ia")
    n.agregar_bloque(HOY, b("mio", "13:00", "14:00"), "panel")
    n.guardar_eventos(0, [{"uid": "1", "inicio": f"{HOY}T10:30", "fin": f"{HOY}T12:30", "titulo": "Banco", "todo_el_dia": 0},
                          {"uid": "2", "inicio": f"{HOY}T13:30", "fin": f"{HOY}T13:40", "titulo": "X", "todo_el_dia": 0}])
    assert len(n.acomodar_eventos()) == 3 and n.acomodar_eventos() == []
    h = horas(n)
    assert h["video"][2] == "saltado" and h["mio"] == ("13:00", "14:00", "pendiente")
    assert h["estudio"][0] >= "14:00" and h["comer"][0] >= "14:00"


def test_respaldo(n, tmp_path):
    n.agregar_bloque(HOY, b("x", "13:00", "14:00"), "panel"); n.respaldar(tmp_path / "r")
    assert Nucleo(str(next((tmp_path / "r").glob("*.db")))).bloques(HOY)[0]["titulo"] == "x"


def test_problemas(r, n, m):
    assert m.problemas() == []
    m.calendarios = [{"calendario": 1, "ultima_lectura": f"{HOY}T01:00", "error": "URLError"}]; m._seguidas = 2
    assert len(m.problemas()) == 2


# --- acomodar ---
def test_mas_tiempo_usa_huecos_y_recorta_lo_creativo(r, n):
    n.planear_dia(HOY, [b("a", "09:00", "10:00", "trabajo"), b("video", "10:00", "11:00", "creativo"),
                        b("comer", "11:00", "12:00", "comida")], "ia")
    r.a("09:50"); n.marcar_bloque(n.bloques(HOY)[0]["id"], "voy", "panel"); n.mas_tiempo(15, "panel")
    assert horas(n) == {"a": ("09:00", "10:15", "pendiente"), "video": ("10:15", "11:00", "pendiente"), "comer": ("11:00", "12:00", "pendiente")}
    n.mas_tiempo(30, "panel")
    assert horas(n)["video"][2] == "saltado"


def test_mas_tiempo_no_choca_con_cita(r, n):
    n.agregar_bloque(HOY, b("entrevista", "10:00", "11:00", "cita"), "panel")
    n.agregar_bloque(HOY, b("a", "09:00", "10:00", "trabajo"), "ia")
    antes = horas(n); r.a("09:30")
    with pytest.raises(Invalido): n.mas_tiempo(15, "panel")
    assert horas(n) == antes


def test_empujado_brinca_la_cita(r, n):
    n.agregar_bloque(HOY, b("entrevista", "11:00", "12:00", "cita"), "panel")
    n.planear_dia(HOY, [b("a", "09:00", "09:50", "trabajo"), b("barrer", "10:00", "11:00", "quehacer")], "ia")
    r.a("09:40"); n.marcar_bloque([x for x in n.bloques(HOY) if x["titulo"] == "a"][0]["id"], "voy", "panel")
    n.mas_tiempo(30, "panel")
    assert horas(n)["barrer"][:2] == ("12:00", "13:00") and horas(n)["entrevista"][:2] == ("11:00", "12:00")


def test_ejercicio_tarde_pasa_a_manana(r, n):
    n.planear_dia(HOY, [b("ejercicio", "19:50", "20:50", "ejercicio")], "ia")
    n.planear_dia(MAN, [b("cena", "19:30", "20:00", "comida")], "ia")
    r.a("20:52"); n.cerrar_vencidos()
    assert not n.bloques(HOY) and horas(n, MAN)["ejercicio"][:2] == ("20:00", "21:00")


def test_estudio_solo_hoy_y_con_tope(r, n):
    n.cambiar_ajustes({"trabajo_max_min": 120}, "panel")
    n.planear_dia(HOY, [b("estudio", "09:00", "10:00", "estudio"), b("vacantes", "12:00", "13:00", "trabajo")], "ia")
    r.a("10:02"); n.cerrar_vencidos(); assert horas(n)["estudio"][0] == "10:07"
    with pytest.raises(Invalido): n.agregar_bloque(HOY, b("mas", "15:00", "16:00", "trabajo"), "ia")
    n.agregar_bloque(HOY, b("mas", "15:00", "16:00", "trabajo"), "panel")


def test_hoy_no_puedo_y_deshacer(r, n):
    n.agregar_bloque(HOY, b("entrevista", "13:00", "14:00", "cita"), "panel")
    n.planear_dia(HOY, [b("trastes", "09:00", "09:30", "quehacer"), b("video", "10:00", "11:00", "creativo"),
                        b("pastilla", "11:00", "11:05", indispensable=True)], "ia")
    antes = horas(n); n.hoy_no_puedo("panel"); h = horas(n)
    assert "trastes" not in h and h["video"][2] == "saltado" and h["entrevista"][2] == h["pastilla"][2] == "pendiente"
    assert "trastes" in horas(n, MAN)
    n.deshacer("panel"); assert horas(n) == antes and not n.bloques(MAN)


# --- permisos ---
def test_la_ia_no_toca_citas_ni_lo_del_usuario(r, n):
    c = n.agregar_bloque(HOY, b("entrevista", "13:00", "14:00", "cita"), "ia")["id"]
    p = n.agregar_bloque(HOY, b("dentista", "15:00", "16:00"), "panel")["id"]
    for id in (c, p):
        for f in (lambda: n.borrar_bloque(id, "ia"), lambda: n.cambiar_bloque(id, {"inicio": "12:00"}, "ia"),
                  lambda: n.marcar_bloque(id, "saltado", "ia")):
            with pytest.raises(Invalido): f()
    n.planear_dia(HOY, [], "ia"); assert len(n.bloques(HOY)) == 2
    with pytest.raises(Invalido): n.planear_dia("mal", [], "ia")


def test_deshacer_ajeno(r, n):
    n.agregar_bloque(HOY, b("x", "13:00", "14:00"), "panel")
    with pytest.raises(Invalido): n.deshacer("ia")


def test_encimados_no_guardan_nada(n):
    n.planear_dia(HOY, [b("a", "09:00", "10:00")], "ia")
    with pytest.raises(Invalido): n.planear_dia(HOY, [b("x", "11:00", "12:00"), b("y", "11:30", "13:00")], "ia")
    assert list(horas(n)) == ["a"]


def test_plantilla_respeta_lo_recorrido(r, n, m):
    n.guardar_plantilla("martes", [b("leer", "12:00", "13:00"), b("barrer", "15:00", "16:00", "quehacer")], "ia")
    n.agregar_bloque(HOY, b("dentista", "12:30", "13:30", "cita"), "panel")
    m.tick(); assert set(horas(n)) == {"dentista", "barrer"}


def test_calendario_repetido_y_zona(n):
    ics = b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:x\r\nBEGIN:VEVENT\r\nUID:1\r\nSUMMARY:Dentista\r\nDTSTART:20261228T150000Z\r\nDTEND:20261228T160000Z\r\nRRULE:FREQ=DAILY;COUNT=3\r\nEND:VEVENT\r\nBEGIN:VEVENT\r\nUID:2\r\nSUMMARY:Cumple\r\nDTSTART;VALUE=DATE:20261229\r\nDTEND;VALUE=DATE:20261230\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    tz = ZoneInfo("America/Mexico_City")
    n.guardar_eventos(0, calendario.leer(ics, datetime(2026, 12, 28, tzinfo=tz), 5, tz))
    assert [(e["titulo"], e["inicio"][11:]) for e in n.eventos(HOY)] == [("Cumple", "00:00"), ("Dentista", "09:00")]


def test_tele_libre():
    e = {"en_espera": False, "entrada_activa": True, "app_id": None}
    assert esta_libre(e) and esta_libre({**e, "app_id": FONDO})
    for c in ({"en_espera": True}, {"entrada_activa": False}, {"entrada_activa": None}, {"app_id": "YouTube"}):
        assert not esta_libre({**e, **c})


# --- web ---
@pytest.fixture
def web(n, tmp_path):
    app = crear(tmp_path, {"panel": "p" * 30, "muse": "m" * 30}, voz=VozFalsa(tmp_path, "s", "v"), nucleo=n, arrancar=False)
    return TestClient(app), app


def test_claves(web):
    c, app = web
    P, M = ({"Authorization": "Bearer " + k * 30} for k in "pm")
    assert c.post("/api/estado").status_code == 401 and c.post("/api/estado", headers=M).status_code == 401
    assert c.post("/api/estado", headers=P).status_code == 200
    assert c.post("/mcp/" + "m" * 30, json={}).status_code == 401 and c.post("/mcp/mala", json={}).status_code == 401
    assert c.get("/casa").status_code == 401 and c.get("/api-altavoz").status_code == 401
    assert c.get("/audio/..%2fx.db").status_code == 404
    assert c.post("/api/cambiar_ajustes", json={"cambios": {"celular_ip": "8.8.8.8"}}, headers=P).status_code == 400


def test_refri_ve_todo(web, n):
    c, app = web
    t = n.agregar_bloque(HOY, b("trastes", "09:00", "10:00", "quehacer"), "ia")["id"]
    s = n.agregar_bloque(HOY, b("entrevista", "11:00", "12:00", "cita"), "panel")["id"]
    cod = c.post("/api/conectar_refri", headers={"Authorization": "Bearer " + "p" * 30}, json={}).json()["codigo"]
    assert c.post("/casa/conectar", json={"codigo": "x"}).status_code == 401
    assert c.post("/casa/conectar", json={"codigo": cod}).status_code == 200
    assert [x["titulo"] for x in c.get("/casa").json()["personas"][0]["bloques"]] == ["trastes", "entrevista"]
    assert c.post("/casa", json={"persona": 1, "id": s, "estado": "hecho"}).json()["personas"][0]["bloques"][1]["estado"] == "hecho"
    assert c.post("/casa", json={"persona": 1, "id": t, "estado": "hecho"}).json()["personas"][0]["bloques"][0]["estado"] == "hecho"
    assert c.post("/api/estado").status_code == 401


def test_codigo_de_refri_se_agota(web):
    c, app = web
    cod = c.post("/api/conectar_refri", headers={"Authorization": "Bearer " + "p" * 30}, json={}).json()["codigo"]
    for _ in range(5): c.post("/casa/conectar", json={"codigo": "no"})
    assert c.post("/casa/conectar", json={"codigo": cod}).status_code == 401


def test_botones_del_celular(web, n):
    c, app = web
    id = n.agregar_bloque(HOY, b("trastes", "09:00", "10:00", "quehacer"), "ia")["id"]
    u = app.motor.notif.enlace("", id, "hecho")
    assert c.post(u.replace(".hecho.", ".saltado.")).status_code == 403 and n.bloque(id)["estado"] == "pendiente"
    assert c.post(u).status_code == 200 and n.bloque(id)["estado"] == "hecho"


def test_evento_es_marcador_y_ver_casa_lleva_tipo(n):
    from midia.nucleo import PIDE_RESPUESTA
    e = n.agregar_bloque(HOY, b("cierre del día", "22:30", "22:45", "evento"), "panel")
    t = n.agregar_bloque(HOY, b("lavar trastes", "21:00", "21:15", "quehacer"), "panel")
    assert e["tipo"] == "evento" and "evento" not in PIDE_RESPUESTA
    casa = {b["id"]: b for b in n.ver_casa()["bloques"]}
    assert casa[e["id"]]["tipo"] == "evento" and casa[t["id"]]["tipo"] == "quehacer"
