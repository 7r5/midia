# Instalación en el NAS

Arranca en **modo sombra**: anota en el historial lo que habría dicho, cuándo y dónde, sin hablar ni notificar.
Así puede correr junto a otro sistema de avisos y compararse. Se cambia en el panel, y ese día se apaga el otro.

1. Clonar en un dataset propio y correr `./generar-claves.sh`. En `.env`, llenar `NOMBRE` y `PRIVADO`.
2. En `.env`, poner en `CALENDARIOS` la dirección secreta iCal de Google Calendar (Configuración del calendario >
   Integrar el calendario). Es una contraseña: no va en la bitácora ni en el chat.
3. Revisar que 8787 y 8788 estén libres y correr `docker compose up -d --build`. La voz ya viene en la imagen.
   El contenedor no corre como root: antes, `mkdir -p datos/ntfy && chown -R 1000:1000 datos`.
4. Reservar en el router IP fija para el NAS, las bocinas, la tele y el celular.
5. En el celular, abrir `http://IP-DEL-NAS:8787` y entrar con la clave `panel` de `.env`.
6. Ajustes > Buscar bocinas y teles (si no aparece: «Agregar por IP»). Elegir si cada una está arriba o abajo.
7. Instalar la app **ntfy**, agregar el servidor `http://IP-DEL-NAS:8788` y suscribirse al tema `NTFY_TEMA` de `.env`.
   En Android: Batería > nunca suspender.
8. Desde el celular, en el Wi-Fi: Ajustes > «Usar este teléfono». En ese Wi-Fi, usar siempre la misma MAC para que no cambie la IP.
9. Ajustes > Dar código (pantalla del refri), y abrir `http://IP-DEL-NAS:8787/refri` en su navegador.
10. Uptime Kuma: monitores HTTP a `/salud` y `/salud/todo`.

Los puertos no se abren a internet. Para contestar notificaciones fuera de casa, usar Tailscale en el celular y poner
esa dirección del NAS en el ajuste `url_celular`; ntfy también tiene que alcanzarse por ahí.

## Segunda persona
1. `./generar-claves.sh --segunda`, llenar `NOMBRE_2` (y `CALENDARIOS_2`, si quiere) y `docker compose up -d`.
2. En su celular: la misma dirección, con la clave `panel2`. En ntfy, el tema `NTFY_TEMA_2`.
3. La IA se conecta aparte, con la clave `muse2`. Cada clave solo ve y cambia el horario de su dueño.

Son dos bases separadas. Se comparten las bocinas, el modo sombra y el refri, que se manejan desde el panel principal.
Los avisos dicen el nombre, y si una duerme o está en una cita, los de la otra le llegan al celular.

## Entrar desde fuera, sin clave (Cloudflare Access)
1. **Primero** la aplicación en Access, solo con los correos permitidos. **Después** la ruta del túnel, hacia el puerto 8787.
2. Publicar solo `/`, `/api`, `/api-altavoz`, `/audio`, `/fuentes`, `/iconos` y `/manifiesto`. No `/mcp`, `/refri`, `/casa`,
   `/salud` ni ntfy. `/accion` (botones de notificación) iría sin Access: cada botón lleva firma y vence.
3. En `.env`: `ACCESO_EQUIPO` (NOMBRE.cloudflareaccess.com), `ACCESO_AUD` (la etiqueta AUD de esa aplicación), `CORREO` y
   `CORREO_2`. Luego `docker compose up -d`.

Cada correo abre su propio panel. midia comprueba la firma de Cloudflare: escribir la cabecera a mano no sirve.
Las claves no se borran: son la entrada en la red local, también cuando no hay internet, y las usan las IA.

## Notificación en vivo con barra (app de Home Assistant)
Reemplaza a ntfy en ese celular y agrega lo que toca ahora, con barra, cuenta regresiva y botones. Necesita Android 16 para la barra en vivo.
1. En el celular, la app de Home Assistant con su sesión iniciada y notificaciones permitidas.
2. En Home Assistant, con un usuario administrador: su perfil > Seguridad > **Tokens de larga duración** > crear uno para Mi Día.
3. En `.env`: `HA_URL`, `HA_TOKEN`, `HA_CELULAR` y, si aplica, `HA_CELULAR_2`. El nombre del celular sale en Home Assistant,
   en Herramientas para desarrolladores > Acciones, buscando `notify.mobile_app_`; se escribe sin `notify.`.
4. `docker compose up -d`, y en el panel: Ajustes > **Lo que toca ahora, en vivo**.

El token controla toda la casa: solo vive en `.env`. Los avisos pasan por los servidores de notificaciones de Google.
Para que los botones contesten fuera de casa, la app tiene que alcanzar a Home Assistant (acceso externo o VPN).
En algunos teléfonos hace falta activar «Notificaciones en vivo para todas las aplicaciones» en las opciones de desarrollador.

## Respaldo
Cada día queda una copia en `datos/respaldos/` (14 días). Está en el mismo disco: conviene copiarla fuera del NAS.
Restaurar: `docker compose stop mi-dia`, borrar `datos/midia.db-wal` y `-shm`, copiar el respaldo como `datos/midia.db`
y arrancar.

## Lista de prueba con aparatos reales
- [ ] La bocina se **oye** (que informe «reproduciendo» no basta) y regresa a su volumen.
- [ ] Tele apagada: no se enciende. Con una app o HDMI: no interrumpe. En reposo: anotar qué informa «Probar».
      Si nunca aparece como libre, ajustar `esta_libre` en `midia/voz.py` con ese dato.
- [ ] La notificación llega con pantalla apagada y sus botones funcionan.
- [ ] Al salir se marca «Fuera de casa» en unos 10 minutos, y no ocurre con el celular dormido en casa.
- [ ] El refri conserva la página después de apagarse la pantalla.

## MCP
- En la red local: `http://IP-DEL-NAS:8787/mcp`, con `Authorization: Bearer` y la clave de cada IA.
- Desde fuera: por VPN. Si se usa un túnel público, publicar solo `/mcp`.
