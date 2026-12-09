# -*- coding: utf-8 -*-
"""
agents/slide_html_builder.py — Constructor del slide HTML TV-Grade + helpers puros
=============================================================================
Funciones puras extraídas de SlideGeneratorAgent para modularizar:

- estimate_audio_duration: estimación de duración del audio (fallback).
- generate_default_visuals: metadatos de kicker/placa/remate por temática.
- generate_timed_subtitles: segmentación karaoke con corrección de desfase.
- build_slide_html: template HTML completo (Ken Burns + subtítulos).

Sin estado: las constantes son de módulo y la API del agente delega aquí.
"""

import json
import random
import re
from typing import Dict, List, Optional, Union

from .constants import INSTITUTIONAL_CLOSING_PHRASES

try:
    import jinja2
    HAS_JINJA2 = True
except ImportError:
    HAS_JINJA2 = False

# --- Constantes de ritmo de locución rioplatense (TTS) ---
WPS_SPEECH_RATE: float = 2.08   # palabras por segundo (voz rioplatense TTS)
INITIAL_PAUSE: float = 1.0      # pausa inicial antes de empezar a leer
CLOSING_BUFFER: float = 3.0     # buffer de cierre/promo
MIN_EST_DURATION: float = 4.0
MAX_EST_DURATION: float = 120.0

# --- Constantes de la frase promocional institucional ---
PROMO_THRESHOLD: float = 5.0    # duración mínima total para incluir promo
PROMO_PAUSE: float = 1.0        # pausa de 1s entre cuerpo y promo
PROMO_MIN_DUR: float = 2.5      # duración mínima estimada de la promo
PROMO_MAX_DUR: float = 4.0      # duración máxima estimada de la promo
PROMO_WPS: float = 0.45         # palabras por segundo para la promo




def estimate_audio_duration(text: str) -> float:
    """
    Calcula una estimación PROVISIONAL de la duración del audio en segundos.
    Úsese SOLO como fallback cuando no se dispone de la duración real del MP3.
    La duración real debe provenir de pydub/ffprobe y pasar por audio_duration
    explícita a create_slide_html().
    """
    words = len(text.strip().split()) if text else 0
    duration = (words / WPS_SPEECH_RATE) + INITIAL_PAUSE + CLOSING_BUFFER
    return max(MIN_EST_DURATION, min(round(duration, 1), MAX_EST_DURATION))


def generate_default_visuals(title: str, text: str) -> Dict:
    """
    Genera metadatos estructurados para el kicker y elementos visuales
    en caso de que no hayan sido provistos por el modelo de IA.
    """
    t_lower = f"{title} {text}".lower()

    # Determinar Kicker / Categoría según temática local
    if any(k in t_lower for k in ['obras', 'paviment', 'asfalto', 'cordón', 'vial', 'iluminaci', 'bacheo']):
        kicker = "OBRAS PÚBLICAS"
    elif any(k in t_lower for k in ['polic', 'comisar', 'detuv', 'rob', 'aprehend', 'allanamiento', 'delit']):
        kicker = "POLICIALES"
    elif any(k in t_lower for k in ['salud', 'hospital', 'médic', 'caps', 'enferm', 'vacun']):
        kicker = "SALUD"
    elif any(k in t_lower for k in ['deport', 'fútbol', 'básquet', 'campeón', 'ciclism', 'automovilism']):
        kicker = "DEPORTES"
    elif any(k in t_lower for k in ['cultur', 'teatro', 'músic', 'cine', 'taller', 'fiesta']):
        kicker = "CULTURA"
    elif any(k in t_lower for k in ['educac', 'escuel', 'alumn', 'docent', 'jardín']):
        kicker = "EDUCACIÓN"
    elif any(k in t_lower for k in ['agro', 'rural', 'camp', 'cosech', 'ganad']):
        kicker = "AGRO Y PRODUCCIÓN"
    elif any(k in t_lower for k in ['municip', 'intendente', 'concej', 'salomón']):
        kicker = "MUNICIPIO"
    else:
        kicker = "SALADILLO VIVO"

    clean_title = re.sub(r'[\r\n]+', ' ', title).strip()
    words = clean_title.split()
    titular_apertura = " ".join(words[:10]).rstrip(' ,.:;')
    full_context = f"{clean_title}. {text}"

    quote_match = re.search(r'["“]([^"”]{12,140})["”]', full_context)
    stat_match = re.search(r'(\$\s*\d+[\d\.,]*\s*(?:millones?|mil|pesos|dólares)?|\b\d+[\d\.,]*\s*(?:millones?|cuadras?|viviendas?|hectáreas?|alumnos?|casos|efectivos|%|km)\b)', full_context, re.IGNORECASE)

    if quote_match:
        tipo_placa = "CITA"
        author = "DECLARACIÓN EN SALADILLO VIVO"
        if re.search(r'salom[oó]n|intendente', full_context, re.I):
            author = "JOSÉ LUIS SALOMÓN | INTENDENTE"
        elif re.search(r'comisar|polic', full_context, re.I):
            author = "AUTORIDADES POLICIALES"
        elif re.search(r'hospital|salud|director|m[eé]dic', full_context, re.I):
            author = "AUTORIDADES DE SALUD"

        placa = {
            "titulo": "DECLARACIÓN DESTACADA",
            "destacado": f'"{quote_match.group(1).strip()}"',
            "bajada": author
        }
    elif stat_match:
        tipo_placa = "DATO_NUMERICO"
        bajada_stat = clean_title
        if len(bajada_stat) > 75:
            bajada_stat = bajada_stat[:72].rsplit(' ', 1)[0] + '...'

        placa = {
            "titulo": "CIFRA DESTACADA",
            "destacado": stat_match.group(1).upper().strip(),
            "bajada": bajada_stat
        }
    else:
        tipo_placa = "RESUMEN"
        sentences = [s.strip() for s in re.split(r'[\.\n]+', text) if len(s.strip()) > 25]
        summary_text = sentences[0] if sentences else clean_title
        if len(summary_text) > 85:
            summary_text = summary_text[:82].rsplit(' ', 1)[0] + '...'
        placa = {
            "titulo": "SÍNTESIS DE LA NOTICIA",
            "destacado": clean_title,
            "bajada": summary_text
        }

    remate = "Más detalles en saladillovivo.com.ar"
    sentences = [s.strip() for s in re.split(r'[\.\n]+', text) if len(s.strip()) > 20]
    if len(sentences) >= 2:
        last_s = sentences[-1]
        last_words = last_s.split()
        if 3 <= len(last_words) <= 12:
            remate = " ".join(last_words).rstrip(' ,.:;')

    return {
        "kicker": kicker,
        "titular_apertura": titular_apertura,
        "tipo_placa": tipo_placa,
        "placa": placa,
        "remate": remate
    }


