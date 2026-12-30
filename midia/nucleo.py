"""Datos y reglas del horario. No sabe nada de bocinas, web ni MCP."""
import ipaddress
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

FMT = "%Y-%m-%dT%H:%M"
DIAS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]
VENTANA = timedelta(minutes=3)   # un aviso más viejo que esto ya no se dice...
RESCATE = timedelta(minutes=30)  # ...salvo el de empezar: tras un reinicio se recupera hasta media hora después

FIJOS = {"cita", "stream"}                       # su hora no se recorre
RECORRE = {"ejercicio", "quehacer"}              # si no se hizo, se busca otro hueco o mañana
RECORRE_HOY = {"trabajo", "estudio"}             # se busca hueco hoy; si no hay, se salta
ELASTICOS = {"creativo", "juego", "descanso", "otro", "evento"}  # ceden su tiempo; si queda poco, se saltan. «evento» es un marcador de hora (cierre del día, bajar pantallas): no es tarea y no se completa
TIPOS = FIJOS | RECORRE | RECORRE_HOY | ELASTICOS | {"comida"}
PIDE_RESPUESTA = RECORRE | RECORRE_HOY
HUMANOS = {"panel", "refri", "celular"}
LUGARES = {"", "arriba", "abajo", "fuera"}
MAX_RECORRIDOS = 2

AJUSTES = {
    "modo": "sombra",             # sombra = solo anota lo que habría dicho; real = habla y notifica
    "bocinas": [],                # ver _revisar_bocinas
    "oir_en_panel": False,        # para probar sin bocina
    "en_vivo": False,             # notificación fija con lo que toca ahora; no suena, así que también sirve en sombra
    "url_bocinas": "",            # vacío = detectar la IP del NAS
    "url_celular": "",            # vacío = la misma; pon la de Tailscale para contestar fuera de casa
    "celular_ip": "",             # vacío = suponer que siempre está en casa
    "ausente_min": 10,
    "aviso_fin_min": 5, "aviso_evento_min": 10, "repite_min": 5, "notifica_min": 10,
    "silencio_desde": "22:30", "silencio_hasta": "07:00",
    "ejercicio_hasta": "21:00", "quehacer_hasta": "22:00", "trabajo_max_min": 360,
    "palabras_silencio": "entrevista, interview, llamada, reunion, junta",
    "hora_plantilla": "06:45",
}
DE_LA_CASA = {"modo", "bocinas", "url_bocinas", "url_celular"}  # los decide el panel principal para todos
HORAS = {"silencio_desde", "silencio_hasta", "ejercicio_hasta", "quehacer_hasta", "hora_plantilla"}
TOPES = {"ausente_min": 120, "aviso_fin_min": 120, "aviso_evento_min": 240, "repite_min": 60,
         "notifica_min": 120, "trabajo_max_min": 1440}
CAMPOS = ["id", "inicio", "fin", "titulo", "tipo", "lugar", "detalle", "pasos", "indispensable",
          "estado", "confirmado", "recorridos", "autor"]

ESQUEMA = """
CREATE TABLE IF NOT EXISTS bloques(
  id INTEGER PRIMARY KEY AUTOINCREMENT, inicio TEXT NOT NULL, fin TEXT NOT NULL,
  titulo TEXT NOT NULL, tipo TEXT NOT NULL, lugar TEXT NOT NULL, detalle TEXT NOT NULL,
  pasos TEXT NOT NULL, indispensable INTEGER NOT NULL DEFAULT 0,
  estado TEXT NOT NULL DEFAULT 'pendiente', confirmado INTEGER NOT NULL DEFAULT 0,
  recorridos INTEGER NOT NULL DEFAULT 0, autor TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS eventos(
  origen INTEGER, uid TEXT, inicio TEXT, fin TEXT, titulo TEXT, todo_el_dia INTEGER);
CREATE TABLE IF NOT EXISTS dichos(clave TEXT PRIMARY KEY, cuando TEXT);
CREATE TABLE IF NOT EXISTS historial(
  id INTEGER PRIMARY KEY AUTOINCREMENT, cuando TEXT, autor TEXT, que TEXT, texto TEXT);
CREATE TABLE IF NOT EXISTS versiones(
  id INTEGER PRIMARY KEY AUTOINCREMENT, cuando TEXT, autor TEXT, que TEXT, bloques TEXT);
CREATE TABLE IF NOT EXISTS kv(clave TEXT PRIMARY KEY, valor TEXT);
CREATE TABLE IF NOT EXISTS agua(
  id INTEGER PRIMARY KEY AUTOINCREMENT, fecha TEXT NOT NULL, cuando TEXT NOT NULL, ml INTEGER NOT NULL);
"""

AGUA_DESDE, AGUA_HASTA = "07:00", "22:30"  # ventana del ritmo: lo que debería llevar tomado a cada hora
AGUA_META = 2600                            # ml al día por defecto (35 ml por kilo con 74 kg)
AGUA_ATRASO = 250                           # se considera atraso solo si falta esto o más contra el ritmo


class Invalido(ValueError):
    """Error que se le puede enseñar tal cual a quien llamó."""


def _hora(texto):
    try:
        return datetime.strptime(texto, "%H:%M").time()
    except (ValueError, TypeError):
        raise Invalido(f"Hora inválida: {texto!r}. Usa HH:MM en 24 horas.") from None


def _fecha(texto):
    try:
        return date.fromisoformat(texto)
    except (ValueError, TypeError):
        raise Invalido(f"Fecha inválida: {texto!r}. Usa AAAA-MM-DD.") from None


def _sin_acentos(texto):
    return str(texto).lower().translate(str.maketrans("áéíóú", "aeiou"))


