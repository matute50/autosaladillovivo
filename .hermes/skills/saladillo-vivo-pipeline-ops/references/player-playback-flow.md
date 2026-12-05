# Flujo de reproducción del reproductor (TV/Next.js)

Fuente de verdad: `~/saladillo-vivo-pro/src/`.

## Cadena de clic → slide → vuelta a YouTube

1. `components/tv/TvContentRail.tsx::handleCardClick` — arma `{url: url_slide, type:'html', duration: animation_duration || duration || 15, audioUrl, title}` y llama `playSlide()`. `audioUrl` pasa por `getProcessedAudioUrl` (relativos se anteponen con `NEXT_PUBLIC_MEDIA_URL` o `https://media.saladillovivo.com.ar`).
2. `store/useNewsPlayerStore.ts` — estado del slide (`currentSlide`, `isPlaying`, `stopSlide`). `playSlide` normaliza `embedsAudio ?? true`.
3. `store/usePlayerStore.ts::pauseForSlide()` — guarda `savedVideo` + `savedProgress` y pausa el video YouTube. `resumeAfterSlide()` — reanuda `savedVideo` con `startAt: savedProgress` e intro aleatoria.
4. `components/layout/VideoSection.tsx` — orquestador (efecto "Gestión de duración y limpieza del slide", ~línea 165):
   - `<audio hidden>` compartido: `onLoadedMetadata` → `setAudioDurationSec(el.duration)` y `postMessage SET_AUDIO_DURATION` al iframe del slide (Ken Burns se readapta en runtime).
   - `onEnded` del audio → `stopSlide(); resumeAfterSlide();` — ÚNICA vía de vuelta a YouTube cuando hay audio.
   - Timer de respaldo del slide: el slide NO tiene duración máxima propia. Con audio conocido = `audioDurationSec + 1s` (cola para fade a presentación YouTube). Sin audio pero con `currentSlide.duration` configurado = esa duración. Sin audio conocido NI `slideDur` → NO se programa timer (evita cortar una locución larga): el slide se cierra por `onEnded` o cuando `onLoadedMetadata` revele la duración y re-dispare el effect.
   - Fade-out de 1s SOLO cuando NO hay audio conocido (`hasKnownAudio === false`).
5. Slides `.html` de Supabase Storage se renderizan via `srcDoc` (CSP `default-src: none` del storage bloquea iframe directo).

## Flujo de reproducción simplificado (sin clips post-news, fix 2026-11-13)

Secuencia directa de 6 pasos: clic → intro `noticias.mp4` → slide → retorno inmediato a YouTube. **No existen videos musicales intermedios ni categoría `clips` en este flujo.**

| Paso | Qué pasa | Duración | Cómo se dispara |
|------|----------|----------|-----------------|
| **0** | YouTube reproduce normalmente | — | Estado inicial |
| **1** | Clic en noticia → YouTube pausa, guarda estado (`savedVideo` + `savedProgress`) | Instantáneo | `handleCardClick` → `playSlide()` |
| **2** | Fade-in de `noticias.mp4` (intro marca) con audio | ~4.64 s | Overlay `z-[998]` aparece; watchdog 7s de seguridad |
| **3** | Fade-in de slide (iframe) con audio centralizado | 0.3 s | `noticias.mp4` termina (`onEnded`) → padre envía `START_NEWS_PLAYBACK` |
| **4** | Slide reproduce animaciones + subtítulos sincronizados por `AUDIO_TIME_UPDATE` | `audio_duracion_total` | Handler `onTimeUpdate` del `<audio>` padre (~cada 250ms) |
| **5** | Audio `<audio>` termina (`onEnded`) → `stopSlide()` | — | Handler `onEnded` del elemento `<audio>` centralizado |
| **6** | Fade-in directo de 0.3s del video YouTube original | 0.3 s | `resumeAfterSlide()` carga `savedVideo` con `startAt: savedProgress` |

**Paso 6 es directo:** tras cerrar el slide se restaura inmediatamente el video YouTube que estaba reproduciéndose antes. No hay introducciones musicales, no hay categoría `clips`, no hay videos intermedios.

**Fade-in del slide:** el contenedor del iframe aplica `opacity: 0 → 1` con `transition-opacity duration-300` al recibir `START_NEWS_PLAYBACK`.

**Fade-in del YouTube post-slide:** `resumeAfterSlide()` setea estado `isPostNewsFadeIn: true`; el div wrapper del slot activo usa `transition-opacity duration-300`; el handler `onLoadedData` o `onCanPlay` del video restaura opacidad 1 tras 300ms.

**Orden de capas (z-index):**
- Slides HTML: `z-40`
- YouTube / slots A-B: `z-10` / `z-20`
- Overlay intro `noticias.mp4`: `z-[998]`
- Overlay musical clips (ya no usado en este flujo): omitido

