#!/usr/bin/env python3
"""
AraVideoGeneratorSingleTake — Genera UN SOLO VIDEO CONTINUO de Ara.

En vez de concatenar clips separados (que pierden consistencia de voz/acento),
genera TODO el reportaje en una sola toma continua usando Veo 3.1.

Uso:
    python3 ara_video_generator_single_take.py \
        --script /home/matias/saladillo-vivo-pro/guion_ara_single_take.json \
        --base /home/matias/videos/ara_base_maestra.png \
        --out /home/matias/videos/ara_video_single_take.mp4
"""
import asyncio
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "/home/matias/google-flow-skill")

from flow_provider import (
    startup, shutdown, create_project, select_video_mode,
    upload_frame, submit_prompt, get_canvas_count, wait_for_video,
    download_latest,
)
from flow_provider.browser import get_page
from flow_provider.wait import media_ids

MODEL = "Veo 3.1 - Lite"
RATIO = "9:16"
# Veo 3.1 puede generar hasta 60s, usamos 30s para seguridad
DURATION_SEC = 30


async def generate_single_take(prompt: str, start_frame: str, out_path: str) -> str:
    """Genera un ÚNICO video continuo desde un fotograma inicial + prompt."""
    await startup()
    try:
        await create_project()
        await select_video_mode(mode="fotogramas", model=MODEL, aspect_ratio=RATIO, count=1)
        await upload_frame(start_frame, slot="initial")
        await asyncio.sleep(2)

        pre = await get_canvas_count()
        page = await get_page()
        before_ids = await media_ids(page)

        await submit_prompt(prompt)
        asset_id = await wait_for_video(pre_submit_count=pre, exclude_media_ids=before_ids, max_retries=0)
        return await download_latest(out_path, resolution="720p", is_video=True, asset_id=asset_id)
    finally:
        await shutdown()


def main():
    parser = argparse.ArgumentParser(description="Generate single-take Ara news video")
    parser.add_argument("--script", required=True, help="Path to Ara JSON script (single_take format)")
    parser.add_argument("--base", default="/home/matias/videos/ara_base_maestra.png")
    parser.add_argument("--out", required=True, help="Output path for final MP4")
    args = parser.parse_args()

    with open(args.script, encoding="utf-8") as f:
        script = json.load(f)

    veo_prompt = script.get("veo_prompt_long_video", "")
    speech_es = script.get("single_block_script", {}).get("speech_es", "")
    
    if not veo_prompt:
        print("❌ No veo_prompt_long_video found in script")
        return

    print(f"🎬 Ara Single Take Generator")
    print(f"   Script : {args.script}")
    print(f"   Base   : {args.base}")
    print(f"   Model  : {MODEL} | Ratio: {RATIO}")
    print(f"   Duration: ~{DURATION_SEC}s continuous take")
    print(f"   Speech : \"{speech_es[:60]}...\"")
    print()

    out_dir = Path(args.out).parent
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir = out_dir / "ara_work_single"
    work_dir.mkdir(exist_ok=True)

    clip_path = str(work_dir / "clip_01.mp4")

    try:
        result = asyncio.run(generate_single_take(
            prompt=veo_prompt,
            start_frame=args.base,
            out_path=clip_path,
        ))
        
        if result and os.path.exists(result):
            size_mb = os.path.getsize(result) / 1048576
            print(f"\n✅ Video generado: {result} ({size_mb:.2f} MB)")
            
            # Copiar al output final
            shutil.copy2(result, args.out)
            final_size = os.path.getsize(args.out) / 1048576
            print(f"✅ Video final: {args.out} ({final_size:.2f} MB)")
        else:
            print(f"❌ Failed to generate single take")
    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()
    finally:
        try:
            shutil.rmtree(work_dir, ignore_errors=True)
        except Exception:
            pass


if __name__ == "__main__":
    main()
