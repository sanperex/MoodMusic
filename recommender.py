from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from config import MAPEO_MUSICAL, NUM_RECOMENDACIONES
from music_client import obtener_candidatas, buscar_en_youtube, PORTADA_RESPALDO, _normalizar_texto

# Peso del feedback negativo: cuánto resta parecerse a una canción rechazada (👎)
PESO_RECHAZO = 0.3
# Cuántas veces cuenta cada canción marcada con 👍 dentro del perfil
PESO_LIKE = 2
# Máximo de canciones del mismo artista en un Top 3 (para dar variedad)
MAX_POR_ARTISTA = 2


def _clave(titulo: str, artista: str) -> tuple:
    return (titulo.lower(), artista.lower())


# Peso de cada parte del perfil en la afinidad final. Si una parte está vacía
# (ej. el usuario no dio gustos), su peso se reparte entre las demás.
PESOS_PERFIL = {"gustos": 0.55, "emocion": 0.30, "likes": 0.15}


def _puntuar(perfiles: dict[str, str], textos_candidatas: list[str], textos_rechazados: list[str]) -> list[float]:
    """
    TF-IDF + similitud del coseno por partes:
      afinidad = Σ peso_parte * coseno(canción, perfil_parte) - PESO_RECHAZO * parecido a rechazadas

    Se separa en partes porque con un solo texto el IDF castiga lo que más se repite
    en el pool (justo el género favorito) y ganaban canciones genéricas por emoción.
    """
    activos = {k: v for k, v in perfiles.items() if v.strip()}
    if not activos:
        return [0.0] * len(textos_candidatas)

    nombres = list(activos)
    corpus = [activos[k] for k in nombres] + textos_candidatas + textos_rechazados
    try:
        matriz = TfidfVectorizer(strip_accents="unicode").fit_transform(corpus)
    except ValueError:  # vocabulario vacío
        return [0.0] * len(textos_candidatas)

    p, n = len(nombres), len(textos_candidatas)
    candidatas = matriz[p:p + n]
    total_pesos = sum(PESOS_PERFIL[k] for k in nombres)

    puntajes = 0
    for i, nombre in enumerate(nombres):
        sim = cosine_similarity(matriz[i:i + 1], candidatas).flatten()
        puntajes = puntajes + (PESOS_PERFIL[nombre] / total_pesos) * sim

    if textos_rechazados:
        penalizacion = cosine_similarity(candidatas, matriz[p + n:]).max(axis=1)
        puntajes = puntajes - PESO_RECHAZO * penalizacion

    return [float(x) for x in puntajes]