## Protocolo postMessage (definitivo, fix 2026-11-13)

### Padre → Iframe
```typescript
// 1. Arranque: intro terminó, slide visible, audio empieza
{ type: 'START_NEWS_PLAYBACK', payload: { duration: number } }

// 2. Tick de sincronización (~cada 250ms mientras suena audio)
{ type: 'AUDIO_TIME_UPDATE', payload: { currentTime: number, duration: number } }

// 3. Cierre ordenado (solo si padre fuerza; no usado en flujo normal)
{ type: 'SLIDE_CLOSE', payload: {} }
```

### Iframe → Padre
```typescript
// 1. Slide cargó, parseó sus datos, está listo para recibir START
{ type: 'SLIDE_READY', payload: { slideDuration: number } }

// 2. Error interno en el slide (imagen no carga, JS crash)
{ type: 'SLIDE_ERROR', payload: { message: string } }
```

**Reglas:**
- El iframe **no arranca** animaciones ni subtítulos hasta recibir `START_NEWS_PLAYBACK`.
- `AUDIO_TIME_UPDATE` es la **única fuente de tiempo** para el slide (no `Date.now()` interno).
- `slideDuration` en `SLIDE_READY` = `audio_duracion_total + 1.0` (segundo extra de cola).
- En flujo normal, el padre NO envía `SLIDE_CLOSE`; el cierre ocurre por unmount React cuando `stopSlide()` desmonta el iframe.

## Datos de entrada del SlideGeneratorAgent

El pipeline (orchestrator) entrega al agente estos campos ya procesados:

```python
{
    "article_id": int,
    "titulo_gancho": str,           # ≤14 palabras, para mostrar en página
    "cuerpo_para_locucion": str,    # texto que fue al TTS (sin título)
    "audio_url": str,               # URL pública bucket audios
    "audio_duracion_total": float,  # segundos exactos del MP3 final (body + 1s + promo)
    "imagen_principal": str,        # URL imagen principal (la que se ve en página)
    "galeria": List[str],           # TODAS las fotos de la noticia (incluye principal como primera)
    "frases_promo_usada": str,      # la frase promocional concatenada al audio
    "subtitulos": List[Dict],       # [{text, start, end, is_promo: bool}, ...]
    "centros_atencion": List[Dict], # por imagen: {x, y, zoom_in, zoom_out} para Ken Burns
}
```

**Regla crítica:** cada slide usa **exclusivamente** imágenes de su propia noticia. Prohibido cross-article image usage.

**Duración del slide generado:** `audio_duracion_total + 1.0` segundo (cola de seguridad).

## Manejo de errores y fallbacks

| Escenario | Comportamiento |
|-----------|---------------|
| **A — Sin slide HTML** (`url_slide` no existe o 404) | Audio suena completo, sin imagen/animación |
| **B — Sin audio** (`audio_url` no existe) | Slide mudo, imágenes animan normal (Ken Burns/crossfade) |
| **C — JS error en slide** | Iframe envía `SLIDE_ERROR`; padre ejecuta fade-out slide a los 2s y cierra |
| **D — Audio dura más de lo esperado** | Watchdog: `Math.max(30, duracion * 1.5)` segundos como techo máximo |
| **E — Iframe no responde `START_NEWS_PLAYBACK`** | Timeout 5s desde el mensaje → `stopSlide()` automático |

## Pitfalls críticos — React reutiliza iframe entre noticias

Si falta `key` estable en el contenedor del iframe, React recicla el DOM node al cambiar de noticia. Consecuencias: timers huérfanos de la noticia anterior siguen corriendo, fotogramas se superponen, subtítulos aparecen con datos de otra nota.

**Regla:** siempre usar `key={rawUrl}` (o clave estable única por artículo) en el `<div>` que envuelve el `<iframe>` para forzar desmontaje/remontaje completo cuando cambia la fuente del slide.

## Pitfalls críticos — Timer de rotación inmune a mensajes repetidos

El bug "la imagen principal parpadea y queda clavada" tenía como causa que `applyDuration` (llamado desde cada `AUDIO_TIME_UPDATE` que llega ~cada 250ms) hacía `clearInterval(slideInterval)` y recreaba el timer con `currentIndex=0`. La rotación nunca avanzaba.

**Regla:** en JS de slides gobernado por iframe-parent postMessage, el timer de avance debe ser creado una sola vez en init. Los mensajes SOLO ajustan variables (`photoDurMs`, `--slide-photo-duration`), NUNCA recrean el `setInterval`. Inmunizar el timer contra mensajes repetidos.

## Consulta de lectura Supabase (artículos recientes) — patrón fiable

