# Farmacia de turno — ajustes de UI (cruz del header + overlay)

Fecha: 2026-12-02
Tamaño: cambio chico sobre la feature ya existente (`docs/superpowers/specs/2026-12-02-farmacia-turno-overlay-design.md` y su plan).
Alcance: solo front (`src/components/ui/FarmaciaWidget.tsx`, `src/components/tv/FarmaciaOverlay.tsx`, `src/hooks/useFarmaciaTurno.ts`, `src/app/globals.css`). El pipeline Python y el DDL **no se tocan**.

## Intento y por qué

La cruz verde es la única entrada a la farmacia de turno y hoy es chica y estática: pasa desapercibida en el header. El objetivo es que se vea y que se note viva. En el overlay sobra información de backoffice (`Fuente: ...`, botón `Actualizar`) y el nombre queda dentro de una caja dura sobre un fondo demasiado transparente.

Dato de contexto que ordena la caché: **el turno de farmacias cambia todos los días a las 08:00**. No hace falta refrescar cada 10 minutos ni ofrecer un botón de refresco manual.

## Metas

1. Cruz del header 50% más grande (`22` -> `33` px).
2. Tonos de verde animados en la cruz (cambio de color continuo, suave).
3. Sin el puntito verde de la esquina superior derecha.
4. Fondo del overlay 10% más opaco (`/50` -> `/60`).
5. Caja del nombre de la farmacia con efecto blur.
6. Dirección y teléfono más grandes.
7. Sin `Fuente: ...` y sin botón `Actualizar` en el pie del overlay.
8. Caché del hook anclada al corte de las 08:00 en vez de un TTL fijo de 10 minutos.

## No metas

- Nada de suscripciones realtime ni polling por intervalo.
- Cambios en `FarmaciaTurnoAgent`, en la tabla `farmacia_turno` o en el cron.
- Cambios en el copy de estados ("Sin dato verificado para hoy", "Último dato verificado...", aviso de desacuerdo): se conservan.
- Ninguna dependencia nueva.

## Anti metas

- Que el header crezca de alto y mueva la fila del nav (clima / cruz / búsqueda).
- Que la animación de verde sea un parpadeo tipo strobo o compita con el brillo del reproductor.
- Que quitar `Actualizar` deje al usuario con un dato viejo todo el día porque la caché no entiende el corte de las 08:00.

## Restricciones

- El botón `size="icon"` de `src/components/ui/button.tsx` es `h-10 w-10` (40px): un ícono de 33px entra con margen, no hay que agrandar el botón. El placeholder de `dynamic()` en `Header.tsx:20` es `w-10 h-10` y sigue calzando.
- Temas claro y oscuro: toda clase nueva debe verse bien en ambos, igual que el resto del overlay.
- Copy visible en español rioplatense, sin anglicismos.
- `globals.css` ya tiene keyframes (`pulse-color-nav-dark|light` en `src/app/globals.css:436`); la animación nueva sigue ese estilo, en CSS y fuera de `@layer` para no pelear con Tailwind.

## Enfoques considerados

**A. Keyframes CSS sobre el color del SVG (elegido).** `lucide` dibuja con `currentColor`, así que una animación de `color` en el ícono alcanza: tres tonos (`emerald-500 -> emerald-300 -> green-400`), ~4s, `ease-in-out`, `infinite`. Cero JavaScript, cero re-renders en el header, y se puede apagar con `prefers-reduced-motion`.

**B. `framer-motion` animando el color del ícono.** Funciona (ya está instalado) pero mete un componente animado en el header, más código para el mismo resultado y no respande `prefers-reduced-motion` sin trabajo extra. Descartado.

**C. Registrar la animación en `tailwind.config.ts` como utilidad del tema.** Sobredimensionado para un ícono puntual; ensucia la configuración global. Descartado.

## Diseños por punto

### Header (`FarmaciaWidget.tsx`)
- `<Cross size={22}>` -> `<Cross size={33}>`.
- Clase nueva `farmacia-cross-anim` sobre el ícono, definida en `globals.css` junto a los keyframes existentes.
- Se borra el `<span>` del puntito verde y, con él, `tieneDatoDeHoy` y el helper `esHoyLocal` del widget (quedan sin uso y los levanta el linter). El hook `useFarmaciaTurno()` deja de consumir `farmacia` en el widget; el botón se muestra siempre igual que hoy.

### Overlay (`FarmaciaOverlay.tsx`)
- Fondo: `bg-black/50` -> `bg-black/60` y `bg-white/50` -> `bg-white/60`.
- Caja del nombre: se le agrega blur propio. El contenedor del overlay ya trae `backdrop-blur-sm`, así que los dos blurs se apilan y el resultado puede quedar sutil; se implementa y se verifica a ojo en la build.
- Dirección: `text-base md:text-lg` -> `text-lg md:text-2xl`.
- Teléfono: `text-xl md:text-2xl` -> `text-2xl md:text-3xl`.
- Pie ("sello de frescura"): se elimina `Fuente: {farmacia.fuente}` y el botón `Actualizar`. Queda solo `Actualizado {HH:MM}` en el lado izquierdo, manteniendo el layout `justify-between` para no mover el borde.

### Caché (`src/lib/farmaciaCache.ts` nuevo + `useFarmaciaTurno.ts`)

Toda la decisión queda en funciones puras (sin `window`, sin Supabase) para poder probarlas con `node --test`:

- **Dato del día cacheado:** TTL = milisegundos hasta el próximo corte de las 08:00 locales (hora del dispositivo; Argentina es UTC-3 fijo, sin DST). Si la consulta ocurre a las 07:30 dura 30 minutos; a las 21:00, hasta las 08:00 del día siguiente. Es el único momento en que el turno cambia, así que no hay motivo de mirar de nuevo.
- **Dato ausente o de otro día cacheado:** TTL recortado a `min(hasta el corte 08:00, 30 minutos)`, la misma cadencia del cron del pipeline. Sin esto, un `Actualizar` borrado dejaría atrapado al lector con el turno de ayer hasta el día siguiente aunque el pipeline publique a las 08:30.
- **Piso anti-llamadas:** si la última consulta fue hace menos de 60 segundos no se repite, aunque la fila cacheada sea de otro día. En ese caso se muestra lo que hay (el overlay ya rotula el dato viejo como "Último dato verificado").
- TTL acotado a `[CACHE_FLOOR_MS, 24h]` para que un reloj del dispositivo corrido no produzca duraciones negativas ni cachés eternos.
- Clave `saladillovivo_farmacia_turno_cache_v1` -> `saladillovivo_farmacia_turno_cache_v2` con `savedAt` y `expiresAt`; la v1 queda huérfana en el `localStorage` y no se lee. JSON ilegible o entrada con forma inesperada -> se descarta y se consulta.
- `refrescar()` forzado queda igual en el hook (lo usa el store interno); la UI simplemente deja de exponerlo.

## Lo que queda librado a quien implemente

- Duración exacta y tonos de la animación (arranco en 4s y los tres tonos de arriba; se ajusta a ojo).
- El grado de blur de la caja del nombre (`backdrop-blur-md` de arranque).
- Si conviene subir también el tamaño del aviso de desacuerdo; no está pedido, no se hace sin pedirlo.

## Verificación

- `npm run lint` y `npm run build` sin errores nuevos.
- Sin tests nuevos de unidad: son cambios de estilo y de una regla de caché. La regla de caché se verifica leyendo el código y en el navegador (cargar la página, mirar el `localStorage` y el `expiresAt`).
- Revisión visual en tema claro y oscuro, header y overlay abierto, con dato del día y sin dato del día.
