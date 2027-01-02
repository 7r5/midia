"""La secretaria: notas del día, propuestas de reorganización y su validador.

Nada de esto toca el camino de avisos: son tablas y funciones nuevas sobre la
misma base. La secretaria (un LLM, o la heurística determinista de respaldo)
solo PROPONE; una propuesta se aplica únicamente cuando una persona la
confirma desde su panel (los dos momentos de confirmación de Ricardo: al
pedirla en conversación o en la cola del cierre del día). Sin confirmación,
no se mueve ni un minuto.

Reglas que el validador hace cumplir, pase lo que pase:
- sin choques entre bloques pendientes;
- las anclas no se mueven: citas, stream y lo que puso una persona;
- nadie termina después de la hora de dormir (más una tolerancia corta):
  nada de dormidas silenciosas a las 3:00 am;
- la flexibilidad de cada tipo manda al acortar: cuánto puede ceder y su
  piso mínimo. Al apretarse el día primero se acortan los acortables,
  después se mueve de día, y la dormida no se toca;
- una instancia recurrente diaria que se salta MUERE: no se acumula mañana.
  Solo las tareas únicas (un pago, la hoja de test de la impresora) se
  recorren al día siguiente.
"""
import json
from datetime import datetime, timedelta

from .nucleo import FIJOS, FMT, HUMANOS, Invalido, _dt, _hora

ESQUEMA_SECRETARIA = """
CREATE TABLE IF NOT EXISTS notas_dia(
  id INTEGER PRIMARY KEY AUTOINCREMENT, cuando TEXT NOT NULL, fecha TEXT NOT NULL,
  clase TEXT NOT NULL, bloque_id INTEGER, titulo TEXT NOT NULL DEFAULT '',
  texto TEXT NOT NULL DEFAULT '', porque TEXT NOT NULL DEFAULT '', autor TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS propuestas(
  id INTEGER PRIMARY KEY AUTOINCREMENT, cuando TEXT NOT NULL, fecha TEXT NOT NULL,
  estado TEXT NOT NULL DEFAULT 'pendiente', origen TEXT NOT NULL,
  porque TEXT NOT NULL DEFAULT '', cambios TEXT NOT NULL DEFAULT '[]',
  errores TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS tiempos(
  id INTEGER PRIMARY KEY AUTOINCREMENT, cuando TEXT NOT NULL, fecha TEXT NOT NULL,
  bloque_id INTEGER, titulo TEXT NOT NULL, tipo TEXT NOT NULL,
  planeado_min REAL NOT NULL, real_min REAL, estado TEXT NOT NULL);
"""

CLASES_NOTA = {"salto", "agregado", "movido", "antojo", "reorganizacion", "ventana", "otro"}

# Flexibilidad por tipo de bloque. SOLO «trabajo −30» está confirmado por
# Ricardo (2027-01-02, por su ejemplo de buscar trabajo/vacantes); el resto
# son valores iniciales propuestos por Rika, pendientes de su confirmación,
# y se pueden cambiar sin tocar código guardando el kv «flexibilidad».
FLEXIBILIDAD = {
    "cita":      {"modo": "rigido"},
    "stream":    {"modo": "rigido"},
    "comida":    {"modo": "rigido"},
    "trabajo":   {"modo": "acortable", "acorta_max": 30, "piso_min": 30},
    "estudio":   {"modo": "acortable", "acorta_max": 30, "piso_min": 30},
    "ejercicio": {"modo": "acortable", "acorta_max": 15, "piso_min": 15},
    "quehacer":  {"modo": "acortable", "acorta_max": 15, "piso_min": 10},
    "creativo":  {"modo": "extendible", "piso_min": 10},
    "juego":     {"modo": "extendible", "piso_min": 10},
    "descanso":  {"modo": "extendible", "piso_min": 10},
    "evento":    {"modo": "extendible", "piso_min": 0},
    "otro":      {"modo": "extendible", "piso_min": 10},
}
TOLERANCIA_DORMIDA_MIN = 30  # un bloque puede pasar la hora de dormir esto, ni un minuto más


def preparar(n):
    """Crea las tablas de la secretaria en la base de un Nucleo. Idempotente."""
    n._db.executescript(ESQUEMA_SECRETARIA)


def flexibilidad(n):
    guardada = n.kv("flexibilidad", {})
    return {tipo: {**base, **guardada.get(tipo, {})} for tipo, base in FLEXIBILIDAD.items()}