Para listar las últimas N noticias publicadas o verificar sus `audio_url`/`url_slide`, cargar la key publishable desde `.env` dentro de un script Python (el key publishable/anon NO es secret-guardado, pero el scrubber del terminal redacta claves pegadas inline y causa `401 Invalid API key` o `InvalidURL`):

```python
keys = {}
with open('.env') as f:
    for line in f:
        line = line.strip()
        if '=' in line and not line.startswith('#'):
            k, v = line.split('=', 1); keys[k] = v
key = keys.get('NEXT_PUBLIC_SUPABASE_ANON_KEY') or keys.get('SUPABASE_ANON_KEY')
h = {'apikey': key, 'Authorization': f'Bearer {key}'}
r = requests.get('https://otwvfihzaznyjvjtkvvd.supabase.co/rest/v1/articles',
    params={'select': 'id,title,audio_url,url_slide', 'order': 'created_at.desc', 'limit': '3', 'is_published': 'eq.true'}, headers=h)
```

Para lecturas usa la key publishable/anon; la `SUPABASE_SERVICE_ROLE_KEY` es solo para subir a los buckets `slides`/`audios`.

## Regla de negocio inquebrantable (definida por el usuario, reiterada)

- El audio de la noticia suena COMPLETO: locución hasta el final + silencio 1s + frase promocional, sin fade ni corte.
- El video de YouTube recién vuelve cuando el slide llegó al final de su duración (audio `onEnded` o timer de respaldo vencido).
- Cualquier cambio en `VideoSection.tsx` que toque fade, timers o `onEnded` debe respetar ambas.

## Pitfalls históricos

- **YouTube `onEnded` interrumpe el slide de noticias (fix 2026-11-12):** el iframe de YouTube dispara `onEnded` aunque el jugador esté PAUSADO por el slide (el iframe reporta estado 0 cuando el video alcanza su fin, incluso en pausa). Sin guardia, `VideoPlayer.tsx::onEnded` llama `onClose` → `VideoSection::onClose` → `handleOnEnded()` → carga el siguiente video + intro pre-roll, que tapa/interrumpe el slide justo antes de la frase promocional (síntoma: el cuerpo se lee completo pero la promo se corta). Doble guardia obligatoria:
  1. En `VideoPlayer.tsx::onEnded`: exigir `finalPlaying &&` (el jugador solo debe notificar fin si estaba reproduciendo activamente).
  2. En `VideoSection.tsx`, handlers `onClose` de SLOT A y SLOT B: añadir `&& !isNewsSlide && !isNewsImageAudio` para que el video principal NUNCA se reanude mientras hay una noticia en curso — la noticia es prioridad absoluta.
