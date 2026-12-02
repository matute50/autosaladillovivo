# Farmacia de turno: cruz verde en header + overlay sobre el reproductor

Fecha: 2026-12-02 · Estado: aprobado el enfoque (A) y el alcance (solo la de hoy)

## Goal

Mostrar la farmacia de turno de HOY (nombre, direccion, telefono) en una capa semi
transparente sobre el reproductor multimedia, desplegada desde una cruz verde en el
header, con los datos obtenidos por scraping de las tres fuentes locales y persistidos
en Supabase.

## Hallazgos verificados en vivo (2026-12-02)

1. **Las tres fuentes son WordPress y exponen REST API** - mas estable que scrapear HTML:
   - InfoSaladillo: `GET /wp-json/wp/v2/posts?categories=41&orderby=date&order=desc`
     (categoria "Farmacias", id 41). Publica **una nota por dia a las 08:00** con titulo
     `Libertad - Av. Rivadavia 3158 - 2345-532872`. Es la unica fuente con **telefono**.
   - Ahora Saladillo: `GET /wp-json/wp/v2/search?search=farmacias de turno` devuelve el
     post mensual. Su contenido tiene una lista ordenada de 31 items, uno por dia.
     Ojo: el slug es `farmacias-de-turno-julio-2026` pero el contenido dice
     "MES DICIEMBRE 2026" -> el slug NO indica el mes, hay que leer el contenido.
   - ABC Saladillo: pagina canonica `/farmacias-de-turno/` trae un diccionario JS
     `var farmacias = {nombre: {dir, tel, maps}}` (9 farmacias) y `var turnos = [...]`
     de 31 items. **Pero esa pagina esta congelada en Marzo 2026** (su propio JS tiene
     el guard hardcodeado `hoy.getFullYear() !== 2026 || hoy.getMonth() !== 2`).
     Ultimo articulo mensual propio de ABC encontrado: agosto 2026.
2. **Cruce de validacion**: hoy 02/12/2026 -> InfoSaladillo "Libertad - Av. Rivadavia 3158"
   coincide con el item 2 de la lista de Ahora (LIBERTAD - RIVADAVIA 3158). El diccionario
   de ABC aporta el telefono fijo de Libertad (02344-459019) y su direccion formal.
3. **Roll call de farmacias** (diccionario ABC): Abelenda, Cartelle, Demaria, Fuillerat,
   Juan Martin, Libertad, Manzano, Marcos, Orianda.

## Decisiones de diseno

### Origen de datos y roles
- **InfoSaladillo** = fuente primaria del dia (tiene nombre + direccion + telefono).
- **Ahora Saladillo** = calendario del mes (31 dias) -> respaldo y validacion cruzada.
- **ABC Saladillo** = directorio de contactos: nombre -> direccion formal + telefono fijo.
  No se usa como calendario (esta viejo), solo como enriquecimiento de datos.

### Validacion de vigencia
Cada fuente declara el mes en su contenido. Si la fuente NO declara el mes corriente,
se descarta para "hoy" (marca `stale`). Evita mostrar el calendario viejo de ABC.

### Prioridad ante discrepancia
1. InfoSaladillo del dia (si su fecha de publicacion es hoy o ayer).
2. Calendario de Ahora si declara el mes corriente y coincide.
3. Si difieren: se guarda el valor de InfoSaladillo y se registra la discrepancia en
   `discrepancia` (jsonb) para auditoria. Nunca se muestra una farmacia sin respaldo.

### Persistencia
Tabla `farmacia_turno` en Supabase, **una fila por dia** (dia PK), con `fuente`,
`telefono`, `actualizado_en`. Upsert por dia. El pipeline la alimenta; el front lee
solo la fila de hoy. Guardar el mes completo es barato y permite ver "manana" sin
cambiar nada despues.

DDL no se puede aplicar por REST (PostgREST no ejecuta DDL) -> se entrega en bloques
copiables para el SQL Editor de Supabase, idempotentes y solo ASCII.

### Pipeline
El scraper corre dentro del ciclo que ya existe (cron cada 30 min), como paso
independiente y **no fatal**: un fallo de scraping no puede tumbar el pipeline de
noticias ni su semanticidad de exit codes (0/1/2). Guarda de frescura: solo vuelve a
scrapear si la fila de hoy falta o vencio (umbral de horas), para no martillar los
tres sitios cada 30 minutos.

### UI
- Header: caja Buscar 40% mas corta (`max-w-[200px] sm:max-w-[300px]` ->
  `max-w-[120px] sm:max-w-[180px]`).
- Entre el widget del clima y la caja Buscar: boton **cruz verde** (`role=button`,
  aria-label "Farmacia de turno"), mismo lenguaje visual que los otros botones del nav.
- Overlay: mismo patron que el clima extendido - store zustand dedicado
  (`useFarmaciaUIStore`) + componente montado DENTRO del reproductor
  (`VideoSection`), capa `absolute` semi transparente sobre el video que sigue
  reproduciendose. No es un modal que pausa: el video continua.
- Estetica propia del tema farmaceutico: verde cruz (cruz verde de farmacia),
  nombre grande, direccion, telefono como enlace `tel:`, sello de frescura
  ("Actualizado HH:mm - fuente") y fallback claro si no hay datos.

## Criterios de acceptance

1. Al presionar la cruz verde aparece la capa con la farmacia de hoy y el video sigue
   sonando; al presionar de nuevo se cierra.
2. El ancho de la caja Buscar es 40% menor y el header no se rompe en mobile.
3. Si ninguna fuente valida el mes, el overlay muestra un aviso claro (nunca datos
   viejos presentados como actuales).
4. Un fallo del scraper no cambia el exit code del pipeline de noticias.
5. Tests de parsing en verde con fixtures reales de las tres fuentes.

## Ruled out

- Scraping on-demand desde una route de Next: frágil ante cambios de maquetado, repite
  el trabajo en cada request y no aporta persistencia. Descartado por el enfoque A.
- Usar ABC como calendario principal: su pagina canonica esta congelada en Marzo 2026.
- Parsear el HTML completo de los tres portales: hay REST API disponible y es mas barata.
