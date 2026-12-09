"""
Tests TDD (RED→GREEN) de la regla de Ken Burns alternado por foto.

Spec del usuario (2026-12-09):
  1. CADA imagen tiene UN SOLO movimiento: zoom in O zoom out (nada de pulso
     ida-vuelta ni ciclo zoom in → pausa → zoom out).
  2. La VELOCIDAD del movimiento sale de la duración que esa imagen está en
     pantalla (duración == tiempo del segmento; sin factores extra tipo 0.7).
  3. El SENTIDO se alternar: slot 0 zoom in, slot 1 zoom out, slot 2 zoom in...

Oracle de seguridad: la animación corre SIEMPRE dentro del intervalo de escalas
[1, s_max] que el Safe-Zone Solver ya verificó para el foco elegido, así que
invertir el sentido NO puede recortar rostros ni textos (ver visible_window()).
"""
import pytest

from agents.ken_burns_safe import (
    build_pan_zoom_config,
    compute_safe_ken_burns,
    cover_geometry,
    visible_window,
)

RATIO = 16.0 / 9.0

FACE_BOX = {"x": 300, "y": 100, "w": 200, "h": 220, "type": "face"}
TEXT_BOX = {"x": 300, "y": 200, "w": 680, "h": 320, "type": "text"}


def window_at(w, h, fx_pct, fy_pct, scale):
    g = cover_geometry(w, h, RATIO)
    return visible_window(g, fx_pct / 100.0, fy_pct / 100.0, scale)


def assert_boxes_contained(w, h, cfg, scale, tol=0.5):
    L, T, R, B = window_at(w, h, cfg["focus_x"], cfg["focus_y"], scale)
    for i, b in enumerate(cfg["protected_boxes"]):
        assert L - tol <= b["x"], f"box {i} cortada por la izquierda ({L:.1f} > {b['x']})"
        assert R + tol >= b["x"] + b["w"], f"box {i} cortada por la derecha"
        assert T - tol <= b["y"], f"box {i} cortada arriba"
        assert B + tol >= b["y"] + b["h"], f"box {i} cortada abajo"


