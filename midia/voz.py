"""Texto a audio con Piper (sin nube) y salida por Google Cast o por el panel web."""
import hashlib
import hmac
import logging
import os
import socket
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

log = logging.getLogger("midia.voz")


class Voz:
    def __init__(self, datos: Path, secreto: str, modelo: str):
        self.audios, self.voces = datos / "audios", datos / "voces"
        self.audios.mkdir(parents=True, exist_ok=True)
        self.voces.mkdir(parents=True, exist_ok=True)
        self.secreto, self.modelo = secreto.encode(), modelo
        self._voz, self._lock = None, threading.Lock()
        self.incluidas = Path(os.environ.get("VOCES_INCLUIDAS") or "/voces")  # vienen dentro de la imagen de Docker

    def preparar(self):
        with self._lock:
            self._cargar()

    def _cargar(self):
        if self._voz is None:
            from piper_tts import PiperVoice
            onnx = self.incluidas / f"{self.modelo}.onnx"
            if not onnx.exists():
                onnx = self.voces / f"{self.modelo}.onnx"
            if not (onnx.exists() and Path(f"{onnx}.json").exists()):
                log.info("Descargando la voz %s (solo la primera vez)", self.modelo)
                tmp = self.voces / "tmp"
                tmp.mkdir(exist_ok=True)
                subprocess.run([sys.executable, "-m", "piper_tts.download_voices", self.modelo,
                                "--download-dir", str(tmp)], check=True, timeout=900)
                os.replace(tmp / f"{self.modelo}.onnx.json", f"{onnx}.json")
                os.replace(tmp / f"{self.modelo}.onnx", onnx)
            self._voz = PiperVoice.load(onnx)
        return self._voz

    def audio(self, texto):
        """Devuelve el nombre del wav. El nombre lleva firma para que nadie lo adivine."""
        firma = hmac.new(self.secreto, f"{self.modelo}|{texto}".encode(), hashlib.sha256).hexdigest()[:40]
        ruta = self.audios / f"{firma}.wav"
        with self._lock:
            if not ruta.exists():
                tmp = ruta.with_suffix(".tmp")
                with wave.open(str(tmp), "wb") as w:
                    self._sintetizar(texto, w)
                os.replace(tmp, ruta)
            ruta.touch()
            for viejo in self.audios.glob("*.wav"):
                if time.time() - viejo.stat().st_mtime > 7 * 86400:
                    viejo.unlink(missing_ok=True)
        return ruta.name

    def _sintetizar(self, texto, w):
        self._cargar().synthesize_wav(texto, w)

    def duracion(self, nombre):
        with wave.open(str(self.audios / nombre)) as w:
            return w.getnframes() / w.getframerate()


class SalidaNavegador:
    """El panel abierto pregunta qué hay de nuevo y lo reproduce."""
    def __init__(self):
        self.cola, self.n, self.visto = [], 0, 0.0

    def nuevos(self, desde):
        self.visto = time.monotonic()
        return {"ultimo": self.n, "audios": [a for a in self.cola if a["n"] > desde]}

    def reproducir(self, nombre):
        if not self.visto or time.monotonic() - self.visto > 15:
            raise RuntimeError("No hay ningún panel abierto con el sonido activado")
        self.n += 1
        self.cola = [*self.cola[-19:], {"n": self.n, "audio": nombre}]


def ip_local(destino):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect((destino, 9))
        return s.getsockname()[0]


class Ocupada(RuntimeError):
    """La tele está apagada o alguien la está viendo."""


FONDO = "E8C28D3C"  # app de reposo de Google Cast


def _estado(cast):
    e = cast.status
    return {"en_espera": e.is_stand_by, "entrada_activa": e.is_active_input, "app": e.display_name,
            "app_id": e.app_id, "volumen": e.volume_level}


def _conectar(ip):
    import pychromecast
    cast = pychromecast.get_chromecast_from_host((ip, 8009, None, None, None), tries=1, timeout=8)
    cast.wait(timeout=10)
    if cast.status is None:
        cast.disconnect(timeout=2)
        raise RuntimeError("no contestó")
    return cast


def estado_bocina(ip):
    cast = _conectar(ip)
    try:
        return _estado(cast)
    finally:
        cast.disconnect(timeout=5)


def esta_libre(e):
    """Prendida, mostrando Google Cast y sin nada puesto. Si la tele no informa, se toma como ocupada."""
    return e["en_espera"] is False and e["entrada_activa"] is True and e["app_id"] in (None, FONDO)


def reproducir_cast(ip, url, volumen, duracion, solo_si_libre=False):
    cast = _conectar(ip)
    anterior = None
    try:
        if solo_si_libre and not esta_libre(_estado(cast)):
            raise Ocupada("está apagada o en uso")
        anterior = cast.status.volume_level
        cast.set_volume(volumen / 100)
        mc = cast.media_controller
        mc.play_media(url, "audio/wav")
        sono, limite = False, time.monotonic() + duracion + 15
        while time.monotonic() < limite:
            estado, nuestro = mc.status.player_state, mc.status.content_id == url
            sono = sono or (estado == "PLAYING" and nuestro)
            if estado == "IDLE" and (sono or (nuestro and mc.status.idle_reason == "ERROR")):
                break
            time.sleep(0.2)
        if not sono:
            raise RuntimeError(f"no pudo reproducir el audio; revisa que alcance {url.rsplit('/', 1)[0]}")
    finally:
        try:
            if anterior is not None:
                cast.set_volume(anterior)
        finally:
            cast.disconnect(timeout=5)


def buscar_bocinas():
    import pychromecast
    casts, browser = pychromecast.get_chromecasts(timeout=6, tries=1)
    try:
        return [{"nombre": c.cast_info.friendly_name, "modelo": c.cast_info.model_name,
                 "ip": c.cast_info.host, "solo_audio": c.cast_info.cast_type == "audio"} for c in casts]
    finally:
        for c in casts:
            c.disconnect(timeout=1)
        browser.stop_discovery()
