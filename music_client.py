import html
import json
import os
import re
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import quote_plus

import requests

from config import (
    LASTFM_API_KEY,
    LASTFM_BASE_URL,
    YOUTUBE_API_KEY,
    YOUTUBE_SEARCH_URL,
)

# Imagen de respaldo en caso de que una búsqueda no devuelva miniatura
PORTADA_RESPALDO = "https://images.unsplash.com/photo-1511671782779-c97d3d27a1d4?w=600&q=80"

# ─── Control de cuota de YouTube Data API v3 ──────────────────────────────────
# search.list cuesta 100 unidades SIN importar maxResults (1 o 50 cuestan igual).
YT_COSTO_BUSQUEDA = 100
# Tope propio por debajo de las 10.000 diarias, para no quedarse en cero en una demo.
YT_LIMITE_UNIDADES = int(os.getenv("YOUTUBE_LIMITE_UNIDADES", "9000"))
# Modo ahorro: "1" = no busca en YouTube las canciones de Last.fm (usa enlace de búsqueda
# gratuito y portada de respaldo). Las búsquedas de géneros regionales siguen activas.
YT_MODO_AHORRO = os.getenv("YOUTUBE_MODO_AHORRO", "0") == "1"
# Las búsquedas guardadas en disco se reutilizan durante estos días.
YT_CACHE_DIAS = 7
RUTA_CACHE_YT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache_youtube.json")

# Caché en memoria para Last.fm (no tiene cuota diaria, pero así responde más rápido).
LASTFM_CACHE_SEGUNDOS = 60 * 60

# Traducción de etiquetas emocionales de Last.fm (inglés) a un matiz en español para
# que las búsquedas en YouTube de géneros regionales encuentren canciones en español.
MATIZ_ES = {
    "happy": "alegre", "upbeat": "alegre", "feel good": "alegre", "dance": "para bailar",
    "energetic": "animada", "uplifting": "animada", "workout": "animada", "funk": "para bailar",
    "sad": "triste", "melancholic": "despecho", "piano": "romantica",
    "chill": "suave", "calm": "suave", "relaxing": "relajante", "acoustic": "acustica",
    "ambient": "relajante", "lo-fi": "suave", "soft": "suave", "sleep": "suave",
    "instrumental": "instrumental", "hopeful": "positiva", "warm": "romantica",
    "rock": "con energia", "metal": "con energia", "intense": "con energia", "punk": "con energia",
    "dark": "nostalgica", "atmospheric": "nostalgica", "soundtrack": "nostalgica",
    "dramatic": "con energia", "post-rock": "con energia", "electronic": "animada",
    "experimental": "diferente", "indie": "", "alternative": "", "pop": "",
}

# Palabras que delatan videos que NO son una canción individual.
PATRON_VIDEO_INVALIDO = re.compile(
    r"\b(mix|mixes|megamix|enganchados?|popurr?i|full album|album completo|"
    r"concierto completo|en vivo completo|podcast|entrevista|interview|"
    r"playlist|lista de reproduccion|recopilacion|compilado|compilation|"
    r"grandes exitos|lo mejor de|exitos de|greatest hits|best of|"
    r"\d+\s*(horas?|hours?|hrs?)|karaoke|tutorial|reaccion|reaction|clase de)\b",
    re.IGNORECASE,
)

_lock = threading.Lock()
_cache_lastfm: dict = {}


# ─── Utilidades ───────────────────────────────────────────────────────────────

