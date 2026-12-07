# -*- coding: utf-8 -*-
"""
agents/slide_image_analysis.py — Funciones de análisis de imágenes para slides
==========================================================================
Funciones puras para detección de rostros, banners, atención visual y cajas protegidas.
"""

import os
import logging

try:
    import cv2
    HAS_CV2 = True
except ImportError:
    HAS_CV2 = False

try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    HAS_NUMPY = False

try:
    import mediapipe as mp
    HAS_MEDIAPIPE = True
except ImportError:
    HAS_MEDIAPIPE = False

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

try:
    from .ken_burns_safe import pad_box as kb_pad_box
    KEN_BURNS_SAFE = True
except (ImportError, AttributeError):
    KEN_BURNS_SAFE = False

_log = logging.getLogger(__name__)


# --- CONSTANTES Y SINGLETON DE DETECTOR FACIAL ---
FACE_CONFIDENCE_MIN = 0.6  # falsos positivos por debajo de esto se descartan
FACE_MODEL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 
                             "..", "assets", "models", "blaze_face_short_range.tflite")
_FACE_DETECTOR = None      # None=no intentado | False=no disponible | objeto=listo

def _get_face_detector():
    """Singleton del MediaPipe FaceDetector (BlazeFace short range, tflite, CPU liviano)."""
    global _FACE_DETECTOR
    if _FACE_DETECTOR is not None:
        return _FACE_DETECTOR if _FACE_DETECTOR is not False else None
    try:
        if not os.path.exists(FACE_MODEL_PATH):
            _log.warning("Modelo facial no encontrado: %s", FACE_MODEL_PATH)
            _FACE_DETECTOR = False
            return None
        import mediapipe as mp
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision as mp_vision
        options = mp_vision.FaceDetectorOptions(
            base_options=mp_python.BaseOptions(model_asset_path=FACE_MODEL_PATH),
            running_mode=mp_vision.RunningMode.IMAGE,
            min_detection_confidence=FACE_CONFIDENCE_MIN,
        )
        _FACE_DETECTOR = mp_vision.FaceDetector.create_from_options(options)
    except Exception as exc:
        _log.warning("MediaPipe no disponible (%s); fallback cascadas Haar.", exc)
        _FACE_DETECTOR = False
    return _FACE_DETECTOR if _FACE_DETECTOR is not False else None


# --- FUNCIONES PURES DE ANALISIS DE IMÁGENES ---
def detect_banner_or_sign_title(gray, w, h):
    """Detecta el título principal dentro de un cartel, banner o fotografía de letrero."""
    total_area = float(w * h)

    # Gradiente morfológico para aislar los trazos de caracteres tipográficos
    grad = cv2.morphologyEx(gray, cv2.MORPH_GRADIENT, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)))
    _, thresh = cv2.threshold(grad, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)

    # Conectar caracteres horizontales para agrupar palabras en líneas de titular
    kernel_line = cv2.getStructuringElement(cv2.MORPH_RECT, (25, 4))
    connected = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, kernel_line)
    contours, _ = cv2.findContours(connected, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)

    candidates = []
    for c in contours:
        x, y, bw, bh = cv2.boundingRect(c)
        area = bw * bh
        if area > 0.35 * total_area or bw > 0.95 * w or bh > 0.90 * h:
            continue
        ratio = bw / float(bh) if bh > 0 else 0
        if ratio >= 1.3 and (0.015 * h <= bh <= 0.25 * h) and (0.001 * total_area <= area <= 0.22 * total_area):
            y_center_pct = (y + bh / 2.0) / float(h)
            pos_bonus = 1.40 if (0.10 <= y_center_pct <= 0.58) else 0.85
            importance = (bh ** 2) * bw * pos_bonus
            candidates.append((importance, x, y, bw, bh))

    if candidates:
        candidates.sort(key=lambda item: item[0], reverse=True)
        best_imp, tx, ty, tbw, tbh = candidates[0]
        same_line = [c for c in candidates if abs((c[2] + c[4]/2.0) - (ty + tbh/2.0)) < (tbh * 0.75)]
        if same_line:
            min_x = min(c[1] for c in same_line)
            max_x = max(c[1] + c[3] for c in same_line)
            avg_y = sum(c[2] + c[4]/2.0 for c in same_line) / len(same_line)
            cx = ((min_x + max_x) / 2.0) / float(w) * 100.0
            cy = avg_y / float(h) * 100.0
        else:
            cx = (tx + tbw / 2.0) / float(w) * 100.0
            cy = (ty + tbh / 2.0) / float(h) * 100.0
        cx = max(18.0, min(cx, 82.0))
        cy = max(18.0, min(cy, 75.0))
        return round(cx, 1), round(cy, 1), True

    return 50.0, 38.0, False


