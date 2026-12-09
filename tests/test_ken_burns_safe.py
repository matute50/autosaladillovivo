"""
Tests TDD (RED→GREEN) del Safe-Zone Solver de Ken Burns.
Oracle: las formulas del modelo matemático del spec
(docs/superpowers/specs/2026-12-01-ken-burns-safe-recrop-design.md §3).

El solver debe garantizar que, con object-position == transform-origin == focal
(fx,fy), para toda escala s>=1 la ventana visible quede dentro del bitmap (sin
bordes vacíos) y contenga el 100% de las protected_boxes.
"""
import math
import pytest

from agents.ken_burns_safe import (
    compute_safe_ken_burns,
    build_pan_zoom_config,
    cover_geometry,
    visible_window,
    pad_box,
    focus_from_boxes,
)

RATIO = 16.0 / 9.0
EASING = "cubic-bezier(0.25, 0.1, 0.25, 1.0)"


def window_at(w, h, fx_pct, fy_pct, scale):
    g = cover_geometry(w, h, RATIO)
    return visible_window(g, fx_pct / 100.0, fy_pct / 100.0, scale)


def assert_boxes_contained(w, h, fx_pct, fy_pct, scale, boxes, tol=0.5):
    L, T, R, B = window_at(w, h, fx_pct, fy_pct, scale)
    for i, b in enumerate(boxes):
        assert L - tol <= b["x"], f"box {i} cortada por la izquierda ({L:.1f} > {b['x']})"
        assert R + tol >= b["x"] + b["w"], f"box {i} cortada por la derecha"
        assert T - tol <= b["y"], f"box {i} cortada arriba"
        assert B + tol >= b["y"] + b["h"], f"box {i} cortada abajo"


class TestCoverGeometry:
    def test_landscape_exact_169(self):
        g = cover_geometry(1280, 720, RATIO)
        assert g["cw"] == pytest.approx(1280)
        assert g["ch"] == pytest.approx(720)
        assert g["r_w"] == pytest.approx(1280)
        assert g["r_h"] == pytest.approx(720)

    def test_portrait_wider_crop_than_image(self):
        # 720x1280: cover recorta verticalmente y escala x por 16/9
        g = cover_geometry(720, 1280, RATIO)
        assert g["cw"] == pytest.approx(720)
        assert g["ch"] == pytest.approx(720 / RATIO)
        assert g["r_w"] == pytest.approx(720)
        assert g["r_h"] == pytest.approx(1280)
        assert g["s_cover"] == pytest.approx(1280 * RATIO / 720)

    def test_window_subset_of_bitmap_for_all_scales(self):
        # invariant: sin bordes vacíos para s>=1 cuando origin==object-position
        for (w, h) in [(1280, 720), (720, 1280), (2000, 600), (500, 1400)]:
            g = cover_geometry(w, h, RATIO)
            for fx in (0.05, 0.3, 0.5, 0.8, 0.95):
                for fy in (0.1, 0.5, 0.9):
                    for s in (1.0, 1.18, 2.5):
                        L, T, R, B = visible_window(g, fx, fy, s)
                        assert L >= -1e-6 and T >= -1e-6
                        assert R <= g["r_w"] + 1e-6 and B <= g["r_h"] + 1e-6