def generate_timed_subtitles(text: str, total_duration: float, promo_phrase: str = "En Saladillo Vivo. Dale play a la noticia.") -> List[Dict]:
    """
    Segmenta el texto de la noticia en líneas horizontales de una sola línea
    adaptadas al ancho de pantalla (16:9 broadcast).
    Alinea la lectura del cuerpo de la noticia y garantiza que la frase de promoción
    inicie EXACTAMENTE un segundo después del final de la lectura del cuerpo.

    CORRECCIÓN DE DESFASE: Los timestamps se calculan con pesos estimados de palabras,
    pero la duración real del TTS varía. Para evitar desfase audio-karaoke, se aplica
    un factor de corrección proporcional que iguala el final del body con la duración
    real disponible, y se recalcula la promo para que ocupe exactamente el tiempo
    restante (total_duration - body_end - 1s de pausa).
    """
    clean_text = re.sub(r'\s+', ' ', text.strip()) if text else ""
    words = clean_text.split()
    if not words:
        return []

    # Siempre incluir frase promocional institucional tras pausa de 1s
    # (siempre que la duración permita un cierre viable de >= 2.5s)
    has_promo = total_duration >= PROMO_THRESHOLD
    if has_promo:
        promo_words = promo_phrase.split()
        promo_dur_est = max(PROMO_MIN_DUR, min(PROMO_MAX_DUR, len(promo_words) * PROMO_WPS))
        pause_dur = PROMO_PAUSE
        body_dur = max(4.0, total_duration - pause_dur - promo_dur_est)
    else:
        promo_words = []
        promo_dur_est = 0.0
        pause_dur = 0.0
        body_dur = total_duration

    weights = []
    for w in words:
        p = len(w)
        if w.endswith(('.', '!', '?')):
            p += 6
        elif w.endswith((',', ';', ':')):
            p += 3
        weights.append(max(2, p))

    total_w = sum(weights)
    speech_start = 0.4
    speech_end = body_dur
    avail_time = speech_end - speech_start

    timed_words = []
    cur_t = speech_start
    for i, w in enumerate(words):
        dur = (weights[i] / total_w) * avail_time
        start_t = round(cur_t, 2)
        end_t = round(cur_t + dur, 2)
        timed_words.append({"w": w, "s": start_t, "e": end_t})
        cur_t = end_t

    # Agrupar en segmentos de hasta 2 líneas horizontales (max ~105 caracteres / ~16 palabras)
    lines = []
    cur_line = []
    cur_len = 0
    for tw in timed_words:
        w_str = tw["w"]
        if cur_line and (
            cur_len + len(w_str) + 1 > 105
            or len(cur_line) >= 16
            or (cur_line[-1]["w"].endswith(('.', '!', '?')) and len(cur_line) >= 6)
        ):
            lines.append(cur_line)
            cur_line = [tw]
            cur_len = len(w_str)
        else:
            cur_line.append(tw)
            cur_len += len(w_str) + 1
    if cur_line:
        lines.append(cur_line)

    # Balancear última línea si quedó descolgada (< 6 palabras)
    if len(lines) > 1 and len(lines[-1]) < 6:
        prev = lines[-2]
        last = lines[-1]
        needed = 6 - len(last)
        if len(prev) - needed >= 6:
            moved = prev[-needed:]
            lines[-2] = prev[:-needed]
            lines[-1] = moved + last

    formatted_lines = []
    for idx, l in enumerate(lines):
        formatted_lines.append({
            "index": idx,
            "start": l[0]["s"],
            "end": l[-1]["e"],
            "words": l,
            "is_promo": False
        })

    # === CORRECCIÓN DE DESFASE PROPORCIONAL ===
    # Si el body estimado termina antes o después de body_dur, escalar todos los
    # timestamps para que el último coincida exactamente con body_dur. Esto corrige
    # el desfase causado por variaciones naturales de velocidad del TTS.
    last_body_end = formatted_lines[-1]["end"] if formatted_lines else speech_start
    if last_body_end > speech_start and abs(last_body_end - body_dur) > 0.05:
        scale = body_dur / last_body_end
        for line in formatted_lines:
            line["start"] = round(line["start"] * scale, 2)
            line["end"] = round(line["end"] * scale, 2)
            for word in line["words"]:
                word["s"] = round(word["s"] * scale, 2)
                word["e"] = round(word["e"] * scale, 2)

    # Línea de la frase de promoción: inicia exactamente 1 segundo después
    # del FINAL DEL CUERPO (ya escalado), termina exactamente en total_duration.
    if has_promo and promo_words:
        actual_body_end = formatted_lines[-1]["end"] if formatted_lines else body_dur
        promo_start = round(actual_body_end + pause_dur, 2)
        promo_end = round(total_duration, 2)
        p_avail = max(1.0, promo_end - promo_start)
        p_timed = []
        p_cur = promo_start
        p_weights = [max(2, len(pw)) for pw in promo_words]
        p_total_w = sum(p_weights)
        for i, pw in enumerate(promo_words):
            dur = (p_weights[i] / p_total_w) * p_avail
            p_timed.append({"w": pw, "s": round(p_cur, 2), "e": round(p_cur + dur, 2)})
            p_cur += dur

        formatted_lines.append({
            "index": len(formatted_lines),
            "start": promo_start,
            "end": promo_end,
            "words": p_timed,
            "is_promo": True
        })

    return formatted_lines


