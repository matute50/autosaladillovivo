# -*- coding: utf-8 -*-
"""Vista HTML del panel de estado: formatea el dict de utils.panel_facts.

No decide nada: solo pinta. Todo valor dinámico se escapa. Los bloques cuya fuente falta
(ok=False o nombre en global.sin_datos) se muestran como "sin datos", nunca como 0.
"""
from __future__ import annotations

import html
from typing import Any

PALETTE = {
    "fondo": "#07090f",
    "tarjeta": "#11151f",
    "marca": "#003399",
    "acento": "#38bdf8",
    "ok": "#22c55e",
    "warning": "#f59e0b",
    "error": "#ef4444",
    "texto": "#e5e7eb",
    "apagado": "#6b7280",
}

# Color según el estado global y de cada semáforo.
TONOS = {"OK": PALETTE["ok"], "PRECAUCIÓN": PALETTE["warning"], "CAÍDA": PALETTE["error"]}

CSS = f"""
:root {{
  --fondo: {PALETTE['fondo']}; --tarjeta: {PALETTE['tarjeta']}; --marca: {PALETTE['marca']};
  --acento: {PALETTE['acento']}; --ok: {PALETTE['ok']}; --warning: {PALETTE['warning']};
  --error: {PALETTE['error']}; --texto: {PALETTE['texto']}; --apagado: {PALETTE['apagado']};
}}
* {{ box-sizing: border-box; }}
body {{ margin: 0; background: var(--fondo); color: var(--texto);
  font-family: ui-monospace, "SF Mono", "Cascadia Mono", Menlo, monospace; }}
header {{ display: flex; flex-wrap: wrap; gap: 14px; align-items: center;
  padding: 18px 22px; border-bottom: 2px solid var(--marca); background: #0a0f1c; }}
h1 {{ font-size: 18px; margin: 0; letter-spacing: .08em; text-transform: uppercase; }}
.pill {{ padding: 6px 14px; border-radius: 999px; font-weight: 700; font-size: 14px;
  border: 1px solid currentColor; }}
.meta {{ color: var(--apagado); font-size: 12px; }}
main {{ display: grid; gap: 14px; padding: 18px 22px 34px;
  grid-template-columns: repeat(auto-fit, minmax(310px, 1fr)); }}
section {{ background: var(--tarjeta); border: 1px solid #1f2633; border-radius: 12px;
  padding: 16px 18px; }}
h2 {{ margin: 0 0 12px; font-size: 12px; letter-spacing: .12em; text-transform: uppercase;
  color: var(--acento); }}
.numero {{ font-size: 40px; line-height: 1.05; font-weight: 700; }}
.unidad {{ font-size: 11px; color: var(--apagado); text-transform: uppercase;
  letter-spacing: .1em; }}
.fila {{ display: flex; justify-content: space-between; gap: 10px; font-size: 13px;
  padding: 5px 0; border-bottom: 1px dashed #1f2633; }}
.fila:last-child {{ border-bottom: 0; }}
.grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(84px, 1fr)); gap: 10px; }}
.dato {{ background: #0d1220; border-radius: 8px; padding: 10px; text-align: center; }}
.dato .numero {{ font-size: 30px; }}
.ok {{ color: var(--ok); }} .warn {{ color: var(--warning); }} .err {{ color: var(--error); }}
.mudo {{ color: var(--apagado); }}
.sin-datos {{ color: var(--warning); font-size: 15px; font-weight: 700; letter-spacing: .04em; }}
.slots {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }}
.slot {{ border: 1px solid #1f2633; border-radius: 8px; padding: 8px 10px; font-size: 13px; }}
ul {{ margin: 8px 0 0; padding: 0; list-style: none; }}
a {{ color: var(--acento); text-decoration: none; }}
a:hover {{ text-decoration: underline; }}
footer {{ padding: 0 22px 26px; color: var(--apagado); font-size: 12px; }}
"""

