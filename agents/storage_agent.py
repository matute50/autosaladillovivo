# -*- coding: utf-8 -*-
"""
agents/storage_agent.py — Agente de Base de Datos y Persistencia (Supabase)
========================================================================
Responsable de la persistencia de dos fases críticas en Supabase:
- Fase 1 (Paso 2): Ingesta inicial de noticias como borrador sin publicar ('draft', is_published=False).
- Fase 2 (Paso 4): Actualización del artículo con los textos, títulos y metadatos optimizados por IA.

Garantiza:
- Deduplicación robusta de slugs con verificación en tiempo real.
- Compatibilidad total con el esquema de Supabase (`articles`).
- Reintentos automáticos y fallback ante variaciones de schema cache.
"""

import os
import sys
import json
import time
import re
import unicodedata
from datetime import datetime, timedelta

try:
    import requests
except ImportError:
    print("[StorageAgent] Error: Se requiere 'requests'. Ejecute: pip install requests")
    sys.exit(1)


def load_env_credentials():
    """Lee variables desde el entorno y desde .env.local / .env."""
    env = {}
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    for filename in ['.env.local', '.env']:
        filepath = os.path.join(base_dir, filename)
        if os.path.exists(filepath):
            try:
                with open(filepath, 'r', encoding='utf-8') as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith('#') and '=' in line:
                            k, v = line.split('=', 1)
                            k, v = k.strip(), v.strip().strip("'\"")
                            if k not in env:
                                env[k] = v
            except Exception:
                pass

    for k, v in os.environ.items():
        env[k] = v

    supabase_url = env.get('NEXT_PUBLIC_SUPABASE_URL', 'https://otwvfihzaznyjvjtkvvd.supabase.co').rstrip('/')
    supabase_key = (
        env.get('SUPABASE_KEY') or
        env.get('SUPABASE_SERVICE_ROLE_KEY') or
        env.get('NEXT_PUBLIC_SUPABASE_ANON_KEY')
    )
    return supabase_url, supabase_key