def _overlap_big(a, b):
    """Verifica si dos cajas se solapan ≥70% de su área."""
    ix = max(0.0, min(a['x'] + a['w'], b['x'] + b['w'])) - max(a['x'], b['x'])
    iy = max(0.0, min(a['y'] + a['h'], b['y'] + b['h'])) - max(a['y'], b['y'])
    amin = min(a['w'] * a['h'], b['w'] * b['h'])
    return amin > 0 and (ix * iy) / amin > 0.7


def extract_protected_boxes(image_bytes, logger=None):
    """Cajas protegidas en píxeles originales (Regla 1 + Regla 2): rostros MediaPipe + franjas de texto."""
    log = logger or _log
    protected = []
    faces = []
    if not HAS_CV2 or not image_bytes:
        return protected, faces
    try:
        np_arr = np.frombuffer(image_bytes, np.uint8)
        img = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
        if img is None:
            return protected, faces
        h_img, w_img = img.shape[:2]

        # --- Rostros: MediaPipe con score; fallback Haar si no está disponible ---
        detector = _get_face_detector()
        if detector is not None:
            import mediapipe as mp
            rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
            for det in detector.detect(mp_img).detections:
                conf = float(det.categories[0].score) if det.categories else 0.0
                if conf < FACE_CONFIDENCE_MIN:
                    continue
                bb = det.bounding_box
                faces.append({
                    "x": float(bb.origin_x), "y": float(bb.origin_y),
                    "w": float(bb.width), "h": float(bb.height),
                    "confidence": round(conf, 3)
                })
        if not faces:
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            cascades = [
                cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml'),
                cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_alt2.xml'),
            ]
            for cascade in cascades:
                for (x, y, w, h) in cascade.detectMultiScale(gray, 1.15, 4):
                    faces.append({
                        "x": float(x), "y": float(y), "w": float(w), "h": float(h),
                        "confidence": 0.6
                    })
                if faces:
                    break

        # --- Texto/carteles: franjas morfológicas de alto contraste ---
        text_boxes = []
        if w_img >= 500 and h_img >= 300:
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            gray_blur = cv2.GaussianBlur(gray, (3, 3), 0)
            gradient = cv2.threshold(gray_blur, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)[1]
            close = cv2.morphologyEx(gradient, cv2.MORPH_CLOSE,
                                     cv2.getStructuringElement(cv2.MORPH_RECT, (25, 7)))
            contours, _ = cv2.findContours(close, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            total_area = float(w_img * h_img)
            for cnt in contours:
                x, y, w, h = cv2.boundingRect(cnt)
                if w > 90 and h > 22 and w > 2.6 * h:
                    area_pct = (w * h) / total_area * 100.0
                    if 0.4 < area_pct < 28:
                        text_boxes.append({"x": float(x), "y": float(y), "w": float(w), "h": float(h)})

        # Dedupe: texto que solapa ≥70% con un rostro no se protege como texto
        def _overlap_big(a, b):
            ix = max(0.0, min(a['x'] + a['w'], b['x'] + b['w'])) - max(a['x'], b['x'])
            iy = max(0.0, min(a['y'] + a['h'], b['y'] + b['h']))
            amin = min(a['w'] * a['h'], b['w'] * b['h'])
            return amin > 0 and (ix * iy) / amin > 0.7

        text_boxes = [t for t in text_boxes if not any(_overlap_big(t, f) for f in faces)]

        # Padding de seguridad (Regla 1: 12% arriba cabezas / 8% laterales)
        for f in faces:
            box = kb_pad_box(f['x'], f['y'], f['w'], f['h'],
                             top_pct=0.12, side_pct=0.08, bottom_pct=0.04)
            box.update({"type": "face", "confidence": f.get("confidence")})
            protected.append(box)
        for t in text_boxes:
            box = kb_pad_box(t['x'], t['y'], t['w'], t['h'],
                             top_pct=0.06, side_pct=0.04, bottom_pct=0.06)
            box.update({"type": "text"})
            protected.append(box)

        # Clamp al bitmap
        for b in protected:
            b['x'] = max(0.0, b['x'])
            b['y'] = max(0.0, b['y'])
            b['w'] = min(b['w'], float(w_img) - b['x'])
            b['h'] = min(b['h'], float(h_img) - b['y'])
    except Exception as e:
        log.warning(f"extract_protected_boxes falló: {e}")
    return protected, faces


def detect_attention_center(image_bytes, image_url="", logger=None):
    """Determina con IA y visión por computadora el punto de atención, encuadre y tipo de composición."""
    log = logger or _log
    if not HAS_CV2 or not HAS_NUMPY:
        return 50.0, 45.0, False, "fallback_sin_cv"
    try:
        nparr = np.frombuffer(image_bytes, np.uint8)
        img_bgr = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img_bgr is None:
            return 50.0, 45.0, False, "error_decodificacion"
        h, w = img_bgr.shape[:2]
        gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
        total_area = float(w * h)

        # ==================================================================
        # 1. PERSONAS / ROSTROS (PRIORIDAD ABSOLUTA SOBRE CUALQUIER OTRO OBJETO)
        # ==================================================================
        face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
        profile_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_profileface.xml')
        upperbody_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_upperbody.xml')
        faces = list(face_cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4, minSize=(28, 28)))
        if not faces and not profile_cascade.empty():
            profiles = profile_cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4, minSize=(28, 28))
            if len(profiles) > 0:
                faces = list(profiles)
        if faces:
            min_x = min(f[0] for f in faces)
            max_x = max(f[0] + f[2] for f in faces)
            group_center_x = (min_x + max_x) / 2.0
            focal_x = (group_center_x / w) * 100.0
            highest_face_top = min(f[1] for f in faces)
            avg_face_height = sum(f[3] for f in faces) / len(faces)
            target_y = highest_face_top + (avg_face_height * 0.90)
            focal_y = (target_y / h) * 100.0
            focal_y = max(33.0, min(focal_y, 46.0))
            focal_x = max(20.0, min(focal_x, 80.0))
            desc = f"personas_{len(faces)}_rostros_headroom_balance"
            log.info(f"Centro de atención: {desc} en ({focal_x:.1f}%, {focal_y:.1f}%)")
            return round(float(focal_x), 1), round(float(focal_y), 1), False, desc

        if not upperbody_cascade.empty():
            bodies = upperbody_cascade.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=3, minSize=(60, 60))
            if len(bodies) > 0:
                b = max(bodies, key=lambda x: x[2] * x[3])
                bx = (b[0] + b[2] / 2.0) / w * 100.0
                by = (b[1] + b[3] * 0.35) / h * 100.0
                by = max(33.0, min(by, 46.0))
                bx = max(20.0, min(bx, 80.0))
                log.info(f"Centro de atención: persona torso en ({bx:.1f}%, {by:.1f}%)")
                return round(float(bx), 1), round(float(by), 1), False, "persona_cuerpo_superior"

        # ==================================================================
        # 2. BANNERS, AFICHES O FOTOGRAFÍAS A CARTELES / BANNERS
        # ==================================================================
        grad = cv2.morphologyEx(gray, cv2.MORPH_GRADIENT, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)))
        _, thresh = cv2.threshold(grad, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        kernel_text = cv2.getStructuringElement(cv2.MORPH_RECT, (17, 3))
        text_blobs = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, kernel_text)
        contours, _ = cv2.findContours(text_blobs, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        text_area_sum = 0
        candidate_signs = []
        for c in contours:
            area = cv2.contourArea(c)
            if area > 0.002 * total_area:
                text_area_sum += area
                x_c, y_c, w_c, h_c = cv2.boundingRect(c)
                ratio = w_c / float(h_c)
                if 1.8 <= ratio <= 8.5 and (0.008 * total_area < area < 0.22 * total_area):
                    candidate_signs.append((area, x_c, y_c, w_c, h_c))

        text_coverage = text_area_sum / total_area
        aspect_ratio = w / float(h)
        url_lower = image_url.lower()
        is_banner_keyword = any(k in url_lower for k in [
            'banner', 'flyer', 'afiche', 'cartel', 'promo', 'sorteo', 'programa', 'taller', 'inscripcion', 'necrolo', 'farmacia', 'cuadro', 'comunicado', 'aviso', 'letrero', 'pasacalle', 'folleto'
        ])
        is_direct_banner = is_banner_keyword or text_coverage > 0.07 or (aspect_ratio < 1.15 and text_coverage > 0.035)
        is_photo_of_banner = False
        if not is_direct_banner and text_coverage > 0.025:
            thresh_inv = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 11, 2)
            panel_contours, _ = cv2.findContours(thresh_inv, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
            for pc in panel_contours:
                pa = cv2.contourArea(pc)
                if 0.15 * total_area < pa < 0.85 * total_area:
                    peri = cv2.arcLength(pc, True)
                    approx = cv2.approxPolyDP(pc, 0.04 * peri, True)
                    if len(approx) == 4:
                        is_photo_of_banner = True
                        break

        if is_direct_banner or is_photo_of_banner:
            title_x, title_y, found_title = detect_banner_or_sign_title(gray, w, h)
            focal_x = title_x if found_title else 50.0
            focal_y = title_y if found_title else 38.0
            desc = "foto_a_cartel_titulo_principal" if is_photo_of_banner else "banner_afiche_titulo_principal"
            log.info(f"Centro de atención: {desc} en ({focal_x:.1f}%, {focal_y:.1f}%). Criterio banner 100% visible.")
            return focal_x, focal_y, True, desc

        # ==================================================================
        # 3. EDIFICIOS / FACHADAS (Búsqueda de cartel, letrero o leyenda)
        # ==================================================================
        if candidate_signs:
            candidate_signs.sort(key=lambda s: s[0], reverse=True)
            _, sx, sy, sw, sh = candidate_signs[0]
            sign_x = (sx + sw / 2.0) / w * 100.0
            sign_y = (sy + sh / 2.0) / h * 100.0
            sign_x = max(25.0, min(sign_x, 75.0))
            sign_y = max(25.0, min(sign_y, 65.0))
            log.info(f"Centro de atención: cartel/leyenda en fachada en ({sign_x:.1f}%, {sign_y:.1f}%)")
            return round(float(sign_x), 1), round(float(sign_y), 1), False, "edificio_cartel_leyenda"

        # ==================================================================
        # 4. FACHADA SIN CARTEL o PAISAJE / GENERAL: Equilibrio visual armónico
        # ==================================================================
        blurred = cv2.bilateralFilter(gray, 9, 75, 75)
        edges = cv2.Canny(blurred, 45, 140)
        dilated = cv2.dilate(edges, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=2)
        salient_contours, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if salient_contours:
            valid = [c for c in salient_contours if cv2.contourArea(c) > 0.04 * total_area]
            if valid:
                largest = max(valid, key=cv2.contourArea)
                M = cv2.moments(largest)
                if M['m00'] != 0:
                    obj_x = (M['m10'] / M['m00']) / w * 100.0
                    obj_y = (M['m01'] / M['m00']) / h * 100.0
                    obj_x = max(25.0, min(obj_x, 75.0))
                    obj_y = max(35.0, min(obj_y, 55.0))
                    log.info(f"Centro de atención: objeto saliente en ({obj_x:.1f}%, {obj_y:.1f}%)")
                    return round(float(obj_x), 1), round(float(obj_y), 1), False, "fachada_objeto_saliencia"

        return 50.0, 48.0, False, "fachada_equilibrio_visual"
    except Exception as e:
        log.warning(f"Excepción detectando centro de atención: {e}")
        return 50.0, 48.0, False, "fachada_equilibrio_visual"