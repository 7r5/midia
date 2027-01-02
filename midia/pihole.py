"""Ventanas dinámicas de Pi-hole: el bloqueo sigue a los bloques, no al reloj.

El grupo «ricardo» de Pi-hole ya trae el bloqueo configurado (YouTube y redes
fuera; music.youtube.com permitido). Este módulo solo prende y apaga ese
grupo según el día de midia:

- Enfoque (trabajo, estudio, ejercicio, quehacer, creativo…): bloqueo ACTIVO.
- Descanso o juego, y los huecos de 20 min o más entre bloques: ventana
  ABIERTA (bloqueo apagado). Tras «bajar pantallas» (silencio_desde) no se
  abre ninguna ventana.
- Doble mecanismo: el cálculo nocturno guarda las ventanas de mañana en la
  base (red de seguridad si el interruptor en vivo falla), y el interruptor
  en vivo reacciona al inicio real de cada bloque, se recorra o no.
- Fail-safe: si algo falla, el bloqueo queda CERRADO (activo).

SEGURIDAD DE ESTRENO: el interruptor real está detrás del flag
`activo_real`, APAGADO por defecto. En seco, el módulo solo anota lo que
habría hecho; no hace ni una llamada a Pi-hole. Se enciende a propósito
cuando Ricardo lo decida, nunca por accidente de configuración.
"""
import json
import urllib.request
from datetime import datetime, timedelta

from .nucleo import FMT, Invalido, _dt, _hora
from .secretaria import preparar, registrar_nota

GRUPO = "ricardo"
ABIERTOS = {"descanso", "juego"}       # tipos que abren ventana mientras duran
HUECO_MIN = 20                         # un hueco entre bloques de esto o más también es descanso
BASE_PIHOLE = "http://192.168.72.55:20720"  # app de TrueNAS en el NAS; la tailnet es 100.84.97.64


def ventanas_del_dia(n, fecha):
    """Las ventanas abiertas (sin bloqueo) de un día, según sus bloques.

    Devuelve [{inicio, fin}] en formato FMT, ya recortadas a las horas
    despierto: nada antes de silencio_hasta ni después de silencio_desde.
    """
    aj = n.ajustes()
    dia = datetime.strptime(fecha, "%Y-%m-%d")
    abre = datetime.combine(dia, _hora(aj["silencio_hasta"]))
    cierra = datetime.combine(dia, _hora(aj["silencio_desde"]))
    if cierra <= abre:
        cierra += timedelta(days=1)
    bloques = sorted((b for b in n.bloques(fecha) if b["estado"] == "pendiente"),
                     key=lambda b: b["inicio"])
    crudas = [(_dt(b["inicio"]), _dt(b["fin"])) for b in bloques if b["tipo"] in ABIERTOS]
    for a, b in zip(bloques, bloques[1:]):
        if (_dt(b["inicio"]) - _dt(a["fin"])) >= timedelta(minutes=HUECO_MIN):
            crudas.append((_dt(a["fin"]), _dt(b["inicio"])))
    ventanas = []
    for ini, fin in sorted(crudas):
        ini, fin = max(ini, abre), min(fin, cierra)
        if ini >= fin:
            continue
        if ventanas and ini <= _dt(ventanas[-1]["fin"]):
            ventanas[-1]["fin"] = max(_dt(ventanas[-1]["fin"]), fin).strftime(FMT)
        else:
            ventanas.append({"inicio": ini.strftime(FMT), "fin": fin.strftime(FMT)})
    return ventanas


def calculo_nocturno(n, fecha):
    """Guarda las ventanas de `fecha` en la base (kv «ventanas:<fecha>»).

    Es la red de seguridad: si mañana el interruptor en vivo no corre, las
    ventanas ya están calculadas y se pueden aplicar por hora. Si el cálculo
    falla, se guarda «sin ventanas» (= todo cerrado) y el error en el historial.
    """
    preparar(n)
    try:
        ventanas = ventanas_del_dia(n, fecha)
    except Exception as e:  # fail-safe: ante la duda, cerrado
        n.anotar("sistema", "ventanas", f"{fecha}: el cálculo falló ({e}); queda todo cerrado")
        n.guardar_kv(f"ventanas:{fecha}", [])
        return []
    n.guardar_kv(f"ventanas:{fecha}", ventanas)
    n.anotar("sistema", "ventanas",
             f"{fecha}: {len(ventanas)} ventanas calculadas en la noche")
    return ventanas


