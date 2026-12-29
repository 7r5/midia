"""Lee Google Calendar (u otro) por su dirección secreta iCal. Solo lectura."""
import urllib.request
from datetime import datetime, timedelta

import icalendar
import recurring_ical_events


def bajar(url):
    url = url.replace("webcal://", "https://", 1)
    if not url.startswith("https://"):
        raise ValueError("La dirección del calendario debe ser https")
    with urllib.request.urlopen(url, timeout=30) as r:
        return r.read(20_000_000)


def leer(crudo, desde, dias, tz):
    fmt = "%Y-%m-%dT%H:%M"
    cal, salida = icalendar.Calendar.from_ical(crudo), []
    for e in recurring_ical_events.of(cal).between(desde, desde + timedelta(days=dias)):
        if str(e.get("STATUS", "")).upper() == "CANCELLED":
            continue
        ini, fin = e["DTSTART"].dt, e["DTEND"].dt if "DTEND" in e else e["DTSTART"].dt
        entero = not isinstance(ini, datetime)

        def local(x):
            if not isinstance(x, datetime):
                return datetime(x.year, x.month, x.day)
            return x.astimezone(tz).replace(tzinfo=None) if x.tzinfo else x
        salida.append({"uid": str(e.get("UID", "")), "inicio": local(ini).strftime(fmt),
                       "fin": local(fin).strftime(fmt), "titulo": str(e.get("SUMMARY", "Sin título")),
                       "todo_el_dia": entero})
    return salida
