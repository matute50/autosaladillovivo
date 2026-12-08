"""Agente de farmacia de turno de Saladillo.

Lee las fuentes locales, valida cual cubre el dia de hoy y publica una fila por dia
en la tabla Supabase `farmacia_turno`.
"""
import html as html_module
import json
import os
import re
import sys
import time
import unicodedata
from datetime import date, datetime, timedelta, timezone
from typing import Optional

import requests

URL_INFOSALADILLO = ("https://infosaladillo.com.ar/wp-json/wp/v2/posts"
                     "?categories=41&per_page=6&orderby=date&order=desc")
URL_AHORA = ("https://ahorasaladillo-diariodigital.com.ar/wp-json/wp/v2/posts"
             "?search=farmacias%20de%20turno&per_page=3&orderby=date&order=desc")
URL_ABC = "https://www.abcsaladillo.com.ar/farmacias-de-turno/"
USER_AGENT = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
# A las 08:00 InfoSaladillo publica la nota del dia; con 6 h de antiguedad maxima
# la pipeline de la manana siempre termina de refrescar el dato.
MAX_ANTIGUEDAD_HORAS = 6


def load_env_credentials():
    """URL + clave de Supabase desde el entorno o .env (prefiere la service role).

    La service role hace falta para ESCRIBIR: la tabla tiene RLS y solo expone
    SELECT publico. La clave nunca se imprime.
    """
    env = {}
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for filename in (".env.local", ".env"):
        filepath = os.path.join(base_dir, filename)
        if os.path.exists(filepath):
            try:
                with open(filepath, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith("#") and "=" in line:
                            k, v = line.split("=", 1)
                            k, v = k.strip(), v.strip().strip("'\"")
                            if k not in env:
                                env[k] = v
            except OSError:
                pass
    for k, v in os.environ.items():
        env[k] = v

    supabase_url = env.get("NEXT_PUBLIC_SUPABASE_URL") or env.get("SUPABASE_URL")
    supabase_url = (supabase_url or "https://otwvfihzaznyjvjtkvvd.supabase.co").rstrip("/")
    supabase_key = (env.get("SUPABASE_SERVICE_ROLE_KEY") or env.get("SUPABASE_KEY")
                    or env.get("NEXT_PUBLIC_SUPABASE_ANON_KEY"))
    return supabase_url, supabase_key



class FarmaciaTurnoAgent:
    # Separador de campos en el titulo de la nota diaria: guion medio/largo rodeado de espacios.
    _SEPARADOR = re.compile(r"\s+[-\u2013\u2014|]\s+")
    # Un numero de telefono: empiezo y termino en digito, admito espacios, puntos y guiones.
    _TELEFONO = re.compile(r"\d[\d\s().-]{4,}\d")
    _TIENE_DIGITO = re.compile(r"\d")

    @staticmethod
    def normalize_nombre(nombre: str) -> str:
        """'  FARMACIA LIBERTAD ' -> 'libertad'. Clave comun para cruzar fuentes."""
        desacentuado = unicodedata.normalize("NFKD", nombre or "")
        sin_diacriticos = "".join(c for c in desacentuado if not unicodedata.combining(c))
        limpio = re.sub(r"\s+", " ", sin_diacriticos).strip().lower()
        return re.sub(r"^farmacia\s+", "", limpio)

    _MESES = {
        "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
        "julio": 7, "agosto": 8, "septiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12,
    }
    _MES_ANIO = re.compile(r"(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)\s+(\d{4})", re.IGNORECASE)
    _LISTA = re.compile(r"<ol[^>]*>(.*?)</ol>", re.IGNORECASE | re.DOTALL)
    _ITEM = re.compile(r"<li[^>]*>(.*?)</li>", re.IGNORECASE | re.DOTALL)

    @staticmethod
    def _texto_plano(fragmento_html: str) -> str:
        texto = re.sub(r"<[^>]+>", " ", fragmento_html)
        return re.sub(r"\s+", " ", texto).strip().rstrip(".").strip()

    @staticmethod
    def _titulo(texto: str) -> str:
        """'LIBERTAD' -> 'Libertad'. Los numerales romanos (ABELLENDA II) no se deforman."""
        def una_palabra(palabra: str) -> str:
            if re.fullmatch(r"[IVX]{1,4}", palabra):
                return palabra
            return palabra[:1].upper() + palabra[1:].lower()
        return " ".join(una_palabra(p) for p in texto.split())

    @staticmethod
    def parse_ahora_calendar(content_html: str) -> dict:
        """Contenido del post mensual de Ahora Saladillo -> {'mes','anio','items'}.

        El mes se lee del CONTENIDO, no del slug: el post vigente tiene slug
        'farmacias-de-turno-julio-2026' y adentro dice 'MES DICIEMBRE 2026'.
        El dia de cada farmacia es su posicion (1-indexada) dentro de la <ol>.
        """
        html_ = content_html or ""
        texto = html_module.unescape(html_)

        mes = anio = None
        match_mes = FarmaciaTurnoAgent._MES_ANIO.search(texto)
        if match_mes:
            mes = FarmaciaTurnoAgent._MESES[match_mes.group(1).lower()]
            anio = int(match_mes.group(2))

        match_lista = FarmaciaTurnoAgent._LISTA.search(texto, match_mes.end() if match_mes else 0)
        if not match_lista:
            match_lista = FarmaciaTurnoAgent._LISTA.search(texto)
        if not match_lista:
            return {"mes": mes, "anio": anio, "items": []}

        items = []
        for dia, item_html in enumerate(FarmaciaTurnoAgent._ITEM.findall(match_lista.group(1)), start=1):
            linea = FarmaciaTurnoAgent._texto_plano(item_html)
            if not linea:
                continue
            nombre, direccion = FarmaciaTurnoAgent._partir_item(linea)
            items.append({"dia": dia, "nombre": nombre, "direccion": direccion})

        return {"mes": mes, "anio": anio, "items": items}

    @staticmethod
    def _partir_item(linea: str) -> tuple:
        """'LIBERTAD – RIVADAVIA 3158' y 'FUILLERAT RIVADAVIA 2449' -> nombre + direccion."""
        partes = re.split(r"\s+[-\u2013\u2014]\s+", linea, maxsplit=1)
        if len(partes) == 2:
            return FarmaciaTurnoAgent._titulo(partes[0].strip()), partes[1].strip()

        tokens = linea.split()
        for i, token in enumerate(tokens):
            if re.search(r"\d", token):
                inicio_direccion = max(1, i - 1)
                return (FarmaciaTurnoAgent._titulo(" ".join(tokens[:inicio_direccion])),
                        " ".join(tokens[inicio_direccion:]))
        return FarmaciaTurnoAgent._titulo(linea), ""

    _DIRECTORIO_ABC = re.compile(
        r"\"([^\"]{2,40})\"\s*:\s*\{\s*dir\s*:\s*\"([^\"]*)\"\s*,\s*tel\s*:\s*\"([^\"]*)\"",
    )

    @staticmethod
    def parse_abc_directory(html_page: str) -> dict:
        """ABC Saladillo aporta el ROLL CALL (nombre -> direccion formal + telefono fijo).

        Ojo: este diccionario NO es un calendario. La pagina canonica
        /farmacias-de-turno/ esta congelada en marzo/2026, asi que de ACA se toma
        el telefono oficial de cada farmacia, nunca a quien le toca hoy.
        """
        directorio = {}
        for nombre, direccion, telefono in FarmaciaTurnoAgent._DIRECTORIO_ABC.findall(html_page or ""):
            clave = FarmaciaTurnoAgent.normalize_nombre(nombre)
            if clave:
                directorio[clave] = {"nombre": nombre, "direccion": direccion, "telefono": telefono}
        return directorio

    _TZ_AR = timezone(timedelta(hours=-3))

    @staticmethod
    def arg_today(now_utc: datetime) -> date:
        """Date local de Buenos Aires (UTC-3) para una marca de tiempo UTC."""
        if now_utc.tzinfo is None:
            now_utc = now_utc.replace(tzinfo=timezone.utc)
        return now_utc.astimezone(FarmaciaTurnoAgent._TZ_AR).date()

    @staticmethod
    def _fecha_local(valor: str) -> Optional[date]:
        try:
            dt = datetime.fromisoformat((valor or "").replace("Z", "+00:00"))
        except ValueError:
            return None
        if dt.tzinfo is not None:
            dt = dt.astimezone(FarmaciaTurnoAgent._TZ_AR)
        return dt.date()

    @staticmethod
    def _buscar_directorio(directorio: dict, nombre: str) -> Optional[dict]:
        """Busca 'Abelenda II' tambien como 'abelenda' (el directorio no trae sufijos)."""
        clave = FarmaciaTurnoAgent.normalize_nombre(nombre)
        if clave in directorio:
            return directorio[clave]
        for key, entry in directorio.items():
            if clave.startswith(key + " ") or key.startswith(clave + " "):
                return entry
        return None

    @staticmethod
    def resolve(info_posts: list, ahora_content: str, abc_html: str,
                ahora_date: str, hoy: datetime) -> dict:
        """Cruza las tres fuentes y devuelve la fila del dia (o stale si nadie la cubre).

        `ahora_date` se conserva por contrato pero NO decide la vigencia: el post de Ahora
        tiene slug 'julio-2026' y adentro dice 'MES DICIEMBRE 2026', asi que la vigencia
        se lee SIEMPRE del contenido.
        """
        fecha_hoy = hoy.astimezone(FarmaciaTurnoAgent._TZ_AR).date() if hoy.tzinfo else hoy.date()
        resultado = {
            "fecha": None, "nombre": None, "direccion": None, "telefono": None,
            "fuente": "desconocida", "fuentes": [], "discrepancia": None, "stale": True,
        }

        # 1) InfoSaladillo: la nota diaria (publicada hoy o ayer, porque el turno
        #    arranca a las 08:00 y a la medianoche el vigente todavia es el de ayer).
        info = None
        for post in info_posts or []:
            fecha_post = FarmaciaTurnoAgent._fecha_local(post.get("date", ""))
            if fecha_post not in (fecha_hoy, fecha_hoy - timedelta(days=1)):
                continue
            titulo = html_module.unescape(post.get("title", {}).get("rendered", ""))
            info = FarmaciaTurnoAgent.parse_info_title(titulo)
            if info:
                break

        # 2) Ahora: el calendario mensual SOLO vale si declara el mes de hoy.
        calendario = FarmaciaTurnoAgent.parse_ahora_calendar(ahora_content)
        item_ahora = None
        if calendario["mes"] == fecha_hoy.month and calendario["anio"] == fecha_hoy.year:
            item_ahora = next(
                (i for i in calendario["items"] if i["dia"] == fecha_hoy.day), None)

        directorio = FarmaciaTurnoAgent.parse_abc_directory(abc_html)

        if info:
            resultado.update({
                "fecha": fecha_hoy.isoformat(),
                "nombre": info["nombre"],
                "direccion": info["direccion"],
                "telefono": info["telefono"],
                "fuente": "infosaladillo",
                "fuentes": ["infosaladillo"],
                "stale": False,
            })
            if item_ahora:
                if FarmaciaTurnoAgent.normalize_nombre(item_ahora["nombre"]) == \
                        FarmaciaTurnoAgent.normalize_nombre(info["nombre"]):
                    resultado["fuentes"].append("ahora")
                else:
                    # Se queda con la primaria y deja la diferencia anotada para auditar.
                    resultado["discrepancia"] = {"ahora": item_ahora["nombre"]}
            return resultado

        # 3) Sin nota diaria: el calendario vigente + los datos formales del directorio.
        if item_ahora:
            entry = FarmaciaTurnoAgent._buscar_directorio(directorio, item_ahora["nombre"])
            resultado.update({
                "fecha": fecha_hoy.isoformat(),
                "nombre": item_ahora["nombre"],
                "direccion": (entry or {}).get("direccion") or item_ahora["direccion"],
                "telefono": (entry or {}).get("telefono"),
                "fuente": "ahora",
                "fuentes": ["ahora"] + (["abc"] if entry else []),
                "stale": False,
            })
            return resultado

        # 4) Nadie cubre el dia: nunca se inventa una farmacia.
        return resultado

    # ------------------------------------------------------------------ red

    def _request(self, method: str, url: str, payload=None, params=None, timeout: int = 25):
        """GET/POST con reintentos cortos. Devuelve (status, json_or_text)."""
        last = (0, "")
        for intento in range(3):
            try:
                headers = {"User-Agent": USER_AGENT, "Accept": "application/json, text/html"}
                if "/rest/v1/" in url:
                    # Supabase pide apikey + Bearer en toda llamada REST.
                    _, supabase_key = load_env_credentials()
                    headers["apikey"] = supabase_key or ""
                    headers["Authorization"] = f"Bearer {supabase_key or ''}"
                if params and "on_conflict" in params:
                    # PostgREST solo reemplaza la fila existente si pedimos merge-duplicates.
                    headers["Prefer"] = "resolution=merge-duplicates"
                resp = requests.request(
                    method, url, params=params, json=payload, timeout=timeout, headers=headers)
                try:
                    body = resp.json()
                except ValueError:
                    body = resp.text
                if resp.status_code < 400:
                    return resp.status_code, body
                last = (resp.status_code, body)
            except requests.RequestException as exc:
                last = (0, repr(exc))
            time.sleep(2 * (intento + 1))
        return last

    def scrape(self, hoy: datetime) -> dict:
        """Lee las tres fuentes vivas y devuelve la fila resuelta para `hoy`."""
        status_info, info_posts = self._request("GET", URL_INFOSALADILLO)
        if status_info >= 400 or not isinstance(info_posts, list):
            print(f"[farmacia] InfoSaladillo no respondio (HTTP {status_info})")
            info_posts = []

        status_ahora, ahora_posts = self._request("GET", URL_AHORA)
        ahora_content, ahora_date = "", ""
        if status_ahora < 400 and isinstance(ahora_posts, list) and ahora_posts:
            ahora_content = ahora_posts[0].get("content", {}).get("rendered", "")
            ahora_date = ahora_posts[0].get("date", "")
        else:
            print(f"[farmacia] Ahora Saladillo no respondio (HTTP {status_ahora})")

        status_abc, abc_html = self._request("GET", URL_ABC)
        if status_abc >= 400 or not isinstance(abc_html, str):
            print(f"[farmacia] ABC Saladillo no respondio (HTTP {status_abc})")
            abc_html = ""

        return self.resolve(info_posts, ahora_content, abc_html, ahora_date, hoy)

    # ------------------------------------------------------------ supabase

    def save(self, record: dict) -> bool:
        """Upsert de la fila del dia (PK `fecha`) usando la service role."""
        supabase_url, supabase_key = load_env_credentials()
        if not supabase_key:
            print("[farmacia] faltan credenciales de Supabase, no se guarda")
            return False
        payload = {
            "fecha": record["fecha"],
            "nombre": record.get("nombre"),
            "direccion": record.get("direccion"),
            "telefono": record.get("telefono"),
            "fuente": record.get("fuente") or "desconocida",
            "fuentes": record.get("fuentes") or [],
            "discrepancia": record.get("discrepancia"),
            "stale": bool(record.get("stale")),
        }
        status, body = self._request(
            "POST", f"{supabase_url}/rest/v1/farmacia_turno",
            payload=payload, params={"on_conflict": "fecha"})
        if status >= 400:
            print(f"[farmacia] upsert rechazado (HTTP {status}): {str(body)[:300]}")
            return False
        return True

    def needs_refresh(self, hoy: datetime) -> bool:
        """True si la fila de hoy falta, esta vicia (>6 h) o marca stale."""
        supabase_url, supabase_key = load_env_credentials()
        if not supabase_key:
            return True
        fecha = hoy.astimezone(FarmaciaTurnoAgent._TZ_AR).date() if hoy.tzinfo else hoy.date()
        status, rows = self._request(
            "GET", f"{supabase_url}/rest/v1/farmacia_turno",
            params={"select": "fecha,actualizado_at,stale", "fecha": f"eq.{fecha.isoformat()}",
                    "limit": 1})
        if status >= 400 or not isinstance(rows, list) or not rows:
            return True
        fila = rows[0]
        if fila.get("stale"):
            return True
        try:
            actualizado = datetime.fromisoformat(fila["actualizado_at"].replace("Z", "+00:00"))
        except (KeyError, ValueError, AttributeError):
            return True
        return datetime.now(timezone.utc) - actualizado > timedelta(hours=MAX_ANTIGUEDAD_HORAS)

    # ------------------------------------------------------------------- run

    def run(self, force: bool = False, dry_run: bool = False) -> int:
        """0 = guardado/ok, 1 = fallo. Nunca lanza: lo llama la pipeline como paso aparte."""
        ahora = datetime.now(timezone.utc)
        fecha_hoy = FarmaciaTurnoAgent.arg_today(ahora)
        if not force and not self.needs_refresh(ahora):
            print(f"[farmacia] {fecha_hoy} ya esta cargada y fresca, no hace falta refrescar")
            return 0

        registro = self.scrape(ahora)
        if registro.get("fecha") is None:
            # Nadie cubre el dia: se guarda la fila stale para que la UI avise,
            # nunca se muestra una farmacia vieja como si fuera la de hoy.
            registro["fecha"] = fecha_hoy.isoformat()
            registro["stale"] = True

        print(f"[farmacia] {registro['fecha']} -> {registro['nombre']} "
              f"(fuente={registro['fuente']}, respaldo={registro['fuentes']}, "
              f"discrepancia={registro['discrepancia']}, stale={registro['stale']})")
        if dry_run:
            print("[farmacia] dry-run: no escribo en Supabase")
            return 0
        return 0 if self.save(registro) else 1


    @staticmethod
    def parse_info_title(title: str) -> Optional[dict]:
        """Titulo de la nota diaria de InfoSaladillo -> {'nombre','direccion','telefono'}.

        'Libertad - Av. Rivadavia 3158 - <telefono> 2345-532872' -> Libertad / 3158 / 2345-532872
        Devuelve None cuando el titulo no es una nota de turno (no trae direccion).
        """
        partes = [p.strip() for p in FarmaciaTurnoAgent._SEPARADOR.split((title or "").strip()) if p.strip()]
        if len(partes) < 2:
            return None

        telefono = None
        campos = []
        for campo in partes[1:]:
            digitos = re.findall(r"\d", campo)
            letras = re.findall(r"[a-zA-Z\u00e1-\u00fa]", campo)
            if len(digitos) >= 6 and not letras:
                match = FarmaciaTurnoAgent._TELEFONO.search(campo)
                if match:
                    telefono = match.group(0).strip()
            else:
                campos.append(campo)

        if not campos:
            return None
        direccion = campos[0]
        if not FarmaciaTurnoAgent._TIENE_DIGITO.search(direccion):
            return None

        return {"nombre": partes[0], "direccion": direccion, "telefono": telefono}

    @staticmethod
    def es_nota_de_turno(title: Optional[str]) -> bool:
        """True si el título es la nota diaria de farmacia de turno de las fuentes locales.

        Firma en la práctica: el carácter ☎ del título original de InfoSaladillo
        ('Farmacia Orianda – Av Belgrano N° 3498 – ☎ 02344 430381') o la frase
        'farmacia de turno' al inicio. La capa FarmaciaOverlay del reproductor ya
        cubre este dato: estos artículos no deben generar slide.
        """
        limpio = unicodedata.normalize("NFKC", (title or "")).strip()
        if not limpio:
            return False
        if "☎" in limpio or "✆" in limpio or "📞" in limpio:
            return True
        minimizado = re.sub(r"[^a-z0-9]+", " ", limpio.lower()).strip()
        return minimizado.startswith("farmacia de turno")


if __name__ == "__main__":
    argv = sys.argv[1:]
    sys.exit(FarmaciaTurnoAgent().run(force="--force" in argv, dry_run="--dry-run" in argv))