def _dt(texto):
    return datetime.strptime(texto, FMT)


def ip_privada(texto):
    try:
        return ipaddress.ip_address(texto).is_private
    except ValueError:
        return False


def _revisar_bocinas(lista):
    if not isinstance(lista, list):
        raise Invalido("bocinas debe ser una lista")
    limpias = []
    for b in lista:
        if not isinstance(b, dict) or not str(b.get("nombre") or "").strip():
            raise Invalido("Cada bocina lleva nombre, lugar, ip, volumen y solo_si_libre")
        if b.get("lugar") not in ("arriba", "abajo"):
            raise Invalido("lugar de la bocina debe ser 'arriba' o 'abajo'")
        if not ip_privada(b.get("ip")):
            raise Invalido("ip debe ser una dirección de tu red, por ejemplo 192.168.1.50")
        v = b.get("volumen", 45)
        if type(v) is not int or not 0 <= v <= 100:
            raise Invalido("volumen debe ser un entero de 0 a 100")
        limpias.append({"nombre": str(b["nombre"]).strip(), "lugar": b["lugar"], "ip": b["ip"],
                        "volumen": v, "solo_si_libre": bool(b.get("solo_si_libre", False))})
    if len({b["nombre"] for b in limpias}) != len(limpias):
        raise Invalido("Dos bocinas tienen el mismo nombre")
    return limpias


