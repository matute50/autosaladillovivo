# Diagnóstico: reescritura IA y gancho sobre la imagen

## Contrato actual del gancho (diciembre 2026)
UN solo `titulo_gancho_imagen` por noticia: la LLM entrega una única frase (ideal 4-9 palabras, máx 14), `_gancho_gate` la valida (3-14 palabras, sin `…`/`...`, última palabra no colgante), si falla hay UN reintento enfocado (`_regenerate_gancho`, pasa el motivo al prompt) y después clamp de `titulo_radial` con corte encoma. `_pick_best_gancho` y el array de 5 opciones fueron eliminados; la columna `titulo_gancho_imagen_opciones` sigue existiendo en Supabase pero ya no se escribe ni se consulta. Las menciones al scorer en este documento son historial del diagnóstico.

## Regla de oro
Cuando "el prompt está en el código pero el resultado parece heurístico", el problema casi nunca es el prompt: es que **ningún proveedor de texto tiene API key cargada** y el rewriter cae al `local_heuristic_fallback` en el 100% de las noticias. Todo lo que cuelgue del LLM (gancho de 5 opciones, `titulo_radial`, pulido editorial) queda muerto sin que el pipeline lo anuncie.

**Segunda regla de oro:** un campo bien generado y bien guardado NO es un campo publicado. Antes de decir "ya está en el sitio", verificar el camino del consumidor (abajo).

## Orden de verificación
1. **Probar los proveedores, no leer el prompt.** Instanciar el agente e imprimir si cada proveedor quedó con key:
   ```python
   from agents.ai_rewriter_agent import AiRewriterAgent
   ag = AiRewriterAgent()
   for k, p in ag.providers.items():
       print(f"{k:12s} key_set={bool(p.get('key'))}  name={p['name']}")
   ```
   `key_set=False` en todos ⇒ el paso de reescritura por IA nunca se ejecuta; el resto de la cadena igual publica (heurístico → TTS → slide → Supabase), así que el sitio funciona "bien" con contenido plano.
2. **Confirmarlo con contadores del log del cron** (no con lectura narrativa):
   ```bash
   L=~/.hermes/logs/pipeline.log
   grep -c "IA exitosa" "$L"                           # respuestas reales del LLM
   grep -c "Aplicando Fallback Heurístico Local" "$L"  # caídas al heurístico
   grep -c "Gancho seleccionado de" "$L"               # veces que corrió el scorer
   ```
   Fallbacks ≈ total de reescrituras e "IA exitosa" = 0 ⇒ faltan claves, no mala suerte ni prompt malo.
3. **Comparar el NOMBRE de las variables que el código lee contra las que existen en `.env`.** El bank de TTS usa `GEMINI_API_KEY_NN`; el rewriter busca `GEMINI_API_KEY`, `GOOGLE_API_KEY`, `NEXT_PUBLIC_GEMINI_API_KEY`, `GROQ_API_KEY`, `GLM_API_KEY`/`ZHIPU_API_KEY`, `OPENROUTER_API_KEY`, `OPENAI_API_KEY`. Claves presentes pero con otro nombre = proveedor sin key.
   ```bash
   grep -oE "^[A-Z0-9_]+=" .env | sort -u   # solo nombres; nunca valores de keys
   ```
   Imprimir nombres, jamás valores.
4. **Firma visible en la BD**: `titulo_gancho_imagen` idéntico a `title` (o cortado al medio de una cita, con comilla sin cerrar) en muchas filas recientes ⇒ gancho generado por clamp heurístico, no por la LLM.

## Columnas nuevas en Supabase
- Verificar que la columna existe **antes** de asumir que el campo se persiste: `GET /rest/v1/articles?select=id,<col>&limit=1` responde 400 con `code: 42703`, `column articles.<col> does not exist`.
- `storage_agent.py` reintenta el PATCH borrando la columna desconocida cuando el error trae `'in the schema cache'`: el log muestra el update como exitoso **y el campo se pierde en silencio**. Un campo nuevo exige DDL (`ALTER TABLE ... ADD COLUMN ... jsonb`, ver skill `supabase-sql-schema`) y verificación con un select explícito sobre la fila publicada — no leyendo el código.