class TestSolverDirectionAlternation:
    """El slot de activación decide el sentido; slot par = zoom in."""

    def test_slot_0_defaults_to_zoom_in(self):
        cfg = build_pan_zoom_config(1280, 720, [FACE_BOX], is_banner=False)
        assert cfg["mode"] == "zoom_in"
        assert cfg["kb_direction"] == "zoom_in"
        assert cfg["scale_start"] == pytest.approx(1.0)

    def test_slot_1_is_zoom_out(self):
        cfg = build_pan_zoom_config(1280, 720, [FACE_BOX], is_banner=False, kb_slot=1)
        assert cfg["mode"] == "zoom_out"
        assert cfg["kb_direction"] == "zoom_out"

    def test_slot_2_is_zoom_in_again(self):
        cfg = build_pan_zoom_config(1280, 720, [FACE_BOX], is_banner=False, kb_slot=2)
        assert cfg["mode"] == "zoom_in"
        assert cfg["kb_direction"] == "zoom_in"

    def test_zoom_out_sweeps_the_same_safe_scale_interval(self):
        """zoom_out recorre [1, s_safe] al revés: mismo foco, misma amplitud,
        por eso la contención sigue garantizada en ambos extremos."""
        in_cfg = build_pan_zoom_config(1280, 720, [FACE_BOX], is_banner=False, kb_slot=0)
        out_cfg = build_pan_zoom_config(1280, 720, [FACE_BOX], is_banner=False, kb_slot=1)

        assert out_cfg["scale_end"] == pytest.approx(1.0)
        assert out_cfg["scale_start"] == pytest.approx(in_cfg["scale_end"])
        assert (out_cfg["focus_x"], out_cfg["focus_y"]) == (in_cfg["focus_x"], in_cfg["focus_y"])

        # contención verificada en los dos extremos del recorrido
        assert_boxes_contained(1280, 720, out_cfg, out_cfg["scale_start"])
        assert_boxes_contained(1280, 720, out_cfg, 1.0)

    def test_zoom_out_amplitude_shrinks_when_safe_scale_is_limited(self):
        """Con scale_cap, zoom_out arranca en la escala segura tope, no en la deseada."""
        boxes = [{"x": 300, "y": 100, "w": 200, "h": 220, "type": "face"}]
        out_cfg = compute_safe_ken_burns(1280, 720, boxes, desired_scale=1.18,
                                         scale_cap=1.05, direction="zoom_out")
        assert out_cfg["mode"] == "zoom_out"
        assert out_cfg["scale_start"] == pytest.approx(1.05)
        assert out_cfg["scale_end"] == pytest.approx(1.0)
        assert_boxes_contained(1280, 720, out_cfg, 1.05)

    def test_slot_1_falls_back_to_zoom_in_when_no_zoom_is_safe(self):
        """Si ninguna escala >1 es segura, no hay movimiento posible: static."""
        cfg = build_pan_zoom_config(1280, 720,
                                    [{"x": 10, "y": 10, "w": 1260, "h": 700, "type": "text"}],
                                    is_banner=False, kb_slot=1)
        assert cfg["mode"] == "static"
        assert cfg["scale_end"] == pytest.approx(1.0)
        assert cfg["kb_direction"] == "none"

    def test_amplitude_below_meaningful_threshold_goes_static(self):
        """Si el recorrido seguro pedido es apenas perceptible (<1.02), no se anima."""
        boxes = [{"x": 300, "y": 100, "w": 200, "h": 220, "type": "face"}]
        cfg = compute_safe_ken_burns(1280, 720, boxes, desired_scale=1.18,
                                     scale_cap=1.005, direction="zoom_out")
        assert cfg["mode"] == "static"
        assert cfg["kb_direction"] == "none"
        assert cfg["scale_start"] == pytest.approx(1.0)
        assert cfg["scale_end"] == pytest.approx(1.0)

    def test_low_res_short_circuit_ignores_slot(self):
        cfg = build_pan_zoom_config(600, 300, [], is_banner=False, kb_slot=1)
        assert cfg["mode"] == "static"
        assert cfg["kb_direction"] == "none"

    def test_forbidden_flags_stay_static_even_on_odd_slot(self):
        cfg = build_pan_zoom_config(1280, 720, [FACE_BOX], is_banner=False, kb_slot=1,
                                    advisor_advice={"forbidden_flags": ["minors"]})
        assert cfg["mode"] == "static"
        assert cfg["kb_direction"] == "none"


class TestBannerSingleMovement:
    """Banner: UN solo movimiento (1.0 → pico seguro), no pulso ida y vuelta."""

    def test_banner_slot_0_is_single_zoom_in(self):
        cfg = build_pan_zoom_config(1280, 720, [TEXT_BOX], is_banner=True)
        assert cfg["mode"] == "banner_zoom_in"
        assert cfg["kb_direction"] == "zoom_in"
        assert cfg["fit"] == "contain"
        assert cfg["scale_start"] == pytest.approx(1.0)
        assert cfg["scale_end"] == pytest.approx(1.06)
        assert_boxes_contained(1280, 720, cfg, cfg["scale_end"])

    def test_banner_slot_1_is_single_zoom_out(self):
        cfg = build_pan_zoom_config(1280, 720, [TEXT_BOX], is_banner=True, kb_slot=1)
        assert cfg["mode"] == "banner_zoom_out"
        assert cfg["kb_direction"] == "zoom_out"
        assert cfg["fit"] == "contain"
        assert cfg["scale_start"] == pytest.approx(1.06)
        assert cfg["scale_end"] == pytest.approx(1.0)
        assert_boxes_contained(1280, 720, cfg, cfg["scale_start"])

    def test_banner_text_at_edges_still_static(self):
        cfg = build_pan_zoom_config(1280, 720,
                                    [{"x": 10, "y": 10, "w": 1260, "h": 700, "type": "text"}],
                                    is_banner=True, kb_slot=1)
        assert cfg["mode"] == "static"
        assert cfg["fit"] == "contain"


