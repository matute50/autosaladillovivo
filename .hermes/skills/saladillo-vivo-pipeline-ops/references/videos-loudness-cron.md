# Videos loudness cron (normalize-loudness.js)

Mantiene la columna `volumen_extra` de la tabla Supabase `videos` (catálogo: clips/historia/export/FIERROS/…), que el reproductor aplica como `effectiveVolume = min(1, baseVolume * (volumen_extra || 1))` en `VideoPlayer.tsx:175`. NO forma parte del pipeline de noticias: el audio TTS se normaliza aparte en `agents/audio_generator_agent.py` (`optimize_audio()`, Pydub).

## Setup (2026-12-08, ítem 10 de docs/MEJORAS-2026-12-08.md)
- Script: `scripts/normalize-loudness.js` del repo (portado de Windows a Ubuntu).
- Runner: `~/.hermes/scripts/videos_loudness_weekly.sh` (flock `/tmp/videos_loudness.lock`, `timeout 1500`, log `~/.hermes/logs/loudness.log`).
- Cron Hermes: job `a766a699998e` `videos-loudness-semanal`, `30 5 * * 6` tz America/Argentina/Buenos_Aires, no_agent, deliver local. Un video nuevo queda emparejado como muy tarde el sábado siguiente.
- Binarios: yt-dlp **de pip** (`~/.local/bin/yt-dlp`, siempre actualizar: `python3 -m pip install --user --break-system-packages --upgrade yt-dlp`). El paquete de apt queda viejo y googlevideo le responde 403; el script resuelve `~/.local/bin` antes que `/usr/bin`. Overrides: `YTDLP_BIN` / `FFMPEG_BIN`.
- Credenciales: lee `.env.local`/`.env` del repo con parser propio (sin dotenv). No usa deno.

## Cómo funciona
1. Mide la categoría referencia `SEMBRANDO FUTURO` (ref forzando `volumen_extra = 1.0`).
2. Para cada video: yt-dlp descarga bestaudio a un temporal de `os.tmpdir()` (NO pasar la URL de googlevideo directo a ffmpeg → 403), ffmpeg loudnorm midel los primeros 30 s.
3. Multiplicador = `10^((ref_lufs - cur_lufs)/20)`, clamp 0.2–5.0 → `UPDATE videos SET volumen_extra`.
- Audio mudo o que arranca en silencio: loudnorm devuelve `input_i: -inf` → fallback midiendo el archivo completo; si sigue mudo, escribe 1.0 (marca SILENT, cuenta como ok para no reintentar eternamente).

## Flags
- `--missing-only`: solo filas con `volumen_extra IS NULL` (modo cron; de rutina es no-op porque el catálogo está congelado desde 2026-04-22).
- `--limit N`, `--dry-run`: para pruebas.

## Fallos conocidos
- Bot-wall de YouTube ("Sign in to confirm you're not a bot"): intermitente; el script reintenta 3 veces con backoff 20/40 s. Exit 1 solo si TODOS fallan; los NULL se reintentan el sábado siguiente.
- Si los bloqueos se volvieran sostenidos: evaluar cookies de YouTube. **Deno ya está instalado** (2026-12-08, `pip --user` → `~/.local/bin/deno` 2.9.8; yt-dlp lo detecta solo y el script pasa `--remote-components ejs:github` para el solver de desafíos JS — así desapareció el warning "n challenge solving failed").
- Run manual seguro: `node scripts/normalize-loudness.js --missing-only --dry-run --limit 2`.

## Verificación de un cambio
Consultar REST: `videos?select=id,nombre,volumen_extra&id=in.(<ids>)`. Estado inicial post-port: 0 filas NULL (123→1.58489, 430→1.75388 escritos el 2026-12-08, run GREEN real).