# --- notas y tiempos reales ----------------------------------------------
def registrar_nota(n, clase, texto, autor, bloque=None, porque="", fecha=None):
    if clase not in CLASES_NOTA:
        raise Invalido(f"Clase de nota desconocida: {clase}. Existen: {sorted(CLASES_NOTA)}")
    preparar(n)
    fecha = fecha or (bloque["inicio"][:10] if bloque else n.hoy())
    n._q("INSERT INTO notas_dia(cuando,fecha,clase,bloque_id,titulo,texto,porque,autor) "
         "VALUES(?,?,?,?,?,?,?,?)",
         n.ahora().strftime("%Y-%m-%dT%H:%M:%S"), fecha, clase,
         bloque["id"] if bloque else None, bloque["titulo"] if bloque else "",
         texto, porque, autor)
    n.anotar(autor, f"nota:{clase}", texto)


def notas_del_dia(n, fecha):
    preparar(n)
    return n._q("SELECT * FROM notas_dia WHERE fecha=? ORDER BY id", fecha)


def registrar_cierre(n, bloque_id, estado, autor, real_min=None):
    """Guarda el tiempo planeado (y el real, si se conoce) de un bloque que cerró.

    Es la materia prima del análisis semanal: sin esto, «cuánto tardo de
    verdad lavando trastes» es una adivinanza.
    """
    if estado not in ("hecho", "saltado", "pasado"):
        raise Invalido("estado debe ser hecho, saltado o pasado")
    preparar(n)
    b = n.bloque(bloque_id)
    planeado = (_dt(b["fin"]) - _dt(b["inicio"])).total_seconds() / 60
    n._q("INSERT INTO tiempos(cuando,fecha,bloque_id,titulo,tipo,planeado_min,real_min,estado) "
         "VALUES(?,?,?,?,?,?,?,?)",
         n.ahora().strftime("%Y-%m-%dT%H:%M:%S"), b["inicio"][:10], b["id"], b["titulo"],
         b["tipo"], planeado, real_min, estado)
    registrar_nota(n, "salto" if estado == "saltado" else "otro",
                   f"{b['titulo']}: {estado}", autor, bloque=b)
    return {"titulo": b["titulo"], "planeado_min": planeado, "real_min": real_min, "estado": estado}


def analisis_semanal(n, fecha):
    """Planeado vs real por tipo y por título, de los 7 días que acaban en `fecha`.

    Lo consume la corrida semanal del domingo para proponer calibraciones
    (duraciones y pisos) con datos; las calibraciones NO se aplican solas.
    """
    preparar(n)
    desde = (datetime.strptime(fecha, "%Y-%m-%d") - timedelta(days=6)).strftime("%Y-%m-%d")
    filas = n._q("SELECT titulo,tipo,planeado_min,real_min,estado FROM tiempos "
                 "WHERE fecha>=? AND fecha<=?", desde, fecha)

    def resume(grupo):
        hechos = [f for f in grupo if f["estado"] == "hecho"]
        reales = [f["real_min"] for f in hechos if f["real_min"] is not None]
        return {"veces": len(grupo), "hechos": len(hechos),
                "saltados": sum(1 for f in grupo if f["estado"] == "saltado"),
                "planeado_prom": round(sum(f["planeado_min"] for f in grupo) / len(grupo), 1) if grupo else None,
                "real_prom": round(sum(reales) / len(reales), 1) if reales else None}

    por_tipo, por_titulo = {}, {}
    for f in filas:
        por_tipo.setdefault(f["tipo"], []).append(f)
        por_titulo.setdefault(f["titulo"], []).append(f)
    return {"desde": desde, "hasta": fecha,
            "por_tipo": {k: resume(v) for k, v in sorted(por_tipo.items())},
            "por_titulo": {k: resume(v) for k, v in sorted(por_titulo.items())}}


# --- recurrente o única ----------------------------------------------------
def es_recurrente(n, bloque):
    """True si el bloque forma parte de la plantilla semanal (instancia diaria).

    Una instancia recurrente saltada muere; una tarea única sí se recorre.
    """
    plantillas = n.kv("plantillas", {})
    titulo = bloque["titulo"].strip().lower()
    return any(b.get("titulo", "").strip().lower() == titulo and (b.get("tipo") or "otro") == bloque["tipo"]
               for bloques in plantillas.values() for b in bloques)


