# Empezar: guía para cada persona

Para quien va a usar Mi Día, sin saber de programación. Los recuadros se copian y se pegan a tu asistente de IA.
La instalación en el servidor se hace una sola vez y está en [instalacion.md](instalacion.md).

> Nunca pegues claves ni la dirección secreta del calendario en un chat, una bitácora o este repo.

## Qué te toca según quién eres

| | Primera persona | Segunda persona |
|---|---|---|
| Clave de tu panel | `panel` | `panel2` |
| Clave para tu IA | `muse` | `muse2` |
| Tu calendario en `.env` | `CALENDARIOS` | `CALENDARIOS_2` |
| Tu tema de notificaciones | `NTFY_TEMA` | `NTFY_TEMA_2` |
| Bocinas, refri y modo sombra | Sí | No, los maneja la primera |

Cada quien ve solo su horario. En el refri salen las comidas y los quehaceres de los dos.
Ojo: la IA que tenga tu clave ve tu día completo. Si es la IA de otra persona, decide antes si te parece bien.

## 1. Tu celular (10 minutos)
1. En el Wi-Fi de la casa, abre `http://IP-DEL-SERVIDOR:8787` y entra con la clave de tu panel.
2. Menú del navegador > **Agregar a pantalla de inicio**.
3. Instala la app **ntfy**, agrega el servidor `http://IP-DEL-SERVIDOR:8788` y suscríbete a tu tema.
4. En Android: Ajustes > Batería, y pon ntfy en **nunca suspender**.
5. En el panel, desde tu celular y en el Wi-Fi de la casa: Ajustes > **Usar este teléfono**, y luego **Probar** las notificaciones.

**Desde fuera de casa:** si quien administra puso Cloudflare Access, abre esa dirección, entra con tu correo y ya. No pide clave.

## 2. Tu calendario
Sirve para que tus citas reserven su hora, avisen antes y callen la bocina en entrevistas y llamadas.
1. En Google Calendar, desde una computadora: configuración de tu calendario principal > **Integrar el calendario**.
2. Copia la **dirección secreta en formato iCal**.
3. Quien administre el servidor la pega en tu variable de `.env` y corre `docker compose up -d`.

Google puede tardar en pasar los cambios. Si surge algo para el mismo día, agrégalo también en tu panel como cita.

## 3. Conectar tu IA
```text
Conéctate al MCP de Mi Día: http://IP-DEL-SERVIDOR:8787/mcp, con la
cabecera Authorization: Bearer y mi clave de IA. La clave está en el
.env del servidor; no la escribas en ningún chat ni bitácora.
Llama a "estado" y dime de quién es el horario antes de cambiar nada.
Si atiendes a dos personas, usa una conexión distinta para cada una.
```

## 4. Contarle tus reglas
```text
Hazme preguntas, de una en una, para conocer mis reglas: a qué hora me
levanto y me duermo, trabajo o estudio, ejercicio, comidas, quehaceres
que me tocan y cada cuánto, y qué no quiero que me muevas.
Luego guárdalas con escribir_reglas. Reemplaza todo el texto, así que
antes usa leer_reglas y conserva lo que siga valiendo.
```

## 5. Tareas programadas
```text
Crea 3 tareas programadas, en mi zona horaria, con mi conexión de Mi Día:

1) Diario 21:30, "plan de mañana": estado, leer_reglas, ver_dia de
   mañana y luego planear_dia. Respeta los eventos de mi calendario.
   Deja libre una cuarta parte del día y máximo tres cosas importantes.
   Revisa si falta algún evento importante de los próximos 7 días y
   proponlo.
2) Diario 14:30, "ajuste": ver_dia e historial. Cambia solo lo que ya
   no quepa. Si todo va bien, no hagas nada.
3) Domingo 18:00, "semana": revisa el historial, define ejercicio,
   temas y las tareas que tocan cada 10, 14 o 30 días, y actualiza mis
   reglas y las 7 plantillas de respaldo.

No toques citas ni lo que yo agregué. Si el MCP da error, corrige y
reintenta una vez; si sigue, avísame.
```
No hacen falta tareas para los avisos: de eso se encarga Mi Día.

## 6. Eventos importantes en Google Calendar
```text
¿Puedes crear eventos en mi Google Calendar? Si no, dime qué permiso
falta. Si sí:
- Citas, entrevistas, trámites y vencimientos van en mi calendario
  principal, con inicio y fin. En entrevistas, pon esa palabra en el
  título para que la bocina guarde silencio.
- Si yo te lo pido, créalo al momento. Si lo encontraste en un correo,
  pregúntame antes. Revisa que no exista ya.
- Nunca muevas ni borres mis eventos sin preguntarme.
- Si Mi Día ya lee mi calendario, no cargues la misma cita en los dos.
```

## 7. Opcional, a prueba: todo el día en Google Calendar
```text
Crea un calendario aparte llamado "Mi Día", sin notificaciones.
Después de planear a las 21:30 y de ajustar a las 14:30, haz que quede
igual que ver_dia: crea, mueve o borra solo ahí. No copies los eventos
ni las citas que ya están en mi calendario principal.
```
**Nunca pongas ese calendario en `CALENDARIOS` ni `CALENDARIOS_2`:** Mi Día vería sus propios bloques como citas.
Si Mi Día recorre algo, este calendario no se entera hasta la siguiente revisión. El panel siempre tiene lo correcto.

## 8. Actualizar (solo quien administra el servidor)
El servidor no se actualiza solo. El horario y las claves no se pierden: viven en `datos/` y `.env`.
```text
Actualiza Mi Día a la última versión del repo:
1) Revisa que la CI de ese commit esté en verde.
2) Respalda datos/ y .env fuera del repo, y anota el commit que corre.
3) git pull --ff-only y docker compose up -d --build
4) Revisa /salud y /salud/todo, y que no haya cambiado el modo.
5) Si algo falla, regresa al commit anterior.
Dime el resultado sin escribir claves.
```

## Uso diario
El día se ve como **línea de tiempo** o como **lista**; se cambia con el botón a la derecha de la fecha, y tu celular lo recuerda.
Toca un día de la semana para verlo; las flechas cambian de semana y tocar la fecha abre el calendario.
Toca un bloque para ver su detalle, marcarlo, editarlo o borrarlo. En **Ajustes** están el tema claro u oscuro, el silencio,
las bocinas y tu celular.

| Botón | Qué hace |
|---|---|
| Voy | Ya empezaste: deja de insistir |
| Hecho | Terminado |
| 15 min más | Atrasa o alarga lo actual y acomoda lo demás |
| Saltar | Hoy no se hace |
| Hoy no puedo | Deja solo citas, stream, comidas y lo indispensable |
| Pausar 1 hora | Silencio; lo que toque en ese rato no se acumula |
| Deshacer | Regresa el último cambio, tuyo o de la IA |

Si no contestas, avisa dos veces, manda una notificación y se calla. No cuenta como incumplir.