class StorageAgent:
    """
    Agente de persistencia en Supabase (tabla 'articles').
    """
    def __init__(self, table='articles'):
        self.url, self.key = load_env_credentials()
        self.table = table
        self.base_rest_url = f"{self.url}/rest/v1/{self.table}"

    def get_headers(self, return_representation=True):
        """Genera cabeceras de autorización de PostgREST."""
        headers = {
            'Authorization': f'Bearer {self.key}',
            'Content-Type': 'application/json',
            'apikey': self.key,
        }
        if return_representation:
            headers['Prefer'] = 'return=representation'
        else:
            headers['Prefer'] = 'return=minimal'
        return headers

    def verify_connection(self):
        """Verifica que Supabase responda correctamente."""
        try:
            resp = requests.get(
                self.base_rest_url,
                params={'select': 'id', 'limit': 1},
                headers=self.get_headers(False),
                timeout=15
            )
            return resp.status_code == 200
        except Exception as e:
            print(f"  [StorageAgent] Error verificando conexión con Supabase: {e}")
            return False

    def slugify(self, text):
        """Genera un slug limpio y URL-friendly."""
        if not text:
            return f"noticia-{int(time.time())}"
        text = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode('utf-8')
        text = re.sub(r'[^\w\s-]', '', text).strip().lower()
        clean_slug = re.sub(r'[-\s]+', '-', text)
        return clean_slug[:90].rstrip('-')

    def check_slug_exists(self, slug):
        """Verifica si un slug ya existe en Supabase."""
        try:
            resp = requests.get(
                self.base_rest_url,
                params={'select': 'slug', 'slug': f'eq.{slug}', 'limit': 1},
                headers=self.get_headers(False),
                timeout=15
            )
            if resp.status_code == 200:
                data = resp.json()
                return len(data) > 0
            return False
        except Exception:
            return False

    def generate_unique_slug(self, base_title):
        """Genera un slug único sin colisiones."""
        base_slug = self.slugify(base_title)
        if not self.check_slug_exists(base_slug):
            return base_slug

        counter = 1
        new_slug = f"{base_slug}-{counter}"
        while self.check_slug_exists(new_slug):
            counter += 1
            new_slug = f"{base_slug}-{counter}"
        return new_slug

    # --------------------------------------------------------------------------
    # PASO 2: GUARDAR EN BASE DE DATOS COMO BORRADOR (INGESTA RAW)
    # --------------------------------------------------------------------------
    def save_draft(self, article_data):
        """
        Inserta un artículo scrapeado en la tabla 'articles' en estado 'draft',
        con is_published=False, reservando el slug y devolviendo el ID asignado.
        """
        raw_title = article_data.get('original_title') or article_data.get('title') or 'Noticia sin título'
        raw_text = article_data.get('original_text') or article_data.get('text') or ''
        raw_desc = article_data.get('original_description') or article_data.get('description') or raw_text[:200]
        image_url = article_data.get('image_url') or 'https://saladillovivo.vercel.app/default-og-image.png'

        unique_slug = self.generate_unique_slug(raw_title)
        now_iso = datetime.now().isoformat()

        gallery_urls = article_data.get('images_urls') or ([image_url] if image_url else [])

        payload = {
            'title': raw_title,
            'text': raw_text,
            'description': raw_desc[:300],
            'slug': unique_slug,
            'image_url': image_url,
            'og_image_url': image_url,
            'thumbnail_url': image_url,
            'images_urls': gallery_urls,
            'featureStatus': 'secondary',
            'status': 'draft',
            'is_published': False,
            'created_at': article_data.get('created_at') or now_iso,
            'updatedAt': now_iso
        }

        current_payload = dict(payload)
        headers = self.get_headers(return_representation=True)

        for _ in range(5):
            resp = requests.post(self.base_rest_url, headers=headers, json=current_payload, timeout=25)
            if resp.status_code in (200, 201):
                res_data = resp.json()
                if isinstance(res_data, list) and len(res_data) > 0:
                    created = res_data[0]
                    created_id = created.get('id')
                    print(f"  [StorageAgent] [Paso 2: Guardado Borrador] ID: {created_id} | Slug: {unique_slug}")
                    article_data['id'] = created_id
                    article_data['slug'] = unique_slug
                    article_data['db_saved'] = True
                    return created
            elif resp.status_code == 400 and 'in the schema cache' in resp.text:
                m = re.search(r"'(\w+)' column", resp.text)
                if m:
                    missing_col = m.group(1)
                    if missing_col in current_payload:
                        del current_payload[missing_col]
                        continue
            print(f"  [StorageAgent] Error al guardar borrador ({resp.status_code}): {resp.text}")
            break

        return None

    # --------------------------------------------------------------------------
    # PASO 5: OTRA VEZ GUARDAR EN BASE DE DATOS (ACTUALIZAR CON IA Y AUDIO)
    # --------------------------------------------------------------------------
    def update_with_ai(self, article_id, ai_data=None, audio_url=None, slide_url=None):
        """
        Actualiza el registro existente en Supabase con los datos reestructurados por la IA,
        la URL de audio y la URL del slide interactivo si fueron generados.
        Actualiza title, text, description, metadatos SEO, keywords, featureStatus, audio_url y url_slide.
        """
        if not article_id:
            print("  [StorageAgent] Error: Se requiere article_id para actualizar.")
            return None

        now_iso = datetime.now().isoformat()
        patch_payload: dict = {
            'updatedAt': now_iso
        }

        if ai_data:
            # Conservar el título ORIGINAL completo en el campo 'title'
            original_title = ai_data.get('title', '')
            # `titulo_radial` es el resumen para audio (máx. 12 palabras)
            radial_title = ai_data.get('titulo_radial') or ai_data.get('titulo_ia')
            content = ai_data.get('contenido_ia') or ai_data.get('text')
            description = ai_data.get('meta_description') or ai_data.get('description')
            feature_status = ai_data.get('featureStatus') or 'secondary'

            raw_keywords = ai_data.get('meta_keywords') or ai_data.get('palabras_clave') or []
            keywords_str = ', '.join(raw_keywords) if isinstance(raw_keywords, list) else str(raw_keywords)

            if original_title:
                patch_payload['title'] = original_title
                patch_payload['meta_title'] = original_title
            if radial_title:
                patch_payload['titulo_radial'] = radial_title
            if content:
                patch_payload['text'] = content
            if description:
                patch_payload['description'] = description[:300]
                patch_payload['meta_description'] = description[:160]
            if keywords_str:
                patch_payload['meta_keywords'] = keywords_str
            if feature_status:
                patch_payload['featureStatus'] = feature_status
            patch_payload['status'] = 'ai_processed'

            # Dirección de voz por tramo: persiste los tramos del redactor (texto +
            # estilo compactados) para que los regeneradores mantengan la misma
            # intención actoral. String JSON: sirve igual para columna jsonb o text.
            _parts = ai_data.get('narracion_parts')
            if isinstance(_parts, list):
                _compact = [
                    {"text": str(_p.get("text", "")).strip(),
                     "style": str((_p.get("speech_metadata") or {}).get("style", ""))}
                    for _p in _parts
                    if isinstance(_p, dict) and str(_p.get("text", "")).strip()
                ]
                if _compact:
                    patch_payload['body_voice_tuning'] = json.dumps(_compact, ensure_ascii=False)

            # Guardar también los nuevos campos si existen en la tabla
            hook_title = ai_data.get('titulo_gancho_imagen') or ai_data.get('titulo_gancho')
            if hook_title:
                patch_payload['titulo_gancho_imagen'] = hook_title
            # 'titulo_gancho_imagen_opciones' quedó DEPRECADA: el pipeline entrega un
            # solo gancho. La columna existe en Supabase pero ya no se alimenta.
        else:
            original_title = ''
            radial_title = ''

        final_audio_url = audio_url or (ai_data.get('audio_url') if ai_data else None)
        final_slide_url = slide_url or (ai_data.get('url_slide') or ai_data.get('slide_url') if ai_data else None)

        if final_audio_url:
            patch_payload['audio_url'] = final_audio_url

        # Duración REAL del audio (locución completa + pausa 1s + promo): manda en
        # animation_duration para que el reproductor sepa cuánto debe sonar la
        # noticia antes de volver al video de YouTube.
        _adur = ai_data.get('audio_duration') if ai_data else None
        if _adur:
            try:
                patch_payload['animation_duration'] = float(_adur)
            except (TypeError, ValueError):
                pass

        if final_slide_url:
            patch_payload['url_slide'] = final_slide_url

        current_payload = dict(patch_payload)
        headers = self.get_headers(return_representation=True)

        for _ in range(5):
            resp = requests.patch(
                self.base_rest_url,
                params={'id': f'eq.{article_id}'},
                headers=headers,
                json=current_payload,
                timeout=25
            )
            if resp.status_code in (200, 204):
                audio_tag = f" | Audio: [OK]" if final_audio_url else ""
                slide_tag = f" | Slide: [OK]" if final_slide_url else ""
                print(f"  [StorageAgent] [Paso 5: Actualizado en BD con IA{audio_tag}{slide_tag}] ID: {article_id} | Titulo: \"{(original_title or radial_title or '')[:40]}...\"")
                try:
                    res_json = resp.json()
                    return res_json[0] if (isinstance(res_json, list) and len(res_json) > 0) else current_payload
                except Exception:
                    return current_payload
            elif resp.status_code == 400 and 'in the schema cache' in resp.text:
                m = re.search(r"'(\w+)' column", resp.text)
                if m:
                    missing_col = m.group(1)
                    if missing_col in current_payload:
                        del current_payload[missing_col]
                        continue
            print(f"  [StorageAgent] Error al actualizar con IA ({resp.status_code}): {resp.text}")
            break

        return None

    def update_with_ai_and_audio(self, article_id, ai_data=None, audio_url=None, slide_url=None):
        """Alias explícito para actualizar con IA y Audio/Slide."""
        return self.update_with_ai(article_id, ai_data=ai_data, audio_url=audio_url, slide_url=slide_url)

    def update_with_ai_audio_and_slide(self, article_id, ai_data=None, audio_url=None, slide_url=None):
        """Actualiza artículo con IA, audio y slide (compatibilidad total con SlideGeneratorAgent)."""
        return self.update_with_ai(article_id, ai_data=ai_data, audio_url=audio_url, slide_url=slide_url)

    def find_recent_processed_articles(self, days=3, limit=150):
        """Busca artículos recientes en Supabase para deduplicación editorial más robusta."""
        try:
            cutoff = (datetime.now() - timedelta(days=days)).isoformat()
            resp = requests.get(
                self.base_rest_url,
                params={
                    'select': 'id,title,text,slug,status,is_published,created_at,updatedAt,audio_url,url_slide,image_url,og_image_url,thumbnail_url',
                    'created_at': f'gte.{cutoff}',
                    'order': 'created_at.desc',
                    'limit': limit,
                },
                headers=self.get_headers(False),
                timeout=25
            )
            if resp.status_code != 200:
                print(f"  [StorageAgent] Error buscando artículos recientes: HTTP {resp.status_code} - {resp.text[:300]}")
                return []
            rows = []
            for row in resp.json() or []:
                article = dict(row)
                article['db_id'] = article.get('id')
                rows.append(article)
            return rows
        except Exception as e:
            print(f"  [StorageAgent] Error buscando artículos recientes: {e}")
            return []

    def find_pending_ai_articles(self, limit=20):
        """Busca artículos en la base de datos que estén en estado 'draft' y no procesados por IA."""
        try:
            resp = requests.get(
                self.base_rest_url,
                params={
                    'select': 'id,title,text,description,image_url,images_urls,slug,status,created_at',
                    'status': 'eq.draft',
                    'is_published': 'eq.false',
                    'order': 'created_at.desc',
                    'limit': limit
                },
                headers=self.get_headers(False),
                timeout=20
            )
            if resp.status_code == 200:
                return resp.json()
            return []
        except Exception as e:
            print(f"  [StorageAgent] Error buscando artículos pendientes: {e}")
            return []

    def mark_draft_blocked(self, article_id, reason='blocked_language'):
        """(Item 2, 2026-12-08) Sacar un draft del pool de reencolado.

        find_pending_ai_articles reencola status='draft' e is_published=false en
        cada ciclo. Un draft bloqueado por idioma debe salir de ese pool para no
        gastar rewriter en vano; queda en la tabla con status='blocked_language'
        para revisión editorial (backfill_language_gate.py lo releva).
        """
        try:
            resp = requests.patch(
                self.base_rest_url,
                params={'id': f'eq.{article_id}'},
                headers=self.get_headers(return_representation=False),
                json={'status': reason},
                timeout=20
            )
            if resp.status_code in (200, 204):
                print(f"  [StorageAgent] Draft ID {article_id} marcado '{reason}' "
                      f"(fuera del reencolado, queda para revisión editorial)")
                return True
            print(f"  [StorageAgent] No se pudo marcar draft {article_id}: HTTP {resp.status_code}")
            return False
        except Exception as e:
            print(f"  [StorageAgent] Error marcando draft {article_id}: {e}")
            return False

    # --------------------------------------------------------------------------
    # ACTUALIZACIÓN DE VIDEO ARA
    # --------------------------------------------------------------------------
    def update_ara_script(self, article_id, script_data):
        """
        Guarda el guion estructurado (jsonb) y setea estado en 'guion_listo'.
        """
        payload = {'ara_script_blocks': script_data, 'video_status': 'guion_listo'}
        return self._update_article_fields(article_id, payload)

    def start_ara_generation(self, article_id):
        """
        Cambia el estado a 'generando' cuando se inicia la generación de clips.
        """
        return self._update_article_fields(article_id, {'video_status': 'generando'})

    def save_ara_clips(self, article_id, clip_urls):
        """
        Guarda las URLs o rutas de los clips MP4 generados (array jsonb).
        """
        payload = {
            'ara_video_clips': clip_urls,
            'video_status': 'completado'
        }
        return self._update_article_fields(article_id, payload)

    def finalize_ara_video(self, article_id, final_url):
        """
        Guarda la URL del video final ensamblado y marca como completado.
        """
        payload = {
            'ara_video_final_url': final_url,
            'video_status': 'completado'
        }
        return self._update_article_fields(article_id, payload)

    def log_ara_error(self, article_id, error_msg):
        """
        Registra un error específico en ara_error_log y cambia status a 'error'.
        """
        payload = {
            'ara_error_log': error_msg,
            'video_status': 'error'
        }
        return self._update_article_fields(article_id, payload)

    def _update_article_fields(self, article_id, fields):
        """Helper genérico para patches parciales."""
        fields['updatedAt'] = datetime.now().isoformat()
        headers = self.get_headers(return_representation=True)
        try:
            resp = requests.patch(
                self.base_rest_url,
                params={'id': f'eq.{article_id}'},
                headers=headers,
                json=fields,
                timeout=15
            )
            if resp.status_code in (200, 204):
                print(f"  [StorageAgent] Video Ara campos actualizados para ID {article_id}")
                return True
            else:
                print(f"  [StorageAgent] Error actualizando campos Ara ({resp.status_code}): {resp.text[:150]}")
                return False
        except Exception as e:
            print(f"  [StorageAgent] Excepción al actualizar campos Ara: {e}")
            return False
