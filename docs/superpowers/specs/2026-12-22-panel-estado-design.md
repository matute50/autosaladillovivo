# Panel de Estado Saladillo Vivo — diseño

Fecha: 2026-12-22 · Estado: aprobado por Matias (charla) · Tipo: cambio chico, 1 archivo nuevo

## Intent / por qué
Hoy el estado del sistema solo se ve por terminal o por los partes que manda el 9B. Falta una
**cabina de mando visual** que cualquiera pueda abrir en el navegador y contestar, en 10 segundos:
¿está todo bien? ¿qué se publicó hoy? ¿cuánta cuota queda?

## Goles
- Una sola página, sin login, que se actualiza sola.
- Cubrir los 5 bloques: estado global · último ciclo del pipeline · jobs de las últimas 24h ·
  cuotas Gemini · reportes del 9B.
- Cero dependencias nuevas (Python stdlib nomás) — corre en el mini PC de 2 núcleos sin pesar.
- Sobrevive reboot y caída del propio panel.

## No-goles
- **Sin acciones**: el panel no corre jobs ni dispara nada (decisión explícita de Matias; se agrega
  después sobre esta base si hace falta).
- Sin Supabase, sin Next.js, sin npm corriendo para el panel.
- Sin histórico graficado ni series temporales (solo foto del estado actual + 24h).

## Anti-metas
- No tocar los scripts existentes del pipeline ni del 9B.
- No sumar dependencias (ni Flask, ni Chart.js).
- No mostrar jamás material sensible: ni claves, ni tokens, ni rutas de .env.

## Restricciones
- Puerto **8090**: el 8080 lo ocupa `llama-server` (OpenSet 9B).
- Bind default `127.0.0.1`; flag `--lan` (0.0.0.0) para abrirlo al celular. Solo lectura, así que
  abrirlo a la LAN no exposesecrets: la vista no contiene datos sensibles.
- Python del venv del proyecto: `/home/matias/saladillo-vivo-pro/.venv/bin/python3`.

## Fuentes de datos (verificadas en el disco)
| Bloque | Fuente | Notas |
|---|---|---|
| Vigía | `~/.hermes/cache/vigia_state` + `vigia_blackouts.log` | ONLINE / EN_CAÍDA + últimos cortes |
| Servicios | `systemctl is-active` → `openset-llm` (user), `freellmapi` | reusa `services_status()` |
| Cron 24h | `~/.hermes/cron/jobs.json` + `executions.db` (tabla `executions`) | 15 jobs habilitados; reusa `cron_facts()` |
| Pipeline | `~/saladillo-vivo-pro/data/cycle_summary.json` | scraped/drafts/slides/audios/publicados/duración |
| Cuotas Gemini | `~/saladillo-vivo-pro/data/gemini_quota_state.json` | hoy: slots 2,5,6,7,8,9,10,11,12,13 con `requests`/`remaining` |
| Reportes 9B | `~/.hermes/reports/{parte,incidentes,auditoria-nombres,diagnostico,cola}-*.md` + `parte-habla-*.mp3` | links locales |
| Cola 9B | `~/.hermes/cache/cola_9b/queue-YYYY-MM-DD.json` | ítems pendientes de procesar |

## Enfoques considerados
- **A. Servidito local con auto-refresh** ← **elegido** (decisión de Matias). Datos vivos, se abre y
  ya está, se puede pasar al celu.
- B. HTML estático que regenera un cron cada 15 min. Más simple (sin proceso corriendo), pero el
  dato llega tarde y no sirve para ver una corrida en curso.
- C. Regenerar al abrir. Sin proceso permanente, pero cada apertura vuelve a leer todo y no hay
  refresh en pantalla.

## El cómo (decisiones cerradas)
- **Tres archivos en el repo** (no en `~/.hermes/scripts`, que no está bajo git y quedaría sin
  versionar ni sin tests): `utils/panel_facts.py` (recolectores puros), `utils/panel_view.py`
  (render HTML/CSS) y `scripts/panel_estado.py` (server + CLI). Sigue siendo cero build.
- **Recolectores propios que replican las lecturas probadas** de `nueveb_secretario.py`
  (`cron_facts`, `vigia_facts`, `services_status`) en vez de importarlas: la ruta de import cruzado
  repo→`~/.hermes` rompería la suite pytest del repo en cualquier otra máquina. Se aprovecha su
  conocimiento (los paths y la query sqlite están verificados en disco), no su código.
- **HTTP con `http.server`** de stdlib: `GET /` → HTML; `GET /api/state` → JSON; `GET /reports/<file>`
  → markdown de los partes (sanitizado a nombre de archivo conocido, sin path traversal).
- **Refresh**: la página consulta `/api/state` cada 30 s; el servidor cachea el armado de facts con
  TTL de 15 s para no estar picando `systemctl` ni sqlite como un loco.
- **Arranque**: unidad **systemd `--user`** `panel-estado.service` con `Restart=on-failure`, habilitada
  (mismo patrón que `openset-llm`, que ya es servicio de usuario).
- **Estética**: fondo negro + paleta de marca de las slides (`--sv-blue #003399`, `--sv-sky #38bdf8`),
  verde/ámbar/rojo para ok/warn/fail. Cards tipo panel de control, números grandes, chips de estado.

## Le queda al builder
- La disposición fina del layout y el CSS (qué card va dónde, tamaños, animación de refresh).
- Cómo dibujar las barras de cuota (slot lleno/vacío) sin librerías.
- El mecanismo exacto de caché TTL y del whitelist de archivos de reportes.

## Criterio de "terminado"
1. `GET /api/state` devuelve JSON con los 6 bloques y ningún valor `None` silencioso (fuente caída →
   estado explícito "sin datos").
2. La página abre en `http://localhost:8090` y se ve sola cada 30 s.
3. Con `--lan`, se abre desde el celular en la red de casa.
4. `systemctl --user start panel-estado` levanta el panel de cero y el reboot lo trae de vuelta.
5. Los scripts del pipeline y del 9B no cambiaron (git diff vacío en esos archivos).