class TestSafeZoneSolver:
    def test_single_face_landscape_keeps_desired_scale(self):
        # rostro centrado 240x260 en 1280x720: span 240 << CW → escala deseada intacta
        boxes = [{"x": 520, "y": 100, "w": 240, "h": 260, "type": "face"}]
        cfg = compute_safe_ken_burns(1280, 720, boxes, desired_scale=1.18,
                                     focus_hint=(50.0, 30.0))
        assert cfg["mode"] == "zoom_in"
        assert cfg["scale_start"] == 1.0
        assert cfg["scale_end"] == pytest.approx(1.18)
        assert_boxes_contained(1280, 720, cfg["focus_x"], cfg["focus_y"],
                               cfg["scale_end"], boxes)
        assert cfg["easing"] == EASING

    def test_two_far_faces_focus_midpoint_and_reduces_scale(self):
        # dos rostros muy separados: foco = centro geométrico de la unión;
        # span 1020 → cota segura ~1.19; pedido 1.35 debe recortarse
        boxes = [
            {"x": 100, "y": 200, "w": 200, "h": 220, "type": "face"},
            {"x": 900, "y": 160, "w": 220, "h": 240, "type": "face"},
        ]
        cfg = compute_safe_ken_burns(1280, 720, boxes, desired_scale=1.35,
                                     focus_hint=focus_from_boxes(boxes, 1280, 720))
        assert cfg["mode"] == "zoom_in"
        # centro unión x: (100 + 1120)/2 = 610 → 610/1280*100 = 47.66%
        assert cfg["focus_x"] == pytest.approx(47.66, abs=1.2)
        assert cfg["scale_end"] <= 1.20  # recorte dinámico (1.35 → seguro)
        assert cfg["scale_end"] >= 1.10
        assert_boxes_contained(1280, 720, cfg["focus_x"], cfg["focus_y"],
                               cfg["scale_end"], boxes)

    def test_bottom_banner_portrait_shifts_focus_and_stays_safe(self):
        # cartel en el pie de una vertical 720x1280: el foco debe moverse para
        # que el texto quede 100% contenido ya en s=1 y seguir seguro en s_end
        boxes = [{"x": 40, "y": 1100, "w": 640, "h": 120, "type": "text"}]
        cfg = compute_safe_ken_burns(720, 1280, boxes, desired_scale=1.18,
                                     focus_hint=(50.0, 90.0))
        assert cfg["mode"] == "zoom_in"
        assert cfg["violations"] == []
        assert cfg["focus_y"] >= 93.0  # (Bmax-CH)/(R_h-CH) = 93.17%
        assert cfg["scale_end"] == pytest.approx(1.18, abs=0.07)
        assert_boxes_contained(720, 1280, cfg["focus_x"], cfg["focus_y"],
                               cfg["scale_end"], boxes)

    def test_full_frame_box_forces_static(self):
        boxes = [{"x": 0, "y": 0, "w": 1280, "h": 720, "type": "text"}]
        cfg = compute_safe_ken_burns(1280, 720, boxes, desired_scale=1.18)
        assert cfg["mode"] == "static"
        assert cfg["scale_start"] == 1.0 and cfg["scale_end"] == 1.0

    def test_face_touching_top_edge_reduces_scale_not_crop_face(self):
        # rostro pegado al borde superior: zoom debe achicarse, JAMÁS cortar el rostro.
        # El hint lo fija la regla 1 (zona ojos/frente: y + 0.38*h) vía focus_from_boxes.
        boxes = [{"x": 600, "y": 4, "w": 180, "h": 200, "type": "face"}]
        cfg = compute_safe_ken_burns(1280, 720, boxes, desired_scale=1.18,
                                     focus_hint=focus_from_boxes(boxes, 1280, 720))
        assert cfg["mode"] in ("zoom_in", "static")
        assert_boxes_contained(1280, 720, cfg["focus_x"], cfg["focus_y"],
                               cfg["scale_end"], boxes)
        if cfg["mode"] == "zoom_in":
            assert cfg["scale_end"] < 1.18

    def test_no_boxes_uses_hint_and_desired_scale(self):
        cfg = compute_safe_ken_burns(1280, 720, [], desired_scale=1.10,
                                     focus_hint=(50.0, 50.0))
        assert cfg["mode"] == "zoom_in"
        assert cfg["scale_end"] == pytest.approx(1.10)
        assert cfg["focus_x"] == pytest.approx(50.0)
        assert cfg["focus_y"] == pytest.approx(50.0)

    def test_crop_rect_reported_in_original_pixels(self):
        boxes = [{"x": 520, "y": 100, "w": 240, "h": 260, "type": "face"}]
        cfg = compute_safe_ken_burns(1280, 720, boxes, desired_scale=1.18)
        crop = cfg["crop"]
        # ventana final a scale_end en px de imagen original
        assert crop["width"] == pytest.approx(1280 / cfg["scale_end"], rel=0.01)
        assert crop["left"] >= 0 and crop["top"] >= 0
        assert crop["left"] + crop["width"] <= 1280 + 1
        assert crop["top"] + crop["height"] <= 720 + 1