def _normalizar_texto(texto: str) -> str:
    """Minúsculas y sin tildes: 'Música Popular' -> 'musica popular'."""
    sin_tildes = unicodedata.normalize("NFKD", texto or "")
    sin_tildes = "".join(c for c in sin_tildes if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", sin_tildes).strip().lower()


def _hoy_pacifico() -> str:
    """La cuota de YouTube se reinicia a medianoche hora del Pacífico (aprox. UTC-8)."""
    return datetime.now(timezone(timedelta(hours=-8))).strftime("%Y-%m-%d")


def _cargar_cache_yt() -> dict:
    try:
        with open(RUTA_CACHE_YT, "r", encoding="utf-8") as f:
            datos = json.load(f)
        if isinstance(datos, dict) and "busquedas" in datos and "cuota" in datos:
            return datos
    except (OSError, ValueError):
        pass
    return {"busquedas": {}, "cuota": {"fecha": _hoy_pacifico(), "unidades": 0, "agotada": False}}


def _guardar_cache_yt():
    try:
        limite = time.time() - YT_CACHE_DIAS * 86400
        _cache_yt["busquedas"] = {
            k: v for k, v in _cache_yt["busquedas"].items() if v.get("t", 0) >= limite
        }
        tmp = RUTA_CACHE_YT + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_cache_yt, f, ensure_ascii=False)
        os.replace(tmp, RUTA_CACHE_YT)
    except OSError as e:
        print(f"⚠️ No se pudo guardar la caché de YouTube: {e}")


_cache_yt = _cargar_cache_yt()


def _reiniciar_cuota_si_nuevo_dia():
    hoy = _hoy_pacifico()
    if _cache_yt["cuota"].get("fecha") != hoy:
        _cache_yt["cuota"] = {"fecha": hoy, "unidades": 0, "agotada": False}


def estado_cuota_youtube() -> dict:
    """Unidades usadas hoy y si la cuota está bloqueada (útil para logs o un comando)."""
    with _lock:
        _reiniciar_cuota_si_nuevo_dia()
        return dict(_cache_yt["cuota"], limite=YT_LIMITE_UNIDADES)


def _url_busqueda_youtube(titulo: str, artista: str) -> str:
    """Enlace de búsqueda en YouTube: no gasta cuota y siempre funciona."""
    return "https://www.youtube.com/results?search_query=" + quote_plus(f"{titulo} {artista}")


def _mejor_miniatura(thumbnails: dict) -> str:
    return (
        thumbnails.get("high", {}).get("url")
        or thumbnails.get("medium", {}).get("url")
        or thumbnails.get("default", {}).get("url")
        or PORTADA_RESPALDO
    )


def _es_video_valido(titulo: str) -> bool:
    """Descarta mixes, compilaciones, podcasts, karaokes y videos de varias horas."""
    return not PATRON_VIDEO_INVALIDO.search(_normalizar_texto(html.unescape(titulo)))


def _limpiar_canal(canal: str) -> str:
    canal = re.sub(r"\s*-\s*topic$", "", canal or "", flags=re.IGNORECASE)
    canal = re.sub(r"(vevo|oficial|official|music|musica|tv)$", "", canal, flags=re.IGNORECASE)
    return canal.strip(" -|")


def _limpiar_titulo_youtube(titulo_raw: str, canal: str, termino_busqueda: str) -> tuple[str, str]:
    """
    Extrae (titulo_cancion, artista) desde títulos típicos de YouTube como
    'Jorge Velosa - La Cucharita (Video Oficial)'.
    """
    texto = html.unescape(titulo_raw).strip()
    texto = re.sub(
        r"[\(\[][^\)\]]*(official|oficial|video|audio|lyric|letra|hd|4k|en vivo|live|visualizer)[^\)\]]*[\)\]]",
        "",
        texto,
        flags=re.IGNORECASE,
    )
    texto = re.sub(r"\s*\|.*$", "", texto).strip()  # 'Canción | Canal' -> 'Canción'

    for separador in (" - ", " – ", " — "):
        if separador in texto:
            artista, titulo = (p.strip() for p in texto.split(separador, 1))
            if artista and titulo:
                return titulo, artista

    artista = _limpiar_canal(canal) or termino_busqueda.title()
    return texto, artista


# ─── Peticiones a las APIs ────────────────────────────────────────────────────

