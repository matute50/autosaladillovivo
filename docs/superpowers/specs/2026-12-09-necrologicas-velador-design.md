# Necrológicas "Velador" en la columna de anuncios — Spec

**Fecha:** 2026-12-09 · **Estado:** aprobado por Matías en conversación (GIF provisto por él)

## 1. Qué es

Una tarjeta "velador" en la columna derecha de anuncios de la home: arriba el GIF
`Candle_flame_flickers_on_lily_d58330fa.gif` (llama de vela sobre fondo negro puro,
480×270, 127 frames), y debajo los fallecidos de los últimos 2 días de InfoSaladillo.
Cada persona se muestra 4 segundos; el cambio entre nombres es un fundido a negro
(fade out → fade in), que empasta con el fondo negro del GIF.

Datos por persona: **fecha de fallecimiento, nombre y apellido, edad**.

## 2. Fuente de datos

InfoSaladillo (WordPress, tema Jago) expone su API REST pública:

- Categoría `necrologicas` → `id=10` (`/wp-json/wp/v2/categories?search=necrolog`).
- Listado: `GET /wp-json/wp/v2/posts?categories=10&per_page=10&orderby=date&order=desc&after=<ISO-UTC>`
- Cada post trae `date` (local, `-03:00`), `date_gmt`, `title.rendered`, `link`,
  y el cuerpo con el parte de CESPAZ. Ejemplo real (2026-12-09):

  > CESPAZ informa: que falleció a la edad de 78 años LUCIA MATILDE MÉNDEZ de GRECO.
  > Sus restos son velados en sala A de Ces Paz. Sepelio el día 09/12/2026 a las 11:15 hs…

- **Precedente exacto en el repo:** `agents/farmacia_turno_agent.py` ya consume la misma
  API de este sitio (`categories=41`) con User-Agent Mozilla y upsert a Supabase.
  Este feature es un agente hermano, no una modificación del de farmacia.

## 3. Contrato de datos (lo que se muestra vs. lo que se sabe)

El parte de CESPAZ **no declara explícitamente la fecha de fallecimiento**; declara la
fecha de sepelio. Regla de honestidad:

- `fecha_sepelio`: parseada de `Sepelio … el día DD/MM/YYYY`.
- `fecha_fallecimiento` (columna que muestra la tarjeta): `fecha_sepelio` si existe;
  si no, la fecha de publicación del post (proxy conservador — el parte se publica el
  día del fallecimiento o al día siguiente).
- En la tarjeta la fecha se muestra **sin etiqueta** (solo "9 de diciembre", formato
  `es-AR`): así no se afirma "fallecimiento" cuando lo que sabemos es sepelio/publicación.

## 4. Arquitectura

```
InfoSaladillo WP-JSON (cat 10, últimos 48 h)
        │  agents/necrologicas_agent.py  (scraper + parser + upsert, hermano de farmacia)
        ▼
Supabase tabla nueva `necrologicas` (RLS: SELECT público, escritura service-role)
        │  useNecrologicas (anon key, client-side, igual que useFarmaciaTurno)
        ▼
NecrologicasVelador.tsx en DesktopLayout, columna aside de AdsSection
   GIF vela arriba · rotación 4 s/persona · fade to black (framer-motion)
```

- **Scrapeo:** paso NO-fatal en `~/.hermes/scripts/saladillo_pipeline.sh` (mismo patrón
  que el paso farmacia; no puede tumbar el exit code del pipeline de noticias).
- **No toca el flujo de noticias:** las necrológicas ya son excluidas de audio/slide
  (ítem 6, `es_noticia_necrologica`); este feature es un canal paralelo y no modifica
  ese contrato.
- **Limpieza:** el agente borra filas con `publicado_at < now() - 7 días` en cada ciclo
  (la purga nocturna de `articles` no llega a esta tabla; la tabla debe quedarse chica).
- **Ventana visible:** el front solo muestra filas cuya `fecha_fallecimiento` esté dentro
  de los últimos 2 días (filtro client-side además del `after` del scrapeo).
- Si no hay nadie dentro de la ventana → **la tarjeta no se renderiza** (sin vela fantasma).

## 5. Componente visual

- Ubicación: columna derecha del `DesktopLayout`, **arriba de** `AdsSection`, dentro del
  mismo `aside` (`max-w-350`). Solo desktop (la TV es desktop); mobile lo hereda si el
  layout lo muestra, sin trabajo extra.