JS = """
const TICK_MS = 30000;
async function refrescar() {
  const latiguillo = document.getElementById('latido');
  try {
    const res = await fetch('/api/state', {cache: 'no-store'});
    const estado = await res.json();
    latiguillo.textContent = 'latido ' + estado.generated_at;
    const pagina = await (await fetch('/', {cache: 'no-store'})).text();
    const nuevo = new DOMParser().parseFromString(pagina, 'text/html').querySelector('main');
    if (nuevo) document.querySelector('main').replaceWith(nuevo);
  } catch (e) {
    latiguillo.textContent = 'sin respuesta del servidor';
    latiguillo.className = 'pill err';
  }
}
setInterval(refrescar, TICK_MS);
"""


def _esc(valor: Any) -> str:
    return html.escape(str(valor), quote=True)


# Estado de servicio en lenguaje simple: nunca "active", "inactive" ni "?".
_AMABLE = {"active": "andando", "?": "desconocido"}


def _sin_datos() -> str:
    return '<div class="sin-datos">sin datos</div>'


def _dato(numero: Any, unidad: str, clase: str = "") -> str:
    if numero is None:
        numero = "—"
    return (
        f'<div class="dato"><div class="numero {clase}">{_esc(numero)}</div>'
        f'<div class="unidad">{_esc(unidad)}</div></div>'
    )


def _bloque_mudo(bloque: dict) -> bool:
    return not bloque.get("ok", False)


def _render_global(estado: dict) -> str:
    g = estado.get("global") or {}
    servicios = g.get("servicios") or {}
    filas = []
    for label, valor in servicios.items():
        clase = "ok" if valor == "active" else ("mudo" if valor == "?" else "err")
        amable = _AMABLE.get(valor, "detenido")
        filas.append(f'<div class="fila"><span>{_esc(label)}</span>'
                     f'<span class="{clase}">{_esc(amable)}</span></div>')
    blackouts = g.get("blackouts") or []
    color = TONOS.get(g.get("status"), PALETTE["apagado"])
    return f"""<section id="global">
  <h2>Estado global</h2>
  <div class="numero" style="color:{color}">{_esc(g.get("status") or "—")}</div>
  <div class="unidad">vigía: {_esc(g.get("vigia") or "sin datos")}</div>
  {''.join(filas) or _sin_datos()}
  <div class="fila"><span>cortadas registradas</span><span>{_esc(len(blackouts))}</span></div>
</section>"""


def _render_pipeline(estado: dict) -> str:
    p = estado.get("pipeline") or {}
    if _bloque_mudo(p):
        return '<section id="pipeline"><h2>Ciclo de noticias</h2>' + _sin_datos() + "</section>"
    minutos = p.get("minutes_since")
    desde = f"hace {int(abs(minutos))} min" if minutos is not None else "—"
    return f"""<section id="pipeline">
  <h2>Ciclo de noticias</h2>
  <div class="numero">{_esc(desde)}</div>
  <div class="unidad">desde el último ciclo ({_esc(p.get("start") or "—")})</div>
  <div class="grid">
    {_dato(p.get("scraped"), "noticias encontradas")}
    {_dato(p.get("drafts"), "artículos escritos", "warn" if p.get("drafts") else "")}
    {_dato(p.get("slides"), "slides")}
    {_dato(p.get("audios"), "audios")}
    {_dato(p.get("published"), "publicados en el sitio", "ok" if p.get("published") else "mudo")}
    {_dato(p.get("duration_s"), "s")}
  </div>
</section>"""


def _render_cron(estado: dict) -> str:
    c = estado.get("cron") or {}
    if _bloque_mudo(c):
        return '<section id="cron"><h2>Tareas programadas</h2>' + _sin_datos() + "</section>"
    filas = []
    for nombre, conteo in sorted((c.get("runs") or {}).items()):
        failed = conteo.get("failed", 0)
        clase = "err" if failed else "ok"
        filas.append(
            f'<div class="fila"><span>{_esc(nombre)}</span>'
            f'<span class="{clase}">{_esc(conteo.get("ok", 0))} bien · {_esc(failed)} no terminaron</span></div>'
        )
    error = c.get("last_error")
    if error:
        filas.append(f'<div class="fila"><span>último error</span>'
                     f'<span class="err">{_esc(error)}</span></div>')
    return f"""<section id="cron">
  <h2>Tareas programadas</h2>
  <div class="numero">{_esc(c.get("jobs", 0))}</div>
  <div class="unidad">tareas programadas</div>
  {''.join(filas)}
</section>"""


