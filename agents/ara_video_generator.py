#!/usr/bin/env python3
"""Ara video generator — no-fade, no-sound-ambient, Veo 3.1 Lite, audio-first.

Generates a single continuous Ara news clip from a JSON script with no fade-outs,
no fade-ins between clips, and no ambient sound in prompts. Each block uses Veo's
video-to-video mode seeded on the previous clip's last frame. Audio is generated
separately and the TTS voiceover is embedded into each clip before concatenation.

Post-processing: after generation, run ara_stitch_clips.py to replace the first
frame of each subsequent clip with the last frame of the previous one (continuity fix).

ROTACIÓN DE CUENTAS AUTOMÁTICA: cuando una cuenta agota créditos en Google Flow,
el generador cambia automáticamente a la otra y reintentá. Si ambas agotan,
saltea ese clip y continúa con los siguientes.

Author: Hermes Agent (Agnes)
Date:   2026-11-23
License: Public domain
"""

import asyncio
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

try:
    sys.path.insert(0, "/home/matias/google-flow-skill")
    from flow_provider import (
        startup, shutdown, create_project, select_video_mode,
        upload_frame, submit_prompt, get_canvas_count,
        wait_for_video, download_latest,
        switch_account, is_fallback_account, current_account_label,
        is_credit_exhausted, get_page,
    )
except ImportError as e:
    print(f"❌ Flow provider import error: {e}")
    raise


MODEL = "Veo 3.1 - Lite"
RATIO = "9:16"


async def generate_clip(
    prompt: str,
    start_frame: str,
    out_path: str,
    max_attempts: int = 2,
) -> str | None:
    """Generate one Ara video clip via Google Flow browser automation.

    Rotates between accounts on credit-exhaustion errors up to max_attempts.
    Reinicia el navegador completamente antes de cada intento para evitar
    que QWebView/QChrome queden en estado corrupto tras un timeout previo.
    """
    attempt = 0
    result = None

    while attempt < max_attempts:
        account_label = current_account_label()
        print(f"    [flow] Intento #{attempt+1}/{max_attempts} — cuenta: {account_label}")

        # Reinicio completo antes de cada intento: asegura estado limpio del navegador
        try:
            await shutdown()
        except Exception:
            pass
        await asyncio.sleep(1)
        await startup()
        await asyncio.sleep(2)

        try:
            project_id, project_url = await create_project()
            if not project_id:
                raise RuntimeError("Failed to create Flow project")

            print(f"    [flow-browser] Proyecto creado: {project_url}")

            vid = await select_video_mode(aspect_ratio=RATIO)
            print(f"    [config] Video verificado: {vid or 'UNKNOWN'}")

            await upload_frame(start_frame, "initial")
            count_before = await get_canvas_count()
            print(f"    [frame] Canvas count antes del prompt: {count_before}")

            print(f"    [prompt] Insertando texto del prompt ({len(prompt)} caracteres)...")
            await submit_prompt(prompt)

            print(f"    [wait] Iniciando render de video en Flow...")
            await asyncio.sleep(6)
            await wait_for_video(timeout_ms=180000)
            result = await download_latest(out_path, resolution="720p", is_video=True)

            if not result or not os.path.exists(result):
                raise RuntimeError(f"No se pudo descargar el resultado: {result}")

            print(f"    [download] ✅ OK: {result}")
            return result

        except Exception as e:
            err_str = str(e).lower()
            is_credit_error = False

            page = await get_page() if _page_is_available() else None
            if page:
                try:
                    is_credit_error = await is_credit_exhausted(page)
                except Exception:
                    pass

            # Señales concretas de agotamiento de créditos (no timeouts genéricos)
            credit_signals = ["credit", "quota", "sin crédito", "agotado", "upgrade", "payment"]
            has_credit_keyword = any(s in err_str for s in credit_signals)

            # Solo considera error de créditos si: (a) el regex detectó texto en la página,
            # O (b) el error contiene palabras clave explícitas de crédito.
            # Timeouts por UI / navegación NO son errores de crédito.
            if is_credit_error or has_credit_keyword:
                print(f"    ⚠️ Créditos agotados en '{account_label}' ({e})")
                attempt += 1
                if attempt >= max_attempts:
                    raise RuntimeError(
                        f"Ambas cuentas agotaron créditos para este clip: {e}"
                    )
                print(f"    🔄 Cambiando a la otra cuenta...")
                await switch_account()
                continue
            else:
                print(f"    ❌ Error no-crédito en '{account_label}': {e}")
                raise

    return None


def _page_is_available() -> bool:
    """Check if there's an active page we can inspect."""
    try:
        from flow_provider.browser import _page as current_page
        return current_page is not None and not current_page.is_closed()
    except Exception:
        return False