class Nucleo:
    def __init__(self, ruta, reloj=None, casa=None):
        """Una base por persona. `casa` es el núcleo principal, de donde salen los ajustes compartidos."""
        self.casa = casa
        self.tz = ZoneInfo(os.environ.get("TZ") or "America/Mexico_City")
        self._reloj = reloj or (lambda: datetime.now(self.tz).replace(tzinfo=None))
        self._lock = threading.RLock()
        self._db = sqlite3.connect(ruta, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(ESQUEMA)

    # --- utilidades -----------------------------------------------------
    def ahora(self):
        return self._reloj()

    def hoy(self):
        return self.ahora().date().isoformat()

    def _q(self, sql, *args):
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args).fetchall()]

    @contextmanager
    def _tx(self):
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    @contextmanager
    def _cambio(self, autor, que, texto=""):
        """Transacción que guarda cómo estaban los bloques antes, para poder deshacer."""
        with self._tx():
            self._q("INSERT INTO versiones(cuando,autor,que,bloques) VALUES(?,?,?,?)",
                    self.ahora().strftime(FMT), autor, f"{que} {texto}".strip(),
                    json.dumps(self._q("SELECT * FROM bloques WHERE fin>=?",
                                       (self.ahora() - timedelta(days=2)).strftime(FMT)), ensure_ascii=False))
            self._q("DELETE FROM versiones WHERE id<=(SELECT max(id)-50 FROM versiones)")
            yield
            self._sin_encimar()
            self.anotar(autor, que, texto)

    def kv(self, clave, defecto=None):
        filas = self._q("SELECT valor FROM kv WHERE clave=?", clave)
        return json.loads(filas[0]["valor"]) if filas else defecto

    def guardar_kv(self, clave, valor):
        self._q("INSERT OR REPLACE INTO kv VALUES(?,?)", clave, json.dumps(valor, ensure_ascii=False))

    def anotar(self, autor, que, texto=""):
        self._q("INSERT INTO historial(cuando,autor,que,texto) VALUES(?,?,?,?)",
                self.ahora().strftime("%Y-%m-%dT%H:%M:%S"), autor, que, texto)

    def historial(self, limite=30):
        return self._q("SELECT cuando,autor,que,texto FROM historial ORDER BY id DESC LIMIT ?",
                       max(1, min(int(limite), 200)))

    # --- agua (solo de la primera persona; el servidor lo exige) -------------
    def meta_agua(self):
        return self.kv("meta_agua", AGUA_META)

    def fijar_meta_agua(self, ml, autor):
        if type(ml) is not int or not 250 <= ml <= 10000:
            raise Invalido("La meta de agua debe ser un entero entre 250 y 10000 ml")
        with self._tx():
            self.guardar_kv("meta_agua", ml)
            self.anotar(autor, "meta_agua", f"{ml} ml al día")
        return self.estado_agua()

    def registrar_agua(self, ml, autor):
        if type(ml) is not int or not 1 <= ml <= 3000:
            raise Invalido("El agua se registra en ml: un entero entre 1 y 3000 (un vaso son unos 250)")
        with self._tx():
            self._q("INSERT INTO agua(fecha,cuando,ml) VALUES(?,?,?)",
                    self.hoy(), self.ahora().strftime("%Y-%m-%dT%H:%M:%S"), ml)
            self.anotar(autor, "agua", f"+{ml} ml")
        return self.estado_agua()

    def deshacer_agua(self, autor):
        filas = self._q("SELECT id,ml FROM agua WHERE fecha=? ORDER BY id DESC LIMIT 1", self.hoy())
        if not filas:
            raise Invalido("Hoy no hay registro de agua que deshacer")
        with self._tx():
            self._q("DELETE FROM agua WHERE id=?", filas[0]["id"])
            self.anotar(autor, "agua", f"deshecho: -{filas[0]['ml']} ml")
        return self.estado_agua()

    def _agua_esperada(self, fecha, meta):
        """Lo que debería llevar tomado a esta hora, repartiendo la meta entre AGUA_DESDE y AGUA_HASTA."""
        if fecha < self.hoy():
            return meta
        if fecha > self.hoy():
            return 0
        dia = self.ahora().date()
        ini = datetime.combine(dia, _hora(AGUA_DESDE))
        fin = datetime.combine(dia, _hora(AGUA_HASTA))
        if self.ahora() <= ini:
            return 0
        if self.ahora() >= fin:
            return meta
        return round(meta * (self.ahora() - ini) / (fin - ini))

    def estado_agua(self, fecha=None):
        fecha = fecha or self.hoy()
        _fecha(fecha)
        filas = self._q("SELECT cuando,ml FROM agua WHERE fecha=? ORDER BY id", fecha)
        total = sum(f["ml"] for f in filas)
        meta = self.meta_agua()
        esperado = self._agua_esperada(fecha, meta)
        falta = max(0, esperado - total)
        return {"fecha": fecha, "total_ml": total, "meta_ml": meta,
                "porcentaje": round(100 * total / meta) if meta else 0,
                "esperado_ml": esperado, "falta_ml": falta, "atrasado": falta >= AGUA_ATRASO,
                "registros": filas}

    # --- ajustes --------------------------------------------------------
    def ajustes(self):
        propios = {**AJUSTES, **self.kv("ajustes", {})}
        if self.casa:
            comunes = self.casa.ajustes()
            propios.update({k: comunes[k] for k in DE_LA_CASA})
        return propios

    def cambiar_ajustes(self, cambios, autor):
        cambios = dict(cambios)
        for k, v in cambios.items():
            if k not in AJUSTES:
                raise Invalido(f"Ajuste desconocido: {k}. Existen: {sorted(AJUSTES)}")
            if self.casa and k in DE_LA_CASA:
                raise Invalido(f"{k} se cambia desde el panel principal")
            if k == "modo" and v not in ("sombra", "real"):
                raise Invalido("modo debe ser sombra o real")
            if k in HORAS:
                _hora(v)
            elif k in TOPES and (type(v) is not int or not 0 <= v <= TOPES[k]):
                raise Invalido(f"{k} debe ser un entero de 0 a {TOPES[k]}")
            elif k == "bocinas":
                cambios[k] = _revisar_bocinas(v)
            elif k in ("oir_en_panel", "en_vivo") and type(v) is not bool:
                raise Invalido(f"{k} debe ser true o false")
            elif k == "celular_ip" and v and not ip_privada(v):
                raise Invalido("celular_ip debe ser una dirección de tu red")
            elif k.startswith("url_") and v and not str(v).startswith(("http://", "https://")):
                raise Invalido(f"{k} debe empezar con http:// o https://")
            elif k == "palabras_silencio" and not isinstance(v, str):
                raise Invalido("palabras_silencio es un texto separado por comas")
        with self._tx():
            self.guardar_kv("ajustes", {**self.kv("ajustes", {}), **cambios})
            self.anotar(autor, "ajustes", json.dumps(cambios, ensure_ascii=False))
        return self.ajustes()

    # --- lectura --------------------------------------------------------
    @staticmethod
    def _leer(f):
        return {**f, "pasos": json.loads(f["pasos"]), "indispensable": bool(f["indispensable"]),
                "confirmado": bool(f["confirmado"])}

    def bloque(self, id):
        filas = self._q("SELECT * FROM bloques WHERE id=?", id)
        if not filas:
            raise Invalido(f"No existe el bloque {id}")
        return self._leer(filas[0])

    def bloques(self, fecha):
        _fecha(fecha)
        return [self._leer(f) for f in self._q(
            "SELECT * FROM bloques WHERE substr(inicio,1,10)=? ORDER BY inicio", fecha)]

    def eventos(self, fecha):
        fin = (_fecha(fecha) + timedelta(days=1)).isoformat()
        return self._q("SELECT inicio,fin,titulo,todo_el_dia FROM eventos "
                       "WHERE inicio<? AND fin>? ORDER BY inicio", fin, fecha + "T00:00")

    def ver_dia(self, fecha):
        bs, evs = self.bloques(fecha), self.eventos(fecha)
        choques = [f"'{b['titulo']}' choca con el evento '{e['titulo']}' ({e['inicio'][11:]})"
                   for b in bs for e in evs
                   if b["estado"] == "pendiente" and not e["todo_el_dia"]
                   and b["inicio"] < e["fin"] and e["inicio"] < b["fin"]]
        return {"fecha": fecha, "dia": DIAS[_fecha(fecha).weekday()],
                "ahora": self.ahora().strftime(FMT), "bloques": bs, "eventos": evs, "choques": choques}

    def ver_casa(self, dia=0):
        """Lo que muestra la pantalla del refri: el día completo, todos los tipos de bloque.
        Cada bloque lleva su tipo: el refri pinta los de tipo «evento» como una raya
        con su hora y su nombre, sin nada que completar; los demás son tareas."""
        return {"ahora": self.ahora().strftime(FMT), "bloques": [
            {k: b[k] for k in ("id", "inicio", "fin", "titulo", "detalle", "estado", "tipo")}
            for b in self.bloques((self.ahora().date() + timedelta(days=dia)).isoformat())]}

    # --- escritura --------------------------------------------------------
    def _normalizar(self, fecha, b):
        dia, titulo = _fecha(fecha), str(b.get("titulo") or "").strip()
        if not titulo:
            raise Invalido("Cada bloque necesita un titulo")
        tipo, lugar = b.get("tipo") or "otro", b.get("lugar") or ""
        if tipo not in TIPOS:
            raise Invalido(f"Tipo desconocido en '{titulo}': {tipo}. Existen: {sorted(TIPOS)}")
        if lugar not in LUGARES:
            raise Invalido("lugar debe ser arriba, abajo, fuera o vacío")
        ini = datetime.combine(dia, _hora(b.get("inicio")))
        fin = datetime.combine(dia, _hora(b.get("fin")))
        if fin == ini:
            raise Invalido(f"'{titulo}' empieza y termina a la misma hora")
        if fin < ini:  # cruza la medianoche
            fin += timedelta(days=1)
        if fin - ini > timedelta(hours=16):
            raise Invalido(f"'{titulo}' dura más de 16 horas; revisa inicio y fin")
        dur, pasos = (fin - ini).total_seconds() / 60, []
        for p in b.get("pasos") or []:
            try:
                minuto, texto = int(p["minuto"]), str(p["texto"]).strip()
            except (KeyError, TypeError, ValueError):
                raise Invalido("Cada paso lleva 'minuto' (número) y 'texto'") from None
            if not 0 <= minuto < dur or not texto:
                raise Invalido(f"Paso fuera de '{titulo}': minuto {minuto} de {dur:.0f}, o texto vacío")
            pasos.append({"minuto": minuto, "texto": texto})
        return {"inicio": ini.strftime(FMT), "fin": fin.strftime(FMT), "titulo": titulo, "tipo": tipo,
                "lugar": lugar, "detalle": str(b.get("detalle") or ""),
                "pasos": sorted(pasos, key=lambda p: p["minuto"]), "indispensable": bool(b.get("indispensable"))}

    def _insertar(self, b, autor):
        with self._lock:
            return self._db.execute(
                "INSERT INTO bloques(inicio,fin,titulo,tipo,lugar,detalle,pasos,indispensable,autor) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (b["inicio"], b["fin"], b["titulo"], b["tipo"], b["lugar"], b["detalle"],
                 json.dumps(b["pasos"], ensure_ascii=False), int(b["indispensable"]), autor)).lastrowid

    def _poner(self, id, **campos):
        self._q(f"UPDATE bloques SET {','.join(k + '=?' for k in campos)} WHERE id=?", *campos.values(), id)

    def _sin_encimar(self):
        choque = self._q(
            "SELECT a.titulo t1,a.inicio i1,b.titulo t2,b.inicio i2 FROM bloques a JOIN bloques b "
            "ON a.id<b.id AND a.inicio<b.fin AND b.inicio<a.fin "
            "WHERE a.estado='pendiente' AND b.estado='pendiente' LIMIT 1")
        if choque:
            c = choque[0]
            raise Invalido(f"Se enciman '{c['t1']}' ({c['i1']}) y '{c['t2']}' ({c['i2']}). No se guardó nada.")

    @staticmethod
    def _protegido(b, autor):
        """La IA cambia lo que generó una IA; nunca citas ni lo que puso el usuario."""
        return autor not in HUMANOS and (b["tipo"] == "cita" or b["autor"] in HUMANOS)

    def _exigir(self, b, autor):
        if self._protegido(b, autor):
            raise Invalido(f"'{b['titulo']}' es una cita o lo puso el usuario: solo se cambia desde su panel.")

    def _minutos_trabajo(self, fecha, sin=None):
        return sum((_dt(b["fin"]) - _dt(b["inicio"])).total_seconds() / 60 for b in self.bloques(fecha)
                   if b["tipo"] in RECORRE_HOY and b["estado"] in ("pendiente", "hecho", "pasado") and b["id"] != sin)

    def _tope_trabajo(self, fecha, autor):
        tope, van = self.ajustes()["trabajo_max_min"], self._minutos_trabajo(fecha)
        if autor not in HUMANOS and van > tope:
            raise Invalido(f"Trabajo y estudio suman {van:.0f} minutos y el máximo es {tope}. No se guardó nada.")

    def planear_dia(self, fecha, bloques, autor):
        """Reemplaza lo que aún no empieza y puso una IA. Conserva citas, lo del usuario y lo recorrido."""
        nuevos = [self._normalizar(fecha, b) for b in bloques]
        _fecha(fecha)
        with self._cambio(autor, "planear_dia", f"{fecha}: {len(nuevos)} bloques"):
            for b in self.bloques(fecha):
                if (b["inicio"] > self.ahora().strftime(FMT) and b["estado"] == "pendiente"
                        and not b["recorridos"] and not self._protegido(b, autor)):
                    self._q("DELETE FROM bloques WHERE id=?", b["id"])
            for b in nuevos:
                self._insertar(b, autor)
            self._tope_trabajo(fecha, autor)
        return self.ver_dia(fecha)

    def agregar_bloque(self, fecha, bloque, autor):
        b = self._normalizar(fecha, bloque)
        with self._cambio(autor, "agregar_bloque", f"{b['inicio']} {b['titulo']}"):
            id = self._insertar(b, autor)
            self._tope_trabajo(fecha, autor)
        return self.bloque(id)

    def cambiar_bloque(self, id, cambios, autor):
        v = self.bloque(id)
        self._exigir(v, autor)
        base = {**v, "inicio": v["inicio"][11:], "fin": v["fin"][11:]}
        fecha = cambios.get("fecha") or v["inicio"][:10]
        b = self._normalizar(fecha, {**base, **{k: x for k, x in cambios.items() if x is not None}})
        with self._cambio(autor, "cambiar_bloque", f"{id}: {b['inicio']} {b['titulo']}"):
            self._poner(id, **{**b, "pasos": json.dumps(b["pasos"], ensure_ascii=False)})
            self._tope_trabajo(fecha, autor)
        return self.bloque(id)

    def borrar_bloque(self, id, autor):
        b = self.bloque(id)
        self._exigir(b, autor)
        with self._cambio(autor, "borrar_bloque", f"{b['inicio']} {b['titulo']}"):
            self._q("DELETE FROM bloques WHERE id=?", id)
        return {"borrado": b}

    def marcar_bloque(self, id, estado, autor):
        """voy = ya lo empecé: deja de insistir. hecho, saltado y pendiente cambian el estado."""
        if estado not in ("voy", "pendiente", "hecho", "saltado"):
            raise Invalido("estado debe ser voy, pendiente, hecho o saltado")
        b = self.bloque(id)
        self._exigir(b, autor)
        with self._cambio(autor, "marcar_bloque", f"{b['titulo']}: {estado}"):
            if estado == "voy":
                self._poner(id, confirmado=1, pasos=json.dumps(self._pasos_desde_ahora(b), ensure_ascii=False))
            else:
                self._poner(id, estado=estado, confirmado=int(estado == "hecho"))
        return self.bloque(id)

    def _pasos_desde_ahora(self, b):
        """Si empezó tarde, los pasos se dictan desde que dijo «voy», no desde la hora planeada."""
        tarde = int((self.ahora() - _dt(b["inicio"])).total_seconds() // 60)
        dur = (_dt(b["fin"]) - _dt(b["inicio"])).total_seconds() / 60
        if b["confirmado"] or tarde < 1:
            return b["pasos"]
        return [{**p, "minuto": p["minuto"] + tarde} for p in b["pasos"] if p["minuto"] + tarde < dur]

    def deshacer(self, autor):
        with self._tx():
            v = self._q("SELECT * FROM versiones ORDER BY id DESC LIMIT 1")
            if not v:
                raise Invalido("No hay nada que deshacer")
            v = v[0]
            if autor not in HUMANOS and v["autor"] in HUMANOS:
                raise Invalido("El último cambio lo hizo el usuario: solo se deshace desde su panel.")
            desde = (_dt(v["cuando"]) - timedelta(days=2)).strftime(FMT)
            self._q("DELETE FROM bloques WHERE fin>=?", desde)
            for b in json.loads(v["bloques"]):
                self._q(f"INSERT INTO bloques({','.join(CAMPOS)}) VALUES({','.join('?' * len(CAMPOS))})",
                        *(b[c] for c in CAMPOS))
            self._q("DELETE FROM versiones WHERE id=?", v["id"])
            self.anotar(autor, "deshacer", f"{v['que']} (de {v['autor']})")
        return {"deshecho": v["que"], "de": v["autor"], "cuando": v["cuando"]}

    # --- acomodar -------------------------------------------------------
    def _limite(self, tipo, dia):
        aj = self.ajustes()
        hora = _hora(aj.get(f"{tipo}_hasta") or aj["silencio_desde"])
        if tipo not in RECORRE and _hora(aj["silencio_desde"]) <= _hora(aj["silencio_hasta"]):
            return datetime.combine(dia, datetime.min.time()) + timedelta(days=1)  # duerme pasada la medianoche
        return datetime.combine(dia, hora)

    def _ocupado(self, dia, sin=()):
        f = dia.isoformat()
        ayer = (dia - timedelta(days=1)).isoformat()
        return sorted([(_dt(b["inicio"]), _dt(b["fin"])) for b in self.bloques(ayer) + self.bloques(f)
                       if b["estado"] == "pendiente" and b["id"] not in sin]
                      + [(_dt(e["inicio"]), _dt(e["fin"])) for e in self.eventos(f) if not e["todo_el_dia"]])

    @staticmethod
    def _hueco(desde, dur, ocupado, limite):
        ini = desde
        for a, b in ocupado:
            if a < ini + dur and ini < b:
                ini = b
        return ini if ini + dur <= limite else None

    def _mover(self, b, ini):
        dur = _dt(b["fin"]) - _dt(b["inicio"])
        self._poner(b["id"], inicio=ini.strftime(FMT), fin=(ini + dur).strftime(FMT),
                    estado="pendiente", confirmado=0, recorridos=b["recorridos"] + 1)

    def _reubicar(self, b, desde, hoy_tambien=True):
        """Busca otro lugar según el tipo. Devuelve qué pasó, para contárselo al usuario."""
        dur, dia = _dt(b["fin"]) - _dt(b["inicio"]), desde.date()
        if b["recorridos"] < MAX_RECORRIDOS:
            if hoy_tambien and b["tipo"] in RECORRE | RECORRE_HOY | {"comida"}:
                cabe = (b["tipo"] not in RECORRE_HOY or self._minutos_trabajo(dia.isoformat(), sin=b["id"])
                        + dur.total_seconds() / 60 <= self.ajustes()["trabajo_max_min"])
                ini = cabe and self._hueco(desde, dur, self._ocupado(dia, {b["id"]}), self._limite(b["tipo"], dia))
                if ini:
                    self._mover(b, ini)
                    return f"{b['titulo']} pasó a las {ini:%H:%M}"
            if b["tipo"] in RECORRE:
                man = dia + timedelta(days=1)
                for hora in (_dt(b["inicio"]).time(), _hora(self.ajustes()["silencio_hasta"])):
                    ini = self._hueco(datetime.combine(man, hora), dur, self._ocupado(man, {b["id"]}),
                                      self._limite(b["tipo"], man))
                    if ini:
                        self._mover(b, ini)
                        return f"{b['titulo']} pasó a mañana a las {ini:%H:%M}"
        self._poner(b["id"], estado="saltado")
        return f"{b['titulo']} se saltó"

    def _empujar(self, cursor, saltar=()):
        """Recorre lo que sigue hoy solo lo necesario: los huecos libres absorben el atraso."""
        dia = cursor.date()
        n = self.ahora().strftime(FMT)
        futuros = [b for b in self.bloques(self.hoy())
                   if b["estado"] == "pendiente" and b["inicio"] > n and b["id"] not in saltar]
        quietos = [b for b in futuros if b["tipo"] in FIJOS]
        fijos = sorted([(_dt(b["inicio"]), _dt(b["fin"])) for b in quietos]
                       + [(_dt(e["inicio"]), _dt(e["fin"])) for e in self.eventos(self.hoy()) if not e["todo_el_dia"]])
        for b in quietos:
            if _dt(b["inicio"]) < cursor:
                raise Invalido(f"No cabe: chocaría con '{b['titulo']}' a las {b['inicio'][11:]}. No se movió nada.")
        notas, sin_lugar = [], []
        for b in futuros:
            if b in quietos:
                continue
            ini, fin = _dt(b["inicio"]), _dt(b["fin"])
            dur = fin - ini
            if b["tipo"] in ELASTICOS:
                nuevo = max(ini, cursor)
                if nuevo == ini:
                    cursor = max(cursor, fin)
                elif fin - nuevo >= dur / 2:
                    pasos = [p for p in b["pasos"] if timedelta(minutes=p["minuto"]) < fin - nuevo]
                    self._poner(b["id"], inicio=nuevo.strftime(FMT), pasos=json.dumps(pasos, ensure_ascii=False))
                    notas.append(f"{b['titulo']} empieza a las {nuevo:%H:%M}")
                    cursor = fin
                else:
                    self._poner(b["id"], estado="saltado")
                    notas.append(f"{b['titulo']} se saltó")
                continue
            if ini >= cursor:
                cursor = fin
                continue
            nuevo = self._hueco(cursor, dur, fijos, self._limite(b["tipo"], dia))
            if nuevo is None:
                self._poner(b["id"], estado="saltado")  # se reubica al final, cuando ya se sabe qué quedó libre
                sin_lugar.append(b)
                continue
            self._poner(b["id"], inicio=nuevo.strftime(FMT), fin=(nuevo + dur).strftime(FMT))
            notas.append(f"{b['titulo']} pasó a las {nuevo:%H:%M}")
            cursor = nuevo + dur
        for b in sin_lugar:
            notas.append(self._reubicar(b, cursor, hoy_tambien=False))
        return notas

    def mas_tiempo(self, minutos, autor, id=None):
        """Bloque en curso sin empezar: se atrasa. En curso y confirmado: se alarga. Lo demás se acomoda."""
        if type(minutos) is not int or not 1 <= minutos <= 240:
            raise Invalido("minutos debe ser un entero de 1 a 240")
        ahora = self.ahora().replace(second=0, microsecond=0)
        n, d = ahora.strftime(FMT), timedelta(minutes=minutos)
        with self._cambio(autor, "mas_tiempo", f"{minutos} min"):
            pend = [b for b in self.bloques(self.hoy()) if b["estado"] == "pendiente" and b["fin"] > n]
            b = next((x for x in pend if x["id"] == id), None) if id else (pend[0] if pend else None)
            if not b:
                raise Invalido("Ese bloque ya terminó o no es de hoy" if id else "Ya no queda nada pendiente hoy")
            self._exigir(b, autor)
            ini, fin = _dt(b["inicio"]), _dt(b["fin"])
            if ini <= ahora and (b["confirmado"] or b["tipo"] not in PIDE_RESPUESTA):
                fin += d
            else:
                nuevo = max(ini, ahora) + d
                ini, fin = nuevo, nuevo + (fin - ini)
            if fin > self._limite(b["tipo"], ahora.date()) and b["tipo"] in RECORRE:
                raise Invalido(f"'{b['titulo']}' terminaría demasiado tarde. Mejor sáltalo o pásalo a mañana.")
            for a, z in ((_dt(e["inicio"]), _dt(e["fin"])) for e in self.eventos(self.hoy()) if not e["todo_el_dia"]):
                if ini < z and a < fin and a > ahora:
                    raise Invalido(f"No cabe: tienes un evento a las {a:%H:%M}. No se movió nada.")
            self._poner(b["id"], inicio=ini.strftime(FMT), fin=fin.strftime(FMT))
            notas = self._empujar(fin, {b["id"]})
        return {"cambios": notas, "dia": self.ver_dia(self.hoy())}

    def hoy_no_puedo(self, autor):
        """Deja solo citas, stream, comidas y lo indispensable. Ejercicio y quehacer pasan a mañana."""
        n, notas = self.ahora().strftime(FMT), []
        with self._cambio(autor, "hoy_no_puedo"):
            for b in self.bloques(self.hoy()):
                if (b["estado"] == "pendiente" and b["fin"] > n and not b["indispensable"]
                        and b["tipo"] not in FIJOS | {"comida"} and not self._protegido(b, autor)):
                    notas.append(self._reubicar(b, self.ahora(), hoy_tambien=False))
        return {"cambios": notas, "dia": self.ver_dia(self.hoy())}

    def acomodar_eventos(self):
        """Un evento del calendario reserva su hora: lo que puso una IA y aún no empieza se quita de en medio."""
        n = self.ahora().strftime(FMT)
        evs = [e for e in self.eventos(self.hoy()) if not e["todo_el_dia"] and e["fin"] > n]
        choca = lambda b: any(b["inicio"] < e["fin"] and e["inicio"] < b["fin"] for e in evs)
        malos = [b for b in self.bloques(self.hoy()) if b["estado"] == "pendiente" and b["inicio"] > n
                 and b["tipo"] not in FIJOS and not self._protegido(b, "sistema") and choca(b)]
        if not malos:
            return []
        with self._cambio("sistema", "acomodar_eventos", ", ".join(b["titulo"] for b in malos)):
            notas = [self._reubicar(b, _dt(b["inicio"])) for b in malos]
        for t in notas:
            self.anotar("sistema", "recorrido", t)
        return notas

    def en_curso(self):
        """El bloque de este momento y el título del que sigue."""
        n, bs = self.ahora().strftime(FMT), [b for b in self.bloques(self.hoy()) if b["estado"] == "pendiente"]
        return (next((b for b in bs if b["inicio"] <= n < b["fin"]), None),
                next((f"{b['titulo']} a las {b['inicio'][11:]}" for b in bs if b["inicio"] > n), None))

    def cerrar_vencidos(self):
        """Lo que terminó sin marcarse. No contestar no cuenta como incumplir."""
        ahora, notas = self.ahora().replace(second=0, microsecond=0), []
        viejos = [self._leer(f) for f in self._q(
            "SELECT * FROM bloques WHERE estado='pendiente' AND fin<=? ORDER BY inicio",
            (ahora - timedelta(minutes=1)).strftime(FMT))]
        if not viejos:
            return notas
        with self._cambio("sistema", "cerrar_vencidos", ", ".join(b["titulo"] for b in viejos)):
            for b in viejos:
                if b["tipo"] in PIDE_RESPUESTA and not b["confirmado"] and self.ajustes()["modo"] == "real":
                    notas.append(self._reubicar(b, ahora + timedelta(minutes=5)))
                else:
                    self._poner(b["id"], estado="pasado")
        for t in notas:
            self.anotar("sistema", "recorrido", t)
        return notas

    # --- plantillas y calendario ------------------------------------------
    def guardar_plantilla(self, dia, bloques, autor):
        dia = _sin_acentos(dia)
        if dia not in DIAS:
            raise Invalido(f"Día inválido. Usa uno de {DIAS}.")
        for b in bloques:
            self._normalizar("2026-01-05", b)
        with self._tx():
            self.guardar_kv("plantillas", {**self.kv("plantillas", {}), dia: bloques})
            self.anotar(autor, "guardar_plantilla", f"{dia}: {len(bloques)} bloques")
        return self.kv("plantillas")

    def aplicar_plantilla_si_falta(self):
        ahora, hoy = self.ahora(), self.hoy()
        if ahora.time() < _hora(self.ajustes()["hora_plantilla"]) or self.kv("plantilla_revisada") == hoy:
            return
        self.guardar_kv("plantilla_revisada", hoy)
        base = self.kv("plantillas", {}).get(DIAS[ahora.weekday()])
        if not base or any(not b["recorridos"] and b["autor"] not in HUMANOS for b in self.bloques(hoy)):
            return
        ocupado, caben = self._ocupado(ahora.date()), []
        for b in base:
            x = self._normalizar(hoy, b)
            i, f = _dt(x["inicio"]), _dt(x["fin"])
            if i >= ahora.replace(second=0, microsecond=0) and not any(i < z and a < f for a, z in ocupado):
                caben.append(b)
        try:
            self.planear_dia(hoy, caben, "plantilla")
        except Invalido as e:
            self.anotar("sistema", "fallo plantilla", str(e))

    def guardar_eventos(self, origen, eventos):
        with self._tx():
            self._q("DELETE FROM eventos WHERE origen=?", origen)
            for e in eventos:
                self._q("INSERT INTO eventos VALUES(?,?,?,?,?,?)", origen, e["uid"], e["inicio"],
                        e["fin"], e["titulo"], int(e["todo_el_dia"]))

    # --- avisos ---------------------------------------------------------
    def avisos(self, desde, hasta):
        """Avisos entre dos momentos, calculados del horario actual: mover un bloque mueve su aviso."""
        aj, salida = self.ajustes(), []

        def pon(b, tipo, cuando, texto, via="voz", botones=()):
            salida.append({"clave": f"b{b['id']}:{tipo}:{cuando.strftime(FMT)}", "cuando": cuando, "texto": texto,
                           "via": via, "lugar": b["lugar"], "bloque": b["id"], "botones": list(botones),
                           "ventana": {"inicio": min(RESCATE, _dt(b["fin"]) - cuando),
                                       "cita": _dt(b["inicio"]) - cuando}.get(tipo, VENTANA)})
        filas = [self._leer(f) for f in self._q(
            "SELECT * FROM bloques WHERE estado IN ('pendiente','pasado') AND inicio<=? AND fin>=? ORDER BY inicio",
            (hasta + timedelta(days=1)).strftime(FMT), (desde - timedelta(days=1)).strftime(FMT))]
        inicios = {b["inicio"]: b["titulo"] for b in filas if b["estado"] == "pendiente"}
        for b in filas:
            ini, fin, t = _dt(b["inicio"]), _dt(b["fin"]), b["titulo"]
            dur, sigue, pide = fin - ini, inicios.get(b["fin"]), b["tipo"] in PIDE_RESPUESTA
            if pide and b["confirmado"]:
                pon(b, "lohiciste", fin, f"Terminó {t}. ¿Lo hiciste?", "notif", ("hecho", "saltado"))
            if b["tipo"] == "cita":
                if aj["aviso_evento_min"]:
                    pon(b, "cita", ini - timedelta(minutes=aj["aviso_evento_min"]),
                        f"En {aj['aviso_evento_min']} minutos: {t}. {b['detalle']}".strip())
                continue
            pon(b, "inicio", ini, f"Es hora de {t}. {b['detalle']}".strip(),
                botones=("voy", "mas15", "saltado") if pide else ())
            if pide and not b["confirmado"]:
                for clave, m, via, texto in (("repite", aj["repite_min"], "voz", f"Te recuerdo: {t}."),
                                             ("notifica", aj["notifica_min"], "notif", f"Sigue pendiente: {t}")):
                    if m and timedelta(minutes=m) < dur:
                        pon(b, clave, ini + timedelta(minutes=m), texto, via, ("voy", "mas15", "saltado"))
            for i, p in enumerate(b["pasos"]):
                if b["confirmado"] or not pide or p["minuto"] == 0:  # no dicta ejercicios a un cuarto vacío
                    pon(b, f"paso{i}", ini + timedelta(minutes=p["minuto"]), p["texto"])
            m = aj["aviso_fin_min"]
            if m and dur > timedelta(minutes=2 * m) and (b["confirmado"] or not pide):
                pon(b, "porterminar", fin - timedelta(minutes=m),
                    ("Queda 1 minuto" if m == 1 else f"Quedan {m} minutos") + f" de {t}."
                    + (f" Después sigue {sigue}." if sigue else ""))
        m = aj["aviso_evento_min"]
        for e in self._q("SELECT * FROM eventos WHERE todo_el_dia=0") if m else ():
            salida.append({"clave": f"e{e['uid']}:{e['inicio']}:{m}", "via": "voz", "lugar": "", "bloque": None,
                           "cuando": _dt(e["inicio"]) - timedelta(minutes=m), "botones": [],
                           "ventana": timedelta(minutes=m),
                           "texto": f"En {m} minutos tienes {e['titulo']}."})
        return sorted((a for a in salida if desde <= a["cuando"] <= hasta), key=lambda a: a["cuando"])

    def pendientes(self):
        ahora = self.ahora()
        dichos = {f["clave"] for f in self._q("SELECT clave FROM dichos")}
        toca = [a for a in self.avisos(ahora - RESCATE, ahora)
                if a["clave"] not in dichos and ahora - a["cuando"] <= a["ventana"]]
        tarde = {a["bloque"] for a in toca if ":inicio:" in a["clave"] and ahora - a["cuando"] > VENTANA}
        for a in toca:
            if ahora - a["cuando"] > VENTANA and ":inicio:" in a["clave"]:
                a["texto"] = f"Desde las {a['cuando']:%H:%M} toca" + a["texto"].removeprefix("Es hora de").rstrip()
            elif ahora - a["cuando"] > VENTANA:
                a["texto"] = a["texto"].replace(a["texto"].split(" minutos")[0], f"En {self._faltan(a, ahora)}", 1)
        # Si el de empezar llegó tarde, no repetir enseguida el mismo recordatorio.
        sobra = [a for a in toca if a["bloque"] in tarde and (":repite:" in a["clave"] or ":notifica:" in a["clave"])]
        for a in toca:
            a["cubre"] = [x["clave"] for x in sobra if x["bloque"] == a["bloque"]] if ":inicio:" in a["clave"] else []
        return [a for a in toca if a not in sobra]

    def _faltan(self, a, ahora):
        inicio = a["cuando"] + timedelta(minutes=self.ajustes()["aviso_evento_min"])
        return max(0, int((inicio - ahora).total_seconds() // 60))

    def dar_por_dichos(self, avisos, que, texto=None):
        ahora = self.ahora()
        with self._tx():
            for a in avisos:
                for clave in (a["clave"], *a.get("cubre", ())):
                    self._q("INSERT OR IGNORE INTO dichos VALUES(?,?)", clave, ahora.strftime(FMT))
            self._q("DELETE FROM dichos WHERE cuando<?", (ahora - timedelta(days=7)).strftime(FMT))
            self.anotar("sistema", que, texto or " ".join(a["texto"] for a in avisos))

    def respaldar(self, carpeta, dias=14):
        """Copia íntegra de la base, una por día. Restaurar = parar, copiar de vuelta como midia.db y arrancar."""
        destino = carpeta / f"midia-{self.hoy()}.db"
        if destino.exists():
            return
        carpeta.mkdir(parents=True, exist_ok=True)
        tmp = destino.with_suffix(".tmp")
        tmp.unlink(missing_ok=True)
        with self._lock:
            copia = sqlite3.connect(tmp)
            self._db.backup(copia)
            copia.close()
        os.replace(tmp, destino)
        for viejo in sorted(carpeta.glob("midia-*.db"))[:-dias]:
            viejo.unlink()

    def callado(self):
        ahora, aj = self.ahora(), self.ajustes()
        n, hasta = ahora.strftime(FMT), self.kv("pausa_hasta")
        if hasta and n < hasta:
            return f"en pausa hasta las {hasta[11:]}"
        return self.no_molestar()

    def no_molestar(self):
        """Dormir y citas: también callan los avisos de voz de la otra persona."""
        ahora, aj = self.ahora(), self.ajustes()
        n = ahora.strftime(FMT)
        d, h, t = _hora(aj["silencio_desde"]), _hora(aj["silencio_hasta"]), ahora.time()
        if d != h and ((d <= t < h) if d < h else (t >= d or t < h)):
            return "horas de dormir"
        if self._q("SELECT 1 FROM bloques WHERE tipo='cita' AND estado='pendiente' AND inicio<=? AND fin>?", n, n):
            return "en una cita"
        palabras = [p.strip() for p in _sin_acentos(aj["palabras_silencio"]).split(",") if p.strip()]
        for e in self._q("SELECT titulo FROM eventos WHERE todo_el_dia=0 AND inicio<=? AND fin>?", n, n):
            if any(p in _sin_acentos(e["titulo"]) for p in palabras):
                return "en una cita"
        return None

    def pausar(self, minutos, autor):
        if type(minutos) is not int or not 1 <= minutos <= 1440:
            raise Invalido("minutos debe ser un entero de 1 a 1440")
        hasta = (self.ahora() + timedelta(minutes=minutos)).strftime(FMT)
        self.guardar_kv("pausa_hasta", hasta)
        self.anotar(autor, "pausar", f"hasta {hasta}")
        return {"pausa_hasta": hasta}

    def reanudar(self, autor):
        self.guardar_kv("pausa_hasta", None)
        self.anotar(autor, "reanudar")
        return {"pausa_hasta": None}
