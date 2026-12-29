# Instalación en el NAS

Si ya hay otro sistema de avisos, apagarlo al arrancar este. Primero se prueba con el día vacío.

1. Clonar en un dataset propio y correr `./generar-claves.sh`. En `.env`, llenar `NOMBRE` y `PRIVADO`.
2. En `.env`, poner en `CALENDARIOS` la dirección secreta iCal de Google Calendar (Configuración del calendario >
   Integrar el calendario). Es una contraseña: no va en la bitácora ni en el chat.
3. Revisar que 8787 y 8788 estén libres y correr `docker compose up -d --build`. La primera voz descarga unos 60 MB.
4. Reservar en el router IP fija para el NAS, las bocinas, la tele y el celular.
5. En el celular, abrir `http://IP-DEL-NAS:8787` y entrar con la clave `panel` de `.env`.
6. Aparatos > Buscar en la red. Elegir «Usar arriba» o «Usar abajo» en cada una.
7. Instalar la app **ntfy**, agregar el servidor `http://IP-DEL-NAS:8788` y suscribirse al tema `NTFY_TEMA` de `.env`.
   En Android: Batería > nunca suspender.
8. Aparatos > poner la IP del celular. En ese Wi-Fi, usar siempre la misma MAC para que no cambie la IP.
9. Aparatos > Conectar refri, y abrir `http://IP-DEL-NAS:8787/refri` en su navegador.
10. Uptime Kuma: monitor HTTP a `/salud`.

Los puertos no se abren a internet. Para contestar notificaciones fuera de casa, usar Tailscale en el celular y poner
esa dirección del NAS en el ajuste `url_celular`; ntfy también tiene que alcanzarse por ahí.

## Lista de prueba con aparatos reales
- [ ] La bocina dice la prueba y regresa a su volumen.
- [ ] Tele apagada: no se enciende. Con una app o HDMI: no interrumpe. En reposo: anotar qué informa «Probar».
      Si nunca aparece como libre, ajustar `esta_libre` en `midia/voz.py` con ese dato.
- [ ] La notificación llega con pantalla apagada y sus botones funcionan.
- [ ] Al salir se marca «Fuera de casa» en unos 10 minutos, y no ocurre con el celular dormido en casa.
- [ ] El refri conserva la página después de apagarse la pantalla.

## MCP
- En la red local: `http://IP-DEL-NAS:8787/mcp`, con la clave de cada IA.
- Desde fuera: por VPN. Si se usa un túnel público, publicar solo `/mcp`.