def ventana_en(n, fecha, momento):
    """¿El momento cae en una ventana abierta guardada por el cálculo nocturno?"""
    for v in n.kv(f"ventanas:{fecha}", []):
        if _dt(v["inicio"]) <= momento < _dt(v["fin"]):
            return v
    return None


class ClientePihole:
    """Cliente mínimo de la API de Pi-hole v6 para prender/apagar un grupo.

    Sin contraseña (así quedó Pi-hole, decisión pendiente de Ricardo).
    Solo se usa si el flag activo_real está encendido; en seco ni se crea.
    """

    def __init__(self, base=BASE_PIHOLE, timeout=5):
        self.base, self.timeout = base.rstrip("/"), timeout

    def _llamar(self, metodo, ruta, cuerpo=None):
        req = urllib.request.Request(self.base + ruta, method=metodo,
                                     data=json.dumps(cuerpo).encode() if cuerpo is not None else None,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read() or b"{}")

    def fijar_grupo(self, nombre, activo):
        grupos = self._llamar("GET", f"/api/groups/{nombre}").get("groups") or []
        if not grupos:
            raise Invalido(f"Pi-hole no conoce el grupo {nombre!r}")
        g = {**grupos[0], "enabled": bool(activo)}
        self._llamar("PUT", f"/api/groups/{nombre}", g)
        return g["enabled"]


class ControlVentanas:
    """El interruptor. `cliente` se inyecta (en pruebas, uno falso)."""

    def __init__(self, n, cliente=None, activo_real=False):
        self.n, self.cliente, self.activo_real = n, cliente, activo_real

    def aplicar(self, abierto, motivo):
        """abierto=True → se apaga el bloqueo; False → se activa. Fail-safe:
        si la llamada real falla, se intenta dejar el bloqueo ACTIVO."""
        preparar(self.n)
        if not self.activo_real:
            registrar_nota(self.n, "ventana",
                           f"[en seco] bloqueo {'APAGADO' if abierto else 'ACTIVO'}: {motivo}",
                           "sistema")
            return {"simulado": True, "bloqueo_activo": not abierto, "motivo": motivo}
        if self.cliente is None:
            raise Invalido("activo_real sin cliente de Pi-hole: no hay a quién hablarle")
        try:
            self.cliente.fijar_grupo(GRUPO, activo=not abierto)
        except Exception as e:
            try:
                self.cliente.fijar_grupo(GRUPO, activo=True)  # fail-safe: cerrado
            except Exception:
                pass
            self.n.anotar("sistema", "ventanas",
                          f"FALLÓ el interruptor ({e}); se intentó dejar el bloqueo ACTIVO")
            raise
        registrar_nota(self.n, "ventana",
                       f"bloqueo {'APAGADO' if abierto else 'ACTIVO'}: {motivo}", "sistema")
        return {"simulado": False, "bloqueo_activo": not abierto, "motivo": motivo}

    def al_iniciar_bloque(self, bloque):
        """El interruptor en vivo: sigue al bloque real, no a la hora planeada."""
        abierto = bloque["tipo"] in ABIERTOS
        return self.aplicar(abierto, f"empieza «{bloque['titulo']}» ({bloque['tipo']})")

    def segun_calculo(self, momento=None):
        """Red de seguridad: aplica lo que diga el cálculo nocturno guardado."""
        momento = momento or self.n.ahora()
        v = ventana_en(self.n, momento.strftime("%Y-%m-%d"), momento)
        return self.aplicar(bool(v), f"cálculo nocturno a las {momento:%H:%M}")
