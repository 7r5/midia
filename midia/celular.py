"""Notificaciones con botones por ntfy, y saber si el celular está en casa."""
import hashlib
import hmac
import json
import socket
import time
import urllib.request

ETIQUETAS = {"voy": "Voy", "hecho": "Hecho", "saltado": "Saltar", "mas15": "15 min más"}


class Notificador:
    def __init__(self, url, tema, token, secreto, persona=1):
        self.persona = persona
        self.url, self.tema, self.token, self.secreto = url.rstrip("/"), tema, token, secreto.encode()

    @property
    def listo(self):
        return bool(self.url and self.tema)

    def _firma(self, texto):
        return hmac.new(self.secreto, b"accion|" + texto.encode(), hashlib.sha256).hexdigest()[:40]

    def enlace(self, base, bloque, accion):
        """Cada botón lleva su propio permiso: sirve para ese bloque y esa acción, por 12 horas."""
        return f"{base}/accion/{self.persona}/{self.permiso(bloque, accion)}"

    def permiso(self, bloque, accion):
        cuerpo = f"{bloque}.{accion}.{int(time.time()) + 12 * 3600}"
        return f"{cuerpo}.{self._firma(cuerpo)}"

    def leer_enlace(self, texto):
        try:
            cuerpo, firma = texto.rsplit(".", 1)
            bloque, accion, vence = cuerpo.split(".")
            if hmac.compare_digest(firma.encode(), self._firma(cuerpo).encode()) and int(vence) > time.time():
                return int(bloque), accion
        except ValueError:
            pass
        return None

    def enviar(self, texto, base, bloque=None, botones=()):
        if not self.listo:
            raise RuntimeError("Faltan las notificaciones del celular (NTFY_URL y NTFY_TEMA)")
        cuerpo = {"topic": self.tema, "title": "Mi Día", "message": texto, "actions": [
            {"action": "http", "label": "No lo hice" if a == "saltado" and "hecho" in botones else ETIQUETAS[a],
             "url": self.enlace(base, bloque, a), "method": "POST", "clear": True} for a in botones[:3]]}
        cab = {"Content-Type": "application/json"}
        if self.token:
            cab["Authorization"] = f"Bearer {self.token}"
        urllib.request.urlopen(urllib.request.Request(
            self.url, json.dumps(cuerpo).encode(), cab, method="POST"), timeout=10).close()


def en_red(ip, espera=9):
    """True si el celular contesta en el Wi-Fi, aunque esté dormido o tenga los puertos cerrados."""
    try:
        socket.create_connection((ip, 9), timeout=2).close()
        return True
    except ConnectionRefusedError:
        return True
    except OSError:
        pass
    time.sleep(espera)  # deja que el kernel vuelva a preguntar quién tiene esa IP
    try:
        with open("/proc/net/arp") as f:
            for linea in f.readlines()[1:]:
                c = linea.split()
                if c[0] == ip:
                    return c[2] == "0x2" and c[3] != "00:00:00:00:00:00"
    except OSError:
        pass
    return False