def _hacer_peticion_lastfm(params: dict) -> dict:
    """GET seguro a Last.fm con caché en memoria y manejo de errores."""
    if not LASTFM_API_KEY:
        print("❌ ERROR: LASTFM_API_KEY no está configurada en el archivo .env")
        return {}

    clave = json.dumps(params, sort_keys=True)
    with _lock:
        guardado = _cache_lastfm.get(clave)
        if guardado and time.time() - guardado["t"] < LASTFM_CACHE_SEGUNDOS:
            return guardado["datos"]

    parametros_completos = {"api_key": LASTFM_API_KEY, "format": "json", **params}
    try:
        respuesta = requests.get(LASTFM_BASE_URL, params=parametros_completos, timeout=10)
        respuesta.raise_for_status()
        datos = respuesta.json()
    except (requests.exceptions.RequestException, ValueError) as e:
        print(f"⚠️ Error al consultar Last.fm ({params.get('method')}): {e}")
        return {}

    # Last.fm devuelve errores con HTTP 200 y un campo "error"
    if "error" in datos:
        print(f"⚠️ Last.fm respondió error {datos.get('error')} ({params.get('method')}): {datos.get('message')}")
        return {}

    with _lock:
        _cache_lastfm[clave] = {"t": time.time(), "datos": datos}
    return datos


def _youtube_buscar(consulta: str, max_resultados: int) -> list[dict]:
    """
    ÚNICO punto que llama a search.list. Reutiliza resultados guardados en disco,
    lleva la cuenta de unidades del día y se bloquea solo si la cuota se agota.
    Devuelve una lista de {video_id, titulo, canal, portada}.
    """
    if not YOUTUBE_API_KEY:
        return []

    clave = f"{_normalizar_texto(consulta)}|{max_resultados}"
    with _lock:
        _reiniciar_cuota_si_nuevo_dia()
        guardado = _cache_yt["busquedas"].get(clave)
        if guardado and time.time() - guardado.get("t", 0) < YT_CACHE_DIAS * 86400:
            return guardado["items"]

        cuota = _cache_yt["cuota"]
        if cuota["agotada"] or cuota["unidades"] + YT_COSTO_BUSQUEDA > YT_LIMITE_UNIDADES:
            print(f"🛑 YouTube en pausa: {cuota['unidades']}/{YT_LIMITE_UNIDADES} unidades usadas hoy.")
            return []
        # Se reserva el costo antes de llamar (Google cobra aunque no haya resultados)
        cuota["unidades"] += YT_COSTO_BUSQUEDA

    parametros = {
        "part": "snippet",
        "q": consulta,
        "type": "video",
        "videoCategoryId": "10",  # Categoría 10 = Música
        "maxResults": max_resultados,
        "regionCode": "CO",
        "relevanceLanguage": "es",
        "fields": "items(id/videoId,snippet(title,channelTitle,thumbnails))",
        "key": YOUTUBE_API_KEY,
    }

    try:
        respuesta = requests.get(YOUTUBE_SEARCH_URL, params=parametros, timeout=10)
        if respuesta.status_code == 403 and "quota" in respuesta.text.lower():
            with _lock:
                _cache_yt["cuota"]["agotada"] = True
                _guardar_cache_yt()
            print("🛑 Cuota diaria de YouTube agotada. Se usará el modo sin API hasta mañana.")
            return []
        respuesta.raise_for_status()
        datos = respuesta.json()
    except (requests.exceptions.RequestException, ValueError) as e:
        print(f"⚠️ Error al consultar YouTube ('{consulta}'): {e}")
        with _lock:
            _guardar_cache_yt()  # guarda las unidades gastadas
        return []

    items = []
    for item in datos.get("items", []):
        video_id = item.get("id", {}).get("videoId")
        snippet = item.get("snippet", {})
        if video_id and snippet.get("title"):
            items.append({
                "video_id": video_id,
                "titulo": snippet["title"],
                "canal": snippet.get("channelTitle", ""),
                "portada": _mejor_miniatura(snippet.get("thumbnails", {})),
            })

    with _lock:
        _cache_yt["busquedas"][clave] = {"t": time.time(), "items": items}
        _guardar_cache_yt()
        print(f"📺 YouTube +{YT_COSTO_BUSQUEDA} unidades ('{consulta}'). Hoy: {_cache_yt['cuota']['unidades']}/{YT_LIMITE_UNIDADES}")
    return items


