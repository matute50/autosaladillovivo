"""
Extractora de imágenes para noticias de Saladillo.

Adaptada de la skill /home/matias/Descargas/skill para integrarse
en el pipeline de saladillo-vivo-pro y asegurar que cada slide
contenga únicamente las imágenes de la noticia en cuestión.

Flujo:
1. Extrae las URLs de imágenes desde el cuerpo de cada artículo
   (excluyendo logos, avatares, banners y contenido repetido).
2. Devuelve una lista canónica ordenada por relevancia:
   [og_image, first_body_img, ...others...]
3. Se integra directamente en ScraperAgent.parse_article() para
   reemplazar la extracción manual anterior.
"""

import re
import urllib.parse
from typing import List, Optional, Set

import requests
from bs4 import BeautifulSoup

# Extensiones válidas para fotos editoriales
VALID_IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".gif")

# Expresión regular para eliminar resoluciones tipo -600x400.jpg del basename
WP_DIMENSION_REGEX = re.compile(r"(-\d+x\d+)(\.\w+)$", re.IGNORECASE)

# Dominios de avatares / servicios externos a descartar
_AVATAR_DOMAINS = {"gravatar.com", "facebook.com", "twitter.com"}

# Palabras en la ruta que indican ruido publicitario o UI
_IMG_NOISE_KEYWORDS = [
    "logo",
    "icon",
    "share-buttons",
    "banner-",
    "jeg-empty",
    "placeholder",
    "default-og-image",
    "widget",
    "avatar",
    "fb_externo",
    "wp-content/themes/",
    "assets/img",
]

# Palabras clave específicas del sitio AhoraSaladillo para detectar avisos
AVISO_PATTERNS = [
    "/aviso-",
    "-aviso.",
    "_correcto.",
    "Correcto",
    "aviso-correcto-stm",
]


def canonicalize_image_url(raw_url: str, base_url: str) -> Optional[str]:
    """Normaliza una URL de imagen descartando ruido visual."""
    if not raw_url:
        return None

    # Completar URL relativa
    raw_url = raw_url.strip()
    if raw_url.startswith("//"):
        full_url = "https:" + raw_url
    elif raw_url.startswith("http://") or raw_url.startswith("https://"):
        full_url = raw_url
    else:
        full_url = urllib.parse.urljoin(base_url, raw_url)

    parsed = urllib.parse.urlparse(full_url)

    # Descartar dominios no deseados
    if any(d in parsed.netloc for d in _AVATAR_DOMAINS):
        return None

    path_lower = parsed.path.lower()

    # Descartar logos, iconos y banners publicitarios
    if any(noise in path_lower for noise in _IMG_NOISE_KEYWORDS):
        return None

    # Descartar imágenes con patrón claro de aviso publicitario
    for pattern in AVISO_PATTERNS:
        if pattern in path_lower:
            return None

    # Item 4: limpiar sufijos de tamaño de WordPress (-80x80, -1024x576, etc.)
    # para usar siempre la imagen original full. Conserva query string.
    full_url = re.sub(
        r"-\d+x\d+(\.(?:webp|jpg|jpeg|png|gif))(\?[^\s]*)?$",
        r"\1\2",
        full_url,
        flags=re.IGNORECASE,
    )

    return full_url


def get_base_filename_key(url: str) -> str:
    """Extrae un identificador canónico del basename de la URL."""
    parsed = urllib.parse.urlparse(url)
    clean_path = parsed.path
    clean_path = WP_DIMENSION_REGEX.sub(r"\2", clean_path)
    return clean_path.lower()


def is_editorial_image(url: str, og_image_url: Optional[str] = None) -> bool:
    """Determina si una URL corresponde a una foto editorial de la noticia."""
    if not url:
        return False
    key = get_base_filename_key(url)
    # Si ya es la imagen principal OG, es editorial por definición
    if og_image_url and get_base_filename_key(og_image_url) == key:
        return True
    # Dimensiones muy pequeñas suelen ser miniaturas/no-editoriales
    dims = re.search(r"-?(\d+)x(\d+)", key)
    if dims:
        w, h = int(dims.group(1)), int(dims.group(2))
        if max(w, h) < 200:
            return False
    return True


def extract_images_from_article(
    article_url: str,
    html: Optional[str] = None,
    timeout: int = 15,
) -> List[str]:
    """
    Extrae todas las imágenes editoriales de una noticia dada su URL.
    Retorna una lista de URLs canónicas únicas ordenadas por importancia.
    Prioridad: og:image > primera imagen del cuerpo > resto de galería.
    """
    images_found: List[str] = []
    seen_keys: Set[str] = set()

    def add_image_if_valid(raw_img_url: Optional[str]):
        if not raw_img_url:
            return
        canonical = canonicalize_image_url(raw_img_url, article_url)
        if not canonical:
            return
        # Duplicados se detectan por basename sin resolución
        key = get_base_filename_key(canonical)
        if key not in seen_keys:
            seen_keys.add(key)
            images_found.append(canonical)

    try:
        resp = requests.get(article_url, headers={
            "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                           "AppleWebKit/537.36 (KHTML, like Gecko) "
                           "Chrome/124.0.0.0 Safari/537.36"),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
            "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
        }, timeout=timeout)
        if resp.status_code != 200:
            return images_found

        soup = BeautifulSoup(resp.text, "html.parser")

        # 1. Imagen principal OG (prioridad máxima)
        og_img = soup.find("meta", property="og:image")
        if og_img and og_img.get("content"):
            add_image_if_valid(og_img.get("content"))

        # 2. Imagen destacada / featured
        featured_img = (
            soup.find("img", class_="wp-post-image")
            or soup.find("div", class_="blog-img")
            or soup.find("figure", class_="featured-image")
        )
        if featured_img:
            if featured_img.name == "img":
                src = featured_img.get("src") or featured_img.get("data-src")
                add_image_if_valid(src)
            else:
                for im in featured_img.find_all("img"):
                    src = im.get("src") or im.get("data-src")
                    add_image_if_valid(src)

        # 3. Cuerpo de la noticia (galería)
        body_container = (
            soup.find("div", class_="blog-content")       # Ahora Saladillo
            or soup.find("div", class_="entry-content")    # InfoSaladillo
            or soup.find("div", class_="td-post-content")  # Diseño especial
            or soup.find("article")                        # ABC Saladillo
        )

        if body_container:
            for img in body_container.find_all("img"):
                # Saltear miniaturas diminutas (ej: botones de navegación)
                classes = " ".join(img.get("class") or [])
                if "tnews_80X80" in classes or "80x80" in (img.get("src") or ""):
                    continue
                # Determinar SRC real (lazy loading possible)
                src = (
                    img.get("data-src")
                    or img.get("data-lazy-src")
                    or img.get("data-original")
                    or img.get("src")
                )
                add_image_if_valid(src)

    except Exception as e:
        print(f"[ImageExtractor] Error al revisar fotos de {article_url}: {e}")

    return images_found