def _render_quota(estado: dict) -> str:
    q = estado.get("quota") or {}
    if _bloque_mudo(q):
        return '<section id="quota"><h2>Voces de Gemini</h2>' + _sin_datos() + "</section>"
    limite = q.get("limit", 10)
    libres = sum(s.get("remaining", 0) for s in q.get("slots") or [])
    fichas = []
    for s in q.get("slots") or []:
        clase = "err" if s.get("agotada") else ("warn" if s.get("remaining", 0) == 0 else "ok")
        marca = "agotada" if s.get("agotada") else "disponible"
        fichas.append(
            f'<div class="slot"><span class="{clase}">{_esc(s.get("slot"))}: '
            f'{_esc(s.get("requests"))}/{_esc(limite)}</span> '
            f'<span class="unidad">{_esc(marca)}</span></div>'
        )
    return f"""<section id="quota">
  <h2>Voces de Gemini</h2>
  <div class="numero {'err' if libres == 0 else 'ok'}">{_esc(libres)}</div>
  <div class="unidad">audios que quedan hoy (límite {_esc(limite)} por clave)</div>
  <div class="slots">{''.join(fichas)}</div>
  <div class="unidad">actualizado: {_esc(q.get("updated") or "—")}</div>
</section>"""


def _render_reports(estado: dict) -> str:
    reportes = estado.get("reports") or []
    if not reportes:
        return '<section id="reports"><h2>Reportes 9B</h2>' + _sin_datos() + "</section>"
    items = "".join(
        f'<li><a href="/reports/{_esc(r["name"])}">{_esc(r["name"])}</a> '
        f'<span class="unidad">{_esc(r.get("mtime_iso"))}</span></li>'
        for r in reportes
    )
    return f"""<section id="reports">
  <h2>Reportes 9B</h2>
  <div class="numero">{_esc(len(reportes))}</div>
  <div class="unidad">reportes disponibles</div>
  <ul>{items}</ul>
</section>"""


def _render_cola(estado: dict) -> str:
    c = estado.get("cola") or {}
    if _bloque_mudo(c):
        return '<section id="cola"><h2>Cola del 9B</h2>' + _sin_datos() + "</section>"
    return f"""<section id="cola">
  <h2>Cola del 9B</h2>
  <div class="numero {'warn' if c.get("pending") else 'ok'}">{_esc(c.get("pending", 0))}</div>
  <div class="unidad">pendientes · {_esc(c.get("generated") or "—")}</div>
</section>"""


def _render_pc(estado: dict) -> str:
    p = estado.get("pc") or {}
    if _bloque_mudo(p):
        return '<section id="pc"><h2>La PC</h2>' + _sin_datos() + "</section>"
    return f"""<section id="pc">
  <h2>La PC</h2>
  <div class="grid">
    {_dato(p.get("cpu"), "CPU en uso %")}
    {_dato(p.get("ram"), "Memoria en uso %")}
    {_dato(p.get("temp_c"), "CPU a °C")}
  </div>
</section>"""


def render(state: dict) -> str:
    """Página completa (auto-refresco cada 30 s contra /api/state)."""
    g = state.get("global") or {}
    color = TONOS.get(g.get("status"), PALETTE["apagado"])
    cuerpo = "".join(
        fn(state)
        for fn in (_render_global, _render_pipeline, _render_cron, _render_quota, _render_reports, _render_cola, _render_pc)
    )
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Saladillo Vivo · Cabina de mando</title>
<style>{CSS}</style>
</head>
<body>
<header>
  <h1>Saladillo Vivo · Cabina de mando</h1>
  <span class="pill" style="color:{color}">{_esc(g.get("status") or "—")}</span>
  <span class="pill" id="latido">latido {_esc(state.get("generated_at") or "—")}</span>
  <span class="meta">solo lectura · refresco cada 30 s</span>
</header>
<main>{cuerpo}</main>
<footer>Panel local de solo lectura: no arranca tareas ni publica. Para accionar está el comando del ciclo.</footer>
<script>{JS}</script>
</body>
</html>"""
