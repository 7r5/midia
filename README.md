# Mi Día

Horario diario con avisos por voz en casa. Corre en el NAS y sigue avisando aunque fallen las IA o internet.
**Si solo lo vas a usar, empieza por [docs/empezar.md](docs/empezar.md)**: tiene los pasos y los mensajes para tu IA.
Las reglas están en [docs/reglas.md](docs/reglas.md) y la instalación en [docs/instalacion.md](docs/instalacion.md).

| Dónde | Qué |
|---|---|
| `/` | Panel del celular (clave `panel`) |
| `/` con clave `panel2` | Panel de la segunda persona, con su propio horario |
| `/refri` | Tablero de cocina con el día completo de los dos; las tareas se tachan y los bloques tipo «evento» salen como una raya, sin nada que completar; se conecta con un código |
| `/mcp` | Para las IA, con `Authorization: Bearer <clave>` o `/mcp/<clave>` si `CLAVE_EN_RUTA=1` |
| `/salud`, `/salud/todo` | Para Uptime Kuma: si el reloj vive, y si algo falla aunque viva |

- `midia/nucleo.py`: horario y reglas. `motor.py`: el reloj y dónde avisa. `voz.py`: Piper y Google Cast.
  `celular.py`: notificaciones y presencia. `servidor.py`: MCP, API y páginas.
- Pruebas: `pip install -r requirements.txt -r requirements-pruebas.txt && python -m pytest`
- Nada personal en el código: nombre y claves en `.env`; horario, aparatos, IP y reglas propias en `datos/`. Ninguno se sube.
  Antes del primer push: `git config core.hooksPath .githooks`. Revisa archivos y commits, y no deja subir sin lista `PRIVADO`.

**Sin probar todavía con aparatos reales:** bocina, tele, notificación, detección de si está en casa.
La imagen de Docker sí se construye y genera voz en la CI, pero nadie la ha oído. Ver la lista en la guía.