## Gancho sobre la imagen (tarea editorial)
- `_gancho_gate(gancho)` es método de instancia: llamarlo `Clase._gancho_gate(x)` comete el `self` con el string y revienta con `TypeError`. Instanciar el agente primero.
- Reglas del gate (mismas que `_gancho_is_coherent` en `qa_agent.py`): 3–14 palabras, sin `…`/`...`, última palabra fuera de `_DANGLING_WORDS` (preposición, conjunción, artículo o adjetivo huérfano). Editorialmente apuntar a 4–9 palabras con verbo de acción conjugado + topónimo o cifra.
- **Formato de entrega al usuario**: UN titular por noticia (no 5 variantes). Si el usuario pide variantes, aclarar que el pipeline genera uno solo validado por gate y que elegir entre 5 quedó eliminado por pedido explícito.
- Si el prompt llega con placeholder (`[PEGA AQUÍ EL TEXTO COMPLETO DE LA NOTICIA]`) y no trajeron noticia: **no pedir el texto**. Tomar las filas más recientes ya publicadas (`select=id,title,text,titulo_gancho_imagen&order=id.desc&limit=2`) y hacer el trabajo editorial sobre contenido real; ofrecer aplicar la misma pasada a las demás.
- Rigor editorial: todo dato del titular tiene que estar en el cuerpo de la nota (cifras, topónimos, tiempos). Nada de negaciones o rivalidades inferidas ("no fue una carrera" solo si la nota lo respalda). Prohibido nombrar el medio de origen.
- **Cuidado con el bonus de verbo del scorer:** detecta verbo conjugado por sufijo (`word.endswith("en")`, `"an"`, `"ó"`…), y los sufijos `en`/`an` matchean también las preposiciones sueltas. Un titular con "en" se lleva +20 y gana por accidente sobre uno mejor estructurado (topónimo + dos puntos + verbo real). Al auditar una elección: recalcular el scoring a mano y, si el ganador lo saca por "en", corregir el heuristic excluyendo funciones cortas del set `_DANGLING` o exigiendo palabra ≥4 letras — no cambiar el prompt ni las opciones.

## Persistido ≠ visible: verificar el camino del consumidor (orden obligatorio)
Una columna nueva con datos correctos puede no aparecer jamás en el sitio. Los tres cortes posibles, en este orden:

1. **La consulta del frontend no selecciona la columna.**
   ```bash
   grep -c "titulo_gancho_imagen" src/lib/data.ts        # 0 = la columna nunca llega al componente
   grep -n "apiUrl = .*rest/v1/articles?select=" src/lib/data.ts   # mirar cada select manualmente
   ```
   Cada función de datos (`getArticlesForHome`, `getArticles`, `getArticlesForRss`, `getArticleById`) tiene su propia lista: agregar la columna en TODAS, no solo en la que se usó para probar.
2. **El componente tiene el orden de fallback invertido.**
   ```bash
   grep -n "ganchoImagen\|rawTitle" src/components/NewsCard.tsx
   # rawTitle || ganchoImagen  →  el título gana siempre; el gancho solo se vería si title estuviera vacío
   ```
   Para que un campo nuevo se muestre hay que invertir la precedencia (`gancho || title`), no basta con que exista en el objeto.
3. **El HTML servido no lo contiene** (prueba final, con evidencia):
   ```bash
   curl -sL https://www.saladillovivo.com.ar -o /tmp/sv.html
   grep -c "gancho" /tmp/sv.html                      # 0 => no se renderiza, pase lo que pase en la BD
   grep -o "<fragmento del gancho>[^<]\{0,60\}" /tmp/sv.html | head -3
   ```
   El renderizado puede estar en el payload RSC con acentos escapados: si el grep del texto acentuado falla, buscar una parte sin acentos ("Peregrinaci") y contar hits. Los `next: { revalidate: 30…300 }` de `data.ts` significan que el cambio puede tardar minutos en verse: esperar o tocar la ruta con query string, no concluir "no funcionó".

Nunca reportar "el gancho ya está publicado" solo porque la fila de Supabase tiene el valor. La cadena completa es: generador → columna → `select` del fetch → precedencia del componente → HTML servido.

## Backfill de contenido ya publicado
El arreglo del generador sólo beneficia a las noticias que entran de acá en más; las filas viejas hay que repararlas explícitamente con `scripts/backfill_gancho.py`:

```bash
.venv/bin/python scripts/backfill_gancho.py --ids 1266           # PREVIEW: no escribe
.venv/bin/python scripts/backfill_gancho.py --ids 1266 --apply   # escribe
.venv/bin/python scripts/backfill_gancho.py --ids 1266,1265 --apply
```

Reglas del backfill (por qué están así):
- **Preview por defecto** y `--apply` explícito: se está tocando contenido visible en producción; el humano ve las 5 opciones y el scoring antes de escribir.
- **Parchear una whitelist de columnas** (`titulo_gancho_imagen`, `titulo_gancho_imagen_opciones`). NO usar `storage_agent.update_with_ai`: ese método re-redacta `title`/`text`/SEO de una nota ya publicada.
- **No tocar `updatedAt` ni `created_at`**: el feed ordena por `created_at DESC` y destacados/orden del carrusel dependen de eso; mover el timestamp reordena el sitio.
- **No regenerar audio ni slide** desde un backfill de texto: son otra pasada, otro costo de cuota y otro riesgo.
- **Verificar releyendo la fila después del PATCH 204** (GET del mismo id y comparar), no confiando en el código de estado.
- Detectar el estado roto antes de arreglar: gancho que es idéntico al `title` o prefijo de él ⇒ es clamp heurístico viejo, eso es exactamente lo que hay que reemplazar.
- Aplicar de a una fila primero y mostrar el resultado; recién después el lote.