# --- el validador ------------------------------------------------------------
def _limite_dormida(n, fecha):
    aj = n.ajustes()
    dia = datetime.strptime(fecha, "%Y-%m-%d")
    desde, hasta = _hora(aj["silencio_desde"]), _hora(aj["silencio_hasta"])
    limite = datetime.combine(dia, desde)
    if desde <= hasta:  # duerme pasada la medianoche
        limite += timedelta(days=1)
    return limite + timedelta(minutes=TOLERANCIA_DORMIDA_MIN)


def validar(n, fecha, antes, despues):
    """`antes` y `despues`: listas de bloques (dicts del núcleo) del mismo día.

    Devuelve la lista de errores; vacía = la reorganización es válida.
    """
    errores, flex = [], flexibilidad(n)
    viejos = {b["id"]: b for b in antes}
    limite = _limite_dormida(n, fecha)
    # Los movidos a mañana ya no cuentan en este día: ni chocan ni pasan la dormida de hoy.
    pendientes = sorted((b for b in despues
                         if b["estado"] == "pendiente" and b["inicio"][:10] == fecha),
                        key=lambda b: b["inicio"])
    for a, b in zip(pendientes, pendientes[1:]):
        if a["fin"] > b["inicio"]:
            errores.append(f"Se enciman '{a['titulo']}' y '{b['titulo']}'")
    for b in pendientes:
        if _dt(b["fin"]) > limite:
            errores.append(f"'{b['titulo']}' terminaría a las {b['fin'][11:]}, "
                           f"después de la hora de dormir ({limite.strftime('%H:%M')})")
    for b in despues:  # anclas y flexibilidad se revisan también en los que se van a mañana
        viejo = viejos.get(b["id"])
        if viejo is None:
            continue
        movido = (b["inicio"], b["fin"]) != (viejo["inicio"], viejo["fin"])
        if not movido:
            continue
        if viejo["tipo"] in FIJOS or viejo["autor"] in HUMANOS:
            errores.append(f"'{viejo['titulo']}' es ancla (cita, stream o lo puso el usuario) y no se mueve")
            continue
        f = flex.get(b["tipo"], {"modo": "extendible", "piso_min": 10})
        dur_v, dur_n = (_dt(viejo["fin"]) - _dt(viejo["inicio"])).total_seconds() / 60, \
                       (_dt(b["fin"]) - _dt(b["inicio"])).total_seconds() / 60
        if dur_n < dur_v:  # se acortó
            if f["modo"] == "rigido":
                errores.append(f"'{viejo['titulo']}' es rígido y no se acorta")
            elif f["modo"] == "acortable" and dur_v - dur_n > f["acorta_max"]:
                errores.append(f"'{viejo['titulo']}' solo puede acortarse {f['acorta_max']} min "
                               f"(se intentaron {dur_v - dur_n:.0f})")
            if dur_n < f.get("piso_min", 0):
                errores.append(f"'{viejo['titulo']}' quedaría en {dur_n:.0f} min, "
                               f"debajo de su piso de {f.get('piso_min', 0)} min")
    return errores


