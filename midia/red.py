"""Encontrar bocinas: por anuncios de la red (mDNS) y, además, preguntando a cada IP. En muchos NAS el puerto de mDNS
ya está ocupado, así que lo primero solo es una ayuda."""
import ipaddress
import logging
import socket
import struct
from concurrent.futures import ThreadPoolExecutor

log = logging.getLogger("midia.red")
CAST = 8009
MAX_IPS = 1024  # hasta una red /22, que usan algunos equipos mesh


def red_local(rutas="/proc/net/route", mia=None):
    """La red de la interfaz con salida a internet, para no buscar en las redes internas de Docker."""
    with open(rutas) as f:
        filas = [linea.split() for linea in f.readlines()[1:]]
    ip = lambda h: socket.inet_ntoa(struct.pack("<L", int(h, 16)))
    salidas = {c[0] for c in filas if c[1] == "00000000" and int(c[3], 16) & 2}
    redes = [ipaddress.ip_network(f"{ip(c[1])}/{ip(c[7])}") for c in filas
             if c[0] in salidas and c[1] != "00000000" and not int(c[3], 16) & 2]
    redes = [r for r in redes if r.is_private and not r.is_link_local and r.prefixlen < 31]
    if not redes:
        raise RuntimeError("No pude saber cuál es tu red. Agrega la bocina por su IP.")
    r = max(redes, key=lambda x: x.prefixlen)
    if r.num_addresses > MAX_IPS:  # red enorme: solo el tramo donde está el servidor
        r = ipaddress.ip_network(f"{mia or _mi_ip(r)}/24", strict=False)
    return r


def _mi_ip(red):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect((str(red[1]), 9))
        return s.getsockname()[0]


def _abierto(ip):
    try:
        socket.create_connection((ip, CAST), timeout=0.8).close()
        return True
    except OSError:
        return False


def datos_bocina(ip):
    """Nombre y modelo, preguntándole al aparato. None si ahí no hay nada que hable Google Cast."""
    if not _abierto(ip):
        return None
    from pychromecast import dial
    d = dial.get_device_info(ip, timeout=6)
    if not d:  # contesta en el puerto, pero no dice quién es
        return {"nombre": f"Aparato {ip}", "modelo": "sin identificar", "ip": ip, "solo_audio": False}
    return {"nombre": d.friendly_name, "modelo": d.model_name, "ip": ip, "solo_audio": d.cast_type == "audio"}


def _por_anuncios():
    import pychromecast
    casts, browser = pychromecast.get_chromecasts(timeout=5, tries=1)
    try:
        return [{"nombre": c.cast_info.friendly_name, "modelo": c.cast_info.model_name, "ip": c.cast_info.host,
                 "solo_audio": c.cast_info.cast_type == "audio"} for c in casts if c.cast_info.port == CAST]
    finally:
        for c in casts:
            c.disconnect(timeout=1)
        browser.stop_discovery()


def _por_ips():
    with ThreadPoolExecutor(128) as ex:
        ips = [str(i) for i in red_local().hosts()]
        vivas = [ip for ip, si in zip(ips, ex.map(_abierto, ips)) if si]
        return [d for d in ex.map(datos_bocina, vivas) if d]


def buscar_bocinas():
    """Junta los dos caminos. Si ninguno pudo buscar, lo dice: no es lo mismo que no haber bocinas."""
    halladas, errores = {}, []
    for camino in (_por_ips, _por_anuncios):
        try:
            for b in camino():
                halladas.setdefault(b["ip"], b)
        except Exception as e:
            log.warning("Búsqueda %s: %s: %s", camino.__name__, type(e).__name__, e)
            errores.append(str(e) or type(e).__name__)
    if len(errores) == 2:
        raise RuntimeError("No pude buscar en la red: " + "; ".join(errores))
    return sorted(halladas.values(), key=lambda b: b["nombre"])