- **Fade-out sobre la promo**: el fade de 1s arrancaba en `duración_audio − 1000ms`, exactamente sobre la frase institucional (el MP3 tiene relleno del códec en la cola) — se desvanecía la última sílaba. Con audio conocido: volumen 1 hasta `onEnded`, sin fade.
- **Margen del timer de respaldo = +1s, nunca más (fix 2026-11-11):** el usuario exige que cada slide dure exactamente `audio + 1s`. Un margen de +3s desalineaba el cierre y, peor, el fallback `(slideDur > 5 ? Math.max(slideDur, 35) : 40)` cortaba el slide a los 40s cuando `audioDurationSec` era aún null (carrera con `onLoadedMetadata`) y `slideDur` era 0 → truncaba cualquier locución >40s antes de la promo. Regla: si la duración real del audio aún no cargó, NO programar corte — esperar `onEnded` y dejar que `onLoadedMetadata` dispare la re-ejecución del effect. Limpiar timer con guard `if (timer) clearTimeout(timer)`.
- `clearTimeout(null)` rompe TS: crear el timer condicional y limpiar con guard (`if (t) clearTimeout(t)`).
- El type-check del frontend es por LSP: el repo NO tiene typescript instalado y `npx tsc` instala un paquete falso (`tsc@2.x`).
- `NewsModal`/`ReproductorMultimedia` (vista web de la nota) usan `NewsSlidePlayer`/`VideoPlayer` con su propio `onEnded→onClose`; el modo TV es `VideoSection` — no confundir al parchar.
- **Dual-audio en slide con `srcDoc` (RESUELTO 2026-11-11, commit `b600363`):** ya NO existe `<audio id="slideAudio">` en el HTML generado ni llamadas a `audio.play()`/`audio.pause()` desde el iframe. La sincronización es ahora 100% centralizada por `VideoSection.tsx` via `postMessage` (`START_NEWS_PLAYBACK`, `SET_AUDIO_DURATION`, `AUDIO_TIME_UPDATE`). El iframe solo recibe mensajes; no controla reproducción alguna. Cualquier agente nuevo debe respetar este patrón: el HTML del slide nunca debe contener `<audio>` ni manipularlo por JS.
- **Umbral promo antiguo (>8s):** ahora `>=5.0s` para incluir promo en noticias cortas. Si se modifica, actualizar también `test_slide_promo_included_for_short_articles` en `tests/test_slide_generator_agent.py`.
- **Race condition de doble timer en `VideoSection.tsx` (fix 2026-11-12):** No programar timers de cierre de slide en `useEffect` dependientes de `audioDurationSec`. El timer debe ser programado en el handler `onLoadedMetadata` del elemento `<audio>` (`slideCloseTimerRef.current = setTimeout(..., (el.duration + 1) * 1000)`). El evento `onEnded` del `<audio>` es la fuente primaria de verdad y debe cancelar explícitamente el timer de respaldo (`if (slideCloseTimerRef.current) clearTimeout(slideCloseTimerRef.current)`).
- **Manejo de errores en `<audio onError>` (fix 2026-11-12):** Si el audio falla al cargar (red, CORS, URL rota), el evento `onError` debe cancelar los timers, ejecutar `stopSlide()` y `resumeAfterSlide()` para evitar que el reproductor quede colgado indefinidamente.
- **AudioSync re-asigna `src` durante slide activo y dispara `onEnded` prematuro (fix 2026-11-13):** el `useEffect` AudioSync en `VideoSection.tsx` (línea ~225) reaccionaba a cambios de `volume`, `isMuted`, `currentVideo` y re-ejecutaba `audioRef.current.src = audioUrl` aunque fuera LA MISMA URL. En varios navegadores, re-asignar `src` al mismo valor resetea el elemento de audio internamente y dispara `onEnded` → `stopSlide()` → el slide se cierra antes de terminar la frase promocional. **Fix:** guard early-return al inicio del effect: `if (isSlidePlaying && (isNewsSlide || isNewsImageAudio)) return;` (no tocar el audio mientras el slide suena). Añadir `isSlidePlaying` al array de dependencias para que el guard se evalúe reactivamente.
- **`embedsAudio` en `TvContentRail.tsx` (fix 2026-11-12):** Los slides HTML no manejan `<audio>` interno; el audio es centralizado por `VideoSection.tsx`. `TvContentRail` debe pasar `embedsAudio: false` explícitamente al llamar `playSlide()` para mantener paridad con `NewsCard.tsx`.
- **IDs numéricos de Supabase rompen comparación de slots (fix 2026-11-12):** Las funciones que consultan la tabla `videos` vía RPC directo (no a través de las interfaces tipadas) pueden devolver `id` como número cuando la columna es `int4`/`bigint`. El sistema de slots compara IDs con `===` (strict equality): si `slotAVideo.id` es un string `"142"` pero `currentVideo.id` es el número `142`, la comparación falla silenciosamente — el slot no se asigna, el video musical no se reproduce. **Regla:** todas las funciones que devuelven `Video | null` deben normalizar `id` a string y `createdAt` a ISO: `{ ...item, id: String(item.id), createdAt: item.createdAt ? new Date(item.createdAt).toISOString() : new Date().toISOString() }`. Esto aplica especialmente a `getRandomMusicalVideo()` y cualquier función custom que construya `Video` a mano.
- **Flujo post-news sin clip visible: diagnóstico recomendado.** Cuando el usuario reporta que el clip musical no aparece tras un slide de noticias, agregar logs en tres puntos: (1) dentro de `finishIntro()` ANTES del `set()`: `console.log('BEFORE set:', get().currentVideo?.id)`; (2) DESPUÉS del `set()`: confirmar `isContentPlaying: true` y el `musical.id`; (3) en el `useEffect` de sincronización de slots en `VideoSection.tsx`: log de `activeSlot`, `currentVideo.id`, `slotAVideo?.id`, `slotBVideo?.id`. Si el log de slot no muestra el nuevo ID de musical, el problema está en que `currentVideo` no se actualizó o el slot swap no se disparó; si el log sí lo muestra pero el video no se ve, el problema es de autoplay (`isContentPlaying !== true` o el player prop `autoplay` no se activa).
- **Grep de chunk minificado de Next.js no confirma cambios frontend:** `VideoSection.tsx` es un client component que vive en un chunk cargado dinámicamente, NO en los chunks listados en el HTML inicial. Grepear el bundle deployado puede dar falsos negativos (el código cambia pero el grep busca en el HTML estático) o falsos positivos (un string idéntico aparece en otro contexto). Regla: verificar cambios frontend por `next build` exit 0 + revisión del archivo fuente + prueba en navegador, nunca confiar en grep del bundle para confirmar atributos de componentes cliente.