# --- propuestas: se encolan, no se aplican solas ------------------------------
def _simular(n, fecha, cambios):
    """Aplica los cambios sobre copias y devuelve el día resultante."""
    dia = [dict(b) for b in n.bloques(fecha)]
    por_id = {b["id"]: b for b in dia}
    for c in cambios:
        b = por_id.get(c.get("id"))
        if b is None:
            raise Invalido(f"La propuesta toca el bloque {c.get('id')}, que no existe en {fecha}")
        op = c.get("op")
        if op == "saltar":
            b["estado"] = "saltado"
        elif op in ("mover", "acortar"):
            b["inicio"], b["fin"] = f"{fecha}T{c['inicio']}", f"{fecha}T{c['fin']}"
        elif op == "mover_manana":
            man = (datetime.strptime(fecha, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
            b["inicio"] = f"{man}T{c.get('inicio', b['inicio'][11:])}"
            b["fin"] = f"{man}T{c.get('fin', b['fin'][11:])}"
        else:
            raise Invalido(f"Operación desconocida en la propuesta: {op!r}")
    return dia


def encolar_propuesta(n, fecha, cambios, porque, origen):
    """Guarda la propuesta como PENDIENTE, ya validada. No aplica nada."""
    preparar(n)
    antes = n.bloques(fecha)
    try:
        despues = _simular(n, fecha, cambios)
        errores = validar(n, fecha, antes, despues)
    except Invalido as e:
        errores = [str(e)]
    with n._tx():
        cur = n._db.execute(
            "INSERT INTO propuestas(cuando,fecha,estado,origen,porque,cambios,errores) "
            "VALUES(?,?, 'pendiente',?,?,?,?)",
            (n.ahora().strftime("%Y-%m-%dT%H:%M:%S"), fecha, origen, porque,
             json.dumps(cambios, ensure_ascii=False), json.dumps(errores, ensure_ascii=False)))
        pid = cur.lastrowid
    n.anotar(origen, "propuesta", f"#{pid} para {fecha}: {porque} ({len(cambios)} cambios"
             + (f"; con errores: {'; '.join(errores)}" if errores else "") + ")")
    return {"id": pid, "estado": "pendiente", "errores": errores, "cambios": cambios, "porque": porque}


def propuestas_pendientes(n, fecha=None):
    preparar(n)
    filas = n._q("SELECT * FROM propuestas WHERE estado='pendiente'"
                 + (" AND fecha=?" if fecha else "") + " ORDER BY id",
                 *(((fecha,) if fecha else ())))
    return [{**f, "cambios": json.loads(f["cambios"]), "errores": json.loads(f["errores"])}
            for f in filas]


def _aplicar(n, fecha, cambios, autor):
    for c in cambios:
        if c["op"] == "saltar":
            n.marcar_bloque(c["id"], "saltado", autor)
        elif c["op"] in ("mover", "acortar"):
            n.cambiar_bloque(c["id"], {"inicio": c["inicio"], "fin": c["fin"]}, autor)
        elif c["op"] == "mover_manana":
            man = (datetime.strptime(fecha, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
            b = n.bloque(c["id"])
            n.cambiar_bloque(c["id"], {"fecha": man, "inicio": c.get("inicio", b["inicio"][11:]),
                                       "fin": c.get("fin", b["fin"][11:])}, autor)


def confirmar_propuesta(n, pid, autor):
    """Aplica una propuesta. Solo una persona puede confirmar, y se revalida
    contra el día como está AHORA (pudo cambiar desde que se propuso)."""
    if autor not in HUMANOS:
        raise Invalido("Solo una persona confirma propuestas; la secretaria propone, no dispone.")
    preparar(n)
    filas = n._q("SELECT * FROM propuestas WHERE id=?", pid)
    if not filas:
        raise Invalido(f"No existe la propuesta {pid}")
    p = filas[0]
    if p["estado"] != "pendiente":
        raise Invalido(f"La propuesta {pid} ya está {p['estado']}")
    cambios = json.loads(p["cambios"])
    errores = validar(n, p["fecha"], n.bloques(p["fecha"]), _simular(n, p["fecha"], cambios))
    if errores:
        n._q("UPDATE propuestas SET estado='invalida', errores=? WHERE id=?",
             json.dumps(errores, ensure_ascii=False), pid)
        raise Invalido("La propuesta ya no es válida: " + "; ".join(errores))
    _aplicar(n, p["fecha"], cambios, autor)
    n._q("UPDATE propuestas SET estado='aplicada' WHERE id=?", pid)
    registrar_nota(n, "reorganizacion", f"Propuesta #{pid} aplicada: {p['porque']}",
                   autor, porque=p["porque"], fecha=p["fecha"])
    return {"id": pid, "estado": "aplicada", "porque": p["porque"]}


def rechazar_propuesta(n, pid, autor):
    if autor not in HUMANOS:
        raise Invalido("Solo una persona rechaza propuestas.")
    preparar(n)
    filas = n._q("SELECT * FROM propuestas WHERE id=? AND estado='pendiente'", pid)
    if not filas:
        raise Invalido(f"No hay propuesta pendiente con id {pid}")
    n._q("UPDATE propuestas SET estado='rechazada' WHERE id=?", pid)
    n.anotar(autor, "propuesta", f"#{pid} rechazada")
    return {"id": pid, "estado": "rechazada"}


# --- la secretaria determinista (respaldo sin LLM) ------------------------------
def proponer_si_aprieta(n, fecha):
    """Si el día se pasa de la hora de dormir, propone: primero acortar los
    acortables, después mover de día las tareas únicas o saltar las
    recurrentes. Devuelve la propuesta encolada, o None si el día cabe."""
    limite = _limite_dormida(n, fecha) - timedelta(minutes=TOLERANCIA_DORMIDA_MIN)
    flex = flexibilidad(n)
    trabajo = [dict(b) for b in n.bloques(fecha) if b["estado"] == "pendiente"]
    if not trabajo or max(_dt(b["fin"]) for b in trabajo) <= limite:
        return None
    exceso = (max(_dt(b["fin"]) for b in trabajo) - limite).total_seconds() / 60
    cambios, notas = [], []
    acortado = {}  # id -> minutos ya cedidos en esta propuesta
    for b in trabajo:  # 1) acortar acortables, en orden, recorriendo lo demás
        if exceso <= 0:
            break
        f = flex.get(b["tipo"], {})
        if f.get("modo") != "acortable":
            continue
        dur = (_dt(b["fin"]) - _dt(b["inicio"])).total_seconds() / 60
        cede = min(f["acorta_max"], dur - f["piso_min"], exceso)
        if cede <= 0:
            continue
        acortado[b["id"]] = cede
        exceso -= cede
        notas.append(f"{b['titulo']} se acorta {cede:.0f} min")
    # reconstruir el día con los acortes y los recorridos que provocan
    corrimiento = 0.0
    resultado = []
    for b in trabajo:
        ini, fin = _dt(b["inicio"]) - timedelta(minutes=corrimiento), _dt(b["fin"]) - timedelta(minutes=corrimiento)
        if b["id"] in acortado:
            fin -= timedelta(minutes=acortado[b["id"]])
            corrimiento += acortado[b["id"]]
        resultado.append({**b, "inicio": ini.strftime(FMT), "fin": fin.strftime(FMT)})
    if exceso > 0:  # 2) mover de día la última tarea movible, o saltarla si es recurrente
        for b in reversed(resultado):
            if b["tipo"] in FIJOS or b["autor"] in HUMANOS or b["tipo"] == "evento":
                continue
            if es_recurrente(n, b):
                cambios.append({"op": "saltar", "id": b["id"]})
                notas.append(f"{b['titulo']} se salta (es de todos los días; mañana toca la normal)")
            else:
                cambios.append({"op": "mover_manana", "id": b["id"]})
                notas.append(f"{b['titulo']} pasa a mañana (tarea única)")
            exceso = 0
            break
    for b in resultado:  # volcar acortes y recorridos como operaciones
        viejo = next(x for x in n.bloques(fecha) if x["id"] == b["id"])
        if (b["inicio"], b["fin"]) != (viejo["inicio"], viejo["fin"]) and \
                not any(c["id"] == b["id"] for c in cambios):
            cambios.append({"op": "acortar" if b["fin"] != viejo["fin"] and b["inicio"] == viejo["inicio"]
                            else "mover", "id": b["id"],
                            "inicio": b["inicio"][11:], "fin": b["fin"][11:]})
    if not cambios:
        return None
    return encolar_propuesta(n, fecha, cambios,
                             "El día se pasaba de la hora de dormir. " + "; ".join(notas) + ".",
                             "secretaria")


# --- la secretaria LLM -----------------------------------------------------------
def contexto_del_dia(n, fecha):
    """Lo que se le entrega al LLM: el día, sus notas, la flexibilidad y las reglas."""
    return {"fecha": fecha, "bloques": n.bloques(fecha), "notas": notas_del_dia(n, fecha),
            "flexibilidad": flexibilidad(n), "ajustes": n.ajustes(),
            "reglas": ["Las anclas (cita, stream, lo del usuario) no se mueven.",
                       "Primero se acortan los acortables; la dormida no se toca.",
                       "Una recurrente saltada muere; solo las únicas pasan a mañana.",
                       "Toda propuesta lleva su porqué y espera confirmación humana."]}


class SecretariaLLM:
    """Envoltorio del modelo: recibe el contexto y devuelve cambios + porqué.

    El callable `llm` se inyecta (en producción será la llamada al modelo;
    en pruebas, una función). Sin callable no propone nada: la base queda
    lista sin depender de ninguna API esta noche.
    """

    def __init__(self, llm=None):
        self.llm = llm

    def proponer(self, n, fecha):
        if self.llm is None:
            raise Invalido("La secretaria LLM no está conectada todavía (sin modelo inyectado).")
        salida = self.llm(contexto_del_dia(n, fecha))
        cambios, porque = salida.get("cambios") or [], str(salida.get("porque") or "").strip()
        if not cambios or not porque:
            raise Invalido("La secretaria debe proponer cambios y explicar el porqué.")
        return encolar_propuesta(n, fecha, cambios, porque, "llm")
