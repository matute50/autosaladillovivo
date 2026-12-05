# Ensamblaje del MP3 de noticia: ffmpeg, NO pydub

## Requisito funcional (regla editorial)
El `.mp3` de cada slide debe ser **cuerpo de la noticia + exactamente 1000 ms de silencio + frase promocional** (elegida determinísticamente por `article_id`). Si la promo no se oye, el slide queda sin su frase institucional y se considera bug.

## Por qué ffmpeg y no pydub
El pipeline corre en **Python 3.14**, donde el módulo estándar `audioop` fue **removido**. `pydub` depende de `audioop`, así que `AudioSegment.from_file(...)` y el export **fallan silenciosamente** ahí.

Síntoma típico: `_splice_exact_pause` y `_join_with_pause` (basados en pydub) devuelven `None`, y el código cae en el último recurso de publicar **solo el cuerpo sin la promo**.

**Regla:** cualquier operación de concatenación / silencio / medición de duración / export MP3 en el audio del pipeline debe usar **`ffmpeg`/`ffprobe`** vía `subprocess`, no pydub. Verificar disponibilidad con `_ffmpeg_exists()` (busca `ffmpeg` en PATH y también la ruta absoluta `/home/matias/.hermes/tools/ffmpeg-9.0.1-linux-x64/bin/`).

## Estrategia robusta de ensamblaje
1. **Doble síntesis** (método principal): sintetizar cuerpo y promo POR SEPARADO con la MISMA voz/motor, luego unirlos. Es determinista; no depende de que el TTS produzca un silencio detectable.
2. Sintetizar la promo forzando el MISMO motor que funcionó para el cuerpo (`prefer_engine=`), para que no cambie de voz.
3. Concatenar con `ffmpeg` usando `adelay` sobre la promo y `concat`:
   ```
   ffmpeg -y -i body.mp3 -i promo.mp3 \
     -filter_complex "[1:a]adelay=1000|1000[p];[0:a][p]concat=n=2:v=0:a=1[out]" \
     -map "[out]" -c:a libmp3lame -b:a 128k joined.mp3
   ```
4. Medir duración real final con `ffprobe -show_entries format=duration`.

## Verificación
El MP3 final debe loggear `ffmpeg concat OK: cuerpo + 1000ms silencio + promo` y reportar duración mayor que la del cuerpo solo. Confirmar en el log la línea `✅ Audio ensamblado: cuerpo + 1s pausa + promo`.

## Regeneración masiva
`scripts/regenerate_recent_audio.py` regenera audio + slide (usa `process_article_audio`). Corre con `REGEN_DAYS=365 REGEN_LIMIT=300` para todos los publicados. **Bloqueo externo:** las keys de Gemini TTS free agotan su cupo diario (HTTP 429) tras ~25-30 artículos; el resto falla hasta que resetea. No es bug del código — esperar el reset diario y relanzar.

## Límite de stack
Nunca apagar la promo como último recurso. Si el ensamblaje falla, loggear error CRÍTICO; publicar el MP3 sin promo es una regresión silenciosa que el usuario detecta por ausencia de la frase institucional.