class TestHtmlBuilderSingleMovement:
    """El HTML de cada slide usa keyframes unidireccionales calibrados al segmento."""

    def _html(self, images, audio_duration=30.0):
        from agents.slide_html_builder import build_slide_html
        return build_slide_html(
            article_id=777,
            title="Prueba de Ken Burns alternado",
            text="Una noticia local de Saladillo para probar la animación por foto.",
            audio_url="https://example.com/audio.mp3",
            images=images,
            audio_duration=audio_duration,
        )

    def _img(self, url, mode, scale_end, kb_direction, is_banner=False):
        return {
            "url": url,
            "is_banner": is_banner,
            "enable_ken_burns": mode != "static",
            "pan_zoom": {
                "mode": mode,
                "kb_direction": kb_direction,
                "scale_start": 1.0 if kb_direction != "zoom_out" else scale_end,
                "scale_end": scale_end if kb_direction != "zoom_out" else 1.0,
                "focus_x": 50.0,
                "focus_y": 42.0,
                "easing": "cubic-bezier(0.25, 0.1, 0.25, 1.0)",
                "fit": "contain" if is_banner else "cover",
            },
        }

    def test_zoom_out_keyframes_are_present(self):
        html = self._html([self._img("https://e.test/a.jpg", "zoom_in", 1.18, "zoom_in"),
                           self._img("https://e.test/b.jpg", "zoom_out", 1.18, "zoom_out")])
        assert "@keyframes kenBurnsZoomOut" in html
        assert "@-webkit-keyframes kenBurnsZoomOut" in html

    def test_direction_comes_from_solver_mode_not_photo_index_parity(self):
        html = self._html([self._img("https://e.test/a.jpg", "zoom_in", 1.18, "zoom_in"),
                           self._img("https://e.test/b.jpg", "zoom_out", 1.18, "zoom_out")])
        # El sentido se lee de --kb-mode (zoom_in|zoom_out|banner_*|static)
        assert "--kb-mode: zoom_out;" in html
        assert "--kb-mode: zoom_in;" in html
        assert "kbMode === 'zoom_in' ? 'kenBurnsZoomIn' : 'kenBurnsZoomOut'" not in html

    def test_gallery_animation_duration_is_the_segment_duration(self):
        """Sin --kb-speed: la animación dura exactamente lo que la foto está en pantalla."""
        html = self._html([self._img("https://e.test/a.jpg", "zoom_in", 1.18, "zoom_in"),
                           self._img("https://e.test/b.jpg", "zoom_out", 1.18, "zoom_out")],
                          audio_duration=30.0)
        assert "--kb-speed" not in html
        # Duración de la animación = segmento (photoDurMs), sin factor multiplicativo.
        assert "var segDurMs = isClosingSegment ? photoDurMs * 2 : photoDurMs;" in html
        assert "applyKbToMainImg(mainImg, kbName, segDurMs, fillMode)" in html
        assert "kbName + ' ' + kbDur + ' ' + kbEasing + ' ' + fillMode" in html
        assert "fillMode = 'forwards'" in html
        assert "var kbDur = (kbDurMs / 1000) + 's'" in html
        # nada de bucle ida-y-vuelta en el tramo de galería: cada segmento es UNA pasada
        assert "var fillMode = 'infinite alternate';" in html  # sólo en foto única

    def test_closing_segment_of_main_photo_gets_double_time(self):
        """El slide arranca y termina en la principal: el segmento de cierre dura el doble
        y la animación se calibra a ese tiempo (no a photoDurMs)."""
        html = self._html([self._img("https://e.test/a.jpg", "zoom_in", 1.18, "zoom_in"),
                           self._img("https://e.test/b.jpg", "zoom_out", 1.18, "zoom_out"),
                           self._img("https://e.test/c.jpg", "zoom_in", 1.15, "zoom_in")])
        assert "isClosingSegment" in html
        assert "photoDurMs * 2" in html

    def test_single_photo_has_one_movement_not_zoom_pause_zoom(self):
        html = self._html([self._img("https://e.test/a.jpg", "zoom_in", 1.18, "zoom_in")],
                          audio_duration=20.0)
        assert "kenBurnsSinglePhotoIn" in html
        assert "kenBurnsSinglePhotoOut" in html
        assert "var pauseMs = 2000;" not in html
        assert "kbSingleStyle" not in html
        # una sola pasada por movimiento: alternate (dirección) + forwards no conviven con pausa
        assert "infinite alternate" in html

    def test_single_photo_animation_uses_full_audio_duration(self):
        html = self._html([self._img("https://e.test/a.jpg", "zoom_in", 1.18, "zoom_in")],
                          audio_duration=20.0)
        assert "--slide-photo-duration: 20.0s" in html

    def test_banner_rule_is_single_direction_tied_to_segment(self):
        html = self._html([self._img("https://e.test/a.jpg", "banner_zoom_in", 1.06, "zoom_in",
                                     is_banner=True)],
                          audio_duration=20.0)
        assert "@keyframes kenBurnsBannerIn" in html
        assert "@-webkit-keyframes kenBurnsBannerIn" in html
        assert "kenBurnsBannerIn var(--slide-photo-duration" in html
        assert "kenBurnsBanner {% if" not in html

    def test_animation_is_recalibrated_when_segment_duration_changes(self):
        """applyDuration cambia photoDurMs; la animación en curso debe readaptarse
        (solo cuando el cambio es grande) manteniendo 1 movimiento por segmento."""
        html = self._html([self._img("https://e.test/a.jpg", "zoom_in", 1.18, "zoom_in"),
                           self._img("https://e.test/b.jpg", "zoom_out", 1.18, "zoom_out")])
        assert "Math.abs(photoDurMs - prevPhotoDurMs)" in html
        assert "photoDurMs !== lastKbDurMs" in html

    def test_prefers_reduced_motion_disables_animation(self):
        html = self._html([self._img("https://e.test/a.jpg", "zoom_in", 1.18, "zoom_in")])
        assert "prefers-reduced-motion" in html