def generar_recomendaciones(
    emocion_clave: str,
    estrategia: str,
    generos_favoritos: list[str] = None,
    artistas_favoritos: list[str] = None,
    canciones_gustadas: list[dict] = None,
    historial_ids: set[tuple] = None,
    canciones_rechazadas: list[dict] = None,
) -> list[dict]:
    """
    Selecciona el Top 3 de canciones personalizadas usando TF-IDF y Similitud del Coseno,
    y enriquece las ganadoras con enlace y portada de YouTube (reutilizando datos si ya
    provienen de YouTube para no gastar cuota).
    """
    generos_favoritos = generos_favoritos or []
    artistas_favoritos = artistas_favoritos or []
    canciones_gustadas = canciones_gustadas or []
    historial_ids = historial_ids or set()
    canciones_rechazadas = canciones_rechazadas or []

    # 1. Reglas musicales según emoción y estrategia
    info_emocion = MAPEO_MUSICAL.get(emocion_clave, MAPEO_MUSICAL["neutralidad"])
    config_estrategia = info_emocion.get(estrategia, info_emocion["acompanar"])

    tags_emocionales = config_estrategia["tags"]
    ambiente = config_estrategia["ambiente"]
    motivo_base = config_estrategia["motivo"]

    # 2. Candidatas (Last.fm + YouTube para géneros regionales)
    candidatas = obtener_candidatas(
        tags_emocionales=tags_emocionales,
        generos_favoritos=generos_favoritos,
        artistas_favoritos=artistas_favoritos,
    )

    # 3. Nunca repetir rechazadas. Preferir canciones no mostradas; si ya se mostraron
    #    todas, se permite repetir las que no fueron rechazadas.
    claves_rechazadas = {tuple(r["clave"]) for r in canciones_rechazadas if r.get("clave")}
    permitidas = [c for c in candidatas if _clave(c["titulo"], c["artista"]) not in claves_rechazadas]
    candidatas_nuevas = [c for c in permitidas if _clave(c["titulo"], c["artista"]) not in historial_ids]
    if not candidatas_nuevas:
        candidatas_nuevas = permitidas
    if not candidatas_nuevas:
        return []

    # 4. Perfil del usuario en tres partes: gustos, emoción y likes de la sesión
    perfiles = {
        "gustos": " ".join([g.lower() for g in generos_favoritos] + [a.lower() for a in artistas_favoritos]),
        "emocion": " ".join(tags_emocionales),
        "likes": " ".join(
            t.get("texto_caracteristicas", "") for t in canciones_gustadas for _ in range(PESO_LIKE)
        ),
    }

    # 5. Puntuar y ordenar (a igual puntaje, gana la que ya trae portada: 0 unidades extra)
    puntajes = _puntuar(
        perfiles,
        [c["texto_caracteristicas"] for c in candidatas_nuevas],
        [r.get("texto_caracteristicas", "") for r in canciones_rechazadas if r.get("texto_caracteristicas")],
    )
    canciones_puntuadas = sorted(
        zip(candidatas_nuevas, puntajes),
        key=lambda x: (round(x[1], 4), "portada" in x[0]),
        reverse=True,
    )

    # 6. Top 3 con variedad de artistas
    seleccion = []
    por_artista = {}
    for cancion, score in canciones_puntuadas:
        artista = cancion["artista"].lower()
        if por_artista.get(artista, 0) >= MAX_POR_ARTISTA:
            continue
        seleccion.append((cancion, score))
        por_artista[artista] = por_artista.get(artista, 0) + 1
        if len(seleccion) == NUM_RECOMENDACIONES:
            break
    if len(seleccion) < NUM_RECOMENDACIONES:  # pocas opciones: completar sin la regla
        for par in canciones_puntuadas:
            if par not in seleccion:
                seleccion.append(par)
            if len(seleccion) == NUM_RECOMENDACIONES:
                break

    # 7. Enriquecer con YouTube solo las ganadoras que no traen portada
    recomendaciones_finales = []
    for cancion, score in seleccion:
        texto = cancion["texto_caracteristicas"]
        es_artista_fav = any(fav.lower() in cancion["artista"].lower() for fav in artistas_favoritos)
        genero_fav = next((g for g in generos_favoritos if _normalizar_texto(g) in texto), None)
        motivo = motivo_base
        if es_artista_fav:
            motivo = f"{motivo_base} Además, es de tus artistas favoritos ({cancion['artista']})."
        elif genero_fav:
            motivo = f"{motivo_base} Además, coincide con tu género favorito ({genero_fav})."

        if "portada" in cancion:
            enlace_final, portada_final = cancion["enlace"], cancion["portada"]
        else:
            try:
                datos_yt = buscar_en_youtube(cancion["titulo"], cancion["artista"], cancion.get("enlace", ""))
            except Exception as e:  # nunca romper la recomendación por YouTube
                print(f"⚠️ Fallo inesperado enriqueciendo '{cancion['titulo']}': {e}")
                datos_yt = {"enlace": cancion.get("enlace", ""), "portada": PORTADA_RESPALDO}
            enlace_final, portada_final = datos_yt["enlace"], datos_yt["portada"]

        recomendaciones_finales.append({
            "cancion": cancion["titulo"],
            "artista": cancion["artista"],
            "genero": cancion["genero"],
            "ambiente": ambiente,
            "motivo": motivo,
            "enlace": enlace_final or "https://www.youtube.com",
            "portada": portada_final,
            "_afinidad": round(max(score, 0.0) * 100, 1),
            "_texto_caracteristicas": cancion["texto_caracteristicas"],
            "_clave": _clave(cancion["titulo"], cancion["artista"]),
        })

    return recomendaciones_finales