def buscar_en_youtube(titulo: str, artista: str, enlace_respaldo: str = "") -> dict:
    """
    Enlace directo y portada de una canción concreta. Si no hay cuota, no hay clave
    o está activo el modo ahorro, devuelve un enlace de búsqueda (0 unidades).
    """
    respaldo = {"enlace": _url_busqueda_youtube(titulo, artista), "portada": PORTADA_RESPALDO}
    if YT_MODO_AHORRO:
        return respaldo

    # maxResults=3 cuesta lo mismo que 1 y permite saltar un video inválido
    for item in _youtube_buscar(f"{titulo} {artista}", max_resultados=3):
        if _es_video_valido(item["titulo"]):
            return {
                "enlace": f"https://www.youtube.com/watch?v={item['video_id']}",
                "portada": item["portada"],
            }
    return respaldo


def buscar_candidatas_youtube(
    termino: str,
    etiqueta_genero: str,
    tags_extra: list[str] = None,
    matiz: str = "",
    limite: int = 12,
) -> list[dict]:
    """
    Candidatas directas desde YouTube (ideal para géneros regionales: carranga,
    vallenato, música popular, salsa, reggaetón...). Una sola búsqueda de 100 unidades
    trae hasta 15 videos que ya incluyen portada y enlace: no hay que buscarlos otra vez.
    """
    tags_extra = tags_extra or []
    consulta = f"{termino} {matiz}".strip()
    resultados = []

    for item in _youtube_buscar(consulta, max_resultados=15):
        if not _es_video_valido(item["titulo"]):
            continue
        titulo, artista = _limpiar_titulo_youtube(item["titulo"], item["canal"], termino)
        if not titulo or not artista:
            continue
        tags = {termino.lower(), etiqueta_genero.lower(), *(t.lower() for t in tags_extra)}
        resultados.append({
            "titulo": titulo,
            "artista": artista,
            "genero": etiqueta_genero.capitalize(),
            "tags": [t for t in tags if t],
            "enlace": f"https://www.youtube.com/watch?v={item['video_id']}",
            "portada": item["portada"],
        })
        if len(resultados) >= limite:
            break

    return resultados


# Nombre anterior, por compatibilidad
buscar_candidatas_youtube_fallback = buscar_candidatas_youtube


def buscar_canciones_por_tag(tag: str, limite: int = 8) -> list[dict]:
    """Canciones por etiqueta en Last.fm. Reintenta sin tildes si no hay resultados."""
    variantes = [tag.strip().lower()]
    sin_tildes = _normalizar_texto(tag)
    if sin_tildes not in variantes:
        variantes.append(sin_tildes)

    tracks_raw = []
    for variante in variantes:
        datos = _hacer_peticion_lastfm({"method": "tag.getTopTracks", "tag": variante, "limit": limite})
        tracks_raw = datos.get("tracks", {}).get("track", [])
        if tracks_raw:
            break

    if isinstance(tracks_raw, dict):  # Last.fm devuelve un dict si hay un solo resultado
        tracks_raw = [tracks_raw]

    resultados = []
    for item in tracks_raw:
        titulo = item.get("name", "").strip()
        artista = item.get("artist", {}).get("name", "").strip()
        if titulo and artista:
            resultados.append({
                "titulo": titulo,
                "artista": artista,
                "genero": tag.capitalize(),
                "tags": [tag.lower()],
                "enlace": item.get("url", "").strip(),
            })
    return resultados


TAGS_IGNORADOS = {
    "seen live", "favorites", "favourite", "favorite", "my favorites", "favourites",
    "love", "loved", "awesome", "beautiful", "amazing", "best", "cool", "good", "great",
    "spotify", "youtube", "albums i own", "under 2000 listeners", "all", "music",
}


