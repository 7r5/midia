# Temporizador propio, secretaria y ventanas de Pi-hole

Base construida la noche del 2027-01-02 en la rama `muse/temporizador-secretaria`,
por orden de Ricardo («hazlo, comienza lo que puedas hoy sin mi»). **No está
desplegado**: producción debuta en modo real esa misma mañana y nada de esto
toca el servicio vivo. Todo es código nuevo y aditivo; `nucleo.py`,
`motor.py` y `servidor.py` no cambiaron.

## Qué hay

| Pieza | Archivo | Estado |
|---|---|---|
| Notas del día y tiempos reales | `midia/secretaria.py` (tablas `notas_dia`, `tiempos`) | Hecho, probado |
| Propuestas con porqué, en cola de confirmación | `midia/secretaria.py` (`propuestas`) | Hecho, probado |
| Validador (choques, anclas, dormida, flexibilidad) | `midia/secretaria.py` | Hecho, probado |
| Heurística determinista «si el día aprieta» | `proponer_si_aprieta` | Hecho, probado |
| Envoltorio del LLM (modelo inyectable) | `SecretariaLLM` | Interfaz lista; **sin modelo conectado** |
| Análisis semanal planeado vs real | `analisis_semanal` | Consulta lista; la corrida del domingo la consumirá |
| Ventanas de Pi-hole (cálculo nocturno + interruptor en vivo) | `midia/pihole.py` | Hecho, probado **en seco** |
| Interruptor real contra Pi-hole | `ClientePihole` + flag `activo_real` | Código listo, **flag apagado por defecto** |
| Cableado al motor (interruptor cada 60 s, cálculo de hoy al arrancar y de mañana desde las 20:00) | `Motor.ventanas_tick` + `servidor.crear` (env `PIHOLE_ACTIVO=1`) | Hecho el 2027-01-02, probado (`tests/test_ventanas_motor.py`) |

## Reglas que ya cumple

- Una propuesta **nunca se aplica sola**: solo la confirma una persona
  (`panel`/`refri`/`celular`), y al confirmar se revalida contra el día
  actual. La secretaria propone; no dispone.
- Orden al apretarse el día: acortar acortables (con su máximo y su piso),
  luego mover de día; la dormida no se toca y ningún bloque puede terminar
  más de 30 min después de `silencio_desde`.
- Instancia recurrente saltada = muere (no se acumula mañana). Solo las
  tareas únicas se recorren al día siguiente. «Recurrente» = aparece en la
  plantilla semanal.
- Flexibilidad por tipo en `FLEXIBILIDAD` (se puede sobreescribir con el kv
  `flexibilidad` sin tocar código). **Solo «trabajo −30 min» está confirmado
  por Ricardo**; los demás valores son propuesta inicial de Rika, pendiente
  de su confirmación.
- Ventanas de Pi-hole: abiertas solo en bloques de descanso/juego y en
  huecos de 20 min o más entre bloques; nunca tras `silencio_desde`.
  Fail-safe: si el interruptor real falla, intenta dejar el bloqueo ACTIVO.

## Qué falta para desplegar (con Ricardo despierto)

1. Conectar el modelo concreto en `SecretariaLLM` (proveedor y clave por la
   vía segura de siempre) y decidir quién llama a `proponer` y cuándo.
2. ~~Cablear el temporizador~~ Hecho para las ventanas el 2027-01-02: el
   motor corre `ventanas_tick` cada 60 s (interruptor al bloque en curso,
   huecos según el cálculo, cálculo de hoy al arrancar y de mañana desde
   las 20:00). Falta solo quién llama a `proponer_si_aprieta` cuando el
   día se mueve (eso va con la secretaria, paso 1).
3. ~~Encender `activo_real`~~ Hecho el 2027-01-02 con Ricardo presente:
   `PIHOLE_ACTIVO=1` en `.env`, desplegado en el NAS y probado en vivo
   (abrir con un bloque de descanso y cerrar con el de enfoque, verificado
   con dig como cliente del grupo; el motor disparó solo el cierre al
   empezar «lavar muchos trastes» a las 08:48). Reversa de un paso:
   quitar la variable y reconstruir, o volver a `8247076`.
4. Que la corrida semanal del domingo consuma `analisis_semanal` y le
   proponga calibraciones en el cierre del día.
5. Apagar las corridas de agente transitorias (9:30 pm, 2:30 pm, domingo
   6:00 pm) solo cuando el temporizador del repo esté vivo y probado.