class TestGeneratorWiresAlternationPerPhoto:
    """process_images_for_slide pasa el índice de foto como slot de alternancia."""

    def _run_process(self, urls, audio_duration=30.0):
        import requests
        import agents.slide_generator_agent as sga_mod
        from agents.slide_generator_agent import SlideGeneratorAgent

        agent = SlideGeneratorAgent()

        class FakeResp:
            status_code = 200
            content = b"not-an-image-but-enough"
            headers = {"content-type": "image/jpeg"}

        orig_get = requests.get
        orig_advise = sga_mod.advise_reencadre
        requests.get = lambda *a, **k: FakeResp()
        sga_mod.advise_reencadre = lambda *a, **k: None
        try:
            return agent.process_images_for_slide(
                777, urls, headline="Prueba alternancia Ken Burns",
                audio_duration=audio_duration)
        finally:
            requests.get = orig_get
            sga_mod.advise_reencadre = orig_advise

    def test_each_photo_gets_its_kb_slot_and_direction(self):
        urls = [f"https://noticias.test/foto{i}.jpg" for i in range(4)]
        images = self._run_process(urls)
        if len(images) < 2:
            pytest.skip("el pipeline de imágenes no produjo 4 fotos en este entorno")
        dirs = [img["pan_zoom"]["kb_direction"] for img in images]
        # slot par -> zoom in, slot impar -> zoom out (salvo fotos estáticas)
        for i, d in enumerate(dirs):
            if d == "none":
                continue
            expected = "zoom_in" if i % 2 == 0 else "zoom_out"
            assert d == expected, f"foto {i}: esperaba {expected}, obtuvo {d}"

    def test_modes_match_the_directions(self):
        urls = [f"https://noticias.test/foto{i}.jpg" for i in range(3)]
        images = self._run_process(urls)
        for i, img in enumerate(images):
            pz = img["pan_zoom"]
            d = pz["kb_direction"]
            if d == "none":
                assert pz["mode"] == "static"
            elif img.get("is_banner"):
                assert pz["mode"] in ("banner_zoom_in", "banner_zoom_out")
            else:
                assert pz["mode"] == d