def _extraer_tags(datos: dict, maximo: int) -> list[str]:
    tags_raw = datos.get("toptags", {}).get("tag", [])
    if isinstance(tags_raw, dict):
        tags_raw = [tags_raw]
    tags = []
    for t in tags_raw:
        nombre = _normalizar_texto(t.get("name", ""))
        if nombre and nombre not in TAGS_IGNORADOS and len(nombre) <= 25:
            tags.append(nombre)
        if len(tags) >= maximo:
            break
    return tags


def buscar_genero_artista(artista: str) -> str:
    """Género real de un artista según Last.fm (ej. 'Silvestre Dangond' -> 'Vallenato')."""
    datos = _hacer_peticion_lastfm({"method": "artist.getTopTags", "artist": artista.strip(), "autocorrect": 1})
    tags = _extraer_tags(datos, 1)
    return tags[0].capitalize() if tags else ""


def buscar_tags_cancion(titulo: str, artista: str) -> list[str]:
    """Etiquetas de la canción en Last.fm (ej. 'romantic', 'sad', 'dance'): dan el matiz emocional."""
    datos = _hacer_peticion_lastfm({
        "method": "track.getTopTags", "track": titulo, "artist": artista, "autocorrect": 1,
    })
    return _extraer_tags(datos, 6)


def buscar_canciones_por_artista(artista: str, limite: int = 5) -> list[dict]:
    """Canciones populares de un artista favorito en Last.fm (corrige nombres mal escritos)."""
    datos = _hacer_peticion_lastfm({
        "method": "artist.getTopTracks",
        "artist": artista.strip(),
        "autocorrect": 1,
        "limit": limite,
    })

    tracks_raw = datos.get("toptracks", {}).get("track", [])
    if isinstance(tracks_raw, dict):
        tracks_raw = [tracks_raw]

    genero = buscar_genero_artista(artista) if tracks_raw else ""
    resultados = []
    for item in tracks_raw:
        titulo = item.get("name", "").strip()
        nombre_artista = item.get("artist", {}).get("name", artista).strip()
        if titulo and nombre_artista:
            resultados.append({
                "titulo": titulo,
                "artista": nombre_artista,
                "genero": genero or "Favorito del usuario",
                "tags": [t for t in (nombre_artista.lower(), "favorito", genero.lower()) if t],
                "enlace": item.get("url", "").strip(),
            })
    return resultados


def _matiz_en_espanol(tags_emocionales: list[str]) -> str:
    for tag in tags_emocionales:
        matiz = MATIZ_ES.get(tag.lower())
        if matiz:
            return matiz
    return ""


