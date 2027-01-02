"""El reloj: cada pocos segundos mira qué toca y decide dónde decirlo."""
import logging
import threading
import time
from datetime import datetime, timedelta

from . import calendario, pihole
from .celular import en_red
from .nucleo import Invalido
from .voz import SalidaNavegador, ip_local, reproducir_cast

log = logging.getLogger("midia.motor")


class Motor:
    def __init__(self, nucleo, voz, notificador, puerto, icals=(), nombre="", respaldos=None, turno=None, celular=None,
                 ventanas=None):
        self.ventanas = ventanas  # interruptor de Pi-hole (ControlVentanas); None = sin ventanas
        self._v_bloque, self._v_abierta = None, None  # bloque ya atendido y último estado aplicado
        self.celular = celular  # su teléfono en la app de Home Assistant, si la usa
        self.n, self.voz, self.notif, self.puerto, self.icals = nucleo, voz, notificador, puerto, list(icals)
        self.nombre, self.respaldos, self._seguidas = nombre, respaldos, 0
        self.navegador = SalidaNavegador()
        self._hablar, self._fallos = turno or threading.Lock(), {}
        self.otros = []  # motores de las demás personas de la casa
        self.calendarios = [{"calendario": i + 1, "ultima_lectura": None, "error": None}
                            for i in range(len(self.icals))]
        self.ultimo_tick, self.en_casa, self._visto, self._perdido = None, True, time.monotonic(), []
        self._notificados = {}  # bloque: hora del aviso que ya le llegó al celular
        self.voz_mal, self.alto = False, threading.Event()

    # --- salidas ----------------------------------------------------------
    def _base(self, destino="192.168.0.1"):
        return f"http://{ip_local(destino)}:{self.puerto}"

    def base_celular(self):
        aj = self.n.ajustes()
        return (aj["url_celular"] or aj["url_bocinas"]).rstrip("/") or self._base(aj["celular_ip"] or "192.168.0.1")

    def hablar(self, texto, lugar="", forzar=False):
        """Intenta las bocinas del lugar, en orden. Devuelve dónde sonó o explica por qué no."""
        texto = " ".join(str(texto).split())
        if not texto or len(texto) > 1000:
            raise Invalido("El texto debe tener de 1 a 1000 caracteres")
        with self._hablar:
            aj, errores = self.n.ajustes(), []
            if aj["oir_en_panel"]:
                self.navegador.reproducir(self.voz.audio(texto))
                return "panel"
            bocinas = [b for b in aj["bocinas"] if not lugar or b["lugar"] == lugar]
            if not bocinas:
                raise RuntimeError(f"No hay bocina configurada{' ' + lugar if lugar else ''}")
            nombre = self.voz.audio(texto)
            for b in bocinas:
                try:
                    base = aj["url_bocinas"].rstrip("/") or self._base(b["ip"])
                    reproducir_cast(b["ip"], f"{base}/audio/{nombre}", b["volumen"], self.voz.duracion(nombre),
                                    b["solo_si_libre"] and not forzar)
                    return b["nombre"]
                except Exception as e:
                    errores.append(f"{b['nombre']}: {e}")
            raise RuntimeError("; ".join(errores))

    def notificar(self, texto, bloque=None, botones=()):
        if self.celular and self.celular.listo:
            try:
                return self.celular.avisar(texto, bloque, botones)
            except Exception as e:
                if not self.notif.listo:
                    raise RuntimeError(f"Home Assistant no pudo notificar: {e}") from None
                log.warning("Home Assistant no pudo notificar, va por ntfy: %s", e)
        self.notif.enviar(texto, self.base_celular(), bloque, botones)

    def responder(self, id, que):
        """Lo que se toca en una notificación."""
        if id == 0:  # la de prueba no tiene bloque
            self.notificar("Funciona: tu respuesta llegó a Mi Día.")
        elif que == "mas15":
            self.n.mas_tiempo(15, "celular", id)
        else:
            self.n.marcar_bloque(id, que, "celular")

    def en_vivo(self):
        if not (self.celular and self.celular.listo):
            return
        b, sigue = self.n.en_curso() if self.n.ajustes()["en_vivo"] and not self.n.no_molestar() else (None, None)
        self.celular.en_vivo(b, self.n.ahora(), self.n.tz, sigue)

    def permiso_para_hablar(self):
        """Lo que una IA no puede saltarse con `decir`. Desde el panel sí se puede."""
        motivo = self.n.callado() or next((m for m in (o.n.no_molestar() for o in self.otros if o.en_casa) if m), None) \
            or (None if self.en_casa else "no hay nadie en casa") \
            or ("modo sombra" if self.n.ajustes()["modo"] == "sombra" else None)
        if motivo:
            raise Invalido(f"Ahora no se habla: {motivo}")

    def _puede_voz(self, avisos):
        return (avisos[0]["via"] == "voz" and self.en_casa and avisos[-1]["lugar"] != "fuera"
                and not any(o.n.no_molestar() and o.en_casa for o in self.otros))

    def _con_nombre(self, texto):
        """Con dos personas en casa, cada aviso dice para quién es."""
        return f"{self.nombre}, {texto[0].lower()}{texto[1:]}" if self.otros and self.nombre else texto

    def _sombra(self, avisos):
        a = avisos[-1]
        voz = self._puede_voz(avisos)
        return "SOMBRA, habría " + (f"hablado {a['lugar'] or 'donde sea'}" if voz else "notificado")

    def _entregar(self, avisos):
        """Voz si está en casa; si no se puede hablar, notificación. Devuelve dónde quedó."""
        avisos = [a for a in avisos if not self._ya_lo_sabe(a)]
        if not avisos:
            return "omitido (ya está en el celular)"
        texto, ultimo = " ".join(a["texto"] for a in avisos), avisos[-1]
        error = None
        if self._puede_voz(avisos):
            try:
                return "dicho en " + self.hablar(texto if ultimo.get("saludo") else self._con_nombre(texto), ultimo["lugar"])
            except Exception as e:
                error = e
        try:
            for a in avisos:  # una por bloque, para que cada una lleve sus propios botones
                self.notificar(a["texto"], a["bloque"], a["botones"])
                self._notificados[a["bloque"]] = a.get("cuando")
            return "notificado"
        except Exception as e:
            raise RuntimeError(f"{error}; {e}" if error else str(e)) from None

    def _ya_lo_sabe(self, a):
        """No insistir con algo que ya le llegó como notificación con botones."""
        antes = self._notificados.get(a["bloque"])
        insiste = any(f":{t}:" in a.get("clave", "") for t in ("repite", "notifica"))
        return bool(insiste and antes and timedelta(0) <= a["cuando"] - antes <= timedelta(minutes=30))

    # --- reloj ------------------------------------------------------------
    def tick(self):
        self.n.aplicar_plantilla_si_falta()
        aj = self.n.ajustes()
        sombra = aj["modo"] == "sombra" and not aj["oir_en_panel"]
        avisos, motivo = self.n.pendientes(), self.n.callado()
        if avisos and motivo:
            self.n.dar_por_dichos(avisos, f"callado ({motivo})")
        elif avisos:
            for grupo in self._grupos(avisos):
                try:
                    self.n.dar_por_dichos(grupo, self._sombra(grupo) if sombra else self._entregar(grupo))
                    self._seguidas = 0
                    for a in grupo:
                        self._fallos.pop(a["clave"], None)
                except Exception as e:  # se reintenta mientras dure la ventana
                    log.warning("No se pudo avisar: %s", e)
                    for a in grupo:
                        self._fallos[a["clave"]] = (a, str(e))
        for clave, (a, error) in list(self._fallos.items()):
            if self.n.ahora() - a["cuando"] > a["ventana"]:
                self._seguidas += 1
                self.n.dar_por_dichos([a], "FALLÓ", f"{a['texto']} [{error}]")
                del self._fallos[clave]
        notas = self.n.cerrar_vencidos()
        if notas and not self.en_casa:
            self._perdido += notas
        self.ultimo_tick = self.n.ahora().strftime("%Y-%m-%dT%H:%M:%S")

    def ventanas_tick(self):
        """El interruptor de Pi-hole sigue al día, no al reloj.

        - Al empezar un bloque manda el bloque: descanso/juego abre la ventana
          (sin bloqueo); cualquier otro tipo la cierra.
        - Sin bloque en curso mandan las ventanas guardadas por el cálculo
          (los huecos de 20 min o más entre bloques también son descanso).
        - El cálculo de hoy se guarda al primer tick y el de mañana desde las
          20:00; al cambiar de bloque se recalculan los huecos en silencio.
        - Solo actúa cuando cambia el estado deseado. Ante cualquier fallo se
          da el bloqueo por ACTIVO (fail-safe) y el día sigue.
        """
        if not self.ventanas:
            return
        n, ahora = self.n, self.n.ahora()
        hoy = ahora.strftime("%Y-%m-%d")
        try:
            if n.kv(f"ventanas:{hoy}") is None:
                pihole.calculo_nocturno(n, hoy)
            manana = (ahora + timedelta(days=1)).strftime("%Y-%m-%d")
            if ahora.hour >= 20 and n.kv(f"ventanas:{manana}") is None:
                pihole.calculo_nocturno(n, manana)
            bloque, _ = n.en_curso()
            if bloque and bloque["id"] != self._v_bloque:
                self._v_bloque = bloque["id"]
                n.guardar_kv(f"ventanas:{hoy}", pihole.ventanas_del_dia(n, hoy))
                r = self.ventanas.al_iniciar_bloque(bloque)
                self._v_abierta = not r["bloqueo_activo"]
                return
            if not bloque and self._v_bloque is not None:
                # Terminó un bloque sin que empiece otro: los huecos se
                # recalculan, por si lo que seguía se saltó o se movió.
                self._v_bloque = None
                n.guardar_kv(f"ventanas:{hoy}", pihole.ventanas_del_dia(n, hoy))
            deseada = bloque["tipo"] in pihole.ABIERTOS if bloque else \
                pihole.ventana_en(n, hoy, ahora) is not None
            if deseada != self._v_abierta:
                r = self.ventanas.aplicar(deseada, "hueco de descanso según el cálculo del día" if deseada
                                          else "se acabó el hueco: vuelve el enfoque")
                self._v_abierta = not r["bloqueo_activo"]
        except Exception:
            self._v_abierta = False  # fail-safe: ante la duda, cerrado
            log.exception("El interruptor de Pi-hole falló; se da el bloqueo por ACTIVO")

    @staticmethod
    def _grupos(avisos):
        """Junta los de voz del mismo lugar en una sola frase; las notificaciones van aparte."""
        voz = {}
        for a in avisos:
            if a["via"] == "voz":
                voz.setdefault(a["lugar"], []).append(a)
        return [*voz.values(), *([a] for a in avisos if a["via"] == "notif")]

    def presencia(self, contesta):
        ausente = self.n.ajustes()["ausente_min"] * 60
        if contesta:
            self._visto = time.monotonic()
            if not self.en_casa:
                self.en_casa = True
                self.n.anotar("sistema", "presencia", "volvió a casa")
                notas, self._perdido = self._perdido, []
                if notas and not self.n.callado() and self.n.ajustes()["modo"] == "real":
                    try:
                        hola = f"Hola {self.nombre}".strip()
                        self._entregar([{"texto": f"{hola}. Mientras no estabas: " + ". ".join(notas[-4:]) + ".",
                                         "via": "voz", "lugar": "", "bloque": None, "botones": [], "saludo": True}])
                    except Exception as e:
                        log.warning("Bienvenida: %s", e)
        elif self.en_casa and time.monotonic() - self._visto > ausente:
            self.en_casa = False
            self.n.anotar("sistema", "presencia", "salió de casa")

    def leer_calendarios(self):
        for i, url in enumerate(self.icals):
            info = self.calendarios[i]
            try:
                hoy = datetime.combine(self.n.ahora().date(), datetime.min.time(), self.n.tz)
                self.n.guardar_eventos(i, calendario.leer(
                    calendario.bajar(url), hoy - timedelta(days=1), 15, self.n.tz))
                info.update(ultima_lectura=self.n.ahora().strftime("%Y-%m-%dT%H:%M"), error=None)
            except Exception as e:  # se quedan los eventos de la última lectura buena
                info["error"] = type(e).__name__  # sin el mensaje: podría traer la dirección secreta
                log.warning("Calendario %s: %s", i + 1, type(e).__name__)
        self.n.acomodar_eventos()
        return self.calendarios

    def problemas(self):
        """Lo que está mal aunque el reloj siga vivo. Para Uptime Kuma."""
        ahora, p = self.n.ahora(), []
        for c in self.calendarios:
            u = c["ultima_lectura"]
            if c["error"] and (not u or ahora - datetime.strptime(u, "%Y-%m-%dT%H:%M") > timedelta(hours=6)):
                p.append(f"calendario {c['calendario']} sin leerse")
        if self._seguidas >= 2:
            p.append(f"{self._seguidas} avisos seguidos sin entregar")
        ha = self.celular and self.celular.listo and self.celular.ha
        if ha and not ha.conectado and time.monotonic() - ha.desde > 600:
            p.append("sin conexión con Home Assistant")
        if self.voz_mal:
            p.append("la voz no carga")
        return p

    def _falta_ha(self):
        """Qué falta para la notificación en vivo, en orden."""
        c = self.celular
        return [t for t, ok in (("el token de Home Assistant", c and c.ha.listo),
                                ("registrar tu celular en la app de Home Assistant", c and c.servicio)) if not ok]

    def estado(self):
        ahora = self.n.ahora()
        return {"persona": self.nombre, "principal": not self.n.casa, "ahora": ahora.strftime("%Y-%m-%dT%H:%M:%S"), "ultimo_tick": self.ultimo_tick,
                "en_casa": self.en_casa, "callado": self.n.callado(), "problemas": self.problemas(), "notificaciones": self.notif.listo or bool(self.celular and self.celular.listo),
                "falta_ha": self._falta_ha(),
                "app_ha": bool(self.celular and self.celular.listo),
                "ajustes": self.n.ajustes(), "calendarios": self.calendarios,
                "proximos_avisos": [{"cuando": a["cuando"].strftime("%Y-%m-%dT%H:%M"), "texto": a["texto"]}
                                    for a in self.n.avisos(ahora, ahora + timedelta(hours=24)) if a["via"] == "voz"][:5],
                "error_actual": next((e for _, e in self._fallos.values()), None)}

    def arrancar(self):
        def bucle(f, cada):
            while not self.alto.is_set():
                try:
                    f()
                except Exception:
                    log.exception("Error en %s", f.__name__)
                self.alto.wait(cada)

        def ver_celular():
            ip = self.n.ajustes()["celular_ip"]
            self.presencia(en_red(ip) if ip else True)
        def mantener():
            if self.respaldos:
                self.n.respaldar(self.respaldos)
            self.voz_mal = True
            self.voz.preparar()
            self.voz_mal = False
        tareas = [(self.tick, 5), (ver_celular, 45), (mantener, 3600), (self.en_vivo, 5)] + ([(self.leer_calendarios, 600)] if self.icals else []) \
            + ([(self.ventanas_tick, 60)] if self.ventanas else [])
        for t in tareas:
            threading.Thread(target=bucle, args=t, daemon=True).start()
