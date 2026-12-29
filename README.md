# Mi Día

Horario diario con avisos por voz en casa. Corre en el NAS y sigue avisando aunque fallen las IA o internet.
Las reglas están en [docs/reglas.md](docs/reglas.md) y la instalación en [docs/instalacion.md](docs/instalacion.md).

| Dónde | Qué |
|---|---|
| `/` | Panel del celular (clave `panel`) |
| `/refri` | Tablero de cocina; solo ve quehaceres y comidas, se conecta con un código |
| `/mcp` | Para las IA, con `Authorization: Bearer <clave>` o `/mcp/<clave>` |
| `/salud` | Para Uptime Kuma |

- `midia/nucleo.py`: horario y reglas. `motor.py`: el reloj y dónde avisa. `voz.py`: Piper y Google Cast.
  `celular.py`: notificaciones y presencia. `servidor.py`: MCP, API y páginas.
- Pruebas: `pip install -r requirements.txt -r requirements-pruebas.txt && python -m pytest`
- Nada personal en el código: nombre y claves en `.env`; horario, aparatos, IP y reglas propias en `datos/`. Ninguno se sube.
  `pytest` falla si una palabra de `PRIVADO` aparece en el repo.

**Sin probar todavía con aparatos reales:** bocina, tele, notificación, detección de si está en casa
y la imagen de Docker. Ver la lista en la guía de instalación.