def build_slide_html(article_id: Union[int, str], title: str, text: str,
                      audio_url: str, images: List[str], audio_duration: Optional[float] = None,
                      visuals: Optional[Dict] = None) -> str:
    """
    Genera el documento HTML del slide interactivo con diseño profesional TV-Grade.
    La fotografía ocupa el 100% de la pantalla con animación Ken Burns continua y nítida.
    El texto de la noticia se subtitula en una sola línea horizontal en la franja inferior,
    llenando el ancho de la pantalla y cambiando de color las palabras de forma sincronizada
    al ritmo exacto del audio (karaoke teleprompter broadcast).
    
    Nota: NO genera etiqueta <audio> interna; la reproducción es centralizada por
    VideoSection.tsx que envía eventos postMessage (START_NEWS_PLAYBACK, AUDIO_TIME_UPDATE,
    SET_AUDIO_DURATION) para sincronizar subtítulos y fotogramas sin riesgo de eco/doble audio.
    """
    if not audio_duration or audio_duration <= 0:
        audio_duration = estimate_audio_duration(text)

    default_v = generate_default_visuals(title, text)
    if not visuals or not isinstance(visuals, dict):
        visuals = default_v
    else:
        for k, v in default_v.items():
            if k not in visuals or not visuals[k]:
                visuals[k] = v

    # Selección determinística de la frase promocional (misma semilla que el audio)
    # para que el subtítulo dorado coincida EXACTAMENTE con la locución del cierre.
    _rng = random.Random(f"saladillo-{article_id}")
    promo_phrase = _rng.choice(INSTITUTIONAL_CLOSING_PHRASES)

    timed_lines = generate_timed_subtitles(text, audio_duration, promo_phrase)
    if not timed_lines:
        timed_lines = [{
            "index": 0,
            "start": 0.4,
            "end": audio_duration,
            "words": [{"w": w, "s": 0.4, "e": audio_duration} for w in title.split()]
        }]

    total_photos = len(images) if images else 1
    # SegmentCount = N fotos + 1 segmento extra para el retorno final a la imagen principal.
    # La rotación es [principal, foto2, ..., fotoN, principal], así el slide empieza y
    # termina siempre en la imagen principal. duration por segmento = audio / (N+1).
    segment_count = total_photos + 1
    photo_duration = round(audio_duration / segment_count, 1) if total_photos > 1 else audio_duration

    template_str = """<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{{ title }}</title>
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Montserrat:ital,wght@0,500;0,700;0,800;0,900;1,600&display=swap" rel="stylesheet">
    <style>
        :root {
            --slide-audio-duration: {{ (audio_duration | round(1)) if audio_duration else 36 }}s;
            --slide-photo-duration: {{ (photo_duration | round(1)) if photo_duration else 15 }}s;
            /* Paleta Saladillo Vivo: azul, celeste, rojo, blanco */
            --sv-blue:  #003399;
            --sv-sky:   #38bdf8;
            --sv-red:   #ff0000;
            --sv-white: #ffffff;
        }

        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }
        
        html, body {
            width: 100%;
            height: 100%;
            overflow: hidden;
            background-color: #000000;
            font-family: 'Century Gothic', 'Montserrat', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            -webkit-font-smoothing: antialiased;
        }

        .fullscreen-container {
            position: absolute;
            top: 0;
            left: 0;
            width: 100vw;
            height: 100vh;
            overflow: hidden;
            background: #000000;
        }

        /* Capas de fotos con transición suave de opacidad (Crossfade) */
        .photo-slide {
            position: absolute;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            opacity: 0;
            transition: opacity 1.5s ease-in-out;
            pointer-events: none;
            overflow: hidden;
        }

        .photo-slide.active {
            opacity: 1;
            pointer-events: auto;
        }

        /* Fondo borroso ambiental para evitar letterboxing y llenar 100% */
        .photo-backdrop {
            position: absolute;
            top: -10%;
            left: -10%;
            width: 120%;
            height: 120%;
            background-size: cover;
            background-position: center;
            filter: blur(28px) brightness(0.4);
            transform: scale(1.15);
        }

        /* Foto principal nítida con animación Ken Burns continua */
        .photo-main {
            position: absolute;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            object-fit: cover;
            image-rendering: high-quality;
            image-rendering: -webkit-optimize-contrast;
            backface-visibility: hidden;
            transform: translateZ(0);
            will-change: transform;
        }

        /* Animaciones Ken Burns unidireccionales. Se aplican de forma INLINE vía JS
           (activatePhoto) sólo a la foto ACTIVA, en el instante de activarse, para que
           el movimiento arranque cuando la foto es visible y no se agote antes (lo que
           dejaría imágenes fijas). Los keyframes están abajo. */

        /* BANNERS / AFICHES: UN solo movimiento (1.0 -> pico seguro, o pico seguro -> 1.0)
           calibrado a la duración que el banner está en pantalla. La regla se emite
           sólo si esta imagen banner tiene movimiento; banner estático queda fijo. */
        {% for img in images %}
        {% if img.is_banner and img.pan_zoom is defined and img.pan_zoom.mode is defined and img.pan_zoom.mode != 'static' %}
        .photo-slide.is-banner .photo-main {
            object-fit: contain !important;
            {% if img.pan_zoom.mode == 'banner_zoom_out' %}
            -webkit-animation: kenBurnsBannerOut var(--slide-photo-duration, 15s) ease-in-out infinite alternate !important;
            animation: kenBurnsBannerOut var(--slide-photo-duration, 15s) ease-in-out infinite alternate !important;
            {% else %}
            -webkit-animation: kenBurnsBannerIn var(--slide-photo-duration, 15s) ease-in-out infinite alternate !important;
            animation: kenBurnsBannerIn var(--slide-photo-duration, 15s) ease-in-out infinite alternate !important;
            {% endif %}
        }
        {% endif %}
        {% endfor %}

        @-webkit-keyframes kenBurnsBannerIn {
            0% { -webkit-transform: scale(var(--kb-scale-start, 1.0)); transform: scale(var(--kb-scale-start, 1.0)); }
            100% { -webkit-transform: scale(var(--kb-scale-end, 1.06)); transform: scale(var(--kb-scale-end, 1.06)); }
        }
        @keyframes kenBurnsBannerIn {
            0% { -webkit-transform: scale(var(--kb-scale-start, 1.0)); transform: scale(var(--kb-scale-start, 1.0)); }
            100% { -webkit-transform: scale(var(--kb-scale-end, 1.06)); transform: scale(var(--kb-scale-end, 1.06)); }
        }
        @-webkit-keyframes kenBurnsBannerOut {
            0% { -webkit-transform: scale(var(--kb-scale-start, 1.06)); transform: scale(var(--kb-scale-start, 1.06)); }
            100% { -webkit-transform: scale(var(--kb-scale-end, 1.0)); transform: scale(var(--kb-scale-end, 1.0)); }
        }
        @keyframes kenBurnsBannerOut {
            0% { -webkit-transform: scale(var(--kb-scale-start, 1.06)); transform: scale(var(--kb-scale-start, 1.06)); }
            100% { -webkit-transform: scale(var(--kb-scale-end, 1.0)); transform: scale(var(--kb-scale-end, 1.0)); }
        }

        /* Ken Burns unidireccional con escala máxima SAFE (Safe-Zone Solver):
           --kb-scale-end nunca supera la escala que mantiene rostros/textos 100% dentro. */
        @-webkit-keyframes kenBurnsZoomIn {
            0% { -webkit-transform: scale(1.0); transform: scale(1.0); }
            100% { -webkit-transform: scale(var(--kb-scale-end, 1.18)); transform: scale(var(--kb-scale-end, 1.18)); }
        }
        @keyframes kenBurnsZoomIn {
            0% { -webkit-transform: scale(1.0); transform: scale(1.0); }
            100% { -webkit-transform: scale(var(--kb-scale-end, 1.18)); transform: scale(var(--kb-scale-end, 1.18)); }
        }
        @-webkit-keyframes kenBurnsZoomOut {
            0% { -webkit-transform: scale(var(--kb-scale-end, 1.18)); transform: scale(var(--kb-scale-end, 1.18)); }
            100% { -webkit-transform: scale(1.0); transform: scale(1.0); }
        }
        @keyframes kenBurnsZoomOut {
            0% { -webkit-transform: scale(var(--kb-scale-end, 1.18)); transform: scale(var(--kb-scale-end, 1.18)); }
            100% { -webkit-transform: scale(1.0); transform: scale(1.0); }
        }

        /* FOTO ÚNICA: UN solo movimiento por pasada (zoom in O zoom out), calibrado a la
           duración completa del audio. JS (applySinglePhotoKenBurns) elige el sentido y lo
           alterna en cada vuelta con 'alternate', así NUNCA hay ida-y-vuelta dentro de la
           misma pasada ni pausa intermedia. */
        @-webkit-keyframes kenBurnsSinglePhotoIn {
            0% { -webkit-transform: scale(1.0); transform: scale(1.0); }
            100% { -webkit-transform: scale(var(--kb-scale-end, 1.18)); transform: scale(var(--kb-scale-end, 1.18)); }
        }
        @keyframes kenBurnsSinglePhotoIn {
            0% { -webkit-transform: scale(1.0); transform: scale(1.0); }
            100% { -webkit-transform: scale(var(--kb-scale-end, 1.18)); transform: scale(var(--kb-scale-end, 1.18)); }
        }
        @-webkit-keyframes kenBurnsSinglePhotoOut {
            0% { -webkit-transform: scale(var(--kb-scale-start, 1.18)); transform: scale(var(--kb-scale-start, 1.18)); }
            100% { -webkit-transform: scale(1.0); transform: scale(1.0); }
        }
        @keyframes kenBurnsSinglePhotoOut {
            0% { -webkit-transform: scale(var(--kb-scale-start, 1.18)); transform: scale(var(--kb-scale-start, 1.18)); }
            100% { -webkit-transform: scale(1.0); transform: scale(1.0); }
        }

        /* Accesibilidad: si el usuario pide menos movimiento, el slide queda fijo
           (WCAG 2.3.3 — sin animación automática). */
        @media (prefers-reduced-motion: reduce) {
            .photo-main,
            .photo-backdrop,
            .subtitle-single-line .word {
                animation: none !important;
                -webkit-animation: none !important;
                transition: none !important;
                transform: none !important;
            }
        }

        /* Banner con protección imposible (texto al borde) o baja resolución:
           la foto queda FIJA, sin animación automática alguna. */
        .photo-slide.kb-static .photo-main {
            animation: none !important;
            -webkit-animation: none !important;
        }

        /* Gradiente cinemático inferior para lectura perfecta sin tapar la foto */
        .bottom-gradient-scrim {
            position: absolute;
            bottom: 0;
            left: 0;
            width: 100%;
            height: 42%;
            background: linear-gradient(to top, rgba(0, 0, 0, 0.92) 0%, rgba(0, 0, 0, 0.58) 50%, rgba(0, 0, 0, 0) 100%);
            pointer-events: none;
            z-index: 10;
        }

        /* ==========================================================================
           SUBTITULADO EN UNA SOLA LÍNEA AL RITMO DEL AUDIO (Karaoke Broadcast)
           ========================================================================== */
        .subtitle-stage {
            position: absolute;
            bottom: 3.0%;
            left: 0;
            width: 100%;
            z-index: 20;
            display: flex;
            align-items: center;
            justify-content: center;
            padding: 0 3.5vw;
            pointer-events: none;
        }

        .subtitle-single-line {
            display: inline-flex;
            flex-wrap: wrap;
            justify-content: center;
            align-items: baseline;
            width: 100%;
            max-width: 95vw;
            font-family: 'Century Gothic', 'Montserrat', -apple-system, sans-serif;
            font-size: clamp(1.1rem, 2.8vw, 2.3rem);
            font-weight: 700;
            line-height: 1.35;
            letter-spacing: -0.01em;
            text-align: center;
        }

        .word-token {
            display: inline-block;
            margin: 0 0.22em;
            color: rgba(255, 255, 255, 0.38); /* Palabras futuras: atenuadas */
            text-shadow: 0 2px 10px rgba(0, 0, 0, 0.95);
            transition: color 0.12s ease, transform 0.12s ease, text-shadow 0.12s ease;
            -webkit-transition: color 0.12s ease, -webkit-transform 0.12s ease, text-shadow 0.12s ease;
            will-change: color, transform;
        }

        /* Palabra activa en el instante de locución — celeste (palette marca) */
        .word-token.active-speaking {
            color: var(--sv-sky) !important;
            font-weight: 900 !important;
            transform: scale(1.09) translateY(-1px);
            text-shadow: 0 0 16px rgba(56, 189, 248, 1), 0 2px 10px rgba(0, 0, 0, 1) !important;
        }

        /* Palabra ya pronunciada */
        .word-token.spoken {
            color: #ffffff !important;
            font-weight: 700;
            opacity: 0.95;
            text-shadow: 0 2px 8px rgba(0, 0, 0, 0.9);
        }

        /* LÍNEA INSTITUCIONAL DE PROMO — misma paleta: activa celeste, futuras azules */
        .subtitle-single-line.is-promo-line .word-token.active-speaking {
            color: var(--sv-sky) !important;
            font-weight: 900 !important;
            transform: scale(1.09) translateY(-1px);
            text-shadow: 0 0 16px rgba(56, 189, 248, 1), 0 2px 10px rgba(0, 0, 0, 1) !important;
        }
        .subtitle-single-line.is-promo-line .word-token.spoken {
            color: rgba(56, 189, 248, 0.85) !important;
            font-weight: 700;
            opacity: 0.9;
        }
        .subtitle-single-line.is-promo-line .word-token {
            color: rgba(56, 189, 248, 0.35);
        }

        /* Barra de progreso global sutil */
        .progress-line-track {
            position: absolute;
            bottom: 0;
            left: 0;
            width: 100%;
            height: 3px;
            background: rgba(255, 255, 255, 0.14);
            z-index: 30;
            overflow: hidden;
        }

        .progress-line-fill {
            width: 0%;
            height: 100%;
            background: linear-gradient(90deg, #003399, #38bdf8, #ff0000);
            box-shadow: 0 0 8px rgba(255, 0, 0, 0.5);
            transition: width 0.1s linear;
        }
    </style>
</head>
<body>
    <div class="fullscreen-container" id="slideshowContainer">
        {% for img in images %}
        <div class="photo-slide {% if loop.first %}active{% endif %} {% if img.is_banner %}is-banner{% endif %}{% if img.pan_zoom is defined and img.pan_zoom.mode is defined and img.pan_zoom.mode == 'static' %} kb-static{% endif %}">
            <div class="photo-backdrop" style="background-image: url('{{ img.url if img.url is defined else img }}');"></div>
            <img src="{{ img.url if img.url is defined else img }}" alt="" class="photo-main"
                 style="transform-origin: {{ img.pan_zoom.focus_x if img.pan_zoom is defined and img.pan_zoom.focus_x is defined else (img.focal_x if img.focal_x is defined else 50) }}% {{ img.pan_zoom.focus_y if img.pan_zoom is defined and img.pan_zoom.focus_y is defined else (img.focal_y if img.focal_y is defined else 45) }}%; object-position: {{ img.pan_zoom.focus_x if img.pan_zoom is defined and img.pan_zoom.focus_x is defined else (img.focal_x if img.focal_x is defined else 50) }}% {{ img.pan_zoom.focus_y if img.pan_zoom is defined and img.pan_zoom.focus_y is defined else (img.focal_y if img.focal_y is defined else 45) }}%;{% if img.pan_zoom is defined %} --kb-scale-end: {{ img.pan_zoom.scale_end }}; --kb-scale-start: {{ img.pan_zoom.scale_start }}; --kb-easing: {{ img.pan_zoom.easing }}; --kb-mode: {{ img.pan_zoom.mode }};{% endif %}"
                 onerror="this.src='/default-og-image.png'">
        </div>
        {% endfor %}
    </div>

    <!-- GRADIENTE CINEMÁTICO INFERIOR -->
    <div class="bottom-gradient-scrim"></div>

    <!-- SUBTITULADO DEL TEXTO EN UNA SOLA LÍNEA AL RITMO DEL AUDIO -->
    <div class="subtitle-stage" id="subtitleStage">
        <div class="subtitle-single-line" id="subtitleLine">
            <!-- Palabras inyectadas dinámicamente -->
        </div>
    </div>

    <!-- BARRA ULTRA FINA DE PROGRESO GLOBAL -->
    <div class="progress-line-track">
        <div class="progress-line-fill" id="progressLineFill"></div>
    </div>

    <script>
        (function() {
            var slides = document.querySelectorAll('.photo-slide');
            var lineEl = document.getElementById('subtitleLine');
            var progressFill = document.getElementById('progressLineFill');

            var timedLines = {{ timed_lines | tojson }};
            var baseDuration = {{ (audio_duration | round(1)) if audio_duration else 36 }};
            var activeDuration = baseDuration;
            var currentLineIndex = -1;
            var currentWordsEls = [];
            var slideInterval = null;
            var hasParentUpdates = false;
            var startTime = performance.now();

            // Estado de rotación de la galería de fotos.
            // Se mantienen FUERA de applyDuration para que los mensajes AUDIO_TIME_UPDATE
            // del padre (frecuentes, ~cada 250ms) NO reinicien el contador ni congelen la
            // rotación. photoDurMs se actualiza en applyDuration sin recrear el timer.
            // Orden: [principal, ...fotos intermedias, principal] → el slide empieza y termina
            // siempre con la imagen principal (índice 0). duration = total / (N+1).
            var currentPhotoIndex = 0;
            var rotationOrder = [];
            for (var _ri = 0; _ri < slides.length; _ri++) { rotationOrder.push(_ri); }
            rotationOrder.push(0); // volver a la imagen principal al final
            var nextRotationIndex = 1; // ya estamos en el índice 0, siguiente avance = 1
            var segmentCount = slides.length + 1;
            // Con varias fotos el tiempo por segmento = total / (N+1) (el segmento extra final
            // vuelve a la imagen principal). Con UNA sola foto el movimiento usa la duración
            // completa del audio. UN solo movimiento por segmento: zoom in O zoom out.
            var photoDurMs = Math.round(((slides.length > 1 ? baseDuration / segmentCount : baseDuration)) * 1000);
            var lastPhotoTick = performance.now();
            var singlePhotoTimer = null; // (foto única) no se usa: no hay pausa intermedia
            // Duración aplicada a la última animación Ken Burns: sirve para recalibrar el
            // timing sin reiniciar el recorrido cuando llega la duración real del audio.
            var lastKbDurMs = 0;
            var singlePhotoPass = 0; // nº de pasada en foto única (para el log de alternancia)

            // Si corre dentro del iframe de VideoSection, espera a que termine la animación NOTICIAS.
            // Si corre en pestaña directa o standalone, arranca de inmediato con autoplay.
            var isEmbedded = (window.self !== window.top);
            var playbackStarted = !isEmbedded;

            function renderLine(lineIdx) {
                if (lineIdx < 0 || lineIdx >= timedLines.length) {
                    if (lineEl) lineEl.innerHTML = '';
                    currentWordsEls = [];
                    currentLineIndex = lineIdx;
                    return;
                }
                currentLineIndex = lineIdx;
                var lineData = timedLines[lineIdx];
                if (!lineEl) return;

                lineEl.innerHTML = '';
                currentWordsEls = [];

                if (lineData.is_promo) {
                    lineEl.classList.add('is-promo-line');
                } else {
                    lineEl.classList.remove('is-promo-line');
                }

                for (var i = 0; i < lineData.words.length; i++) {
                    var wData = lineData.words[i];
                    var span = document.createElement('span');
                    span.className = 'word-token';
                    span.textContent = wData.w;
                    span.dataset.s = wData.s;
                    span.dataset.e = wData.e;
                    lineEl.appendChild(span);
                    currentWordsEls.push({
                        el: span,
                        s: wData.s,
                        e: wData.e
                    });
                }
            }

            function updateSubtitles(currentTime, totalDuration) {
                if (!totalDuration || totalDuration <= 0) return;
                var ratio = Math.max(0, Math.min(1.0, currentTime / totalDuration));
                if (progressFill) {
                    progressFill.style.width = (ratio * 100).toFixed(1) + '%';
                }

                // Escalar tiempo relativo a la duración base calculada
                var timeScale = (baseDuration > 0) ? (totalDuration / baseDuration) : 1.0;
                var effectiveTime = (timeScale > 0) ? (currentTime / timeScale) : currentTime;

                // Buscar la línea correspondiente al instante de audio
                var foundLineIdx = -1;
                for (var i = 0; i < timedLines.length; i++) {
                    var l = timedLines[i];
                    if (effectiveTime >= l.start && effectiveTime <= l.end) {
                        foundLineIdx = i;
                        break;
                    } else if (effectiveTime < l.start) {
                        if (i === 0) foundLineIdx = 0;
                        else foundLineIdx = i - 1;
                        break;
                    }
                }
                if (foundLineIdx === -1 && timedLines.length > 0) {
                    foundLineIdx = timedLines.length - 1;
                }

                if (foundLineIdx !== currentLineIndex) {
                    renderLine(foundLineIdx);
                }

                // Resaltar palabras en la línea activa según el ritmo del audio
                for (var j = 0; j < currentWordsEls.length; j++) {
                    var item = currentWordsEls[j];
                    if (effectiveTime > item.e) {
                        item.el.className = 'word-token spoken';
                    } else if (effectiveTime >= item.s && effectiveTime <= item.e) {
                        item.el.className = 'word-token active-speaking';
                    } else {
                        item.el.className = 'word-token';
                    }
                }
            }

            function applyDuration(durSec) {
                if (!durSec || !isFinite(durSec) || durSec <= 0) return;
                activeDuration = Math.round(durSec * 10) / 10;
                document.documentElement.style.setProperty('--slide-audio-duration', activeDuration + 's');

                var prevPhotoDurMs = photoDurMs;
                if (slides && slides.length > 1) {
                    // SegmentCount = N fotos + 1 segmento extra para volver a la principal al final
                    var perSegment = Math.round((activeDuration / segmentCount) * 10) / 10;
                    document.documentElement.style.setProperty('--slide-photo-duration', perSegment + 's');
                    // Sin factor de velocidad fijo: cada foto tiene UN solo movimiento
                    // (zoom in o zoom out) durante todo su segmento, calibrado a la duración
                    // real del segmento (segDurMs en activatePhoto).
                    photoDurMs = Math.round(perSegment * 1000);
                    if (photoDurMs < 500) photoDurMs = 500;

                    // Si la duración por segmento cambió de verdad (llega la duración real del
                    // padre), RECALIBRAR el timing de la animación en curso sin reiniciar el
                    // recorrido (cambiar sólo animation-duration conserva el progreso del zoom).
                    // Se exige un umbral mínimo (200 ms) para NO tocar la animación en cada
                    // AUDIO_TIME_UPDATE (~250 ms) que reporta la misma duración.
                    if (prevPhotoDurMs > 0 && photoDurMs !== lastKbDurMs && Math.abs(photoDurMs - prevPhotoDurMs) >= 200) {
                        recalibrateKenBurnsDuration();
                    }
                } else {
                    document.documentElement.style.setProperty('--slide-photo-duration', activeDuration + 's');
                    // Foto única: el movimiento usa la duración completa del audio.
                    photoDurMs = Math.round(activeDuration * 1000);
                    if (prevPhotoDurMs > 0 && photoDurMs !== lastKbDurMs && Math.abs(photoDurMs - prevPhotoDurMs) >= 200) {
                        recalibrateKenBurnsDuration();
                    }
                }
            }

            // Inicializar con la primera línea
            if (timedLines.length > 0) {
                renderLine(0);
            }

            // UN solo movimiento por imagen: zoom in O zoom out (nunca ida-y-vuelta).
            //   · El SENTIDO lo decidió el Safe-Zone Solver según el slot de la foto
            //     (par = zoom in, impar = zoom out) y llega en --kb-mode.
            //   · La VELOCIDAD la fija la duración que la foto está en pantalla: la
            //     animación dura exactamente ese segmento (segDurMs), sin factor fijo.
            // Se aplica INLINE vía JS sólo a la foto ACTIVA y en el instante de activarse,
            // para que el movimiento arranque cuando la foto es visible y no se agote antes.
            function pickKbAnimation(kbMode, idx) {
                if (kbMode === 'zoom_out' || kbMode === 'banner_zoom_out') return 'kenBurnsZoomOut';
                if (kbMode === 'zoom_in' || kbMode === 'banner_zoom_in') return 'kenBurnsZoomIn';
                // Slide viejo sin --kb-mode: alternancia estética par/impar como respaldo.
                return (idx % 2 === 0) ? 'kenBurnsZoomIn' : 'kenBurnsZoomOut';
            }

            function applyKbToMainImg(mainImg, kbName, kbDurMs, fillMode) {
                var kbEasing = (getComputedStyle(mainImg).getPropertyValue('--kb-easing')
                    || 'cubic-bezier(0.25, 0.1, 0.25, 1.0)').trim();
                var kbDur = (kbDurMs / 1000) + 's';
                var kbSpec = kbName + ' ' + kbDur + ' ' + kbEasing + ' ' + fillMode;
                mainImg.style.animation = kbSpec;
                mainImg.style.webkitAnimation = kbSpec;
                mainImg.dataset.kbName = kbName;
                lastKbDurMs = kbDurMs;
            }

            // La duración real del audio suele llegar después de arrancar: se ajusta sólo
            // animation-duration, así el zoom en curso continúa con la velocidad nueva.
            function recalibrateKenBurnsDuration() {
                if (!slides || slides.length === 0) return;
                var mainImg = slides[currentPhotoIndex] && slides[currentPhotoIndex].querySelector('.photo-main');
                if (!mainImg || !mainImg.dataset || !mainImg.dataset.kbName) return;
                mainImg.style.animationDuration = (photoDurMs / 1000) + 's';
                mainImg.style.webkitAnimationDuration = (photoDurMs / 1000) + 's';
                lastKbDurMs = photoDurMs;
            }

            function activatePhoto(idx, isClosingSegment) {
                for (var _a = 0; _a < slides.length; _a++) {
                    if (_a !== idx) slides[_a].classList.remove('active');
                }
                slides[idx].classList.add('active');
                var mainImg = slides[idx].querySelector('.photo-main');
                if (!mainImg) return;
                if (slides.length === 1) {
                    applySinglePhotoKenBurns(mainImg);
                    return;
                }
                var csPhoto = getComputedStyle(mainImg);
                var kbMode = (csPhoto.getPropertyValue('--kb-mode') || '').trim();
                if (kbMode === 'static') {
                    // Regla 4 / protección imposible: imagen completamente fija
                    mainImg.style.animation = 'none';
                    mainImg.style.webkitAnimation = 'none';
                    delete mainImg.dataset.kbName;
                    return;
                }
                var kbName = pickKbAnimation(kbMode, idx);
                // Segmento de cierre de la imagen principal (el slide arranca y termina en
                // ella): dura el doble, y la animación se calibra a ese tiempo doble.
                var segDurMs = isClosingSegment ? photoDurMs * 2 : photoDurMs;
                mainImg.style.animation = 'none';
                mainImg.style.webkitAnimation = 'none';
                void mainImg.offsetHeight; // forzar reflow para reiniciar la animación
                var fillMode = 'forwards'; // una sola pasada por segmento: sin bucle ida-y-vuelta
                applyKbToMainImg(mainImg, kbName, segDurMs, fillMode);
            }

            // FOTO ÚNICA: UN solo movimiento por pasada (zoom in O zoom out), sin pausa
            // intermedia, con la duración completa del audio. 'alternate' invierte el sentido
            // en cada pasada: si la pasada 1 es zoom in, la pasada 2 es zoom out.
            function applySinglePhotoKenBurns(mainImg) {
                var csImg = getComputedStyle(mainImg);
                var kbMode = (csImg.getPropertyValue('--kb-mode') || 'zoom_in').trim();
                if (kbMode === 'static') {
                    mainImg.style.animation = 'none';
                    mainImg.style.webkitAnimation = 'none';
                    delete mainImg.dataset.kbName;
                    return;
                }
                var kbName;
                if (kbMode === 'zoom_out' || kbMode === 'banner_zoom_out') {
                    kbName = 'kenBurnsSinglePhotoOut';
                } else {
                    kbName = 'kenBurnsSinglePhotoIn';
                }
                var fillMode = 'infinite alternate';
                var kbDurMs = Math.max(photoDurMs, 3000);
                singlePhotoPass++;
                mainImg.style.animation = 'none';
                mainImg.style.webkitAnimation = 'none';
                void mainImg.offsetHeight;
                applyKbToMainImg(mainImg, kbName, kbDurMs, fillMode);
            }

            // Auto-iniciar rotación de fotos: tick persistente de 100ms que recorre el orden
            // [principal, foto2, foto3, ..., principal]. El timer NO puede ser reiniciado por
            // AUDIO_TIME_UPDATE del padre (~cada 250ms), así que la galería avanza siempre.
            // Al finalizar el último segmento (volver a la principal) el timer se detiene.
            // Con >= 1 se asegura que incluso UNA sola foto tenga animación Ken Burns inline
            // (activatePhoto aplica la dirección según par/impar sin depender de galería).
            if (slides && slides.length >= 1) {
                applyDuration(baseDuration);
                // Activar la primera foto (principal) con su animación Ken Burns ya aplicada
                activatePhoto(0);
            }
            // Solo hay rotación cuando hay más de una foto
            if (slides && slides.length > 1) {
                slideInterval = setInterval(function() {
                    var now = performance.now();
                    // Segmento de cierre (último del orden, la principal otra vez): dura el
                    // doble, así su animación tiene tiempo completo para el mismo recorrido.
                    var isClosingNext = (nextRotationIndex === rotationOrder.length - 1);
                    var waitMs = isClosingNext ? photoDurMs * 2 : photoDurMs;
                    if (now - lastPhotoTick >= waitMs) {
                        if (nextRotationIndex < rotationOrder.length) {
                            // Activar la siguiente según rotationOrder (aplica active + animación)
                            currentPhotoIndex = rotationOrder[nextRotationIndex];
                            activatePhoto(currentPhotoIndex, isClosingNext);
                            nextRotationIndex++;
                            lastPhotoTick = now;
                        } else {
                            // Orden completado: detener el timer. La última foto activa será la
                            // imagen principal (rotationOrder[rotationOrder.length-1] === 0).
                            clearInterval(slideInterval);
                        }
                    }
                }, 100);
            }

            // CLEANUP: Cuando el iframe se desmonta o cambia la página, limpiar timers
            // para evitar que sigan corriendo en segundo plano y mezclando fotos.
            function destroySlide() {
                if (slideInterval) { clearInterval(slideInterval); slideInterval = null; }
                if (singlePhotoTimer) { clearTimeout(singlePhotoTimer); singlePhotoTimer = null; }
                document.removeEventListener('visibilitychange', onVisibilityChange);
                window.removeEventListener('pagehide', destroySlide);
                window.removeEventListener('beforeunload', destroySlide);
            }
            function onVisibilityChange() {
                if (document.hidden) destroySlide();
            }
            document.addEventListener('visibilitychange', onVisibilityChange);
            window.addEventListener('pagehide', destroySlide);
            window.addEventListener('beforeunload', destroySlide);

            // Sincronización centralizada: solo escucha eventos del reproductor padre (VideoSection)
            // El audio se reproduce en el elemento <audio> centralizado de VideoSection.tsx;
            // este iframe NO genera su propio <audio> para evitar doble reproducción/eco.
            window.addEventListener('message', function(e) {
                if (!e.data) return;
                if (e.data.type === 'START_NEWS_PLAYBACK') {
                    playbackStarted = true;
                }
                if ((e.data.type === 'SET_AUDIO_DURATION' || e.data.action === 'SET_AUDIO_DURATION') && e.data.duration) {
                    applyDuration(e.data.duration);
                }
                if (e.data.type === 'AUDIO_TIME_UPDATE') {
                    hasParentUpdates = true;
                    if (e.data.duration && isFinite(e.data.duration) && e.data.duration > 0) {
                        applyDuration(e.data.duration);
                    }
                    var cur = (typeof e.data.currentTime === 'number') ? e.data.currentTime : 0;
                    updateSubtitles(cur, activeDuration);
                }
            });

            // Reloj autónomo de respaldo (solo activa si no hay actualizaciones del padre)
            function autonomousLoop(now) {
                if (playbackStarted && !hasParentUpdates) {
                    var elapsed = (now - startTime) / 1000;
                    updateSubtitles(elapsed % (activeDuration + 0.1), activeDuration);
                }
                requestAnimationFrame(autonomousLoop);
            }
            requestAnimationFrame(autonomousLoop);
        })();
    </script>
</body>
</html>"""

    if HAS_JINJA2:
        template = jinja2.Template(template_str)
        return template.render(
            title=title,
            text=text,
            audio_url=audio_url or "",
            images=images or [],
            slide_is_gallery=bool(images) and len(images) > 1,
            audio_duration=audio_duration,
            photo_duration=photo_duration,
            visuals=visuals,
            timed_lines=timed_lines
        )
    else:
        first_img = images[0] if images else {"url": "/default-og-image.png", "focal_x": 50, "focal_y": 45}
        img_url = first_img.get("url", first_img) if isinstance(first_img, dict) else first_img
        fx = first_img.get("focal_x", 50) if isinstance(first_img, dict) else 50
        fy = first_img.get("focal_y", 45) if isinstance(first_img, dict) else 45
        dur_str = str(round(audio_duration, 1) if audio_duration else 36)
        photo_dur_str = str(round(photo_duration, 1) if photo_duration else 15)
        html = template_str.replace("{{ title }}", title).replace("{{ text }}", text).replace("{{ audio_url }}", audio_url or "")
        html = html.replace("{{ (audio_duration | round(1)) if audio_duration else 36 }}", dur_str)
        html = html.replace("{{ (photo_duration | round(1)) if photo_duration else 15 }}", photo_dur_str)
        html = html.replace("{{ img.url if img.url is defined else img }}", img_url).replace("{{ img.focal_x if img.focal_x is defined else 50 }}", str(fx)).replace("{{ img.focal_y if img.focal_y is defined else 45 }}", str(fy))
        html = html.replace("{{ visuals.kicker }}", visuals.get("kicker", "SALADILLO VIVO"))
        html = html.replace("{{ timed_lines | tojson }}", json.dumps(timed_lines))
        return html

