"""Home Assistant: manda notificaciones a su app (con barra de progreso) y escucha los botones que toques."""
import json
import logging
import re
import threading
import time
import urllib.request

log = logging.getLogger("midia.ha")
BOTON = "MIDIA_"
ETIQUETAS = {"voy": "Voy", "hecho": "Hecho", "saltado": "Saltar", "mas15": "15 min más"}


class HomeAssistant:
    def __init__(self, url, token):
        self.url, self.token = url.strip().rstrip("/"), token.strip()
        self.conectado, self.desde = False, time.monotonic()
        if self.url and not self.url.startswith(("http://", "https://")):
            raise SystemExit("HA_URL debe empezar con http:// o https://")

    @property
    def listo(self):
        return bool(self.url and self.token)

    def notificar(self, servicio, mensaje, titulo="Mi Día", **datos):
        if not re.fullmatch(r"mobile_app_[a-z0-9_]+", servicio):
            raise RuntimeError("HA_CELULAR debe ser como mobile_app_mi_telefono")
        cuerpo = json.dumps({"title": titulo, "message": mensaje, "data": datos}).encode()
        urllib.request.urlopen(urllib.request.Request(
            f"{self.url}/api/services/notify/{servicio}", cuerpo,
            {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}, method="POST"), timeout=10).close()

    def escuchar(self, al_tocar, alto):
        """Se queda conectado y llama al_tocar(texto) con cada botón nuestro. Si se cae, vuelve a intentar."""
        from websockets.sync.client import connect
        espera = 5
        while not alto.is_set():
            try:
                with connect(re.sub(r"^http", "ws", self.url) + "/api/websocket", open_timeout=10, max_size=2**20) as ws:
                    json.loads(ws.recv(timeout=10))
                    ws.send(json.dumps({"type": "auth", "access_token": self.token}))
                    if json.loads(ws.recv(timeout=10)).get("type") != "auth_ok":
                        raise RuntimeError("Home Assistant no aceptó el token")
                    ws.send(json.dumps({"id": 1, "type": "subscribe_events",
                                        "event_type": "mobile_app_notification_action"}))
                    r = json.loads(ws.recv(timeout=10))
                    if not r.get("success"):
                        raise RuntimeError("el token no puede escuchar eventos; tiene que ser de un administrador")
                    self.conectado, espera = True, 5
                    log.info("Home Assistant: escuchando los botones de las notificaciones")
                    silencios = 0
                    while not alto.is_set():
                        try:
                            m = json.loads(ws.recv(timeout=30))
                            silencios = 0
                        except TimeoutError:
                            silencios += 1
                            if silencios >= 2:
                                # Un minuto sin mensajes: comprobar que la conexión sigue viva.
                                # Sin esto, una conexión muerta en silencio (el servidor la soltó
                                # sin cerrar el socket) dejaba los botones sordos para siempre y
                                # «conectado» seguía diciendo que sí. Si el ping no contesta,
                                # la excepción sale y el bucle de fuera reconecta.
                                silencios = 0
                                if not ws.ping().wait(timeout=10):
                                    raise ConnectionError("Home Assistant no contestó el ping")
                            continue
                        a = str(((m.get("event") or {}).get("data") or {}).get("action", ""))
                        if a.startswith(BOTON):
                            texto = a[len(BOTON):]
                            log.info("Home Assistant: botón %s", texto.rsplit(".", 2)[0])  # sin la firma
                            threading.Thread(target=al_tocar, args=(texto,), daemon=True).start()
            except Exception as e:
                log.warning("Home Assistant: %s: %s", type(e).__name__, e)
            if self.conectado:
                self.conectado, self.desde = False, time.monotonic()
            alto.wait(espera)
            espera = min(espera * 2, 300)


class Celular:
    """El teléfono de una persona en la app de Home Assistant."""
    TAG = "midia-ahora"

    def __init__(self, ha, servicio, notif, persona):
        self.ha, self.servicio, self.notif, self.persona = ha, servicio.strip(), notif, persona
        self._ultimo, self._cuando = None, 0.0

    @property
    def listo(self):
        return self.ha.listo and bool(self.servicio)

    def _botones(self, bloque, acciones):
        return [{"action": f"{BOTON}{self.persona}/{self.notif.permiso(bloque, a)}",
                 "title": "No lo hice" if a == "saltado" and "hecho" in acciones and len(acciones) == 2 else ETIQUETAS[a]}
                for a in acciones[:3]]

    def avisar(self, texto, bloque=None, acciones=()):
        self.ha.notificar(self.servicio, texto, tag=f"midia-{bloque or 'aviso'}", ttl=0, priority="high",
                          actions=self._botones(bloque, acciones) if acciones else [])

    def en_vivo(self, b, ahora, tz, sigue=None):
        """Enseña el bloque en curso. La cuenta regresiva la lleva el teléfono; la barra se manda cada 5 minutos."""
        from datetime import datetime
        if not b:
            if self._ultimo:
                self.ha.notificar(self.servicio, "clear_notification", tag=self.TAG)
                self._ultimo = None
            return
        firma = (b["id"], b["inicio"], b["fin"], b["titulo"], b["confirmado"], sigue)
        if firma == self._ultimo and time.monotonic() - self._cuando < 300:
            return
        ini, fin = (datetime.strptime(b[k], "%Y-%m-%dT%H:%M") for k in ("inicio", "fin"))
        pide = b["tipo"] in ("trabajo", "estudio", "ejercicio", "quehacer") and not b["confirmado"]
        texto = " ".join(filter(None, (b["detalle"], f"Sigue {sigue}." if sigue else "")))
        self.ha.notificar(
            self.servicio, texto or f"Hasta las {b['fin'][11:]}", b["titulo"][:1].upper() + b["titulo"][1:], tag=self.TAG, live_update=True,
            alert_once=True, sticky=True, channel="Mi Día en vivo", importance="low",
            progress=max(0, int((ahora - ini).total_seconds())), progress_max=int((fin - ini).total_seconds()),
            chronometer=True, when=int(fin.replace(tzinfo=tz).timestamp()), notification_icon="mdi:weather-sunset-up",
            actions=self._botones(b["id"], ("voy" if pide else "hecho", "mas15", "saltado")))
        self._ultimo, self._cuando = firma, time.monotonic()