- Estilo: tarjeta negra (fondo `#000`, borde sutil `border-white/10`), GIF centrado arriba
  (ancho completo de la tarjeta, `img` plano — no `next/image` — para conservar animación),
  debajo el bloque de la persona: nombre (serif/blanco, ~18px), edad ("de 78 años"),
  fecha ("9 de diciembre"). Título de sección discreto: "Necrológicas".
- Rotación: `setInterval` 4000 ms sobre la lista ordenada (fecha desc, nombre asc).
  Transición con `AnimatePresence` de framer-motion (dependencia ya presente en el repo):
  salida `opacity 1→0` (0.8 s ease-in), entrada `opacity 0→1` (0.8 s ease-out). El
  intervalo de 4 s es el tiempo de permanencia visible.
- El GIF nunca se funde: solo el bloque de nombres funde a negro.
- Renuevo de datos: fetch al montar + `setInterval` de 15 min (sesiones TV largas).
  Sin caché localStorage (a diferencia de farmacia: son filas livianas y la ventana es corta).

## 6. Persistencia (tabla Supabase)

```sql
CREATE TABLE IF NOT EXISTS public.necrologicas (
  id BIGSERIAL PRIMARY KEY,
  wp_id BIGINT NOT NULL UNIQUE,
  slug TEXT NOT NULL,
  title TEXT NOT NULL,
  nombre TEXT NOT NULL,
  edad INT,
  fecha_fallecimiento DATE NOT NULL,
  fecha_sepelio DATE,
  url TEXT NOT NULL,
  publicado_at TIMESTAMPTZ NOT NULL,
  scraped_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_necrologicas_fecha ON public.necrologicas (fecha_fallecimiento DESC);
ALTER TABLE public.necrologicas ENABLE ROW LEVEL SECURITY;
CREATE POLICY necrologicas_public_read ON public.necrologicas FOR SELECT USING (true);
```

DDL se aplica en el Dashboard SQL Editor (PostgREST no ejecuta DDL — skill
`supabase-sql-schema`), en bloques, idempotente. El scraper escribe con service-role
upsert sobre `wp_id`.

## 7. Parsing (reglas con fixtures reales)

Del texto plano del post (HTML stripped):

- **Edad:** `falleci[óo]\s+(?:a\s+la\s+edad\s+de|a\s+los|de)\s+(\d{1,3})\s*años?`
- **Nombre:** lo que sigue a la edad hasta el primer `.` o `:`; se conserva tal cual
  (mayúsculas del parte), con `de`/`y` internos en minúscula. Ej:
  `78 años LUCIA MATILDE MÉNDEZ de GRECO.` → `LUCIA MATILDE MÉNDEZ de GRECO`.
- **Fallback de nombre:** título recortado con `/ecrol[óo]gica\s+(.+)$/` — cubre los
  typos reales del medio ("Mecrológica Marcó", "Ncerológica Ricazzi").
- **Sepelio:** `(?:[Ss]epelio)[^0-9]{0,20}?(\d{1,2})/(\d{1,2})/(\d{4})`.
- Post sin edad y sin nombre parseable → se **omite** (no se inventa nada) y se loguea.

## 8. Ética y riesgos

- Datos de un parte público ya publicado por el medio local; se muestra con la misma
  información, sin agregar interpretaciones ni fotos de la persona.
- No se fabrica la fecha de muerte (ver §3).
- Ventana corta (2 días) + purga propia (7 días): el dato deja de exponerse solo.
- Riesgo operativo: si InfoSaladillo cambia la API o cae, el agente falla sin romper el
  pipeline (paso no-fatal) y la tarjeta simplemente no aparece.

## 9. Criterios de aceptación

1. Tabla `necrologicas` existe con RLS de lectura pública; upsert idempotente por `wp_id`.
2. En un ciclo real, las 3 necrológicas vigentes del día (Méndez/Azpeitia/Aguirre) quedan
   en la tabla con nombre, edad y fecha correctos.
3. En la home, la tarjeta aparece arriba de los anuncios con el GIF animado y rota los
   nombres con fade to black cada 4 s.
4. Con 0 entradas en la ventana de 2 días, no se renderiza la tarjeta.
5. `scripts/run_tests.sh` verde; pipeline cron sigue 0/2/1 intacto aunque el scraper de
   necrológicas falle.