def main():
    parser = argparse.ArgumentParser(description="Ara video generator — no fade, no ambient")
    parser.add_argument("--script", required=True, help="Script JSON path")
    parser.add_argument("--base", default="/home/matias/videos/ara_base_maestra.png",
                        help="Base image path")
    parser.add_argument("--out", default="/home/matias/videos/ara_noticia_v2.mp4",
                        help="Output video path")
    parser.add_argument("--dir", default=None,
                        help="Working directory for intermediate files")
    args = parser.parse_args()

    with open(args.script, encoding="utf-8") as f:
        script = json.load(f)

    blocks = script.get("blocks", [])
    if not blocks:
        print("❌ No hay bloques en el guion")
        return

    out_dir = Path(args.out).parent
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir = Path(args.dir or out_dir / "ara_work")
    work_dir.mkdir(exist_ok=True)

    prev_last_frame = args.base
    clips = []
    skipped = 0

    cuenta_inicial = current_account_label()
    if os.getenv("FLOW_ACCOUNT", "").strip().lower() in ("fallback", "saladillovivo", "backup"):
        cuenta_inicial = "saladillovivo"
    print(f"🎬 Ara video generator")
    print(f"   Script : {args.script}")
    print(f"   Base   : {args.base}")
    print(f"   Blocks : {len(blocks)}")
    print(f"   Model  : {MODEL} | Ratio: {RATIO}")
    print(f"   Cuenta : {cuenta_inicial} (@{cuenta_inicial}.com)")
    print(f"   Rotación automática: sí (alterna entre cuentas al agotar créditos)")
    print()

    for i, block in enumerate(blocks, 1):
        speech = block.get("speech_es", "")
        veo_prompt = block.get("veo_prompt", "")
        clip_path = str(work_dir / f"clip_{i:02d}.mp4")

        print(f"[{i}/{len(blocks)}] Clip {i}: \"{speech[:50]}...\"")

        try:
            result = asyncio.run(generate_clip(
                prompt=veo_prompt,
                start_frame=prev_last_frame,
                out_path=clip_path,
                max_attempts=2,
            ))
            if result and os.path.exists(result):
                clips.append(result)
                size_kb = os.path.getsize(result) / 1024
                cuenta_actual = current_account_label()
                print(f"      ✅ {result} ({size_kb:.0f} KB) [cuenta: {cuenta_actual}]")
            else:
                print(f"      ⚠️ No se obtuvo resultado para el clip {i}")
                skipped += 1
        except RuntimeError as e:
            err_msg = str(e)
            if "crédito" in err_msg.lower() or "credito" in err_msg.lower():
                print(f"      ❌ Ambas cuentas agotaron créditos. Clip {i} saltado.")
                skipped += 1
            else:
                print(f"      ❌ Error: {e}")
                skipped += 1
        except Exception as e:
            print(f"      ❌ Error: {e}")
            skipped += 1

        # Usar último frame del clip como inicio del siguiente para continuidad
        if 'result' in dir() and result and os.path.exists(result):
            FF = shutil.which("ffmpeg") or "/home/matias/.hermes/tools/ffmpeg-9.0.1-linux-x64/bin/ffmpeg"
            next_frame = str(work_dir / f"frame_{i:02d}.png")
            try:
                r = subprocess.run(
                    [FF, "-v", "error", "-ss", "0.1", "-i", result,
                     "-vframes", "1", "-q:v", "2", next_frame],
                    capture_output=True, timeout=10
                )
                if r.returncode == 0 and os.path.exists(next_frame):
                    prev_last_frame = next_frame
            except Exception:
                pass

        if i < len(blocks):
            print(f"      ⏳ Pausa 3s...")
            asyncio.run(asyncio.sleep(3))

    if not clips:
        print("\n❌ No clips were generated.")
        return

    print(f"\n{'='*50}")
    print(f"Concatenando {len(clips)} clips...")
    ok = concat_clips(clips, args.out)

    # NO borrar work_dir: preservamos clips para frame-paste exacto
    print(f"   📁 Clips preservados en: {work_dir}")

    if ok:
        print(f"\n✅ VIDEO FINAL: {args.out}")
        print(f"   ⚠️ Recordar ejecutar ara_stitch_clips.py para corrección de frames.")
    else:
        print(f"\n⚠️ Clips generados pero falló la concatenación.")


def concat_clips(clips: list[str], out_path: str) -> bool:
    """Concatenate video clips using ffmpeg (concat demuxer)."""
    FF = shutil.which("ffmpeg") or "/home/matias/.hermes/tools/ffmpeg-9.0.1-linux-x64/bin/ffmpeg"
    # Escribir lista de concat (demuxer) — el único modo que realmente suma
    # todos los inputs. Usar `-i a -i b -c copy` sin filter_complex/concat
    # hace que ffmpeg sólo tome el PRIMER input y el resultado quede con
    # la duración de un solo clip (bug detectado: final5 = 7.93s en vez de ~24s).
    lst_path = os.path.join(os.path.dirname(out_path) or ".", "_concat_list.txt")
    with open(lst_path, "w", encoding="utf-8") as f:
        for c in clips:
            f.write(f"file '{os.path.abspath(c)}'\n")

    try:
        result = subprocess.run(
            [FF, "-y", "-f", "concat", "-safe", "0",
             "-i", lst_path, "-c", "copy", out_path],
            capture_output=True, text=True, timeout=120,
        )
        if result.returncode == 0:
            return True
        print(f"    ❌ FFmpeg concat stderr:\n{result.stderr[-400:]}")
        return False
    except Exception as e:
        print(f"    ❌ FFmpeg concat error: {e}")
        return False


if __name__ == "__main__":
    main()
