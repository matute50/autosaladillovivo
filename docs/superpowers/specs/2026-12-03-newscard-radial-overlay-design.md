# NewsCard grilla: overlay radial simétrico (viñeta + gradientes)

Fecha: 2026-12-03
Componente: `src/components/NewsCard.tsx` (todas las instancias: grid, carrusel, columnas)

## Intento (por qué)

Las cards de la grilla hoy oscurecen el centro de la foto: el gradiente inferior ocupa
toda la card con `via-black/60` en la mitad, así que la imagen se ve "sucias" en el medio.
Se quiere que la foto se vea limpia en el centro y que la oscurecimiento solo aparezca
hacia los bordes, subiendo desde 0 hasta el valor máximo actual (negro 95%) en los cuatro
límites de la imagen.

## Objetivos

- Oscuridad de overlay = 0 en el centro geométrico de la imagen.
- La rampa llega al valor actual (rgba(0,0,0,0.95)) en los límites superior, inferior,
  izquierdo y derecho; las esquinas (fuera de la elipse) quedan también en 0.95.
- El título blanco sobre el borde inferior y el chip de hora (esquina superior
  izquierda) mantienen legibilidad (banda ≥95% en esos bordes).

## No objetivos

- No tocar `NoticiaClient.tsx` (vista de nota) ni los overlays del player/slide.
- No cambiar tipografía, botón play, hover scale ni animación de entrada.

## Restricciones

- Mantiene el proceso fit-test de NewsCard (14 palabras, 6 viewports): 0 fallos,
  overlay_pct < 100 (skill `saladillo-vivo-newscard-fit-test`).
- Sin dependencias nuevas; Tailwind arbitrary values como en el resto del componente.

## Enfoques considerados

1. **Elipse anisotrópica** — arriba/abajo 95%, izquierda/derecha solo la viñeta suave
   actual (bg-black/10 + inset shadow). Respeta el valor de cada lado hoy.
2. **Elipse uniforme 95% (ELEGIDO — opción elegida por el usuario)** — rampa radial
   simétrica: 0 en el centro, 95% en los cuatro límites; las esquinas quedan 95%
   porque están fuera de la elipse. Más dramático y parejo.

## Diseño

Reemplazar las tres capas actuales (`NewsCard.tsx:215-217`: viñeta radial-mask +
gradiente top lineal + gradiente bottom lineal) por **una sola capa**:

- Elipse `closest-side` centrada en el geometría de la card → semiejes = ancho/2 y
  alto/2 → pasa exactamente por los puntos medios de los cuatro bordes.
- Ramp: `transparent 0% → rgba(0,0,0,0.95) 100%` (linear en la distancia elíptica).
- Fuera de la elipse (esquinas) CSS fija el color final → 95%.

Decisiones del builder (propongo, corregibles):

- Una sola capa `z-10 pointer-events-none` (basta: el título/chip/play quedan en z-30).
- Se elimina el inset shadow de la viñeta: la rampa radial ya da el perfil pedido y
  el shadow ensuciaría el "cero en el centro".
- Aplica igual a card destacada y estándar (misma lógica de overlay; la tipografía
  responsive no se toca).