class TestPadBox:
    def test_face_padding_12_top_8_sides(self):
        p = pad_box(100, 200, 200, 250, top_pct=0.12, side_pct=0.08, bottom_pct=0.04)
        assert p["x"] == pytest.approx(100 - 0.08 * 200)
        assert p["y"] == pytest.approx(200 - 0.12 * 250)
        assert p["w"] == pytest.approx(200 + 2 * 0.08 * 200)
        assert p["h"] == pytest.approx(250 + (0.12 + 0.04) * 250)


class TestBuildPanZoomConfig:
    def test_low_res_short_circuits_to_static(self):
        cfg = build_pan_zoom_config(600, 300, [], is_banner=False)
        assert cfg["mode"] == "static"
        assert cfg["scale_start"] == 1.0 and cfg["scale_end"] == 1.0
        assert cfg["focus_x"] == 50.0 and cfg["focus_y"] == 50.0
        assert cfg["protected_boxes"] == []

    def test_direct_banner_uses_single_movement_contain(self):
        # Texto bien interno: UN solo movimiento 1.0→1.06 (ya no pulso ida-vuelta)
        cfg = build_pan_zoom_config(1280, 720, [{"x": 300, "y": 200, "w": 680, "h": 320, "type": "text"}],
                                    is_banner=True)
        assert cfg["mode"] == "banner_zoom_in"
        assert cfg["kb_direction"] == "zoom_in"
        assert cfg["scale_start"] == pytest.approx(1.0)
        assert cfg["scale_end"] == pytest.approx(1.06)
        assert cfg["fit"] == "contain"

    def test_banner_text_too_close_to_edges_goes_static(self):
        # Regla 2: texto que casi toca los bordes no admite NINGÚN zoom seguro → estático
        cfg = build_pan_zoom_config(1280, 720, [{"x": 10, "y": 10, "w": 1260, "h": 700, "type": "text"}],
                                    is_banner=True)
        assert cfg["mode"] == "static"
        assert cfg["scale_end"] == 1.0
        assert cfg["fit"] == "contain"
        assert cfg["violations"] == []

    def test_faces_force_zoom_in_not_zoom_out(self):
        cfg = build_pan_zoom_config(1280, 720,
                                    [{"x": 300, "y": 100, "w": 200, "h": 220, "type": "face"}],
                                    is_banner=False)
        assert cfg["mode"] == "zoom_in"


class TestAdvisorIntegrationRegressions:
    def test_advisor_scale_cap_respected(self):
        # Escenario: la cara pediría 1.18, pero el advisor limita a 1.05
        boxes = [{"x": 300, "y": 100, "w": 200, "h": 220, "type": "face"}]
        # Simulamos que la configuración viene del merge/advisor
        cfg = compute_safe_ken_burns(1280, 720, boxes, desired_scale=1.18,
                                     scale_cap=1.05)
        assert cfg["scale_end"] == pytest.approx(1.05)

    def test_forbidden_flags_force_static_full_frame(self):
        # Regla: bandera semantic_risk o minors → estático full frame
        boxes = [{"x": 300, "y": 100, "w": 200, "h": 220, "type": "face"}]
        cfg = compute_safe_ken_burns(1280, 720, boxes, forbidden_flags=["semantic_risk"])
        assert cfg["mode"] == "static"
        assert cfg["scale_end"] == 1.0
        # Debe ser 50,50 para full frame
        assert cfg["focus_x"] == 50.0
        assert cfg["focus_y"] == 50.0
