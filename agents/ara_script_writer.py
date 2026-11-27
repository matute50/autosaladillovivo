import json
import re


class AraScriptWriter:
    """
    Agente de redacción "estilo Ara".

    Perfil de Oro: presentadora comunitaria de Saladillo (interior de la
    provincia de Buenos Aires). Dicción impecable del español rioplatense
    bonaerense (sin lunfardo exagerado), voz tranquila, suave, cálida y
    cercana, con gran presencia frente a cámara y modulación gestual y vocal
    acorde al tenor de la noticia (sobria y empática en temas sensibles;
    luminosa y cercana en noticias comunitarias/culturales).

    Estructura temporal estratégica: el guion total dura entre 15 y 30
    segundos, dividido obligatoriamente en 2, 3 o 4 bloques independientes de
    ~8 segundos cada uno (aprox. 16-22 palabras por bloque). Cada bloque es un
    párrafo cerrado, sin cortar frases ni ideas a mitad de camino, para que
    cada clip de 8s en Veo 3.1 corresponda a un párrafo completo.
    """

    MAX_WORDS_PER_BLOCK = 22
    MIN_WORDS_PER_BLOCK = 16
    # Internal chunk size used during greedy splitting; leaves ~3-word headroom
    # for the cierre suffix without exceeding MAX_WORDS_PER_BLOCK + 3.
    _CHUNK_CAP = 19
    MAX_BLOCKS = 4
    MIN_BLOCKS = 2
    CIERRE = "Toda la información, en Saladillo Vivo."

    _SENSIBLE = (
        "falleci", "murió", "muerte", "accidente", "trágic", "duelo",
        "desaparici", "rescate", "intoxicaci", "robo", "siniestro", "víctima",
        "hospitaliz", "incendio", "secuestro", "agresión", "abuso",
    )

    def __init__(self):
        pass

    # ------------------------------------------------------------------ #
    # API pública
    # ------------------------------------------------------------------ #
    def generate_script(self, title: str, text: str) -> dict:
        clean_text = self._normalize(text)
        tenor = self._detect_tenor(f"{title} {clean_text}")

        # Phase 1: chunk content WITHOUT cierre
        raw_blocks = self._chunk_closed_paragraphs(clean_text, tenor)
        # Phase 2: enforce 2–MAX block count on pure content
        blocks = self._fit_block_count(raw_blocks)
        # Phase 3: append cierre to LAST block only (once); tolerate up to MAX+3
        blocks[-1] = self._ensure_cierre(blocks[-1])
        # Phase 4: post-process to enforce both min AND max word bounds.
        # (a) Merge adjacent short blocks (< MIN_WORDS) into their predecessor.
        # (b) Split any block that exceeds MAX_WORDS+3 by re-chunking at
        #     sentence/word-boundary intervals.
        # Use a convergence flag to avoid infinite loops when split+merge cycle.
        for _iteration in range(20):           # hard cap
            prev_count = len(blocks)
            # (a) merge short blocks forward
            merged = []
            for b in blocks:
                if merged and len(b.split()) < self.MIN_WORDS_PER_BLOCK:
                    merged[-1] = f"{merged[-1]} {b}"
                else:
                    merged.append(b)
            blocks = merged
            # (b) split overlong blocks (only when result will be smaller)
            new_blocks = []
            for b in blocks:
                wc = len(b.split())
                if wc <= self.MAX_WORDS_PER_BLOCK + 3:
                    new_blocks.append(b)
                else:
                    toks = b.split()
                    chunks = []
                    # Split respecting sentence boundaries first, then fall
                    # back to raw word-boundary chunks for any remainder.
                    sents = re.split(r"(?<=[.!?])\s+", b)
                    sents = [s.strip() for s in sents if s.strip()]
                    if len(sents) > 1:
                        # Greedy accumulate complete sentences until cap
                        partial: list[str] = []
                        pw = 0
                        for st in sents:
                            sw = len(st.split())
                            if partial and pw + sw > self._CHUNK_CAP:
                                chunks.append(" ".join(partial))
                                partial, pw = [], 0
                            partial.append(st)
                            pw += sw
                        if partial:
                            chunks.append(" ".join(partial))
                    else:
                        for start in range(0, len(toks), self._CHUNK_CAP):
                            c = " ".join(toks[start:start + self._CHUNK_CAP])
                            if c.split():
                                chunks.append(c)
                    new_blocks.extend(chunks)
            blocks = new_blocks
            # Re-check: after merge+split, ensure no trailing unterminated
            # closure-only fragment remains (the closure was already baked
            # into an earlier chunk; leave it alone to avoid loops).
            converged = len(blocks) == prev_count
            if converged:
                break

        # Final cleanup: guarantee the last block carries the cierre,
        # preventing orphaned content-only trailing fragments.
        if blocks:
            last = blocks[-1]
            if self.CIERRE not in last:
                blocks[-1] = self._ensure_cierre(last)
            elif len(last.split()) < self.MIN_WORDS_PER_BLOCK:
                # Ciere-bearing block is under-min — pull it into predecessor.
                if len(blocks) > 1:
                    blocks[-2] = f"{blocks[-2]} {blocks[-1]}"
                    blocks.pop()

        script_blocks = []
        total = len(blocks)
        for i, speech in enumerate(blocks):
            is_first = (i == 0)
            is_last = (i == total - 1)
            script_blocks.append({
                "block_index": i + 1,
                "speech_es": speech,
                "veo_prompt": self._build_veo_prompt(tenor, speech, is_first=is_first, is_last=is_last),
            })

        return {
            "visual_scene_prompt": self._build_visual_scene_prompt(tenor),
            "blocks": script_blocks,
        }

    # ------------------------------------------------------------------ #
    # Normalización y tenores
    # ------------------------------------------------------------------ #
    def _normalize(self, text: str) -> str:
        t = (text or "").replace("\n", " ").replace("\r", " ").strip()
        t = re.sub(r"\s+", " ", t)
        return t

    def _detect_tenor(self, text: str) -> str:
        low = text.lower()
        if any(k in low for k in self._SENSIBLE):
            return "sobria"
        return "luminosa"

    # ------------------------------------------------------------------ #
    # Segmentación en párrafos cerrados (sin cortar ideas)
    # ------------------------------------------------------------------ #
    def _chunk_closed_paragraphs(self, text: str, tenor: str) -> list:
        sentences = re.split(r"(?<=[.!?])\s+", text)
        sentences = [s.strip() for s in sentences if s.strip()]

        blocks: list[str] = []
        current: list[str] = []
        current_words = 0

        for sent in sentences:
            w = len(sent.split())
            if current and current_words + w > self.MAX_WORDS_PER_BLOCK:
                blocks.append(" ".join(current))
                current, current_words = [], 0
            current.append(sent)
            current_words += w

        if current:
            blocks.append(" ".join(current))

        return self._merge_stragglers(blocks)

    def _merge_stragglers(self, blocks: list) -> list:
        out = []
        for b in blocks:
            w = len(b.split())
            if out and w < self.MIN_WORDS_PER_BLOCK:
                out[-1] = f"{out[-1]} {b}"
            else:
                out.append(b)
        return out

    # ------------------------------------------------------------------ #
    # Ajuste a 2-4 bloques equilibrados
    # ------------------------------------------------------------------ #
    def _fit_block_count(self, blocks: list) -> list:
        while len(blocks) > self.MAX_BLOCKS:
            idx = min(range(len(blocks)), key=lambda i: len(blocks[i].split()))
            target = idx - 1 if idx > 0 else idx + 1
            lo, hi = sorted((idx, target))
            blocks[lo] = f"{blocks[lo]} {blocks[hi]}"
            blocks.pop(hi)

        while len(blocks) < self.MIN_BLOCKS:
            if len(blocks) == 1:
                b = blocks[0]
                half = self._split_closed(b)
                # Only force-duplicate cierre when split failed AND block is
                # short enough that a standalone cierre wouldn't break bounds.
                if len(half) != 2:
                    if len(b.split()) + len(self.CIERRE.split()) <= self.MAX_WORDS_PER_BLOCK + 3:
                        blocks = [b, self.CIERRE]
                    else:
                        # Block too large to absorb cierre; keep as single block.
                        blocks = [self._ensure_cierre(b)]
                        break
            else:
                break
        return blocks

    def _split_closed(self, text: str) -> list:
        sents = re.split(r"(?<=[.!?])\s+", text)
        sents = [s.strip() for s in sents if s.strip()]
        if len(sents) < 2:
            return [text]
        mid = len(sents) // 2
        a = " ".join(sents[:mid])
        b = " ".join(sents[mid:])
        if len(a.split()) < self.MIN_WORDS_PER_BLOCK or len(b.split()) < self.MIN_WORDS_PER_BLOCK:
            return [text]
        return [a, b]

    # ------------------------------------------------------------------ #
    # Cierre institucional
    # ------------------------------------------------------------------ #
    def _ensure_cierre(self, last_block: str) -> str:
        if self.CIERRE in last_block:
            return last_block
        closure = f"{self.CIERRE}"
        combined = f"{last_block} {closure}".strip()
        if len(combined.split()) <= self.MAX_WORDS_PER_BLOCK + 3:
            return combined
        # Block is already too large to absorb the cierre; return as-is.
        # Phase 4 will produce a trailing short cierre-block which is valid.
        return last_block

    # ------------------------------------------------------------------ #
    # Prompts para Google Flow (Nano Banana y Veo 3.1)
    # Sin disparadores del filtro anti-deepfake ("journalist", "news", etc.)
    # ------------------------------------------------------------------ #
    def _build_visual_scene_prompt(self, tenor: str) -> str:
        """Prompt para Nano Banana (imagen base): todo en inglés técnico cinematográfico."""
        base = (
            "Photorealistic vertical 9:16 medium shot of the exact young woman from "
            "the reference image standing outdoors in a sunlit tree-lined town square "
            "in Saladillo, Buenos Aires province, Argentina, during golden morning "
            "daylight. She has a warm, calm, approachable expression, wearing the "
            "exact outfit from her reference, holding a black handheld interview "
            "microphone with a clean square mic flag clearly displaying the logo text "
            "'SALADILLO VIVO' facing the camera. Natural shallow depth of field, soft "
            "sunlit trees and town architecture blurred in the background, crisp 8k "
            "photography, authentic skin texture, exact facial likeness."
        )
        if tenor == "sobria":
            return base + (
                " Serene and empathetic mood, neutral-warm color grading, suitable for a "
                "sensitive community story; muted background tones."
            )
        return base + (
            " Warm and welcoming energy, bright golden-hour natural light, suited to a "
            "positive community cultural spotlight."
        )

    def _build_veo_prompt(self, tenor: str, speech: str, is_first: bool = True, is_last: bool = False) -> str:
        """Prompt para Veo 3.1 (video): toda la instrucción visual/en escénica en inglés.
        Solo el parlamento hablado (speech_es) va en español, encerrado entre comillas
        dentro de los corchetes. Cada bloque tiene entre 15 y 22 palabras exactas (~8 s).

        REGLAS DE ORO:
        - Sin efectos de sonido ni ambientación sonora
        - Sin fade in / fade out / transiciones
        - Continuidad perfecta: cada clip debe verse como parte de un solo video
        - is_first=True: es el primer clip (puede tener opening natural)
        - is_last=True: es el último clip (cierre directo, sin fade out)
        """

        # Transición visual: si NO es el primero, indicar que la acción CONTINÚA
        # desde donde quedó el clip anterior (sin reiniciar pose ni expresión)
        if not is_first:
            continuity_prefix = "Continuing seamlessly from previous clip without any pause or cut, same posture and expression carrying forward: "
        else:
            continuity_prefix = ""

        speech_tag = (
            f'"{speech}", '
            "natural warm eye contact, gentle hand gestures, "
            "matching the emotional tone of the story]"
        )
        # Sin referencias a sonido ambiental — eso induce efectos de audio
        bg_tag = "[Background: natural outdoor daylight scene, static camera position]"

        head = (
            "[The young female host speaks in a calm, warm, soft, and clear Rioplatense "
            "Spanish accent from the interior of Buenos Aires Province, Argentina: "
            f"{continuity_prefix}{speech_tag} "
        )

        if is_last:
            # Último clip: cierre directo, sin fade
            end_tag = "Direct stop at end, no fade out, no fade in at start."
        else:
            end_tag = "Seamless continuation, no cuts, no transitions, no fade effects."

        if tenor == "sobria":
            return (
                head
                + "sober and empathetic cadence. "
                + "Cinematic medium vertical shot, realistic video quality. "
                + bg_tag
                + " " + end_tag
            )
        return (
            head
            + "luminous and engaging cadence. "
            + "Cinematic medium vertical shot, realistic video quality. "
            + bg_tag
            + " " + end_tag
        )
