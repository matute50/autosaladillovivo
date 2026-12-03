#!/usr/bin/env python3
"""
regen_last.py — Regenera SOLO la última noticia publicada (audio + slide).
No re-redacta: usa el título/texto ya almacenados. Útil cuando el slide quedó
sin karaoke o el audio no se reprodujo correctamente.
"""
import os, sys, time, json, logging, requests
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agents.audio_generator_agent import AudioGeneratorAgent
from agents.slide_generator_agent import SlideGeneratorAgent
from agents.storage_agent import StorageAgent

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("regen_last")

def main():
    storage = StorageAgent()
    audio_agent = AudioGeneratorAgent()
    slide_agent = SlideGeneratorAgent()

    # 1. Obtener la última noticia publicada
    log.info("🔍 Consultando última noticia publicada...")
    resp = requests.get(
        storage.base_rest_url,
        params={
            "select": "id,title,text,audio_url,url_slide,animation_duration,image_url,slug,status,featureStatus",
            "is_published": "eq.true",
            "order": "created_at.desc",
            "limit": "1",
        },
        headers=storage.get_headers(False),
        timeout=25,
    )
    resp.raise_for_status()
    rows = resp.json() or []
    if not rows:
        log.error("No hay noticias publicadas. Abortando.")
        return

    art = rows[0]
    art_id   = art["id"]
    title    = art.get("title") or ""
    text     = art.get("text") or ""
    images   = list(art.get("images_urls") or [])
    if not images and art.get("image_url"):
        images = [art["image_url"]]

    log.info(f"📰 ID={art_id}  kicker={art.get('kicker','?')}  title={title[:60]}...")
    log.info(f"   audio_url actual: {art.get('audio_url','(ninguno)')}")
    log.info(f"   url_slide actual: {art.get('url_slide','(ninguno)')}")
    log.info(f"   images: {len(images)}")

    # 2. Regenerar audio
    log.info("🔊 Regenerando audio (Gemini TTS → Rime → Edge → gTTS)...")
    new_audio_url = audio_agent.process_article_audio(
        article_id=art_id,
        title=title,
        text=text,
    )
    if not new_audio_url:
        log.error("❌ Audio regeneration failed.")
        return

    dur = getattr(audio_agent, "last_audio_duration", None)
    dur = round(dur, 1) if dur else None
    log.info(f"   ✅ Audio OK: {dur}s → {new_audio_url[:80]}...")

    time.sleep(1)

    # 3. Regenerar slide con el nuevo audio
    log.info("🖼️  Regenerando slide (karaoke + Ken Burns)...")
    try:
        new_slide_url = slide_agent.process_article_slide(
            article_id=art_id,
            title=title,
            text=text,
            audio_url=new_audio_url,
            image_urls=images,
            audio_duration=dur,
        )
    except Exception as e:
        log.error(f"❌ Slide regeneration exception: {e}")
        new_slide_url = None

    if not new_slide_url:
        log.error("❌ Slide regeneration failed. Guardando solo audio.")

    # 4. Actualizar DB con los nuevos valores
    log.info("💾 Actualizando Supabase...")
    patch = {
        "audio_url": new_audio_url,
        "updatedAt": datetime.utcnow().isoformat() + "Z",
    }
    if new_slide_url:
        patch["url_slide"] = new_slide_url
    if dur:
        patch["animation_duration"] = round(dur + 1, 1)

    r = requests.patch(
        storage.base_rest_url,
        params={"id": f"eq.{art_id}"},
        json=patch,
        headers=storage.get_headers(False),
        timeout=25,
    )
    if r.status_code in (200, 204):
        log.info(f"✨ ID {art_id} actualizado con éxito.")
        log.info(f"   audio_url:  {patch.get('audio_url','')[:80]}")
        log.info(f"   url_slide:  {patch.get('url_slide','')[:80]}")
        log.info(f"   animation_duration: {patch.get('animation_duration','')}")
    else:
        log.error(f"❌ PATCH DB failed {r.status_code}: {r.text[:200]}")

    log.info("\n🏁 Regeneración completada.")

if __name__ == "__main__":
    main()