def obtener_candidatas(
    tags_emocionales: list[str],
    generos_favoritos: list[str] = None,
    artistas_favoritos: list[str] = None,
) -> list[dict]:
    """
    Construye el pool de canciones candidatas priorizando los géneros y artistas
    favoritos del usuario sobre las etiquetas emocionales genéricas.

    Estrategia de cuota: Last.fm primero (gratis). Solo si trae menos de 3 canciones
    se hace UNA búsqueda combinada en YouTube (término + matiz emocional en español).
    """
    generos_favoritos = generos_favoritos or []
    artistas_favoritos = artistas_favoritos or []
    candidatas_dict = {}
    matiz = _matiz_en_espanol(tags_emocionales)

    def _agregar_canciones(lista_canciones: list[dict], etiqueta_extra: str = ""):
        for cancion in lista_canciones:
            clave = (cancion["titulo"].lower(), cancion["artista"].lower())
            if clave not in candidatas_dict:
                candidatas_dict[clave] = cancion
                continue
            existente = candidatas_dict[clave]
            if etiqueta_extra and etiqueta_extra.lower() not in existente["tags"]:
                existente["tags"].append(etiqueta_extra.lower())
            if existente["genero"] == "Favorito del usuario" and cancion["genero"] != "Favorito del usuario":
                existente["genero"] = cancion["genero"]
            if "portada" not in existente and "portada" in cancion:
                existente["portada"] = cancion["portada"]
                existente["enlace"] = cancion["enlace"]

    tiene_preferencias = bool(generos_favoritos or artistas_favoritos)

    # 1. Géneros favoritos. Last.fm casi no tiene etiquetas de ánimo para música latina,
    #    así que se busca también "género + matiz" en YouTube (ej. "salsa triste").
    #    Esas canciones traen la emoción y la portada (no hay que buscarlas de nuevo).
    #    En modo ahorro solo se busca en YouTube si Last.fm trae < 3.
    for genero in generos_favoritos[:2]:
        canciones_gen = buscar_canciones_por_tag(genero, limite=8)
        if len(canciones_gen) < 3 or (matiz and not YT_MODO_AHORRO):
            print(f"ℹ️ Buscando '{genero} {matiz}' en YouTube...")
            canciones_gen.extend(buscar_candidatas_youtube(
                termino=genero,
                etiqueta_genero=genero,
                tags_extra=tags_emocionales[:2],
                matiz=matiz,
            ))
        _agregar_canciones(canciones_gen, genero)

    # 2. Artistas favoritos (respaldo YouTube si Last.fm trae < 3)
    for artista in artistas_favoritos[:2]:
        canciones_art = buscar_canciones_por_artista(artista, limite=6)
        if len(canciones_art) < 3:
            print(f"ℹ️ Pocos resultados en Last.fm para '{artista}'. Buscando en YouTube...")
            canciones_art.extend(buscar_candidatas_youtube(
                termino=artista,
                etiqueta_genero="Favorito del usuario",
                tags_extra=tags_emocionales[:2],
                limite=8,
            ))
        _agregar_canciones(canciones_art, artista)

    # 3. Matiz emocional de las canciones favoritas: etiquetas reales de Last.fm
    #    (gratis, en paralelo). Sin esto, ninguna canción de tus gustos "sabe" si es
    #    alegre o triste y el modelo prefería canciones genéricas en inglés.
    sin_tags = [c for c in candidatas_dict.values() if "portada" not in c][:16]
    if sin_tags:
        with ThreadPoolExecutor(max_workers=4) as pool:
            for cancion, tags in zip(sin_tags, pool.map(
                lambda c: buscar_tags_cancion(c["titulo"], c["artista"]), sin_tags
            )):
                cancion["tags"].extend(t for t in tags if t not in cancion["tags"])

    # 4. Canciones genéricas por emoción: solo si no hay preferencias o si tus gustos
    #    trajeron muy pocas canciones (relleno para no quedarse sin Top 3).
    if not tiene_preferencias or len(candidatas_dict) < 6:
        limite_emocion = 3 if tiene_preferencias else 6
        for tag in tags_emocionales[:3]:
            _agregar_canciones(buscar_canciones_por_tag(tag, limite=limite_emocion), tag)

    lista_final = []
    for cancion in candidatas_dict.values():
        tags_unicos = " ".join(sorted(set(cancion["tags"])))
        cancion["texto_caracteristicas"] = _normalizar_texto(
            f"{cancion['artista']} {cancion['genero']} {tags_unicos}"
        )
        lista_final.append(cancion)

    return lista_final


# ─── Prueba rápida (gasta cuota real solo la primera vez; luego usa la caché) ─
if __name__ == "__main__":
    print("🪗 Probando búsqueda priorizada con Carranga y Vallenato...\n")
    muestra = obtener_candidatas(
        tags_emocionales=["happy", "upbeat"],
        generos_favoritos=["carranga", "vallenato"],
        artistas_favoritos=["Jorge Velosa"],
    )
    print(f"✅ Total de candidatas encontradas: {len(muestra)}\n")
    for i, c in enumerate(muestra[:10], 1):
        fuente = "YouTube" if "portada" in c else "Last.fm"
        print(f"{i}. {c['titulo']} - {c['artista']} | Género: {c['genero']} | Fuente: {fuente}")
    print(f"\n📊 Cuota: {estado_cuota_youtube()}")
