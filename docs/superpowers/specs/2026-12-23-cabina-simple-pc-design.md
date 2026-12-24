# Cabina de mando: vocabulario simple, segundos enteros y bloque "La PC"

Fecha: 2026-12-23 · Tamaño: cambio chico · Estado: **aprobado por Matías en el chat** (misma sesión).

## Intención y por qué

La cabina de mando (`scripts/panel_estado.py`) hoy muestra etiquetas técnicas
("scrapeados", "requests libres", "blackouts", "jobs") y un valor de duración con
decimales. Matías quiere leerla en 10 segundos sin jerga y ver de un vistazo cómo está
su PC: CPU, RAM y temperatura del CPU.

## Qué se cambia (aprobado)

1. **Palabras simples** (propuesta del asistente, aprobada tal cual):

   | Hoy | Nuevo |
   |---|---|
   | scrapeados | noticias encontradas |
   | borradores | artículos escritos |
   | publicados | publicados en el sitio |
   | Ciclo del pipeline (h2) | Ciclo de noticias |
   | jobs configurados | tareas programadas |
   | "X ok · Y fallidas" | "X bien · Y no terminaron" |
   | última falla | último error |
   | requests libres hoy (límite N por clave) | audios que quedan hoy (N por clave) |
   | Cuotas Gemini TTS (h2) | Voces de Gemini |
   | active / ? / inactive | andando / desconocido / detenido |
   | blackouts registrados | cortadas registradas |
   | items pendientes | pendientes |
   | footer (pie de página) | "Panel local de solo lectura: no arranca tareas ni publica. Para accionar está el comando del ciclo." |
   | segundos (unidad de duración) | s |

   Nombres propios que **no** se tocan: openset-llm(9B), freellmapi, nombres de jobs
   cron, "vigía", "9B", "slides", "audios", "Cabina de mando".

2. **Segundos enteros**: `duration_s` del bloque pipeline se redondea a entero en
   `read_cycle` (fuente única del valor); la vista lo pinta tal cual. Nunca decimales.

3. **Bloque nuevo "La PC"** (7° sección): tres fichas — CPU en uso %, Memoria en uso %
   y CPU a °C.
   - CPU %: dos lecturas de `/proc/stat` separadas ~0,5 s; busy/total redondeado a
     entero, recortado a [0,100].
   - RAM %: `(MemTotal − MemAvailable) / MemTotal` de `/proc/meminfo`, entero.
   - Temperatura: zona térmica cuyo `type` sea `x86_pkg_temp` (la del CPU en esta PC);
     sin esa zona, se muestra "—" — no se inventa con acpitz.
   - Informativo: **no** participa del estado global (no suma a `sin_datos` ni empuja a
     PRECAUCIÓN).
   - Fuente faltante por ítem → "—" en esa ficha; las tres fallas → "sin datos".

## Enfoques considerados

- **A) Extender el panel actual** (nuevo recolector en `utils/panel_facts.py` + nueva
  sección y etiquetas en `utils/panel_view.py`): elegido — es un solo HTML, ya tiene
  caché TTL, tests y whitelisting; todo lo pedido cabe ahí.
- B) Página/endpoint aparte: descartado — duplica servidor y tests para un bloque.
- C) psutil para CPU/RAM: descartado — el panel es stdlib-only por diseño y `/proc`
  cubre todo.

## Restricciones globales

- Solo stdlib en `utils/panel_facts.py` y `utils/panel_view.py` (sin deps nuevas).
- Ningún recolector lanza excepción ni devuelve None; fuente faltante → `ok=False` → "sin datos"/"—".
- Todo valor dinámico se escapa en la vista (`html.escape`).
- El panel sigue de solo lectura: no se agregan rutas ni mutaciones.
- Porcentajes y segundos: enteros (round).
- Título "Cabina de mando" y refresco de 30 s intactos (tests los fijan).
- Gate Python: `scripts/run_tests.sh --python` (equivalente a
  `env -u PYTHONPATH .venv/bin/python -m pytest tests/`).
- Despliegue local: `systemctl --user restart panel-estado.service` (no hay paso Vercel:
  no se toca `src/` del frontend Next).

## Anti-objetivos

- Que el bloque PC convierta una PC cargada en "PRECAUCIÓN".
- Que la simplificación rompa las pruebas existentes de números/ids.
