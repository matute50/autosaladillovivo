# Plan: la intro de noticias (noticias.mp4) debe reproducirse con audio

Fecha: 2026-12-01 · Componente: `src/components/layout/VideoSection.tsx`

## Diagnóstico (verificado, no supuesto)
- `public/videos_intro/noticias.mp4` **sí tiene pista de audio**: ffprobe → `h264` + `aac`, duración 4.637 s.
- El elemento que la monta está **hard-muted**: `VideoSection.tsx:799-823` → `<video src="/videos_intro/noticias.mp4?v=20b" autoPlay playsInline muted ...>`.
- Contradicción con la locución: el audio de los slides HTML se fuerza audible
  (`VideoSection.tsx:181-182`: `audioRef.current.volume = 1; audioRef.current.muted = false`).
  O sea: el jingle silente y 200 ms después la voz a volumen 1.
- La intro arranca siempre desde un gesto del usuario (`NewsCard.tsx:76` y
  `TvContentRail.tsx:115` llaman `playSlide(...)` dentro de handlers de click), y
  `useNewsPlayerStore.ts:50/71/85` enciende `isNewsIntroActive`.
  → autoplay **con sonido** es legal en Chrome/Safari en ese camino.
- Riesgo real: si algún día la intro arranca sin gesto, `play()` rechaza con
  `NotAllowedError` y la intro nunca se ve (solo el watchdog de 7 s de
  `VideoSection.tsx:299-310` la rescataría). Por eso el arreglo necesita fallback.

## Diseño (decisión única, sin reescribir la máquina de estados)
1. La intro se comporta igual que la locución: **no mutada**, volumen alto.
2. Audible por defecto: se gatea con `volume > 0` (subir el slider a 0 es la única
   acción explícita "no quiero sonido"; `isMuted` del store arranca en `true` por
   default y la locución HTML lo ignora hoy, gatearse con eso dejaría la intro muda
   otra vez para cualquier visitante nuevo).
3. Piso de volumen del jingle: `max(volume, 0.6)` para que el logo sonoro no quede
   tapado con el slider bajo (default persistido es 0.2) y la transición al locutor
   sea pareja. Constante nombrada, modificable en una línea.
4. Fallback de autoplay: intento explícito `play()`; si rechaza, se muta y se
   reintenta → la intro se ve igual (comportamiento actual), nunca pantalla negra.
5. No se toca `noticias.mp4` ni el pre-roll `overlayIntroVideo` (fuera de alcance).

## Micro-tareas
- T1 constants: `NEWS_INTRO_SRC`, `NEWS_INTRO_VOLUME_FLOOR` al inicio del módulo.
- T2 effect `isNewsIntroActive`: setear `muted`/`volume` + `play()` con catch que
  reintenta mutado (ref guard para no reintentar en loop).
- T3 JSX: `ref={newsIntroRef}`, quitar `muted` fijo, `muted={!introAudible}`,
  src desde la constante; `onEnded`/`onError` y watchdog intactos.
- T4 verify: `npm run lint`, `npm run build`, y chequeo en navegador real vía CDP
  (currentTime avanzando, `muted=false`, `volume>0`, sin `NotAllowedError`).

## Criterio de éxito
Al hacer click en una noticia: el video de intro corre con `muted === false`,
`volume >= 0.6`, `currentTime` avanza y `onEnded` dispara
`START_NEWS_PLAYBACK` al iframe sin que el watchdog de 7 s tenga que intervenir.
